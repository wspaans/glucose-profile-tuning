import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { NightscoutError, listProfileNames } from "../src/nightscoutClient.js";

const BASE_CONFIG = { nsHost: "https://ns.example.com" };

function fakeFetch({ ok = true, status = 200, body = [] } = {}) {
  const calls = [];
  const fetchFn = async (url, options) => {
    calls.push({ url, options });
    return { ok, status, json: async () => body };
  };
  fetchFn.calls = calls;
  return fetchFn;
}

test("listProfileNames returns the sorted profile names from the latest doc's store", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Winter: {}, Default: {}, Zomer: {} } }] });
  const names = await listProfileNames({ ...BASE_CONFIG, nsToken: "plain-token" }, fetchFn);
  assert.deepEqual(names, ["Default", "Winter", "Zomer"]);
});

test("listProfileNames returns an empty array when Nightscout has no profile document", async () => {
  const fetchFn = fakeFetch({ body: [] });
  const names = await listProfileNames({ ...BASE_CONFIG, nsToken: "plain-token" }, fetchFn);
  assert.deepEqual(names, []);
});

test("listProfileNames sends the sha1 hex digest of the token as the api-secret header, not the plain value", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: {} } }] });
  await listProfileNames({ ...BASE_CONFIG, nsToken: "plain-token" }, fetchFn);

  const [{ url, options }] = fetchFn.calls;
  assert.equal(url, "https://ns.example.com/api/v1/profile.json?count=1");
  assert.equal(options.headers["api-secret"], createHash("sha1").update("plain-token", "utf8").digest("hex"));
});

test("listProfileNames prefers nsToken over nsApiSecret when both are configured", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: {} } }] });
  await listProfileNames({ ...BASE_CONFIG, nsToken: "token-value", nsApiSecret: "secret-value" }, fetchFn);

  const [{ options }] = fetchFn.calls;
  assert.equal(options.headers["api-secret"], createHash("sha1").update("token-value", "utf8").digest("hex"));
});

test("listProfileNames strips a trailing slash from nsHost before building the URL", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: {} } }] });
  await listProfileNames({ nsHost: "https://ns.example.com/", nsToken: "t" }, fetchFn);

  assert.equal(fetchFn.calls[0].url, "https://ns.example.com/api/v1/profile.json?count=1");
});

test("listProfileNames throws NightscoutError when no credential is configured", async () => {
  await assert.rejects(() => listProfileNames({ ...BASE_CONFIG }, fakeFetch()), NightscoutError);
});

test("listProfileNames throws NightscoutError on a non-ok response", async () => {
  const fetchFn = fakeFetch({ ok: false, status: 401 });
  await assert.rejects(
    () => listProfileNames({ ...BASE_CONFIG, nsToken: "t" }, fetchFn),
    NightscoutError
  );
});

test("listProfileNames throws NightscoutError when the request itself fails", async () => {
  const fetchFn = async () => {
    throw new Error("ECONNREFUSED");
  };
  await assert.rejects(
    () => listProfileNames({ ...BASE_CONFIG, nsToken: "t" }, fetchFn),
    NightscoutError
  );
});
