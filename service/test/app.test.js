import assert from "node:assert/strict";
import { test } from "node:test";
import { createApp } from "../src/app.js";
import { openDb } from "../src/db.js";

const TEST_CONFIG = { port: 0, apiKey: "test-key", nsHost: "https://ns.example.com" };

/** Starts the app on an ephemeral port and returns its base URL + a teardown function. */
async function startTestServer() {
  const app = createApp(TEST_CONFIG, openDb(":memory:"));
  const server = await new Promise((resolve) => {
    const s = app.listen(0, () => resolve(s));
  });
  const { port } = server.address();
  return { baseUrl: `http://127.0.0.1:${port}`, close: () => new Promise((r) => server.close(r)) };
}

test("GET /healthz responds ok without authentication", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/healthz`);
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { status: "ok" });
  } finally {
    await close();
  }
});

test("GET /v1/anything without a bearer token is rejected", async () => {
  const { baseUrl, close } = await startTestServer();
  try {
    const res = await fetch(`${baseUrl}/v1/anything`);
    assert.equal(res.status, 401);
  } finally {
    await close();
  }
});
