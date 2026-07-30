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

test("GET /v1/profiles returns the profile names on success", async () => {
  const { baseUrl, close } = await startTestServer(fakeFetch({ body: [{ store: { Default: {}, Winter: {} } }] }));
  try {
    const res = await fetch(`${baseUrl}/v1/profiles`, { headers: AUTH_HEADERS });
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { profiles: ["Default", "Winter"] });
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
