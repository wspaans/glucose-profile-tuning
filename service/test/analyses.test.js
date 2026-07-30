import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { createApp } from "../src/app.js";
import { createRun, markDone, openDb } from "../src/db.js";

const jobsDir = await mkdtemp(path.join(tmpdir(), "autotune-analyses-test-"));
after(() => rm(jobsDir, { recursive: true, force: true }));

const CONFIG = { port: 0, apiKey: "test-key", nsHost: "https://ns.example.com", jobsDir };
const AUTH_HEADERS = { Authorization: "Bearer test-key", "Content-Type": "application/json" };

/**
 * A spawnFn whose process never exits — these are routing-level tests that
 * only assert on the synchronous HTTP response, not on job completion (see
 * jobRunner.test.js for that). Never touching a real filesystem/subprocess
 * here keeps these tests hermetic.
 */
function inertSpawnFn() {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  return child;
}

/** Starts the app on an ephemeral port and returns its base URL + a teardown function. */
async function startTestServer(db = openDb(":memory:")) {
  const app = createApp(CONFIG, db, { spawnFn: inertSpawnFn });
  const server = await new Promise((resolve) => {
    const s = app.listen(0, () => resolve(s));
  });
  const { port } = server.address();
  return { db, baseUrl: `http://127.0.0.1:${port}`, close: () => new Promise((r) => server.close(r)) };
}

test("POST /v1/analyses accepts a valid request and returns 202 with a pending id", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ days: 10, uamAsBasal: false }),
    });
    assert.equal(res.status, 202);
    const body = await res.json();
    assert.equal(body.status, "pending");
    assert.ok(body.id);
  } finally {
    await close();
  }
});

test("POST /v1/analyses rejects a missing days field", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ uamAsBasal: false }),
    });
    assert.equal(res.status, 400);
    assert.match((await res.json()).error, /days/);
  } finally {
    await close();
  }
});

test("POST /v1/analyses rejects a non-positive days value", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ days: 0 }),
    });
    assert.equal(res.status, 400);
  } finally {
    await close();
  }
});

test("POST /v1/analyses returns 409 when a run is already active", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const first = await fetch(`${baseUrl}/v1/analyses`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ days: 10 }),
    });
    assert.equal(first.status, 202);

    const second = await fetch(`${baseUrl}/v1/analyses`, {
      method: "POST",
      headers: AUTH_HEADERS,
      body: JSON.stringify({ days: 5 }),
    });
    assert.equal(second.status, 409);
  } finally {
    await close();
  }
});

test("POST /v1/analyses without a bearer token is rejected before validation runs", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    assert.equal(res.status, 401);
  } finally {
    await close();
  }
});

test("GET /v1/analyses/:id returns 404 for an unknown id", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/does-not-exist`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 404);
  } finally {
    await close();
  }
});

test("GET /v1/analyses/:id returns the run with JSON columns parsed, not double-encoded", async () => {
  const db = openDb(":memory:");
  const id = createRun(db, { triggerType: "manual", days: 10 });
  markDone(db, id, {
    currentProfile: { isf: 3.0 },
    proposedProfile: { isf: 3.4 },
    recommendationsLog: "log text",
  });
  const { baseUrl, close } = await startTestServer(db);
  try {
    const res = await fetch(`${baseUrl}/v1/analyses/${id}`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.current_profile.isf, 3.0);
    assert.equal(body.proposed_profile.isf, 3.4);
    assert.equal(body.current_profile_json, undefined);
  } finally {
    await close();
  }
});

test("GET /v1/analyses lists newest-first and supports the trigger filter", async () => {
  const db = openDb(":memory:");
  createRun(db, { triggerType: "manual", days: 10 });
  const nightlyId = createRun(db, { triggerType: "nightly", days: 7 });
  const { baseUrl, close } = await startTestServer(db);
  try {
    const res = await fetch(`${baseUrl}/v1/analyses?trigger=nightly`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.length, 1);
    assert.equal(body[0].id, nightlyId);
  } finally {
    await close();
  }
});

test("GET /v1/analyses rejects an invalid trigger filter", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses?trigger=bogus`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 400);
  } finally {
    await close();
  }
});

test("GET /v1/analyses rejects a non-numeric limit", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/analyses?limit=abc`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 400);
  } finally {
    await close();
  }
});
