import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { NightscoutError, listProfiles } from "../src/nightscoutClient.js";

const BASE_CONFIG = { nsHost: "https://ns.example.com" };

const DEFAULT_PROFILE = {
  dia: 5,
  units: "mmol",
  basal: [{ time: "00:00", timeAsSeconds: 0, value: 0.25 }],
  sens: [{ time: "00:00", timeAsSeconds: 0, value: 3.0 }],
  carbratio: [{ time: "00:00", timeAsSeconds: 0, value: 10 }],
};

function fakeFetch({ ok = true, status = 200, body = [] } = {}) {
  const calls = [];
  const fetchFn = async (url, options) => {
    calls.push({ url, options });
    return { ok, status, json: async () => body };
  };
  fetchFn.calls = calls;
  return fetchFn;
}

test("listProfiles returns name + dia/units/schedules for each profile, sorted by name", async () => {
  const fetchFn = fakeFetch({
    body: [{ store: { Winter: DEFAULT_PROFILE, Default: DEFAULT_PROFILE } }],
  });
  const profiles = await listProfiles({ ...BASE_CONFIG, nsToken: "plain-token" }, fetchFn);

  assert.deepEqual(
    profiles.map((p) => p.name),
    ["Default", "Winter"]
  );
  assert.equal(profiles[0].dia, 5);
  assert.equal(profiles[0].units, "mmol");
  assert.deepEqual(profiles[0].basal, [{ time: "00:00", value: 0.25 }]);
  assert.deepEqual(profiles[0].sens, [{ time: "00:00", value: 3.0 }]);
  assert.deepEqual(profiles[0].carbratio, [{ time: "00:00", value: 10 }]);
});

test("listProfiles drops timeAsSeconds, keeping only time/value per schedule entry", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: DEFAULT_PROFILE } }] });
  const [profile] = await listProfiles({ ...BASE_CONFIG, nsToken: "t" }, fetchFn);

  assert.deepEqual(Object.keys(profile.basal[0]), ["time", "value"]);
});

test("listProfiles tolerates a profile missing a schedule array", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Sparse: { dia: 4, units: "mmol" } } }] });
  const [profile] = await listProfiles({ ...BASE_CONFIG, nsToken: "t" }, fetchFn);

  assert.deepEqual(profile.basal, []);
  assert.deepEqual(profile.sens, []);
  assert.deepEqual(profile.carbratio, []);
});

test("listProfiles returns an empty array when Nightscout has no profile document", async () => {
  const fetchFn = fakeFetch({ body: [] });
  const profiles = await listProfiles({ ...BASE_CONFIG, nsToken: "plain-token" }, fetchFn);
  assert.deepEqual(profiles, []);
});

test("listProfiles sends the sha1 hex digest of the token as the api-secret header, not the plain value", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: DEFAULT_PROFILE } }] });
  await listProfiles({ ...BASE_CONFIG, nsToken: "plain-token" }, fetchFn);

  const [{ url, options }] = fetchFn.calls;
  assert.equal(url, "https://ns.example.com/api/v1/profile.json?count=1");
  assert.equal(options.headers["api-secret"], createHash("sha1").update("plain-token", "utf8").digest("hex"));
});

test("listProfiles prefers nsToken over nsApiSecret when both are configured", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: DEFAULT_PROFILE } }] });
  await listProfiles({ ...BASE_CONFIG, nsToken: "token-value", nsApiSecret: "secret-value" }, fetchFn);

  const [{ options }] = fetchFn.calls;
  assert.equal(options.headers["api-secret"], createHash("sha1").update("token-value", "utf8").digest("hex"));
});

test("listProfiles strips a trailing slash from nsHost before building the URL", async () => {
  const fetchFn = fakeFetch({ body: [{ store: { Default: DEFAULT_PROFILE } }] });
  await listProfiles({ nsHost: "https://ns.example.com/", nsToken: "t" }, fetchFn);

  assert.equal(fetchFn.calls[0].url, "https://ns.example.com/api/v1/profile.json?count=1");
});

test("listProfiles throws NightscoutError when no credential is configured", async () => {
  await assert.rejects(() => listProfiles({ ...BASE_CONFIG }, fakeFetch()), NightscoutError);
});

test("listProfiles throws NightscoutError on a non-ok response", async () => {
  const fetchFn = fakeFetch({ ok: false, status: 401 });
  await assert.rejects(() => listProfiles({ ...BASE_CONFIG, nsToken: "t" }, fetchFn), NightscoutError);
});

test("listProfiles throws NightscoutError when the request itself fails", async () => {
  const fetchFn = async () => {
    throw new Error("ECONNREFUSED");
  };
  await assert.rejects(() => listProfiles({ ...BASE_CONFIG, nsToken: "t" }, fetchFn), NightscoutError);
});
