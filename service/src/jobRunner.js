import { spawn } from "node:child_process";
import { mkdir, readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { sha1Hex } from "./crypto.js";
import { logger } from "./logger.js";
import { createRun, hasActiveRun, markDone, markFailed, markRunning } from "./db.js";

/**
 * Thrown by `startAnalysis` when a run is already `pending`/`running`. The
 * route layer turns this into a 409 — see docs/design-profile-tuning.md
 * §3.2: LXC 102 is a 1-core/1GB host, deliberately not sized for concurrent
 * autotune runs.
 */
export class ConflictError extends Error {}

/** How much of a failing process's combined stdout/stderr to keep as `error_message`. */
const OUTPUT_TAIL_LENGTH = 4000;

/**
 * Starts a new autotune analysis: inserts a `pending` row and returns its id
 * immediately, then runs `nightscout-autotune` in the background.
 *
 * `runJob` is deliberately not awaited here — the documented contract
 * (docs/design-profile-tuning.md §3.2) is "insert row, return id
 * immediately," with the CLI run and its `done`/`failed` outcome recorded
 * asynchronously against the same row. Any error from the background run is
 * caught inside `runJob` itself (turned into `markFailed`), so this never
 * produces an unhandled rejection.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {import("./config.js").Config} config
 * @param {import("./db.js").NewRunParams} params
 * @param {typeof import("node:child_process").spawn} [spawnFn] - injectable
 *   for tests; defaults to the real `child_process.spawn`. Production
 *   callers should omit this.
 * @returns {string} the new run's id.
 * @throws {ConflictError} if a run is already pending/running.
 */
export function startAnalysis(db, config, params, spawnFn = spawn) {
  if (hasActiveRun(db)) {
    throw new ConflictError("An analysis is already pending or running");
  }
  const id = createRun(db, params);
  const jobDir = path.join(config.jobsDir, id);
  runJob(db, config, id, jobDir, params, spawnFn).catch((err) => {
    logger.error({ id, error: err.message }, "job.crashed");
  });
  return id;
}

/**
 * Runs one analysis end-to-end: marks the row `running`, spawns
 * `nightscout-autotune` with the CLI's documented env-var interface, reads
 * its output off disk on success, and marks the row `done`/`failed`.
 *
 * Exported (rather than kept private to `startAnalysis`) so tests can await
 * a single run to completion instead of racing the fire-and-forget call
 * inside `startAnalysis`.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {import("./config.js").Config} config
 * @param {string} id
 * @param {string} jobDir
 * @param {import("./db.js").NewRunParams} params
 * @param {typeof import("node:child_process").spawn} [spawnFn]
 * @returns {Promise<void>}
 */
export async function runJob(db, config, id, jobDir, params, spawnFn = spawn) {
  markRunning(db, id);
  const startedAt = Date.now();
  logger.info({ id, trigger: params.triggerType }, "job.started");

  try {
    await mkdir(jobDir, { recursive: true });
    const env = buildEnv(config, params, jobDir);
    await runAutotuneProcess(spawnFn, env, jobDir);
    const results = await readResults(jobDir);
    markDone(db, id, results);
    logger.info({ id, durationMs: Date.now() - startedAt }, "job.finished");
  } catch (err) {
    const message = String(err.message ?? err).slice(-OUTPUT_TAIL_LENGTH);
    markFailed(db, id, message);
    logger.error({ id, durationMs: Date.now() - startedAt, error: message }, "job.failed");
  }
}

/**
 * Builds the child process env for one `nightscout-autotune` invocation.
 *
 * Verified against the tool's own source
 * (github.com/houthacker/nightscout-autotune `bin/app.sh` + `package.json`)
 * rather than assumed: `NS_HOST`/`AUTOTUNE_DAYS`/`UAM_AS_BASAL` are
 * mandatory (the CLI itself refuses to run without them), booleans are the
 * literal strings `"true"`/`"false"`, and `NS_TOKEN`/`NS_API_SECRET` must be
 * the sha1 hex digest of the credential, never the plain value — the CLI's
 * own `--help` documents these as `<sha1(token)>`/`<sha1(secret)>`. Every
 * other var is left unset when not provided so the CLI applies its own
 * documented default (e.g. `AUTOSENS_MIN` 0.7) instead of this service
 * silently duplicating, and risking drifting from, those defaults.
 *
 * @param {import("./config.js").Config} config
 * @param {import("./db.js").NewRunParams} params
 * @param {string} jobDir
 * @returns {NodeJS.ProcessEnv}
 */
function buildEnv(config, params, jobDir) {
  const env = {
    ...process.env,
    NS_HOST: config.nsHost,
    AUTOTUNE_DAYS: String(params.days),
    UAM_AS_BASAL: params.uamAsBasal ? "true" : "false",
    OPENAPS_WORKDIR: jobDir,
  };
  if (config.nsToken) env.NS_TOKEN = sha1Hex(config.nsToken);
  if (config.nsApiSecret) env.NS_API_SECRET = sha1Hex(config.nsApiSecret);
  if (params.profileName) env.NS_PROFILE = params.profileName;
  if (params.autosensMin != null) env.AUTOSENS_MIN = String(params.autosensMin);
  if (params.autosensMax != null) env.AUTOSENS_MAX = String(params.autosensMax);
  if (params.insulinType) env.INSULIN_TYPE = params.insulinType;
  if (params.min5mCarbImpact != null) env.MIN_5MIN_CARBIMPACT = String(params.min5mCarbImpact);
  return env;
}

/**
 * Runs `nightscout-autotune` to completion, resolving on exit code 0 and
 * rejecting (with the last `OUTPUT_TAIL_LENGTH` chars of its combined
 * stdout/stderr) on any other exit or spawn failure — e.g. the binary not
 * being on `PATH`, which is expected on any machine other than the
 * `ghcr.io/houthacker/nightscout-autotune`-based image this service
 * normally runs in.
 *
 * @param {typeof import("node:child_process").spawn} spawnFn
 * @param {NodeJS.ProcessEnv} env
 * @param {string} cwd
 * @returns {Promise<void>}
 */
function runAutotuneProcess(spawnFn, env, cwd) {
  return new Promise((resolve, reject) => {
    const child = spawnFn("nightscout-autotune", [], { env, cwd });
    let output = "";
    child.stdout?.on("data", (chunk) => {
      output += chunk;
    });
    child.stderr?.on("data", (chunk) => {
      output += chunk;
    });
    child.on("error", (err) => {
      reject(new Error(`failed to start nightscout-autotune: ${err.message}`));
    });
    child.on("close", (code) => {
      if (code === 0) {
        resolve();
      } else {
        reject(new Error(`nightscout-autotune exited with code ${code}: ${output.slice(-OUTPUT_TAIL_LENGTH)}`));
      }
    });
  });
}

/**
 * Reads the three artifacts `nightscout-autotune` leaves behind on success:
 * the true starting profile, the final recommendation, and the
 * human-readable log.
 *
 * `currentProfile` comes from `<jobDir>/settings/profile.json`, **not**
 * `<jobDir>/autotune/profile.json` — confirmed by direct inspection of a
 * completed real run on LXC 102, which caught a bug a fixture-only pass had
 * missed. `nightscout-autotune` iterates day by day, each day's
 * `newprofile.<date>.json` output becoming the *next* day's
 * `autotune/profile.<date>.json` input; the undated `autotune/profile.json`
 * left behind at the end is just a copy of the *last* day's output — i.e.
 * byte-for-byte the same as what `findAndReadNewProfile` below already
 * returns as the recommendation, not the original pump profile. The real,
 * untouched starting point is `settings/profile.json`, written once by the
 * base image's `bin/app.sh` before any autotune iteration begins.
 *
 * @param {string} jobDir
 * @returns {Promise<{ currentProfile: object, proposedProfile: object, recommendationsLog: string }>}
 */
async function readResults(jobDir) {
  const autotuneDir = path.join(jobDir, "autotune");
  const [currentProfile, proposedProfile, recommendationsLog] = await Promise.all([
    readJson(path.join(jobDir, "settings", "profile.json")),
    findAndReadNewProfile(autotuneDir),
    readFile(path.join(autotuneDir, "autotune_recommendations.log"), "utf8"),
  ]);
  return { currentProfile, proposedProfile, recommendationsLog };
}

async function readJson(filePath) {
  return JSON.parse(await readFile(filePath, "utf8"));
}

/**
 * `nightscout-autotune` names its recommendation file
 * `newprofile.<YYYY-MM-DD>.json`, with the run date baked into the filename
 * — so the exact name can't be predicted ahead of time. Each job gets its
 * own fresh `jobDir`, so exactly one such file is expected; if the tool's
 * naming ever changes, this fails loudly (surfaced via `markFailed`) rather
 * than silently reading the wrong file.
 *
 * @param {string} autotuneDir
 * @returns {Promise<object>}
 */
async function findAndReadNewProfile(autotuneDir) {
  const entries = await readdir(autotuneDir);
  const candidates = entries.filter((name) => /^newprofile\..+\.json$/.test(name)).sort();
  if (candidates.length === 0) {
    throw new Error(`no newprofile.*.json found in ${autotuneDir}`);
  }
  return readJson(path.join(autotuneDir, candidates[candidates.length - 1]));
}
