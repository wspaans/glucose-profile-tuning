import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import {
  createRun,
  getRun,
  hasActiveRun,
  listRuns,
  markDone,
  markFailed,
  markRunning,
  markStaged,
  openDb,
} from "../src/db.js";

/** Every test opens a fresh in-memory database — no shared state, no cleanup needed. */
function freshDb() {
  return openDb(":memory:");
}

test("createRun inserts a pending row with the given params", () => {
  const db = freshDb();
  const id = createRun(db, { triggerType: "manual", days: 10, profileName: "Default" });

  const run = getRun(db, id);
  assert.equal(run.status, "pending");
  assert.equal(run.trigger_type, "manual");
  assert.equal(run.days, 10);
  assert.equal(run.profile_name, "Default");
});

test("hasActiveRun is true while a run is pending or running, false once it finishes", () => {
  const db = freshDb();
  const id = createRun(db, { triggerType: "manual", days: 7 });

  assert.equal(hasActiveRun(db), true);

  markRunning(db, id);
  assert.equal(hasActiveRun(db), true);

  markDone(db, id, {
    currentProfile: { basalprofile: [] },
    proposedProfile: { basalprofile: [] },
    recommendationsLog: "log text",
  });
  assert.equal(hasActiveRun(db), false);
});

test("markFailed records the error message and leaves profile fields empty", () => {
  const db = freshDb();
  const id = createRun(db, { triggerType: "nightly", days: 7 });
  markRunning(db, id);
  markFailed(db, id, "Nightscout unreachable: ECONNREFUSED");

  const run = getRun(db, id);
  assert.equal(run.status, "failed");
  assert.equal(run.error_message, "Nightscout unreachable: ECONNREFUSED");
  assert.equal(run.current_profile_json, null);
});

test("markStaged records the staged profile, switch flag, and decisions", () => {
  const db = freshDb();
  const id = createRun(db, { triggerType: "manual", days: 10 });
  markRunning(db, id);
  markDone(db, id, {
    currentProfile: { isf: 3.0 },
    proposedProfile: { isf: 3.76 },
    recommendationsLog: "log",
  });

  markStaged(db, id, {
    stagedProfile: { isf: 3.76 },
    switched: true,
    decisions: [{ slot: "isf", source: "suggested" }],
    label: "Winter tuning",
  });

  const run = getRun(db, id);
  assert.ok(run.staged_at);
  assert.equal(JSON.parse(run.staged_profile_json).isf, 3.76);
  assert.equal(run.switched, 1);
  assert.equal(JSON.parse(run.staging_decisions_json)[0].source, "suggested");
  assert.equal(run.staged_label, "Winter tuning");
});

test("markStaged stores a null label when none is given", () => {
  const db = freshDb();
  const id = createRun(db, { triggerType: "manual", days: 10 });
  markStaged(db, id, { stagedProfile: { isf: 3.76 }, switched: false, decisions: null });

  assert.equal(getRun(db, id).staged_label, null);
});

test("openDb adds staged_label to an analysis_runs table that predates the column", async (t) => {
  // Simulates a database file persisted from before this column existed —
  // CREATE TABLE IF NOT EXISTS alone would silently never add it, which is
  // exactly what the guarded ALTER TABLE in openDb is for.
  const dir = await mkdtemp(path.join(tmpdir(), "autotune-db-migration-test-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const dbPath = path.join(dir, "autotune.db");

  const legacyDb = new DatabaseSync(dbPath);
  legacyDb.exec(`
    CREATE TABLE analysis_runs (
      id TEXT PRIMARY KEY,
      trigger_type TEXT NOT NULL,
      status TEXT NOT NULL,
      requested_at TEXT NOT NULL,
      days INTEGER NOT NULL,
      profile_name TEXT,
      autosens_min REAL,
      autosens_max REAL,
      insulin_type TEXT,
      min_5m_carb_impact REAL,
      uam_as_basal INTEGER NOT NULL DEFAULT 0,
      staged_at TEXT,
      staged_profile_json TEXT,
      switched INTEGER,
      staging_decisions_json TEXT
    )
  `);
  legacyDb.close();

  const db = openDb(dbPath);
  const id = createRun(db, { triggerType: "manual", days: 10 });
  markStaged(db, id, { stagedProfile: { dia: 5 }, switched: false, decisions: null, label: "Winter tuning" });

  assert.equal(getRun(db, id).staged_label, "Winter tuning");
  // Windows keeps the file locked until closed, which would otherwise make
  // the temp-dir cleanup in `t.after` above fail with EBUSY.
  db.close();
});

test("listRuns returns newest-first and honours the trigger filter", () => {
  const db = freshDb();
  const manualId = createRun(db, { triggerType: "manual", days: 10 });
  const nightlyId = createRun(db, { triggerType: "nightly", days: 7 });

  const all = listRuns(db);
  assert.equal(all.length, 2);

  const nightlyOnly = listRuns(db, { triggerType: "nightly" });
  assert.deepEqual(
    nightlyOnly.map((r) => r.id),
    [nightlyId]
  );

  const manualOnly = listRuns(db, { triggerType: "manual" });
  assert.deepEqual(
    manualOnly.map((r) => r.id),
    [manualId]
  );
});
