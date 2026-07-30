import { sha1Hex } from "./crypto.js";

/**
 * Thrown when Nightscout itself can't be reached or returns a non-2xx
 * response. Distinguished from a generic error so route handlers can map it
 * to a `502` (upstream problem) rather than a `500` (our own bug).
 */
export class NightscoutError extends Error {}

/**
 * Lists the profile names in Nightscout's current profile document, for the
 * frontend's FR3 "select a current profile to tune from" dropdown (see
 * `routes/profiles.js`).
 *
 * This is the one piece of direct Nightscout HTTP client code in the
 * service — everything else (analysis, staging) goes through the bundled
 * oref0 CLI tools (see `jobRunner.js`), but there's no CLI subcommand for
 * "list profile names," so this makes a plain authenticated `GET
 * /api/v1/profile.json?count=1` itself. Auth reuses the same convention
 * already verified to work for the CLI (`api-secret` header = sha1 hex of
 * the configured token/secret — see `jobRunner.js`'s `buildEnv`), rather
 * than introducing a second, unverified auth mechanism (e.g. Nightscout's
 * `?token=` query-param convention) for this one endpoint.
 *
 * @param {import("./config.js").Config} config
 * @param {typeof fetch} [fetchFn] - injectable for tests; defaults to the
 *   global `fetch`.
 * @returns {Promise<string[]>} profile names, alphabetically sorted; empty
 *   if Nightscout has no profile document at all.
 * @throws {NightscoutError} if no credential is configured, the request
 *   fails, or Nightscout responds with a non-2xx status.
 */
export async function listProfileNames(config, fetchFn = fetch) {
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
  return Object.keys(docs[0].store ?? {}).sort();
}
