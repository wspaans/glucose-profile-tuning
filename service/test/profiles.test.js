import assert from "node:assert/strict";
import { test } from "node:test";
import { createApp } from "../src/app.js";
import { openDb } from "../src/db.js";

const CONFIG = { port: 0, apiKey: "test-key", nsHost: "https://ns.example.com", nsToken: "plain-token" };
const AUTH_HEADERS = { Authorization: "Bearer test-key" };

function fakeFetch({ ok = true, status = 200, body = [] } = {}) {
  return async () => ({ ok, status, json: async () => body });
}

async function startTestServer(fetchFn) {
  const app = createApp(CONFIG, openDb(":memory:"), { fetchFn });
  const server = await new Promise((resolve) => {
    const s = app.listen(0, () => resolve(s));
  });
  const { port } = server.address();
  return { baseUrl: `http://127.0.0.1:${port}`, close: () => new Promise((r) => server.close(r)) };
}

test("GET /v1/profiles returns name + detail for each profile on success", async () => {
  const profile = { dia: 5, units: "mmol", basal: [{ time: "00:00", value: 0.25 }], sens: [], carbratio: [] };
  const { baseUrl, close } = await startTestServer(
    fakeFetch({ body: [{ store: { Default: profile, Winter: profile } }] })
  );
  try {
    const res = await fetch(`${baseUrl}/v1/profiles`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.deepEqual(
      body.profiles.map((p) => p.name),
      ["Default", "Winter"]
    );
    assert.equal(body.profiles[0].dia, 5);
    assert.deepEqual(body.profiles[0].basal, [{ time: "00:00", value: 0.25 }]);
  } finally {
    await close();
  }
});

test("GET /v1/profiles without a bearer token is rejected", async () => {
  const { baseUrl, close } = await startTestServer(fakeFetch());
  try {
    const res = await fetch(`${baseUrl}/v1/profiles`);
    assert.equal(res.status, 401);
  } finally {
    await close();
  }
});

test("GET /v1/profiles returns 502 when Nightscout is unreachable/errors", async () => {
  const { baseUrl, close } = await startTestServer(fakeFetch({ ok: false, status: 500 }));
  try {
    const res = await fetch(`${baseUrl}/v1/profiles`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 502);
  } finally {
    await close();
  }
});
