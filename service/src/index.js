import { createApp } from "./app.js";
import { loadConfig } from "./config.js";
import { logger, redactSecret } from "./logger.js";
import { openDb } from "./db.js";
import { scheduleNightlyRun } from "./scheduler.js";

/**
 * Process entrypoint. Loads config (crashing loudly on misconfiguration —
 * see `config.js`), opens the SQLite database, builds the Express app,
 * registers the FR9 nightly scheduler, and starts listening.
 *
 * Kept deliberately thin: anything more than wiring belongs in `app.js`,
 * `db.js`, a route module, or `scheduler.js`, where it's unit-testable
 * without spinning up a real HTTP listener.
 */
function main() {
  const config = loadConfig();
  logger.info(
    { nsHost: config.nsHost, apiKey: redactSecret(config.apiKey), nsToken: redactSecret(config.nsToken) },
    "starting autotune-service"
  );

  const db = openDb(config.dbPath);
  const app = createApp(config, db);
  scheduleNightlyRun(db, config);

  app.listen(config.port, () => {
    logger.info({ port: config.port }, "autotune-service listening");
  });
}

main();
