import pino from "pino";

/**
 * Application-wide structured logger.
 *
 * Emits newline-delimited JSON to stdout (captured by Docker's `json-file`
 * log driver — see docker-compose.service.yml for rotation settings). Level
 * is controlled by the `LOG_LEVEL` env var (default `info`).
 *
 * Callers must never pass secrets (Nightscout tokens, the service's own
 * bearer API key) as log fields — see `redactSecret` below for the one
 * place a secret's presence (not value) needs to be logged.
 *
 * @type {import("pino").Logger}
 */
export const logger = pino({
  level: process.env.LOG_LEVEL || "info",
  formatters: {
    level(label) {
      return { level: label };
    },
  },
  timestamp: pino.stdTimeFunctions.isoTime,
});

/**
 * Produces a safe, loggable stand-in for a secret value.
 *
 * Never logs the secret itself — only whether it was present and its
 * length, which is enough to debug "did the env var get set at all"
 * without ever writing the credential to logs.
 *
 * @param {string | undefined} value - the secret to redact.
 * @returns {string} `"<unset>"` if the value is empty/undefined, otherwise
 *   `"<redacted, N chars>"`.
 */
export function redactSecret(value) {
  if (!value) {
    return "<unset>";
  }
  return `<redacted, ${value.length} chars>`;
}
