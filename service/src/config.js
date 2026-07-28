/**
 * Centralized environment-variable configuration for autotune-service.
 *
 * All required env vars are validated eagerly at startup (via
 * `loadConfig`), rather than left to fail lazily wherever they're first
 * used — a missing `AUTOTUNE_SERVICE_API_KEY` should crash the container on
 * boot with a clear message, not surface as a confusing 500 on the first
 * request.
 */

/** Env vars that must be set for the service to start at all. */
const REQUIRED_VARS = ["AUTOTUNE_SERVICE_API_KEY", "NS_HOST"];

/**
 * @typedef {object} Config
 * @property {number} port - HTTP port to listen on (`PORT`, default 8080).
 * @property {string} apiKey - shared bearer token required on every
 *   non-health endpoint (`AUTOTUNE_SERVICE_API_KEY`).
 * @property {string} nsHost - Nightscout base URL, e.g.
 *   `https://zb-ns.duckdns.org` (`NS_HOST`).
 * @property {string | undefined} nsToken - Nightscout access token, plain
 *   (not pre-hashed — this module hashes it where needed) (`NS_TOKEN`).
 * @property {string | undefined} nsApiSecret - Nightscout API secret,
 *   plain (`NS_API_SECRET`). Exactly one of `nsToken`/`nsApiSecret` is
 *   expected to be set; both being set is allowed (NS_TOKEN takes
 *   precedence in the tools that consume this config).
 * @property {string} dbPath - path to the SQLite database file
 *   (`DB_PATH`, default `/data/autotune.db`).
 * @property {string} jobsDir - directory the autotune CLI writes per-job
 *   output into (`JOBS_DIR`, default `/data/jobs`).
 * @property {number} nightlyAutotuneDays - default day-count for the
 *   04:00 nightly run (`NIGHTLY_AUTOTUNE_DAYS`, default 7).
 * @property {boolean} nightlyEnabled - whether the nightly scheduler runs
 *   at all (`NIGHTLY_ENABLED`, default true) — set to `false` in tests and
 *   in any environment where an unattended NS-writing job shouldn't fire.
 */

/**
 * Reads and validates the service's configuration from `process.env`.
 *
 * @param {NodeJS.ProcessEnv} [env] - defaults to `process.env`; accepting
 *   it as a parameter (rather than reading `process.env` directly) is what
 *   makes this function unit-testable without mutating global state.
 * @returns {Config}
 * @throws {Error} if any variable in `REQUIRED_VARS` is missing/empty —
 *   the message lists every missing var at once, not just the first one
 *   found, so a misconfigured deploy doesn't need multiple restart cycles
 *   to discover all its problems.
 */
export function loadConfig(env = process.env) {
  const missing = REQUIRED_VARS.filter((name) => !env[name]);
  if (missing.length > 0) {
    throw new Error(`Missing required environment variable(s): ${missing.join(", ")}`);
  }

  return {
    port: Number.parseInt(env.PORT ?? "8080", 10),
    apiKey: env.AUTOTUNE_SERVICE_API_KEY,
    nsHost: env.NS_HOST,
    nsToken: env.NS_TOKEN,
    nsApiSecret: env.NS_API_SECRET,
    dbPath: env.DB_PATH ?? "/data/autotune.db",
    jobsDir: env.JOBS_DIR ?? "/data/jobs",
    nightlyAutotuneDays: Number.parseInt(env.NIGHTLY_AUTOTUNE_DAYS ?? "7", 10),
    nightlyEnabled: (env.NIGHTLY_ENABLED ?? "true").toLowerCase() !== "false",
  };
}
