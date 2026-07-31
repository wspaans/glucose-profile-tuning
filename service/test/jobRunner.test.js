import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { EventEmitter } from "node:events";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { createRun, getRun, openDb } from "../src/db.js";
import { ConflictError, runJob, startAnalysis } from "../src/jobRunner.js";

const BASE_CONFIG = { nsHost: "https://ns.example.com", nsToken: "plain-token" };

function freshDb() {
  return openDb(":memory:");
}

/** A fresh temp directory, removed automatically once the test finishes. */
async function tempJobsDir(t) {
  const dir = await mkdtemp(path.join(tmpdir(), "autotune-jobrunner-test-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  return dir;
}

/**
 * A fake `child_process.spawn`: records every call (command/args/options)
 * and, on the next tick (so `runAutotuneProcess` has already attached its
 * listeners), invokes `behavior(child, options)` to drive the fake process
 * to completion.
 */
function fakeSpawn(behavior) {
  const calls = [];
  const spawnFn = (command, args, options) => {
    calls.push({ command, args, options });
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    process.nextTick(() => {
      behavior(child, options);
    });
    return child;
  };
  spawnFn.calls = calls;
  return spawnFn;
}

/**
 * Mimics the real on-disk layout confirmed against a completed run on LXC
 * 102: `settings/profile.json` (the true, untouched starting profile, written
 * once before any autotune iteration) and `autotune/newprofile.<date>.json`
 * (the final recommendation) are two *different* files with different
 * content — deliberately not reusing `autotune/profile.json` here, since
 * that one turned out to just be a copy of the last day's `newprofile.json`,
 * which is exactly the bug this fixture layout guards against regressing to.
 */
async function writeSuccessFixture(jobDir) {
  const settingsDir = path.join(jobDir, "settings");
  const autotuneDir = path.join(jobDir, "autotune");
  await mkdir(settingsDir, { recursive: true });
  await mkdir(autotuneDir, { recursive: true });
  await writeFile(path.join(settingsDir, "profile.json"), JSON.stringify({ isf: 3.0 }));
  await writeFile(path.join(autotuneDir, "newprofile.2026-07-30.json"), JSON.stringify({ isf: 3.4 }));
  await writeFile(
    path.join(autotuneDir, "autotune_recommendations.log"),
    "Pump | Autotune | Days Missing\n3.0 | 3.4 | 0\n"
  );
}

test("runJob marks the run done and stores the CLI's output on exit code 0", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const params = { triggerType: "manual", days: 10, uamAsBasal: false };
  const id = createRun(db, params);
  const jobDir = path.join(jobsDir, id);

  const spawnFn = fakeSpawn((child, options) => {
    writeSuccessFixture(options.cwd).then(() => child.emit("close", 0));
  });

  await runJob(db, { ...BASE_CONFIG, jobsDir }, id, jobDir, params, spawnFn);

  const run = getRun(db, id);
  assert.equal(run.status, "done");
  assert.ok(run.finished_at);
  assert.equal(JSON.parse(run.current_profile_json).isf, 3.0);
  assert.equal(JSON.parse(run.proposed_profile_json).isf, 3.4);
  assert.match(run.recommendations_log, /Days Missing/);
});

test("runJob builds the documented env: NS_TOKEN as sha1, UAM_AS_BASAL as a literal string", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const params = { triggerType: "manual", days: 5, uamAsBasal: true };
  const id = createRun(db, params);
  const jobDir = path.join(jobsDir, id);

  const spawnFn = fakeSpawn((child, options) => {
    writeSuccessFixture(options.cwd).then(() => child.emit("close", 0));
  });

  await runJob(db, { ...BASE_CONFIG, jobsDir }, id, jobDir, params, spawnFn);

  assert.equal(spawnFn.calls.length, 1);
  const { command, options } = spawnFn.calls[0];
  assert.equal(command, "nightscout-autotune");
  assert.equal(options.env.NS_HOST, "https://ns.example.com");
  assert.equal(options.env.AUTOTUNE_DAYS, "5");
  assert.equal(options.env.UAM_AS_BASAL, "true");
  assert.equal(options.env.OPENAPS_WORKDIR, jobDir);
  assert.equal(options.env.NS_TOKEN, createHash("sha1").update("plain-token", "utf8").digest("hex"));
  assert.notEqual(options.env.NS_TOKEN, "plain-token");
  assert.equal(options.env.AUTOSENS_MIN, undefined);
  assert.equal(options.env.NS_PROFILE, undefined);
});

