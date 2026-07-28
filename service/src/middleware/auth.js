/**
 * Express middleware enforcing the shared bearer token on every protected
 * route (see docs/design-profile-tuning.md §3.3 — every endpoint except
 * `/healthz` requires `Authorization: Bearer <AUTOTUNE_SERVICE_API_KEY>`).
 *
 * This is intentionally a single shared secret, not per-user auth: the
 * only caller is the `autotune-app` Streamlit frontend, itself already
 * behind its own password gate (its own `auth.py`). This layer exists so
 * the microservice — which can write to Nightscout — isn't reachable
 * unauthenticated by anything else on the LAN.
 *
 * @param {string} expectedKey - the configured API key to compare against
 *   (`config.apiKey`), passed in rather than read from `process.env`
 *   directly so this middleware is testable with an arbitrary key.
 * @returns {import("express").RequestHandler}
 */
export function requireApiKey(expectedKey) {
  return (req, res, next) => {
    const header = req.get("authorization") ?? "";
    const [scheme, token] = header.split(" ");
    if (scheme !== "Bearer" || token !== expectedKey) {
      res.status(401).json({ error: "unauthorized" });
      return;
    }
    next();
  };
}
