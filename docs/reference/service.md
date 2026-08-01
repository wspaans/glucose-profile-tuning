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
| `staged_label` | optional free-text note (Gitea issue #8), set alongside the other `staged_*` columns; own record-keeping only, never sent to Nightscout |

### `openDb(dbPath) -> Database`
Opens (creating if needed) the SQLite file at `dbPath`, enables WAL mode,
and applies the schema (`CREATE TABLE IF NOT EXISTS`, so calling this
against an already-initialized file is a safe no-op on the schema itself).
Pass `":memory:"` in tests for a throwaway database with no filesystem
side effects. **Note**: `CREATE TABLE IF NOT EXISTS` only helps a genuinely
fresh database — it does not add new columns to a table that already
exists from a previous version of this schema. `staged_label` was added
after this table's first deploy, so `openDb` also runs a guarded
`ALTER TABLE ... ADD COLUMN` (checked via `PRAGMA table_info` first, since
this Node's bundled SQLite, 3.53.1, doesn't support
`ADD COLUMN IF NOT EXISTS`) — any future column addition needs the same
treatment, not just a schema-string edit.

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

### `markStaged(db, id, { stagedProfile, switched, decisions, label? })`
Records a successful FR6 staging action against an already-`done` run: the
final merged profile that was actually sent to Nightscout, whether
`--switch` was used, and the per-slot accept/reject/custom decisions (for
FR7's audit trail). `label` (Gitea issue #8) is an optional user-supplied
note stored purely for the Geschiedenis page's own record-keeping — it
never reaches Nightscout, which always names the staged profile "OpenAPS
Autosync" regardless (see design-profile-tuning.md §3.3). Deliberately
*not* implemented as a rename of that Nightscout-side profile: doing so
would mean writing and maintaining our own Nightscout profile-document
PATCH against real diabetes profile data, exactly the class of code this
project chose not to reimplement (§3.3) — the audit-trail-only label meets
the actual stated need ("keep track of what I staged") without that risk.

## `src/jobRunner.js`

Wraps the `nightscout-autotune` CLI (baked into the base image, see
[design-profile-tuning.md §1](../design-profile-tuning.md)) as a background
job. The exact env-var contract used here (mandatory vars, boolean string
format, sha1-hashed credentials, output file layout) was verified against
the tool's own source
(`github.com/houthacker/nightscout-autotune`'s `bin/app.sh` +
`package.json`), not assumed — see the inline comments on `buildEnv` and
`readResults` for the specifics and where each was confirmed.

### `ConflictError`
Thrown by `startAnalysis` when a run is already `pending`/`running`. Route
handlers catch this and respond `409`.

### `startAnalysis(db, config, params, spawnFn?) -> string`
Inserts a `pending` row (via `createRun`) and returns its id **synchronously**,
then runs `runJob` in the background without awaiting it — matching the
documented contract that `POST /v1/analyses` returns immediately while the
CLI run happens asynchronously. Throws `ConflictError` (before inserting
anything) if `hasActiveRun` is already true. `spawnFn` defaults to the real
`child_process.spawn`; tests inject a fake to avoid spawning a real process.

### `runJob(db, config, id, jobDir, params, spawnFn?) -> Promise<void>`
Does the actual work `startAnalysis` kicks off: marks the row `running`,
creates `jobDir`, spawns `nightscout-autotune` with the built env, and on a
clean exit reads `settings/profile.json` / `autotune/newprofile.<date>.json`
/ `autotune/autotune_recommendations.log` and calls `markDone`. Any failure
along the way (spawn error, non-zero exit, missing/unparseable output
files) is caught and turned into `markFailed` with a short reason — this
function never throws. Exported separately from `startAnalysis` so tests
can `await` one run to completion instead of racing the fire-and-forget
call inside `startAnalysis`.

Internal-only helpers (not exported): `buildEnv` (builds the child's env —
`NS_HOST`/`AUTOTUNE_DAYS`/`UAM_AS_BASAL` always set, `NS_TOKEN`/
`NS_API_SECRET` sha1-hashed, everything else omitted when not provided so
the CLI's own defaults apply), `sha1Hex`, `runAutotuneProcess` (the
`spawn` → `Promise` adapter, resolves on exit 0 / rejects with the last
4000 chars of combined stdout+stderr otherwise), `readResults` and
`findAndReadNewProfile` (locates the date-stamped
`autotune/newprofile.*.json` since its exact name isn't predictable ahead
of a run — sorts and picks the last, which is the final day processed).

**Bugfix (2026-07-31), read from a real completed run, not fixtures:**
`readResults` originally read `autotune/profile.json` for `currentProfile`.
That was wrong — `nightscout-autotune` iterates day by day, each day's
`newprofile.<date>.json` output becoming the *next* day's
`autotune/profile.<date>.json` input, and the undated `autotune/profile.json`
left behind at the end is just a copy of the *last* day's output (verified
byte-for-byte identical to that day's `newprofile.<date>.json` on a real
run). So `currentProfile` was silently showing the recommendation twice
instead of showing the actual current profile — every comparison on the
frontend looked like "nothing changed" in the worst case, or compared the
recommendation against itself. The real untouched starting profile is
`settings/profile.json`, written once by the base image's `bin/app.sh`
*before* any autotune iteration begins. See `app/profile_compare.py`'s
`compare_carb_ratio` for a second, related bug this same investigation
caught.

## `src/scheduler.js`

Registers FR9's unattended nightly trigger. Verified against `node-cron`
v4's actual documented API (`cron.schedule(expression, task, options)`,
`options.timezone`), not assumed — see [nodecron.com](https://nodecron.com).

### `runNightlyJob(db, config, spawnFn?) -> string | undefined`
Starts one nightly run via the same `startAnalysis` path
`POST /v1/analyses` uses, but with `triggerType: "nightly"`,
`profileName` omitted (always tunes from whatever's currently active in
Nightscout — correct for an unattended run), and `days` from
`config.nightlyAutotuneDays`. Returns the new run's id, or `undefined` if
skipped. A `ConflictError` (a manual run still in flight at 04:00) is
caught and logged (`nightly.skipped`) rather than thrown — this runs from a
cron tick, which has nothing to catch/report an exception to, and skipping
one night is the documented, acceptable outcome rather than crashing the
process.

### `scheduleNightlyRun(db, config, spawnFn?, cronFn?) -> object | undefined`
Registers `runNightlyJob` on a `"0 4 * * *"` (04:00) cron expression with
`timezone: "Europe/Amsterdam"`, unless `config.nightlyEnabled` is `false`
(the case in tests, and any environment where an unattended write-capable
job shouldn't fire), in which case it logs `nightly.disabled` and returns
`undefined` without registering anything. Returns the `node-cron` task
object (`.stop()`, etc.) otherwise. `cronFn` defaults to a closure around
the real `cron.schedule` — wrapped rather than passed directly so a test
double never has to replicate `node-cron`'s own method-call `this`-binding.
Called once from `index.js#main()`, after `createApp` and before
`app.listen`.

## `src/crypto.js`

### `sha1Hex(value) -> string`
Sha1 hex digest of a value. Extracted as a one-function shared module once
a second caller needed it (`nightscoutClient.js`, below) — both the
`nightscout-autotune` CLI's `NS_TOKEN`/`NS_API_SECRET` env vars
(`jobRunner.js`) and Nightscout's own `api-secret` HTTP header
(`nightscoutClient.js`) expect this same sha1-hex form of a credential,
never the plain value.

## `src/stageRunner.js`

### `StageError`
Thrown when `oref0-upload-profile` can't be run, fails, or — see
`runUploadProcess` below — exits 0 without its own output actually
confirming Nightscout accepted the write. Route handlers map it to a `502`
(upstream problem) rather than a `500`.

### `stageProfile(config, profile, options?, spawnFn?) -> Promise<string>`
Runs `oref0-upload-profile` to write a merged profile into Nightscout
(FR6), optionally issuing a Profile Switch treatment
(`options.switchProfile`). Verified against the tool's real source
(`openaps/oref0` v0.7.1's `bin/oref0-upload-profile.js`, the version pinned
into the base image), not assumed — several things this settled:
- The credential positional arg accepts the same sha1-hashed
  `NS_TOKEN`/`NS_API_SECRET` already used for `nightscout-autotune`
  (`jobRunner.js#buildEnv`) — resolves the "verify secret-vs-token
  behavior" item design-profile-tuning.md §3.3 had flagged.
- The script resolves its profile-file argument as
  `require(process.cwd() + '/' + argument)` — a naive concatenation that
  *breaks* on an absolute path (`cwd + '/' + '/tmp/x/profile.json'`
  collapses to `<cwd>/tmp/x/profile.json`, not the intended file). This
  function writes the profile into a fresh temp directory and passes only
  the bare filename, with that directory as the child's `cwd`, so the
  concatenation resolves correctly.
- It always names the staged profile `"OpenAPS Autosync"` (hardcoded) and
  modifies whatever Nightscout currently reports as the *active* profile
  document, rather than adding a distinctly-named profile — see
  design-profile-tuning.md §3.3 for the full implication.
- **Bugfix (2026-07-31)**: its upload `request()` callback only
  `console.log`s the error/response body when Nightscout rejects the write
  (e.g. a 401 from an under-scoped token) — it never sets a non-zero exit
  code on that path. `runUploadProcess` (this file's internal helper)
  therefore checks the captured output for the CLI's own confirmation
  strings (`"Profile uploaded to Nightscout"` / `"Profiles match, no
  upload needed"`, and — only when an upload actually happened —
  `"Profile switch event sent to Nightscout"` if a switch was requested)
  and throws `StageError` if exit code 0 arrives without one, rather than
  trusting the exit code alone. Found via a real 401 in production; see
  design-profile-tuning.md §3.3's inline note.

Returns the CLI's combined stdout/stderr (tail), for surfacing e.g.
"Profile uploaded to Nightscout" / "Profiles match, no upload needed" back
to the frontend. `spawnFn` defaults to the real `child_process.spawn`;
tests inject a fake. Always cleans up its temp directory, even on failure.

## `src/nightscoutClient.js`

### `NightscoutError`
Thrown when Nightscout can't be reached or returns a non-2xx response.
Route handlers map it to a `502` (upstream problem) rather than a `500`.

### `listProfiles(config, fetchFn?) -> Promise<ProfileSummary[]>`
The one piece of direct Nightscout HTTP client code in the service —
everything else (analysis, staging) goes through the bundled oref0 CLI
tools, but there's no CLI subcommand for "list profiles." Calls
`GET /api/v1/profile.json?count=1` with an `api-secret` header set to the
sha1 hex of `config.nsToken ?? config.nsApiSecret` (reusing the exact auth
convention already verified to work for the CLI, rather than introducing
Nightscout's separate `?token=` query-param convention untested).

Returns every profile in the latest document's `store` object,
alphabetically sorted by name (`[]` if Nightscout has no profile document
at all), each summarized as `{name, dia, units, basal, sens, carbratio}` —
`basal`/`sens`/`carbratio` are `{time, value}` arrays, `timeAsSeconds`
dropped since the frontend's preview (FR3) only needs `time`/`value`.
Note this is Nightscout's **native** profile shape
(`store[name].{dia,units,basal,sens,carbratio}`, each schedule entry
`{time, timeAsSeconds, value}`) — verified against a real fixture
(`houthacker/nightscout-autotune/tests/resources/ns_profile.json`), not
assumed — which is a **different** shape from the oref0-converted one
`jobRunner.js`/`profile_compare.py` work with
(`basalprofile[]`/`isfProfile.sensitivities[]`/`carb_ratios.schedule[]`).
A profile missing a schedule array degrades to `[]` for that field rather
than throwing, since Nightscout is an external system whose data isn't
fully within our control. `fetchFn` defaults to the global `fetch`; tests
inject a fake.

## `src/routes/profiles.js`

### `profilesRouter(config, fetchFn?) -> Router`
Builds `GET /profiles` (mounted under `/v1`), backing FR3's "select a
current profile to tune from (fetched live from Nightscout)" dropdown.
Responds `200 {profiles: string[]}`, or `502 {error}` on a
`NightscoutError`. Unlike `analysesRouter`'s handlers, this one is `async`
(it awaits `listProfileNames`'s HTTP call) — Express 4 does **not**
forward a rejected promise from an async handler to error-handling
middleware automatically, so every branch inside is caught explicitly
(including a catch-all `500` for anything unexpected) rather than
re-thrown.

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

## `src/routes/analyses.js`

The FR2 job API (trigger a run, poll its status, list history) plus FR6's
staging endpoint. Mounted under `/v1` in `app.js`, so every route here
requires the bearer API key.

### `analysesRouter(db, config, spawnFn?) -> Router`
Builds `POST /analyses`, `GET /analyses/:id`, `GET /analyses`, and
`POST /analyses/:id/stage`.

`POST /analyses` validates the body (`parseAnalysisRequest`), then calls
`startAnalysis` with `triggerType` hardcoded to `"manual"` — this HTTP
endpoint can never be used to create a `nightly` row; those are created
in-process by `scheduler.js#runNightlyJob`, per
[design-profile-tuning.md §3.4](../design-profile-tuning.md). Responds `202
{id, status: "pending"}` on success, `400` on a validation failure, `409` if
`startAnalysis` throws `ConflictError`. `GET /analyses/:id` 404s on an
unknown id. `GET /analyses` supports `?trigger=manual|nightly` and
`?limit=` query params (backing FR7/FR9's history views), 400ing on an
invalid value for either.

`POST /analyses/:id/stage` 404s on an unknown id, `409`s if the run's
`status` isn't `done` (nothing to stage yet), `400`s on
`parseStageRequest` failure, otherwise calls `stageProfile` and — on
success — `markStaged`, responding
`200 {id, staged: true, switched, output}`. On a `StageError` (the CLI
itself failed), responds `502` with its message. This handler is `async`
(unlike the others here), so — same reasoning as `routes/profiles.js` —
every branch is caught explicitly rather than re-thrown, since Express 4
won't forward an async handler's rejection to error-handling middleware on
its own.

`spawnFn` is threaded through to both `startAnalysis` and `stageProfile`
purely for test injection — they spawn different binaries
(`nightscout-autotune` vs `oref0-upload-profile`), so a test's fake spawn
implementation branches on the command name.

### `parseAnalysisRequest(body) -> {ok, value | error}`
Pure validation function for the `POST /analyses` body: `days` must be a
positive integer, `uamAsBasal` a boolean (defaults `false` if omitted), the
optional tuning overrides type-checked, and `autosensMin` (if both are
given) must not exceed `autosensMax`. Note the request body uses the same
camelCase field names as `NewRunParams` in `db.js` (`profileName`,
`autosensMin`, …), not the snake_case shown in the design doc's illustrative
JSON example — kept consistent with the rest of the JS codebase rather than
matching that example literally.

### `parseStageRequest(body) -> {ok, value | error}`
Pure validation function for the `POST /analyses/:id/stage` body:
`profile` must be an object with a truthy `dia` and a non-empty
`basalprofile` array — a deliberately minimal check, but one worth doing
before ever spawning `oref0-upload-profile`, which has a real gap here:
given genuinely malformed JSON it logs "Could not parse input data" and
*returns without setting a non-zero exit code*, so a malformed profile
could otherwise look like a successful no-op stage instead of the failure
it actually is. `switch` defaults to `false`; `decisions` is accepted as
opaque audit data (FR7) and not validated beyond "was one provided."

### `serializeRun(row) -> object`
Converts a raw `analysis_runs` row into its HTTP JSON shape: the four
`*_json` TEXT columns (`current_profile_json`, `proposed_profile_json`,
`staged_profile_json`, `staging_decisions_json`) are parsed and returned
under their un-suffixed names (`current_profile`, …) as real JSON values,
not double-encoded strings. Every other column passes through unchanged.

## `src/app.js`

### `createApp(config, db, options?) -> Express`
Builds (but does not start) the full Express application: JSON body
parsing, `pino-http` request logging, the unauthenticated `/healthz`
route, and an `/v1/*` router gated by `requireApiKey(config.apiKey)` with
`analysesRouter` and `profilesRouter` mounted inside it. Kept separate from
`index.js`'s `listen()` call specifically so tests can construct an app
with an injected config/db and exercise it with real HTTP requests against
an ephemeral port, without needing a full process
start/`loadConfig()`/`openDb()` cycle. `options.spawnFn`/`options.fetchFn`,
if given, are threaded down to `analysesRouter`/`profilesRouter` —
test-only, production callers omit them.

## `src/index.js`

### `main()`
The process entrypoint: loads config (crashes loudly per
`loadConfig`'s contract if misconfigured), opens the database, builds the
app via `createApp`, registers the FR9 nightly scheduler via
`scheduleNightlyRun`, and starts listening on `config.port`. Not unit
tested directly (it's wiring, not logic) — its pieces (`loadConfig`,
`openDb`, `createApp`, `scheduleNightlyRun`) are each tested independently.

---

*Phase 1 (`jobRunner.js`, `routes/analyses.js`) is done: the job runner and
`POST`/`GET /v1/analyses` handlers, matching
[design-profile-tuning.md §9](../design-profile-tuning.md)'s "Microservice
core (FR2) ... POST/GET /v1/analyses only" scope. Phase 2
(`nightscoutClient.js`, `routes/profiles.js`) is also done: `GET
/v1/profiles`, added alongside the frontend read path since FR3's profile
dropdown needs it — a small deviation from the original "Phase 4 adds ...
GET /v1/profiles" note, made because building the frontend without it
would ship an FR3 that can't actually satisfy its own acceptance
criterion. A small follow-up after Phase 2 shipped
(`listProfileNames` → `listProfiles`) reworked that endpoint to return
each profile's DIA/basal/ISF/carb-ratio detail, not just names — the
frontend's profile dropdown grew a live preview of the selected profile
(design-profile-tuning.md §4.2 point 2), which needed more than a name
list. Phase 3 (`stageRunner.js`, `routes/analyses.js`'s `POST /:id/stage`)
is also done: staging wraps `oref0-upload-profile` alongside the frontend
staging UI it pairs with (`app/pages/2_Overzicht_Resultaat.py`,
`app/merge_profile.py`). Phase 4 (`scheduler.js`) is also done: the FR9
nightly trigger, registered from `index.js#main()` and gated by
`config.nightlyEnabled`/`NIGHTLY_ENABLED` — the config fields themselves
(`nightlyAutotuneDays`, `nightlyEnabled`) were actually added back in
Phase 1, ahead of the feature that reads them, so no `config.js` change was
needed this phase. `GET /v1/analyses?trigger=&limit=`, which Phase 4's
frontend pages (`3_Nachtelijke_Runs.py`, `4_Geschiedenis.py`) consume, was
likewise already built in Phase 3. Each addition gets its own section above
in the same PR that introduces it.*
