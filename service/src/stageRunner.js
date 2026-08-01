import { spawn } from "node:child_process";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { sha1Hex } from "./crypto.js";

/** How much of the CLI's combined stdout/stderr to keep, on both success and failure. */
const OUTPUT_TAIL_LENGTH = 4000;

/**
 * The exact confirmation strings `oref0-upload-profile` logs on its two
 * legitimate "nothing more to do" outcomes, and on a successful switch.
 * Verified against its real source (`openaps/oref0` v0.7.1's
 * `bin/oref0-upload-profile.js`) — see `runUploadProcess`'s docstring for
 * why these are checked at all instead of trusting the exit code.
 */
const UPLOADED_MARKER = "Profile uploaded to Nightscout";
const NO_UPLOAD_NEEDED_MARKER = "Profiles match, no upload needed";
const SWITCHED_MARKER = "Profile switch event sent to Nightscout";

/**
 * Thrown when `oref0-upload-profile` can't be run, fails, or (see
 * `runUploadProcess`) exits 0 without actually confirming Nightscout
 * accepted the write. Route handlers map it to a `502` (upstream problem,
 * matching design-profile-tuning.md §3.3's documented
 * `POST /v1/analyses/{id}/stage` contract).
 */
export class StageError extends Error {}

/**
 * Runs `oref0-upload-profile` to write a merged profile into Nightscout
 * (FR6), optionally issuing a Profile Switch treatment (`--switch`).
 *
 * The exact invocation was verified against the tool's real source
 * (`openaps/oref0` v0.7.1's `bin/oref0-upload-profile.js`, the version
 * pinned into the base image), not assumed:
 *  - The credential positional arg accepts the same sha1-hashed
 *    `NS_TOKEN`/`NS_API_SECRET` already used for `nightscout-autotune` (see
 *    `jobRunner.js#buildEnv`) — the script only re-hashes a value that
 *    *isn't* already a 40-char sha1 hex digest.
 *  - The script resolves its profile-file argument as
 *    `require(process.cwd() + '/' + argument)` — naively concatenated, so
 *    an *absolute* path passed as the argument breaks (`cwd + '/' +
 *    '/tmp/x/profile.json'` collapses to `<cwd>/tmp/x/profile.json`, not
 *    `/tmp/x/profile.json`). This function writes the profile to a fresh
 *    temp directory and passes only the bare filename, with that directory
 *    set as the child's `cwd`, so the concatenation resolves correctly.
 *  - It always names the staged profile `"OpenAPS Autosync"` (hardcoded in
 *    the script) and modifies whatever Nightscout currently reports as the
 *    *active* profile document — see docs/design-profile-tuning.md §3.3 for
 *    the full implication (not the "Autotune YYYY-MM-DD" naming originally
 *    planned).
 *
 * @param {import("./config.js").Config} config
 * @param {object} profile - the merged oref0-shape profile to upload.
 * @param {{ switchProfile?: boolean }} [options]
 * @param {typeof import("node:child_process").spawn} [spawnFn] - injectable
 *   for tests; defaults to the real `child_process.spawn`.
 * @returns {Promise<string>} the CLI's combined stdout/stderr (tail), for
 *   surfacing e.g. "Profile uploaded to Nightscout" / "Profiles match, no
 *   upload needed" back to the frontend.
 * @throws {StageError} if no credential is configured, the process can't be
 *   spawned, it exits non-zero, or (see `runUploadProcess`) it exits 0
 *   without the CLI's own output confirming Nightscout actually accepted
 *   the write.
 */
export async function stageProfile(config, profile, { switchProfile = false } = {}, spawnFn = spawn) {
  const secret = config.nsToken ?? config.nsApiSecret;
  if (!secret) {
    throw new StageError("Neither NS_TOKEN nor NS_API_SECRET is configured");
  }

  const workDir = await mkdtemp(path.join(tmpdir(), "autotune-stage-"));
  try {
    await writeFile(path.join(workDir, "profile.json"), JSON.stringify(profile));

    const args = ["profile.json", config.nsHost, sha1Hex(secret)];
    if (switchProfile) {
      args.push("--switch");
    }
    return await runUploadProcess(spawnFn, args, workDir, { switchRequested: switchProfile });
  } finally {
    await rm(workDir, { recursive: true, force: true });
  }
}

/**
 * Runs the CLI and resolves with its output tail — but only once that
 * output actually confirms Nightscout accepted the write, not just on a
 * zero exit code.
 *
 * **Verified against the real source**: `oref0-upload-profile.js`'s own
 * upload `request()` callback does this on a failed Nightscout response
 * (e.g. a 401 from an under-scoped token):
 * ```js
 * if (error || res.statusCode !== 200) {
 *   console.log(error);
 *   console.log(res.body);
 * } else {
 *   console.log('Profile uploaded to Nightscout');
 * }
 * ```
 * There is no `process.exit(1)` (or any exit call at all) on that failing
 * branch — the process still exits 0. Without this check, a real 401 (the
 * exact case a user hit in production, 2026-07-31: "Profile changed,
 * uploading to Nightscout" followed by Nightscout's own
 * `{status: 401, message: 'Unauthorized', ...}` body) would be reported to
 * the frontend as a successful stage, and `markStaged` would record a
 * write that never actually happened in Nightscout.
 *
 * @param {typeof import("node:child_process").spawn} spawnFn
 * @param {string[]} args
 * @param {string} cwd
 * @param {{ switchRequested?: boolean }} [options]
 * @returns {Promise<string>}
 */
function runUploadProcess(spawnFn, args, cwd, { switchRequested = false } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawnFn("oref0-upload-profile", args, { cwd });
    let output = "";
    child.stdout?.on("data", (chunk) => {
      output += chunk;
    });
    child.stderr?.on("data", (chunk) => {
      output += chunk;
    });
    child.on("error", (err) => {
      reject(new StageError(`failed to start oref0-upload-profile: ${err.message}`));
    });
    child.on("close", (code) => {
      const tail = output.slice(-OUTPUT_TAIL_LENGTH);
      if (code !== 0) {
        reject(new StageError(`oref0-upload-profile exited with code ${code}: ${tail}`));
        return;
      }

      const uploaded = tail.includes(UPLOADED_MARKER);
      const noUploadNeeded = tail.includes(NO_UPLOAD_NEEDED_MARKER);
      if (!uploaded && !noUploadNeeded) {
        reject(new StageError(`oref0-upload-profile did not confirm the profile was uploaded: ${tail}`));
        return;
      }
      // The upstream script never attempts a switch at all when the profile
      // was unchanged (do_upload was false) — only check for the switch
      // confirmation when an upload actually happened.
      if (uploaded && switchRequested && !tail.includes(SWITCHED_MARKER)) {
        reject(new StageError(`oref0-upload-profile uploaded the profile but the Profile Switch failed: ${tail}`));
        return;
      }
      resolve(tail);
    });
  });
}
