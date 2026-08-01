import { randomUUID } from "node:crypto";
import { DatabaseSync } from "node:sqlite";

/**
 * The `analysis_runs` table is the single system-of-record for this
 * service: every manual or nightly autotune run, and every staging
 * decision made against it, lives here. See
 * docs/reference/service.md#analysis_runs for the full column reference
 * and docs/design-profile-tuning.md §3.2 for the design rationale.
 */
const SCHEMA = `
CREATE TABLE IF NOT EXISTS analysis_runs (
  id                     TEXT PRIMARY KEY,
  trigger_type           TEXT NOT NULL CHECK (trigger_type IN ('manual', 'nightly')),
  status                 TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'failed')),
  requested_at           TEXT NOT NULL,
  started_at             TEXT,
  finished_at            TEXT,
  days                   INTEGER NOT NULL,
  profile_name           TEXT,
  autosens_min           REAL,
  autosens_max           REAL,
  insulin_type           TEXT,
  min_5m_carb_impact     REAL,
  uam_as_basal           INTEGER NOT NULL DEFAULT 0,
  error_message          TEXT,
  current_profile_json   TEXT,
  proposed_profile_json  TEXT,
  recommendations_log    TEXT,
  staged_at              TEXT,
  staged_profile_json    TEXT,
  switched               INTEGER,
  staging_decisions_json TEXT,
  staged_label           TEXT
);
CREATE INDEX IF NOT EXISTS idx_analysis_runs_trigger ON analysis_runs (trigger_type, requested_at DESC);
`;

/**
 * True if `table` already has a column named `column`.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {string} table
 * @param {string} column
 * @returns {boolean}
 */
function hasColumn(db, table, column) {
  return db
    .prepare(`PRAGMA table_info(${table})`)
    .all()
    .some((row) => row.name === column);
}

/**
 * Opens (creating if needed) the SQLite database and applies the schema.
 *
 * Safe to call multiple times against the same file — `CREATE TABLE IF NOT
 * EXISTS` makes schema application idempotent for a genuinely fresh
 * database, which is what lets tests open a fresh temp-file DB per test
 * without a separate migration step. It does **not**, however, add new
 * columns to a table that already exists from a previous version of this
 * schema (confirmed: this Node version's bundled SQLite, 3.53.1, doesn't
 * even support `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`) — so any column
 * added after this service's first deploy needs an explicit, guarded
 * `ALTER TABLE` here too, or it silently never appears on an existing
 * persisted database file.
 *
 * @param {string} dbPath - filesystem path to the SQLite file (use `:memory:`
 *   in tests that don't need to persist across process restarts).
 * @returns {import("node:sqlite").DatabaseSync}
 */
export function openDb(dbPath) {
  const db = new DatabaseSync(dbPath);
  db.exec("PRAGMA journal_mode = WAL");
  db.exec(SCHEMA);
  if (!hasColumn(db, "analysis_runs", "staged_label")) {
    db.exec("ALTER TABLE analysis_runs ADD COLUMN staged_label TEXT");
  }
  return db;
}

/**
 * Thin repository wrapping `analysis_runs` CRUD. Kept as plain functions
 * over a passed-in `db` handle (rather than a class) to match this
 * service's style elsewhere and to keep every function trivially testable
 * against an in-memory database.
 */

/**
 * @typedef {object} NewRunParams
 * @property {"manual" | "nightly"} triggerType
 * @property {number} days
 * @property {string} [profileName]
 * @property {number} [autosensMin]
 * @property {number} [autosensMax]
 * @property {string} [insulinType]
 * @property {number} [min5mCarbImpact]
 * @property {boolean} [uamAsBasal]
 */

/**
 * Inserts a new `pending` run row.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {NewRunParams} params
 * @returns {string} the newly generated run id (uuid v4).
 */
export function createRun(db, params) {
  const id = randomUUID();
  db.prepare(
    `INSERT INTO analysis_runs
       (id, trigger_type, status, requested_at, days, profile_name,
        autosens_min, autosens_max, insulin_type, min_5m_carb_impact, uam_as_basal)
     VALUES (@id, @triggerType, 'pending', @requestedAt, @days, @profileName,
             @autosensMin, @autosensMax, @insulinType, @min5mCarbImpact, @uamAsBasal)`
  ).run({
    id,
    triggerType: params.triggerType,
    requestedAt: new Date().toISOString(),
    days: params.days,
    profileName: params.profileName ?? null,
    autosensMin: params.autosensMin ?? null,
    autosensMax: params.autosensMax ?? null,
    insulinType: params.insulinType ?? null,
    min5mCarbImpact: params.min5mCarbImpact ?? null,
    uamAsBasal: params.uamAsBasal ? 1 : 0,
  });
  return id;
}