test("runJob passes through the optional tuning overrides when provided", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const params = {
    triggerType: "manual",
    days: 5,
    uamAsBasal: false,
    profileName: "Default",
    autosensMin: 0.6,
    autosensMax: 1.3,
    insulinType: "ultra-rapid",
    min5mCarbImpact: 6.5,
  };
  const id = createRun(db, params);
  const jobDir = path.join(jobsDir, id);

  const spawnFn = fakeSpawn((child, options) => {
    writeSuccessFixture(options.cwd).then(() => child.emit("close", 0));
  });

  await runJob(db, { ...BASE_CONFIG, jobsDir }, id, jobDir, params, spawnFn);

  const { env } = spawnFn.calls[0].options;
  assert.equal(env.NS_PROFILE, "Default");
  assert.equal(env.AUTOSENS_MIN, "0.6");
  assert.equal(env.AUTOSENS_MAX, "1.3");
  assert.equal(env.INSULIN_TYPE, "ultra-rapid");
  assert.equal(env.MIN_5MIN_CARBIMPACT, "6.5");
});

test("runJob marks the run failed with the output tail on a non-zero exit", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const params = { triggerType: "manual", days: 10, uamAsBasal: false };
  const id = createRun(db, params);
  const jobDir = path.join(jobsDir, id);

  const spawnFn = fakeSpawn((child) => {
    child.stderr.emit("data", "Nightscout unreachable: ECONNREFUSED");
    child.emit("close", 1);
  });

  await runJob(db, { ...BASE_CONFIG, jobsDir }, id, jobDir, params, spawnFn);

  const run = getRun(db, id);
  assert.equal(run.status, "failed");
  assert.match(run.error_message, /ECONNREFUSED/);
  assert.equal(run.current_profile_json, null);
});

test("runJob marks the run failed when the binary can't be spawned", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const params = { triggerType: "manual", days: 10, uamAsBasal: false };
  const id = createRun(db, params);
  const jobDir = path.join(jobsDir, id);

  const spawnFn = fakeSpawn((child) => {
    child.emit("error", new Error("spawn nightscout-autotune ENOENT"));
  });

  await runJob(db, { ...BASE_CONFIG, jobsDir }, id, jobDir, params, spawnFn);

  const run = getRun(db, id);
  assert.equal(run.status, "failed");
  assert.match(run.error_message, /ENOENT/);
});

test("runJob marks the run failed when the expected output files are missing", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const params = { triggerType: "manual", days: 10, uamAsBasal: false };
  const id = createRun(db, params);
  const jobDir = path.join(jobsDir, id);

  // Exits 0 but never writes profile.json/newprofile.*.json/the log — a
  // real-world stand-in would be the CLI changing its output layout.
  const spawnFn = fakeSpawn((child) => {
    child.emit("close", 0);
  });

  await runJob(db, { ...BASE_CONFIG, jobsDir }, id, jobDir, params, spawnFn);

  const run = getRun(db, id);
  assert.equal(run.status, "failed");
  assert.ok(run.error_message);
});

test("startAnalysis returns an id synchronously and rejects a second call while one is active", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);

  // Never emits close/error — simulates a long-running job so the first
  // run stays pending/running for the duration of this test.
  const spawnFn = fakeSpawn(() => {});

  const id = startAnalysis(db, { ...BASE_CONFIG, jobsDir }, { triggerType: "manual", days: 10, uamAsBasal: false }, spawnFn);
  assert.ok(id);
  assert.ok(["pending", "running"].includes(getRun(db, id).status));

  assert.throws(
    () =>
      startAnalysis(
        db,
        { ...BASE_CONFIG, jobsDir },
        { triggerType: "manual", days: 3, uamAsBasal: false },
        spawnFn
      ),
    ConflictError
  );
});
