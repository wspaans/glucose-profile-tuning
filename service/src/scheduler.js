import cron from "node-cron";
import { ConflictError, startAnalysis } from "./jobRunner.js";
import { logger } from "./logger.js";

/** Every day at 04:00, per docs/design-profile-tuning.md §3.4 (FR9). */
const NIGHTLY_CRON_EXPRESSION = "0 4 * * *";
const TIMEZONE = "Europe/Amsterdam";

/**
 * Triggers one nightly analysis run via the same `startAnalysis` path
 * `POST /v1/analyses` uses, but with `trigger: "nightly"` and
 * `profileName` omitted — always tunes from whatever's currently active in
 * Nightscout, the documented correct behavior for an unattended run (see
 * `config.js#nightlyAutotuneDays` for the day-count source).
 *
 * A `ConflictError` (a manual run happens to still be in flight at 04:00)
 * is swallowed rather than thrown: this runs from a cron tick, which has
 * nothing to catch/report an exception to, and skipping one night is the
 * documented, acceptable outcome (§3.4) rather than crashing the process.
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {import("./config.js").Config} config
 * @param {typeof import("node:child_process").spawn} [spawnFn] - injectable
 *   for tests; threaded straight through to `startAnalysis`.
 * @returns {string | undefined} the new run's id, or `undefined` if skipped
 *   because a run was already active.
 */
export function runNightlyJob(db, config, spawnFn) {
  try {
    const id = startAnalysis(
      db,
      config,
      { triggerType: "nightly", days: config.nightlyAutotuneDays, uamAsBasal: false },
      spawnFn
    );
    logger.info({ id, days: config.nightlyAutotuneDays }, "nightly.triggered");
    return id;
  } catch (err) {
    if (err instanceof ConflictError) {
      logger.warn({ error: err.message }, "nightly.skipped");
      return undefined;
    }
    throw err;
  }
}

/**
 * Registers the 04:00 Europe/Amsterdam nightly trigger (FR9), unless
 * `config.nightlyEnabled` is false — e.g. in tests, or any environment
 * where an unattended write-capable job shouldn't fire (see
 * `config.js#nightlyEnabled`).
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {import("./config.js").Config} config
 * @param {typeof import("node:child_process").spawn} [spawnFn] - injectable
 *   for tests, threaded through to `runNightlyJob`.
 * @param {(expression: string, task: () => void, options: object) => object} [cronFn] -
 *   injectable for tests; defaults to the real `node-cron` scheduler.
 *   Wrapped in a closure (rather than passing `cron.schedule` directly) so
 *   a test double never has to replicate `node-cron`'s own `this`-binding.
 * @returns {object | undefined} the scheduled task (exposes `.stop()`, see
 *   node-cron's own API), or `undefined` if nightly runs are disabled and
 *   nothing was scheduled.
 */
export function scheduleNightlyRun(
  db,
  config,
  spawnFn,
  cronFn = (expression, task, options) => cron.schedule(expression, task, options)
) {
  if (!config.nightlyEnabled) {
    logger.info({}, "nightly.disabled");
    return undefined;
  }
  const task = cronFn(NIGHTLY_CRON_EXPRESSION, () => runNightlyJob(db, config, spawnFn), {
    timezone: TIMEZONE,
  });
  logger.info({ cron: NIGHTLY_CRON_EXPRESSION, timezone: TIMEZONE }, "nightly.scheduled");
  return task;
}