/**
 * Fetches a single run by id.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {string} id
 * @returns {object | undefined} the row, or `undefined` if no run has this id.
 */
export function getRun(db, id) {
  return db.prepare("SELECT * FROM analysis_runs WHERE id = ?").get(id);
}

/**
 * Lists runs, newest-first, optionally filtered by trigger type.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {{ triggerType?: "manual" | "nightly", limit?: number }} [filter]
 * @returns {object[]}
 */
export function listRuns(db, filter = {}) {
  const limit = filter.limit ?? 50;
  if (filter.triggerType) {
    return db
      .prepare(
        "SELECT * FROM analysis_runs WHERE trigger_type = ? ORDER BY requested_at DESC LIMIT ?"
      )
      .all(filter.triggerType, limit);
  }
  return db.prepare("SELECT * FROM analysis_runs ORDER BY requested_at DESC LIMIT ?").all(limit);
}

/**
 * True if any run is currently `pending` or `running`.
 *
 * Used to enforce the single-concurrent-job rule described in
 * docs/design-profile-tuning.md §3.2 — LXC 102 is a 1-core/1GB host, not
 * sized for parallel autotune runs.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @returns {boolean}
 */
export function hasActiveRun(db) {
  const row = db
    .prepare("SELECT 1 FROM analysis_runs WHERE status IN ('pending', 'running') LIMIT 1")
    .get();
  return row !== undefined;
}

/**
 * Marks a run `running` and stamps `started_at`.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {string} id
 */
export function markRunning(db, id) {
  db.prepare("UPDATE analysis_runs SET status = 'running', started_at = ? WHERE id = ?").run(
    new Date().toISOString(),
    id
  );
}

/**
 * Marks a run `done`, stamps `finished_at`, and stores the autotune
 * results (the input/output profiles and the human-readable
 * recommendations log read off disk after the CLI process exits).
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {string} id
 * @param {{ currentProfile: object, proposedProfile: object, recommendationsLog: string }} results
 */
export function markDone(db, id, results) {
  db.prepare(
    `UPDATE analysis_runs
     SET status = 'done', finished_at = ?, current_profile_json = ?,
         proposed_profile_json = ?, recommendations_log = ?
     WHERE id = ?`
  ).run(
    new Date().toISOString(),
    JSON.stringify(results.currentProfile),
    JSON.stringify(results.proposedProfile),
    results.recommendationsLog,
    id
  );
}

/**
 * Marks a run `failed`, stamps `finished_at`, and records why.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {string} id
 * @param {string} errorMessage - a short, user-facing reason (e.g. the
 *   tail of the CLI's stderr) — this is what FR9's acceptance criterion
 *   ("when the analysis failed a reason for failure must be shown")
 *   surfaces on the frontend's nightly-runs page.
 */
export function markFailed(db, id, errorMessage) {
  db.prepare(
    "UPDATE analysis_runs SET status = 'failed', finished_at = ?, error_message = ? WHERE id = ?"
  ).run(new Date().toISOString(), errorMessage, id);
}

/**
 * Records a successful staging action (FR6) against a run, including the
 * per-slot accept/reject/custom audit trail (FR7) and an optional
 * user-supplied label (Gitea issue #8) — purely for the Geschiedenis page's
 * own record-keeping; it never touches Nightscout, which always names the
 * staged profile "OpenAPS Autosync" regardless (see
 * docs/design-profile-tuning.md §3.3).
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {string} id
 * @param {{ stagedProfile: object, switched: boolean, decisions: unknown, label?: string | null }} staging
 */
export function markStaged(db, id, staging) {
  db.prepare(
    `UPDATE analysis_runs
     SET staged_at = ?, staged_profile_json = ?, switched = ?, staging_decisions_json = ?, staged_label = ?
     WHERE id = ?`
  ).run(
    new Date().toISOString(),
    JSON.stringify(staging.stagedProfile),
    staging.switched ? 1 : 0,
    JSON.stringify(staging.decisions ?? null),
    staging.label ?? null,
    id
  );
}
