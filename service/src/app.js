import express from "express";
import pinoHttp from "pino-http";
import { logger } from "./logger.js";
import { requireApiKey } from "./middleware/auth.js";
import { healthRouter } from "./routes/health.js";

/**
 * Builds the Express application without starting a server.
 *
 * Separated from `index.js`'s `listen()` call so tests can exercise the
 * app with `supertest`-style in-process requests, and so the app can be
 * constructed with an injected config/logger instead of always reading
 * `process.env` (see `config.js`).
 *
 * Route layout:
 *  - `GET /healthz` — unauthenticated liveness check.
 *  - everything under `/v1/*` — requires `Authorization: Bearer
 *    <config.apiKey>` (see `middleware/auth.js`). Phase 1 mounts the
 *    `/v1/analyses` routes here; this scaffold only sets up the
 *    authenticated router so later phases have a fixed place to attach to.
 *
 * @param {import("./config.js").Config} config
 * @returns {import("express").Express}
 */
export function createApp(config) {
  const app = express();
  app.use(express.json());
  app.use(pinoHttp({ logger }));

  app.use(healthRouter());

  const v1 = express.Router();
  v1.use(requireApiKey(config.apiKey));
  app.use("/v1", v1);

  return app;
}
