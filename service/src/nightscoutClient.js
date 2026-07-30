import { sha1Hex } from "./crypto.js";

/**
 * Thrown when Nightscout itself can't be reached or returns a non-2xx
 * response. Distinguished from a generic error so route handlers can map it
 * to a `502` (upstream problem) rather than a `500` (our own bug).
 */
export class NightscoutError extends Error {}

/**
 * @typedef {object} ProfileScheduleEntry
 * @property {string} time - "HH:MM"
 * @property {number} value
 */

/**
 * @typedef {object} ProfileSummary
 * @property {string} name
 * @property {number} [dia]
 * @property {string} [units] - e.g. "mmol"
 * @property {ProfileScheduleEntry[]} basal
 * @property {ProfileScheduleEntry[]} sens - ISF schedule
 * @property {ProfileScheduleEntry[]} carbratio
 */

/**
 * Lists every profile in Nightscout's current profile document, with enough
 * detail (DIA, basal/ISF/carb-ratio schedules) for the frontend's FR3
 * "select a current profile to tune from" dropdown to show a live preview of
 * whichever one is selected — not just names.
 *
 * This is the one piece of direct Nightscout HTTP client code in the
 * service — everything else (analysis, staging) goes through the bundled
 * oref0 CLI tools (see `jobRunner.js`), but there's no CLI subcommand for
 * "list profiles," so this makes a plain authenticated `GET
 * /api/v1/profile.json?count=1` itself. Auth reuses the same convention
 * already verified to work for the CLI (`api-secret` header = sha1 hex of
 * the configured token/secret — see `jobRunner.js`'s `buildEnv`), rather
 * than introducing a second, unverified auth mechanism (e.g. Nightscout's
 * `?token=` query-param convention) for this one endpoint.
 *
 * The Nightscout-native profile shape read here (`store[name].{dia,units,
 * basal,sens,carbratio}`, each schedule entry `{time, timeAsSeconds, value}`)
 * is **not** the oref0-converted shape `jobRunner.js`/`profile_compare.py`
 * work with (`basalprofile[]`/`isfProfile.sensitivities[]`/
 * `carb_ratios.schedule[]`) — verified against a real fixture from
 * `github.com/houthacker/nightscout-autotune`
 * (`tests/resources/ns_profile.json`), not assumed. `timeAsSeconds` is
 * dropped here since the frontend only needs `time`/`value` to render a
 * preview table.
 *
 * @param {import("./config.js").Config} config
 * @param {typeof fetch} [fetchFn] - injectable for tests; defaults to the
 *   global `fetch`.
 * @returns {Promise<ProfileSummary[]>} alphabetically sorted by name; empty
 *   if Nightscout has no profile document at all.
 * @throws {NightscoutError} if no credential is configured, the request
 *   fails, or Nightscout responds with a non-2xx status.
 */
export async function listProfiles(config, fetchFn = fetch) {
  const secret = config.nsToken ?? config.nsApiSecret;
  if (!secret) {
    throw new NightscoutError("Neither NS_TOKEN nor NS_API_SECRET is configured");
  }

  const url = `${config.nsHost.replace(/\/+$/, "")}/api/v1/profile.json?count=1`;
  let response;
  try {
    response = await fetchFn(url, { headers: { "api-secret": sha1Hex(secret) } });
  } catch (err) {
    throw new NightscoutError(`Could not reach Nightscout at ${config.nsHost}: ${err.message}`);
  }
  if (!response.ok) {
    throw new NightscoutError(`Nightscout returned ${response.status} for ${url}`);
  }

  const docs = await response.json();
  if (!Array.isArray(docs) || docs.length === 0) {
    return [];
  }

  const store = docs[0].store ?? {};
  return Object.keys(store)
    .sort((a, b) => a.localeCompare(b))
    .map((name) => summarizeProfile(name, store[name]));
}

/**
 * @param {string} name
 * @param {object} profile - one entry from Nightscout's `store` object.
 * @returns {ProfileSummary}
 */
function summarizeProfile(name, profile) {
  return {
    name,
    dia: profile?.dia,
    units: profile?.units,
    basal: simplifySchedule(profile?.basal),
    sens: simplifySchedule(profile?.sens),
    carbratio: simplifySchedule(profile?.carbratio),
  };
}

/**
 * @param {Array<{time: string, value: number}>} [entries]
 * @returns {ProfileScheduleEntry[]}
 */
function simplifySchedule(entries) {
  if (!Array.isArray(entries)) {
    return [];
  }
  return entries.map((entry) => ({ time: entry.time, value: entry.value }));
}
