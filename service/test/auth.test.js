import assert from "node:assert/strict";
import { test } from "node:test";
import { requireApiKey } from "../src/middleware/auth.js";

/** Minimal fake req/res/next — avoids pulling in a full HTTP stack for a pure middleware unit test. */
function callMiddleware(headerValue, expectedKey) {
  const req = { get: (name) => (name.toLowerCase() === "authorization" ? headerValue : undefined) };
  let statusCode;
  let body;
  const res = {
    status(code) {
      statusCode = code;
      return this;
    },
    json(payload) {
      body = payload;
    },
  };
  let nextCalled = false;
  requireApiKey(expectedKey)(req, res, () => {
    nextCalled = true;
  });
  return { nextCalled, statusCode, body };
}

test("requireApiKey calls next() when the bearer token matches", () => {
  const result = callMiddleware("Bearer secret-key", "secret-key");
  assert.equal(result.nextCalled, true);
  assert.equal(result.statusCode, undefined);
});

test("requireApiKey rejects a missing Authorization header", () => {
  const result = callMiddleware(undefined, "secret-key");
  assert.equal(result.nextCalled, false);
  assert.equal(result.statusCode, 401);
});

test("requireApiKey rejects a wrong-scheme header", () => {
  const result = callMiddleware("Basic secret-key", "secret-key");
  assert.equal(result.nextCalled, false);
  assert.equal(result.statusCode, 401);
});

test("requireApiKey rejects a mismatched token", () => {
  const result = callMiddleware("Bearer wrong-key", "secret-key");
  assert.equal(result.nextCalled, false);
  assert.equal(result.statusCode, 401);
});
