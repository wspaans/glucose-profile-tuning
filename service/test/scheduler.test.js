import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { getRun, listRuns, openDb } from "../src/db.js";
import { runNightlyJob, scheduleNightlyRun } from "../src/scheduler.js";

const BASE_CONFIG = {
  nsHost: "https://ns.example.com",
  nsToken: "plain-token",
  nightlyAutotuneDays: 7,
  nightlyEnabled: true,
};

function freshDb() {
  return openDb(":memory:");
}

async function tempJobsDir(t) {
  const dir = await mkdtemp(path.join(tmpdir(), "autotune-scheduler-test-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  return dir;
}

/** Same fake as jobRunner.test.js — see that file for why the shape matters. */
function fakeSpawn(behavior) {
  const spawnFn = (command, args, options) => {
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    process.nextTick(() => behavior(child, options));
    return child;
  };
  return spawnFn;
}

test("runNightlyJob creates a nightly-triggered run using the configured day count", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  // Never emits close/error — this test only cares about the synchronous
  // row `startAnalysis` creates before backgrounding the actual CLI run
  // (already covered end-to-end by jobRunner.test.js).
  const spawnFn = fakeSpawn(() => {});

  const id = runNightlyJob(db, { ...BASE_CONFIG, jobsDir, nightlyAutotuneDays: 5 }, spawnFn);

  const run = getRun(db, id);
  assert.equal(run.trigger_type, "nightly");
  assert.equal(run.days, 5);
  assert.equal(run.profile_name, null);
  assert.ok(["pending", "running"].includes(run.status));
});

test("runNightlyJob swallows a ConflictError instead of throwing when a run is already active", async (t) => {
  const db = freshDb();
  const jobsDir = await tempJobsDir(t);
  const spawnFn = fakeSpawn(() => {});

  const firstRunId = runNightlyJob(db, { ...BASE_CONFIG, jobsDir }, spawnFn);

  let secondRunId;
  assert.doesNotThrow(() => {
    secondRunId = runNightlyJob(db, { ...BASE_CONFIG, jobsDir }, spawnFn);
  });
  assert.equal(secondRunId, undefined);

  const rows = listRuns(db, {});
  assert.equal(rows.length, 1, "no second row should have been created");
  assert.equal(rows[0].id, firstRunId);
});

test("scheduleNightlyRun registers the 04:00 Europe/Amsterdam cron expression when enabled", () => {
  const db = freshDb();
  const calls = [];
  const cronFn = (expression, task, options) => {
    calls.push({ expression, task, options });
    return { stop: () => {} };
  };

  const task = scheduleNightlyRun(db, { ...BASE_CONFIG }, undefined, cronFn);

  assert.equal(calls.length, 1);
  assert.equal(calls[0].expression, "0 4 * * *");
  assert.equal(calls[0].options.timezone, "Europe/Amsterdam");
  assert.equal(typeof calls[0].task, "function");
  assert.ok(task);
});

test("scheduleNightlyRun does not register anything when nightlyEnabled is false", () => {
  const db = freshDb();
  const cronFn = () => {
    throw new Error("cronFn should never be called when nightly runs are disabled");
  };

  const task = scheduleNightlyRun(db, { ...BASE_CONFIG, nightlyEnabled: false }, undefined, cronFn);

  assert.equal(task, undefined);
});
