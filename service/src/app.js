import express from "express";
import pinoHttp from "pino-http";
import { logger } from "./logger.js";
import { requireApiKey } from "./middleware/auth.js";
import { analysesRouter } from "./routes/analyses.js";
import { healthRouter } from "./routes/health.js";

/**
 * Builds the Express application without starting a server.
 *
 * Separated from `index.js`'s `listen()` call so tests can exercise the
 * app with `supertest`-style in-process requests, and so the app can be
 * constructed with an injected config/db/logger instead of always reading
 * `process.env` (see `config.js`).
 *
 * Route layout:
 *  - `GET /healthz` — unauthenticated liveness check.
 *  - everything under `/v1/*` — requires `Authorization: Bearer
 *    <config.apiKey>` (see `middleware/auth.js`). Currently just
 *    `/v1/analyses` (see `routes/analyses.js`); later phases add
 *    `/v1/analyses/{id}/stage` and `/v1/profiles`.
 *
 * @param {import("./config.js").Config} config
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {{ spawnFn?: typeof import("node:child_process").spawn }} [options] -
 *   `spawnFn` is threaded through to `analysesRouter` purely for test
 *   injection (see docs/reference/service.md#jobrunnerjs); production
 *   callers omit it.
 * @returns {import("express").Express}
 */
export function createApp(config, db, { spawnFn } = {}) {
  const app = express();
  app.use(express.json());
  app.use(pinoHttp({ logger }));

  app.use(healthRouter());

  const v1 = express.Router();
  v1.use(requireApiKey(config.apiKey));
  v1.use(analysesRouter(db, config, spawnFn));
  app.use("/v1", v1);

  return app;
}
