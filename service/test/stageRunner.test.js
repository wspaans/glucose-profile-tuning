import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { EventEmitter } from "node:events";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { StageError, stageProfile } from "../src/stageRunner.js";

const BASE_CONFIG = { nsHost: "https://ns.example.com", nsToken: "plain-token" };
const PROFILE = { dia: 5, basalprofile: [{ time: "00:00", rate: 0.25 }] };

/**
 * Records every call (command/args/options) and, on the next tick (so
 * `stageProfile` has already attached its listeners), invokes
 * `behavior(child, options)` to drive the fake process to completion.
 */
function fakeSpawn(behavior) {
  const calls = [];
  const spawnFn = (command, args, options) => {
    calls.push({ command, args, options });
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    process.nextTick(() => behavior(child, options));
    return child;
  };
  spawnFn.calls = calls;
  return spawnFn;
}

test("stageProfile passes the bare filename + cwd, not an absolute path", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout");
    child.emit("close", 0);
  });

  await stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn);

  const [{ command, args, options }] = spawnFn.calls;
  assert.equal(command, "oref0-upload-profile");
  assert.equal(args[0], "profile.json");
  assert.ok(path.isAbsolute(options.cwd));
});

test("stageProfile writes the profile as JSON into the child's cwd before spawning", async () => {
  let writtenContent;
  // Read the file *inside* the fake process's behavior callback — by this
  // point the write has definitely completed (it's awaited before spawnFn
  // is ever called) and cleanup hasn't run yet (that's in stageProfile's
  // `finally`, after this promise resolves).
  const spawnFn = fakeSpawn(async (child, options) => {
    writtenContent = await readFile(path.join(options.cwd, "profile.json"), "utf8");
    child.stdout.emit("data", "Profile uploaded to Nightscout");
    child.emit("close", 0);
  });

  await stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn);

  assert.deepEqual(JSON.parse(writtenContent), PROFILE);
});

test("stageProfile passes the sha1 hex digest of the token, not the plain value", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout");
    child.emit("close", 0);
  });

  await stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn);

  const [{ args }] = spawnFn.calls;
  assert.equal(args[1], "https://ns.example.com");
  assert.equal(args[2], createHash("sha1").update("plain-token", "utf8").digest("hex"));
  assert.notEqual(args[2], "plain-token");
});

test("stageProfile prefers nsToken over nsApiSecret when both are configured", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout");
    child.emit("close", 0);
  });

  await stageProfile({ ...BASE_CONFIG, nsApiSecret: "other-secret" }, PROFILE, {}, spawnFn);

  const [{ args }] = spawnFn.calls;
  assert.equal(args[2], createHash("sha1").update("plain-token", "utf8").digest("hex"));
});

test("stageProfile appends --switch only when switchProfile is true", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout\nProfile switch event sent to Nightscout");
    child.emit("close", 0);
  });

  await stageProfile(BASE_CONFIG, PROFILE, { switchProfile: true }, spawnFn);

  assert.deepEqual(spawnFn.calls[0].args.slice(-1), ["--switch"]);
});

test("stageProfile omits --switch by default", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout");
    child.emit("close", 0);
  });

  await stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn);

  assert.ok(!spawnFn.calls[0].args.includes("--switch"));
});

test("stageProfile resolves with the CLI's output on exit code 0", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout");
    child.emit("close", 0);
  });

  const output = await stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn);

  assert.match(output, /uploaded to Nightscout/);
});

test("stageProfile resolves when the profile was already identical (no upload needed)", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profiles match, no upload needed");
    child.emit("close", 0);
  });

  const output = await stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn);

  assert.match(output, /no upload needed/);
});

test("stageProfile rejects with StageError on exit code 0 when Nightscout rejected the upload (real 401 case)", async () => {
  // Reproduces the exact output a user hit in production (2026-07-31):
  // oref0-upload-profile's own upload request() callback only console.logs
  // the error/response body on a non-200 Nightscout response — it never
  // sets a non-zero exit code, so the child process still exits 0.
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit(
      "data",
      "Profile changed, uploading to Nightscout\nnull\n{ status: 401, message: 'Unauthorized', description: 'Invalid/Missing' }"
    );
    child.emit("close", 0);
  });

  await assert.rejects(() => stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn), (err) => {
    assert.ok(err instanceof StageError);
    assert.match(err.message, /401/);
    return true;
  });
});

test("stageProfile rejects with StageError when the upload succeeds but the switch confirmation never arrives", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profile uploaded to Nightscout\nSwitching profile\nnull\n{ status: 401 }");
    child.emit("close", 0);
  });

  await assert.rejects(
    () => stageProfile(BASE_CONFIG, PROFILE, { switchProfile: true }, spawnFn),
    (err) => {
      assert.ok(err instanceof StageError);
      assert.match(err.message, /[Ss]witch/);
      return true;
    }
  );
});

test("stageProfile does not require a switch confirmation when no upload was needed", async () => {
  // Verified against real source: the upstream script's `--switch` handling
  // is nested inside `if (do_upload)`, so it's never even attempted when
  // the profile was already identical — this must not be flagged as a
  // failure just because the switch marker is absent.
  const spawnFn = fakeSpawn((child) => {
    child.stdout.emit("data", "Profiles match, no upload needed");
    child.emit("close", 0);
  });

  const output = await stageProfile(BASE_CONFIG, PROFILE, { switchProfile: true }, spawnFn);

  assert.match(output, /no upload needed/);
});

test("stageProfile rejects with StageError and the output tail on a non-zero exit", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.stderr.emit("data", "Nightscout returned 401");
    child.emit("close", 1);
  });

  await assert.rejects(() => stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn), (err) => {
    assert.ok(err instanceof StageError);
    assert.match(err.message, /401/);
    return true;
  });
});

test("stageProfile rejects with StageError when the binary can't be spawned", async () => {
  const spawnFn = fakeSpawn((child) => {
    child.emit("error", new Error("spawn oref0-upload-profile ENOENT"));
  });

  await assert.rejects(() => stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn), StageError);
});

test("stageProfile throws StageError synchronously-awaited when no credential is configured", async () => {
  await assert.rejects(
    () => stageProfile({ nsHost: "https://ns.example.com" }, PROFILE, {}, fakeSpawn(() => {})),
    StageError
  );
});

test("stageProfile cleans up its temp directory even on failure", async () => {
  let capturedCwd;
  const spawnFn = fakeSpawn((child, options) => {
    capturedCwd = options.cwd;
    child.emit("close", 1);
  });

  await assert.rejects(() => stageProfile(BASE_CONFIG, PROFILE, {}, spawnFn));

  await assert.rejects(() => readFile(path.join(capturedCwd, "profile.json")));
});
