import { Router } from "express";
import { logger } from "../logger.js";
import { NightscoutError, listProfileNames } from "../nightscoutClient.js";

/**
 * Builds the `/profiles` route (mounted under the API-key-gated `/v1`
 * router in `app.js`). Thin passthrough backing FR3's "select a current
 * profile to tune from (fetched live from Nightscout)" dropdown.
 *
 * The handler is `async` (unlike `routes/analyses.js`'s handlers), so —
 * unlike those — it must catch every error itself: Express 4 does not
 * forward a rejected promise from an async handler to error-handling
 * middleware automatically.
 *
 * @param {import("../config.js").Config} config
 * @param {typeof fetch} [fetchFn] - threaded through to `listProfileNames`
 *   purely for test injection; production callers omit it.
 * @returns {import("express").Router}
 */
export function profilesRouter(config, fetchFn) {
  const router = Router();

  router.get("/profiles", async (_req, res) => {
    try {
      const profiles = await listProfileNames(config, fetchFn);
      res.json({ profiles });
    } catch (err) {
      if (err instanceof NightscoutError) {
        res.status(502).json({ error: err.message });
        return;
      }
      logger.error({ error: err.message }, "profiles.unexpected_error");
      res.status(500).json({ error: "internal error" });
    }
  });

  return router;
}
