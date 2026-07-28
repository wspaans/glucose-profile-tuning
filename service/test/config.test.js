import assert from "node:assert/strict";
import { test } from "node:test";
import { loadConfig } from "../src/config.js";

test("loadConfig applies defaults when optional vars are absent", () => {
  const config = loadConfig({
    AUTOTUNE_SERVICE_API_KEY: "secret",
    NS_HOST: "https://ns.example.com",
  });

  assert.equal(config.port, 8080);
  assert.equal(config.dbPath, "/data/autotune.db");
  assert.equal(config.jobsDir, "/data/jobs");
  assert.equal(config.nightlyAutotuneDays, 7);
  assert.equal(config.nightlyEnabled, true);
});

test("loadConfig reads every overridable var", () => {
  const config = loadConfig({
    AUTOTUNE_SERVICE_API_KEY: "secret",
    NS_HOST: "https://ns.example.com",
    PORT: "9090",
    DB_PATH: "/tmp/x.db",
    JOBS_DIR: "/tmp/jobs",
    NIGHTLY_AUTOTUNE_DAYS: "5",
    NIGHTLY_ENABLED: "false",
  });

  assert.equal(config.port, 9090);
  assert.equal(config.dbPath, "/tmp/x.db");
  assert.equal(config.jobsDir, "/tmp/jobs");
  assert.equal(config.nightlyAutotuneDays, 5);
  assert.equal(config.nightlyEnabled, false);
});

test("loadConfig throws listing every missing required var at once", () => {
  assert.throws(
    () => loadConfig({}),
    /AUTOTUNE_SERVICE_API_KEY.*NS_HOST|NS_HOST.*AUTOTUNE_SERVICE_API_KEY/
  );
});
