# Function reference — `service/` (autotune-service)

Living document: updated in the same PR as any change that adds, removes,
or changes the behavior of an exported function. This is a hand-maintained
companion to the JSDoc comments in the source itself — the source is
authoritative for exact signatures, this doc is for browsing the whole
service's surface area in one place without opening every file.

Design rationale for each module lives in
[design-profile-tuning.md](../design-profile-tuning.md); this file is
purely "what does each function do," not "why does this module exist."

## `src/config.js`

### `loadConfig(env = process.env) -> Config`
Reads and validates all environment variables the service needs. Throws a
single `Error` listing every missing required variable
(`AUTOTUNE_SERVICE_API_KEY`, `NS_HOST`) at once if any are absent, so a
misconfigured deploy fails loudly and completely on the first start attempt
rather than dribbling out one missing-var error per restart. Accepts an
`env` object (rather than always reading `process.env` directly) purely so
tests can call it with an arbitrary map without mutating global state.
Returns a `Config` object with every field the rest of the service reads
(port, api key, Nightscout host/token/secret, DB path, jobs dir, nightly
schedule settings) — see the `@typedef Config` JSDoc block for the full
field list and defaults.

## `src/logger.js`

### `logger`
The shared `pino` logger instance, JSON-lines to stdout, ISO timestamps.
Level from `LOG_LEVEL` (default `info`). Every other module imports this
rather than constructing its own logger, so log output is uniform and a
single env var controls verbosity everywhere.

### `redactSecret(value) -> string`
Turns a secret value into a safe-to-log placeholder: `"<unset>"` if
empty/undefined, otherwise `"<redacted, N chars>"`. Used anywhere a log
line needs to confirm *that* a secret was configured without ever writing
the secret itself to logs (e.g. the startup log line in `index.js`).

## `src/db.js`

SQLite (Node's built-in `node:sqlite`, `DatabaseSync` — no native
dependency to compile/ship, available since Node 22.5 and present in the
base image's Node 24) persistence for the `analysis_runs` table — the
service's only persistent state. Column reference:

| column | meaning |
|---|---|
| `id` | uuid, primary key |
| `trigger_type` | `manual` \| `nightly` |
| `status` | `pending` \| `running` \| `done` \| `failed` |
| `requested_at` / `started_at` / `finished_at` | ISO 8601 timestamps |
| `days`, `profile_name`, `autosens_min`, `autosens_max`, `insulin_type`, `min_5m_carb_impact`, `uam_as_basal` | job parameters as submitted |
| `error_message` | set only on `failed` |
| `current_profile_json` / `proposed_profile_json` | oref0 pump-profile shape, set on `done` |
| `recommendations_log` | verbatim `autotune_recommendations.log` text |
| `staged_at` / `staged_profile_json` / `switched` / `staging_decisions_json` | set once FR6 staging succeeds |

### `openDb(dbPath) -> Database`
Opens (creating if needed) the SQLite file at `dbPath`, enables WAL mode,
and applies the schema (`CREATE TABLE IF NOT EXISTS`, so calling this
against an already-initialized file is a safe no-op on the schema itself).
Pass `":memory:"` in tests for a throwaway database with no filesystem
side effects.

### `createRun(db, params) -> string`
Inserts a new `pending` row from a `NewRunParams` object (trigger type,
days, and the optional tuning overrides) and returns the generated run id.
This is the entry point for both a manual `POST /v1/analyses` and an
internal nightly-scheduler trigger — both call this the same way, only the
`triggerType` differs.

### `getRun(db, id) -> object | undefined`
Fetches one row by id, or `undefined` if it doesn't exist — callers (route
handlers) turn `undefined` into a 404, this function itself doesn't throw.

### `listRuns(db, { triggerType?, limit? }) -> object[]`
Newest-first list of runs, optionally filtered to one trigger type. Backs
both FR7's full history view and FR9's nightly-only view — same function,
different filter.

### `hasActiveRun(db) -> boolean`
True if any row is currently `pending` or `running`. The job runner checks
this before starting a new run and returns `409 Conflict` if true — LXC 102
is a 1-core/1GB host, deliberately not sized for concurrent autotune runs.

### `markRunning(db, id)`
Transitions a row to `running` and stamps `started_at`. Called immediately
before the `nightscout-autotune` child process is spawned.

### `markDone(db, id, { currentProfile, proposedProfile, recommendationsLog })`
Transitions a row to `done`, stamps `finished_at`, and stores the three
pieces of output read off disk after the CLI process exits successfully
(the input `profile.json`, the output `newprofile.json`, and the
human-readable recommendations log).

### `markFailed(db, id, errorMessage)`
Transitions a row to `failed`, stamps `finished_at`, and records a
short, user-facing reason (typically the tail of the CLI's stderr). This
is what satisfies FR9's acceptance criterion that a failed nightly run
must show a reason on the frontend.

### `markStaged(db, id, { stagedProfile, switched, decisions })`
Records a successful FR6 staging action against an already-`done` run: the
final merged profile that was actually sent to Nightscout, whether
`--switch` was used, and the per-slot accept/reject/custom decisions (for
FR7's audit trail).

## `src/middleware/auth.js`

### `requireApiKey(expectedKey) -> RequestHandler`
Returns an Express middleware that requires
`Authorization: Bearer <expectedKey>` on the request, responding `401
{"error": "unauthorized"}` and short-circuiting the chain if the header is
missing, malformed, or doesn't match. `expectedKey` is passed in (not read
from `process.env` inside the middleware) so it's testable with an
arbitrary key without touching global state. This is the service's only
access control — see `docs/design-profile-tuning.md` §3.3 for why a single
shared secret (rather than per-user auth) is the right level of protection
here.

## `src/routes/health.js`

### `healthRouter() -> Router`
Builds the `GET /healthz` route — unauthenticated by design (Docker's own
`HEALTHCHECK` and the frontend's connectivity check both need to reach it
without the API key). Responds `200 {"status": "ok"}`.

## `src/app.js`

### `createApp(config) -> Express`
Builds (but does not start) the full Express application: JSON body
parsing, `pino-http` request logging, the unauthenticated `/healthz`
route, and an `/v1/*` router gated by `requireApiKey(config.apiKey)`. Kept
separate from `index.js`'s `listen()` call specifically so tests can
construct an app with an injected config and exercise it with real HTTP
requests against an ephemeral port, without needing a full process
start/`loadConfig()`/`openDb()` cycle.

## `src/index.js`

### `main()`
The process entrypoint: loads config (crashes loudly per
`loadConfig`'s contract if misconfigured), opens the database, builds the
app via `createApp`, and starts listening on `config.port`. Not unit
tested directly (it's wiring, not logic) — its pieces (`loadConfig`,
`openDb`, `createApp`) are each tested independently.

---

*Phase 1 will add: the job runner (`spawn`-based execution of
`nightscout-autotune`), the `/v1/analyses` route handlers, and
`/v1/analyses/{id}/stage` wrapping `oref0-upload-profile`. Phase 4 adds the
nightly `node-cron` scheduler. Each addition gets its own section above
in the same PR that introduces it.*
