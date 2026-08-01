import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { test } from "node:test";
import { createApp } from "../src/app.js";
import { createRun, getRun, markDone, openDb } from "../src/db.js";

const CONFIG = { port: 0, apiKey: "test-key", nsHost: "https://ns.example.com", nsToken: "plain-token" };
const AUTH_HEADERS = { Authorization: "Bearer test-key", "Content-Type": "application/json" };
const VALID_PROFILE = { dia: 5, basalprofile: [{ time: "00:00", rate: 0.25 }] };

/** A spawnFn whose fake `oref0-upload-profile` process closes with a fixed exit code/output. */
function fakeSpawn({ exitCode = 0, stdout = "Profile uploaded to Nightscout", stderr = "" } = {}) {
  const calls = [];
  const spawnFn = (command, args, options) => {
    calls.push({ command, args, options });
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    process.nextTick(() => {
      if (stdout) child.stdout.emit("data", stdout);
      if (stderr) child.stderr.emit("data", stderr);
      child.emit("close", exitCode);
    });
    return child;
  };
  spawnFn.calls = calls;
  return spawnFn;
}

async function startTestServer(db, spawnFn) {
  const app = createApp(CONFIG, db, { spawnFn });
  const server = await new Promise((resolve) => {
    const s = app.listen(0, () => resolve(s));
  });
  const { port } = server.address();
  return { baseUrl: `http://127.0.0.1:${port}`, close: () => new Promise((r) => server.close(r)) };
}

function doneRun(db, { days = 10 } = {}) {
  const id = createRun(db, { triggerType: "manual", days });
  markDone(db, id, {
    currentProfile: { dia: 5 },
    proposedProfile: { dia: 5 },
    recommendationsLog: "log",
  });
  return id;
}

test("POST /v1/analyses/:id/stage returns 404 for an unknown id", async () => {
  const db = openDb(":memory:");
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/does-not-exist/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE }),
    });
    assert.equal(res.status, 404);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage returns 409 when the run isn't done", async () => {
  const db = openDb(":memory:");
  const id = createRun(db, { triggerType: "manual", days: 10 }); // stays "pending"
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE }),
    });
    assert.equal(res.status, 409);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage rejects a profile missing dia/basalprofile", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: { dia: 5, basalprofile: [] } }),
    });
    assert.equal(res.status, 400);
    assert.match((await res.json()).error, /basalprofile/);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage rejects a non-boolean switch", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE, switch: "yes" }),
    });
    assert.equal(res.status, 400);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage succeeds, records markStaged, and passes --switch through", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const spawnFn = fakeSpawn({
    stdout: "Profile uploaded to Nightscout\nSwitching profile\nProfile switch event sent to Nightscout",
  });
  const { baseUrl, close } = await startTestServer(db, spawnFn);
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE, switch: true, decisions: [{ time: "00:00", source: "current" }] }),
    });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.staged, true);
    assert.equal(body.switched, true);
    assert.match(body.output, /uploaded to Nightscout/);

    assert.ok(spawnFn.calls[0].args.includes("--switch"));

    const run = getRun(db, id);
    assert.ok(run.staged_at);
    assert.equal(run.switched, 1);
    assert.deepEqual(JSON.parse(run.staged_profile_json), VALID_PROFILE);
    assert.deepEqual(JSON.parse(run.staging_decisions_json), [{ time: "00:00", source: "current" }]);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage stores and returns an optional label (#8)", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE, label: "Winter tuning" }),
    });
    assert.equal(res.status, 200);
    assert.equal((await res.json()).label, "Winter tuning");
    assert.equal(getRun(db, id).staged_label, "Winter tuning");
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage treats an empty-string label as no label", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE, label: "" }),
    });
    assert.equal(res.status, 200);
    assert.equal(getRun(db, id).staged_label, null);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage rejects a non-string label", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE, label: 42 }),
    });
    assert.equal(res.status, 400);
    assert.match((await res.json()).error, /label/);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage returns 502 with the CLI's output when oref0-upload-profile fails", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn({ exitCode: 1, stdout: "", stderr: "Nightscout returned 401" }));
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE }),
    });
    assert.equal(res.status, 502);
    assert.match((await res.json()).error, /401/);

    const run = getRun(db, id);
    assert.equal(run.staged_at, null);
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage returns 502 (not 200) when Nightscout rejects the write despite exit code 0", async () => {
  // Regression test for the real production bug (2026-07-31): a 401 from an
  // under-scoped Nightscout token was reported to the user as a successful
  // stage, because oref0-upload-profile itself exits 0 even when its
  // Nightscout POST fails — it only console.logs the error/response body.
  const db = openDb(":memory:");
  const id = doneRun(db);
  const spawnFn = fakeSpawn({
    exitCode: 0,
    stdout: "Profile changed, uploading to Nightscout\nnull\n{ status: 401, message: 'Unauthorized', description: 'Invalid/Missing' }",
  });
  const { baseUrl, close } = await startTestServer(db, spawnFn);
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ profile: VALID_PROFILE }),
    });
    assert.equal(res.status, 502);
    assert.match((await res.json()).error, /401/);

    const run = getRun(db, id);
    assert.equal(run.staged_at, null, "a rejected Nightscout write must not be recorded as staged");
  } finally {
    await close();
  }
});

test("POST /v1/analyses/:id/stage without a bearer token is rejected", async () => {
  const db = openDb(":memory:");
  const id = doneRun(db);
  const { baseUrl, close } = await startTestServer(db, fakeSpawn());
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}/stage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile: VALID_PROFILE }),
    });
    assert.equal(res.status, 401);
  } finally {
    await close();
  }
});
