import { Router } from "express";

/**
 * Builds the `/healthz` route.
 *
 * Deliberately unauthenticated (see `middleware/auth.js`'s docstring) —
 * this is what the frontend's connectivity check and Docker's own
 * `HEALTHCHECK` both poll, and neither should need the API key just to
 * learn "is the process up."
 *
 * @returns {import("express").Router}
 */
export function healthRouter() {
  const router = Router();
  router.get("/healthz", (_req, res) => {
    res.json({ status: "ok" });
  });
  return router;
}
