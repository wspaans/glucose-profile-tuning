import { createHash } from "node:crypto";

/**
 * Sha1 hex digest of a value — the format both the `nightscout-autotune` CLI
 * (`NS_TOKEN`/`NS_API_SECRET` env vars, see `jobRunner.js`) and Nightscout's
 * own `api-secret` HTTP header (see `nightscoutClient.js`) expect in place
 * of a plain credential.
 *
 * @param {string} value
 * @returns {string}
 */
export function sha1Hex(value) {
  return createHash("sha1").update(value, "utf8").digest("hex");
}
