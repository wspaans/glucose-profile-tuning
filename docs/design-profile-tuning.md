# Design specification: oref0-autotune profile tuning

Status: **final — user reviewed**
Requirements: [requirements-profile-tuning.md](requirements-profile-tuning.md) (FR1–FR9, NFR1–NFR5)
Related: [design-reporting.md](design-reporting.md) (same conventions, separate app)

This is a design spec, not code. Implementation proceeds one phase at a
time, each shipped through its own CI/CD pipeline (§8).

**Implementation status (2026-07-31):** all five phases in §9's plan are
now built (scaffold through nightly scheduler + audit trail, i.e. every FR
in [requirements-profile-tuning.md](requirements-profile-tuning.md) except
whatever §10's still-open items below cover). Per-function detail lives in
[docs/reference/service.md](reference/service.md) and
[docs/reference/app.md](reference/app.md) — both kept current per-PR — not
duplicated here; this doc stays the design rationale, corrected in place
where implementation proved an original assumption wrong (see the inline
"Resolved"/"Bugfix" notes throughout).

## 1. FR1 recap — infra decision (already executed)

FR1 (boot + inspect LXC 102/107) is done; full findings are recorded directly
in [requirements-profile-tuning.md §4 FR1](requirements-profile-tuning.md).
Summary: **LXC 102 (`autotune`, 192.168.2.13)** already has a working, pinned
Docker image — `ghcr.io/houthacker/nightscout-autotune:latest` — that bundles
the *entire* oref0 npm toolkit, not just the autotune algorithm:

| Tool (already installed in the image) | Role in this design |
|---|---|
| `nightscout-autotune` (image's default CMD) | Fetches NS entries/treatments/profile, runs oref0-autotune, writes results to `$OPENAPS_WORKDIR` |
| `oref0-upload-profile profile.json NSURL secret [--preview] [--switch]` | Converts an oref0-format profile back to Nightscout's profile-store format **and** uploads it, optionally issuing a Profile Switch treatment |
| `convert-ns-profile` / `mm-format-ns-profile` | The NS-format ⇄ oref0-format conversion primitives, used internally by the two tools above |

This changes the shape of the whole feature for the better: **we do not need
to write any Nightscout-profile-format conversion code ourselves.** Both
directions (NS → oref0 for analysis, oref0 → NS for staging) are already
solved, tested, and previously proven against the user's real Nightscout
instance (bash history on LXC 102 shows a full run against
`https://zb-ns.duckdns.org` completing 9 months ago). This is exactly the
"had to manually parse parts of the profile" pain point called out in FR2 —
resolved by wrapping existing tools instead of reimplementing them.

LXC 107 is not used; it's a messier, native (non-Docker) install of the same
underlying toolkit with no functional advantage over 102. It stays stopped.

## 2. Architecture overview

Two new pieces, one existing piece untouched:

```
┌─────────────────────────────┐        ┌──────────────────────────────────┐
│ LXC 120 (glucose-app)        │        │ LXC 102 (autotune)                │
│                              │        │                                    │
│ ┌──────────────────────────┐ │  HTTPS │ ┌────────────────────────────────┐│
│ │ glucose-dashboard         │ │  Bearer│ │ autotune-service (new)         ││
│ │ (existing, untouched)     │ │  token │ │ Node/Express, image FROM       ││
│ └──────────────────────────┘ │◄───────┼─┤ ghcr.io/houthacker/            ││
│                              │        │ │ nightscout-autotune             ││
│ ┌──────────────────────────┐ │        │ │  - owns the NS write token      ││
│ │ autotune-app (new)        │─┼────────┼─▶  - owns the SQLite audit DB    ││
│ │ Streamlit, own auth gate  │ │        │ │  - runs analyses (spawn)       ││
│ └──────────────────────────┘ │        │ │  - runs oref0-upload-profile    ││
│                              │        │ │  - nightly scheduler (04:00)    ││
└──────────────────────────────┘        │ └────────────────────────────────┘│
                                          │            │                     │
                                          └────────────┼─────────────────────┘
                                                        │ HTTPS (existing NS
                                                        │ read/write token)
                                                        ▼
                                              Nightscout (zb-ns.duckdns.org)
```

Key property driving this split: **the frontend never talks to Nightscout
directly, and never holds a Nightscout credential.** It only holds a shared
bearer token to call `autotune-service`. All Nightscout I/O — reading
entries/treatments/profile for analysis, and writing the staged profile /
Profile Switch — happens on LXC 102, inside `autotune-service`, using the one
write-scoped NS token (NFR2). This keeps the dosing-adjacent credential in
exactly one place, matches architecture decision #3 in the requirements doc
(isolating write-capable code from the read-only dashboard), and means the
Streamlit app can be redeployed or rebuilt at any time without touching
secrets or state — it's a pure, stateless UI.

Repo layout: one new repo, **`glucose-profile-tuning`**, with two
subdirectories and their own Dockerfiles:
- `service/` — the Node microservice (deployed to LXC 102)
- `app/` — the Streamlit frontend (deployed to LXC 120, alongside
  `glucose-dashboard` as a second `docker-compose` service — that LXC has
  ~800MB RAM headroom today, plenty for a second, mostly-idle Streamlit UI)

One repo keeps this a single reviewable unit (matching how the user framed
FR1–FR9 as one feature); the two Dockerfiles/deploy targets keep the runtime
isolation NFR1 asks for.

## 3. `autotune-service` (LXC 102)

### 3.1 Why Node, not Python

The base image is Alpine + Node 24 with the entire oref0 toolkit already
installed as Node/shell scripts under `/usr/local/bin`. Adding Python +
FastAPI on top would mean two language runtimes doing the same job one
already does. Building the HTTP layer in Node (Express) lets it `spawn()`
`nightscout-autotune` and `oref0-upload-profile` as sibling processes in the
same container/filesystem — no Docker socket, no Docker-in-Docker. (Mounting
the host's `docker.sock` to let a container launch sibling containers was
considered and rejected — unnecessary privilege escalation for a homelab
service that already has direct in-image access to the tools it needs.)

### 3.2 Job model

A single SQLite table, `analysis_runs`:

| column | type | notes |
|---|---|---|
| `id` | TEXT (uuid) | PK |
| `trigger` | TEXT | `manual` \| `nightly` |
| `requested_at` / `started_at` / `finished_at` | TEXT (ISO 8601) | |
| `status` | TEXT | `pending` \| `running` \| `done` \| `failed` |
| `days`, `profile_name`, `autosens_min`, `autosens_max`, `insulin_type`, `min_5m_carb_impact`, `uam_as_basal` | job params as submitted | `profile_name` nullable — omitted means "NS's current default", per the tool's own documented behavior |
| `error_message` | TEXT, nullable | |
| `current_profile_json` / `proposed_profile_json` | TEXT (JSON), nullable until done | oref0 pump-profile shape (`basalprofile[]`, `isf`, `carbratio`, `dia`, `autosens_min/max`) — this is the *input* `profile.json` and *output* `newprofile.json` the tool already produces |
| `recommendations_log` | TEXT, nullable | verbatim `autotune_recommendations.log` — human-readable Pump/Autotune/Days-missing table, used for FR4's estimation detail |
| `staged_at` | TEXT, nullable | set once FR6 staging succeeds |
| `staged_profile_json` | TEXT (JSON), nullable | the final merged profile actually sent to NS |
| `switched` | INTEGER (bool), nullable | whether `--switch` was used |
| `staging_decisions_json` | TEXT (JSON), nullable | per-slot accept/reject/custom record, for FR7 audit trail |
| `staged_label` | TEXT, nullable | optional free-text note set alongside staging (Gitea issue #8), own record-keeping only — never sent to Nightscout |

Only one job may be `pending`/`running` at a time (LXC 102 is 1 core / 1GB —
not built for concurrency); a second trigger while one is in flight gets
`409 Conflict`.

Job execution: `POST /v1/analyses` inserts a `pending` row, immediately
returns `{id, status: "pending"}`, then asynchronously:
1. mark `running`, set `started_at`
2. `spawn("nightscout-autotune", [], {env: {...NS_HOST, AUTOTUNE_DAYS, UAM_AS_BASAL, NS_TOKEN (sha1'd), NS_PROFILE, AUTOSENS_MIN/MAX, INSULIN_TYPE, MIN_5MIN_CARBIMPACT, OPENAPS_WORKDIR: "/data/jobs/<id>"}})`
3. on exit code 0: read `profile.json`, `newprofile.*.json`, and
   `autotune_recommendations.log` out of the job's workdir, populate the row,
   mark `done`
4. on non-zero exit: capture stderr/stdout tail as `error_message`, mark
   `failed`

**Bugfix (2026-07-31), found via a real failed run, not fixtures:** any
`profile_name` containing a space (confirmed with `"OpenAPS Autosync"` —
`oref0-upload-profile`'s own hardcoded staging name, see §3.3, which
becomes trivially selectable again via `GET /v1/profiles` after a first
successful stage) made every subsequent analysis using that profile fail
with a cryptic `UNKNOWN_VALUE: Unknown value: Autosync` from
`command-line-args`. Root cause, verified against
`houthacker/nightscout-autotune@main`'s actual source: `/converter/bin/app.sh`
builds its internal `convert-ns-profile --profile $NS_PROFILE ...` call with
`$NS_PROFILE` **unquoted**, so the shell word-splits a space-containing
value into two argv tokens; `main.js`'s `command-line-args` definitions only
reserve one `defaultOption` slot (`ns-host`) for an unmatched token, so the
second word has nowhere to go and the parser throws. Not fixable from
`jobRunner.js`'s side (the bug is in the base image's own shell script, not
in how we build the child's env) — fixed instead with a one-line `sed`
patch to `/converter/bin/app.sh` in `service/Dockerfile`, applied as a
build step on top of `FROM ghcr.io/houthacker/nightscout-autotune:latest`,
with a `grep` immediately after that fails the build loudly if a future
base-image update reformats that line instead of silently reintroducing
the bug.

### 3.3 HTTP API

All endpoints (except `/healthz`) require `Authorization: Bearer
<AUTOTUNE_SERVICE_API_KEY>`.

- `POST /v1/analyses` — body `{days, profile_name?, autosens_min?, autosens_max?, insulin_type?, min_5m_carb_impact?, uam_as_basal, trigger: "manual"}` → `202 {id, status}` or `409` if one's already running.
- `GET /v1/analyses/{id}` — full row as JSON (shape above).
- `GET /v1/analyses?trigger=&limit=` — history list, newest first (backs FR7 and FR9's nightly-runs page).
- `POST /v1/analyses/{id}/stage` — body `{profile: <merged oref0-shape JSON>, switch: bool, decisions: [...]}` → runs `oref0-upload-profile <tmpfile> $NS_HOST <secret> [--switch]`, updates the row, returns `200` or `502` with the CLI's stderr on failure.
  **Resolved (verified against `openaps/oref0` v0.7.1's actual
  `bin/oref0-upload-profile.js` source, not assumed):**
  - The positional `api-secret` arg *does* accept a token interchangeably
    with a secret — the script hashes whatever it's given unless it's
    already exactly 40 chars (a sha1 hex digest) or prefixed `token=`, so
    passing the same sha1-hashed `NS_TOKEN`/`NS_API_SECRET` already used
    for `nightscout-autotune` works unchanged, via the same `api-secret`/
    `API-SECRET` header mechanism.
  - **The staged profile is always named `"OpenAPS Autosync"`** (hardcoded
    in oref0 itself), not `"Autotune YYYY-MM-DD"` as originally planned
    here — the tool fetches Nightscout's *currently active* profile
    document (`GET /api/v1/profile/current`), replaces (or adds, on the
    first stage) a sub-profile named exactly `OpenAPS Autosync` inside it,
    and re-uploads the whole document as a new dated Nightscout document
    (old one untouched, `_id` stripped so it becomes a new entry). History
    is still browsable by date via Nightscout's own document timestamps,
    just not by a distinctive per-run name. This is the standard
    OpenAPS/oref0 convention, not a bug — decided to accept it as-is
    (2026-07-31) rather than write our own `POST /api/v1/profile` call to
    get custom naming, which would reintroduce exactly the
    Nightscout-profile-format code Phase 0/1 deliberately avoided by
    reusing this tool. FR7's "reuse Nightscout's own profile history"
    plan (§4, requirements doc) still holds; just adjust any UI text that
    assumed a per-run distinctive name.
  - The tool also requires `bg_targets`/`target_low`/`target_high` data on
    the profile it's given (throws on some malformed input, though its own
    validation for this is weak) — `merge_profile()` must pass these
    through from the current profile unchanged, not just the FR5-editable
    basal/ISF/carb-ratio/DIA fields, since the user never reviews targets
    here.
  - **Resolved (2026-07-31, against a real completed analysis run, not
    fixtures):** `nightscout-autotune`'s output never sets
    `isfProfile.units`, confirming the risk above was real — without it,
    `oref0-upload-profile` would skip its own mg/dL↔mmol conversion and
    write the raw mg/dL/U value straight into this mmol-configured
    Nightscout, off by ~18x. Fixed in `app/merge_profile.py#merge_profile`,
    which always sets `isfProfile.units = "mg/dl"` on the profile handed to
    this endpoint, regardless of what the user edited — this is what makes
    `oref0-upload-profile`'s own conversion logic actually fire. See
    `docs/reference/app.md`'s `merge_profile` entry.
  - This same real run also surfaced an unrelated but more serious bug in
    `jobRunner.js#readResults` (it was reading the *recommendation* as
    `current_profile`, not the actual pump profile) — fixed separately
    (`fix-current-profile-source`, merged 2026-07-31, see
    `docs/reference/service.md`'s `runJob` entry) before this staging
    endpoint was built on top of it.
  - **Bugfix (2026-07-31), reported live by the user (Gitea issue #7)**:
    a stage that Nightscout actually *rejected* (401 Unauthorized, an
    under-scoped `NS_TOKEN`/`NS_API_SECRET`) was reported to the frontend as
    a success. Root cause, verified against the real source: the script's
    upload `request()` callback only `console.log`s the error/response body
    on a non-200 Nightscout response — it never calls `process.exit(1)` (or
    exits at all) on that path, so the process still exits 0. Fixed in
    `stageRunner.js#runUploadProcess`, which now checks the captured output
    for the CLI's own confirmation strings (`"Profile uploaded to
    Nightscout"` / `"Profiles match, no upload needed"`, plus `"Profile
    switch event sent to Nightscout"` when a switch was requested) and
    throws `StageError` if exit code 0 arrives without one — see
    `docs/reference/service.md`'s `stageProfile` entry.
    **If this recurs**: a 401 specifically (vs. some other failure) most
    likely means the configured token/secret on LXC 102 lacks
    `api:profile:create` — this is exactly what happened next (see §5,
    resolved 2026-08-01): a plain `careportal`-role token doesn't cover
    profile writes on real Nightscout, only `api:treatments:create`.
  - **Feature (2026-07-31, Gitea issue #8)**: users can attach an optional
    free-text label to a staging action ("so I can keep track of what I
    staged"), stored in a new `staged_label` column and shown on the
    Geschiedenis page. Deliberately scoped as **our own audit trail only**,
    not a rename of the Nightscout-side profile — the user was offered
    both options and chose this one. `oref0-upload-profile` has no CLI flag
    for a custom name (it hardcodes `"OpenAPS Autosync"`, see above), so
    the alternative would have meant writing and maintaining a Nightscout
    profile-document PATCH against real diabetes profile data ourselves —
    exactly the class of code this section already chose not to
    reimplement. See `docs/reference/service.md`'s `markStaged` entry and
    `docs/reference/app.md`'s page 2/4 entries.
  - **Bugfix (2026-08-06), reported live by the user (Gitea issue #12)**: a
    changed carb ratio was never actually written to Nightscout — the old
    value stayed, even though the write itself succeeded (no error). Root
    cause, verified against the real `oref0-upload-profile.js` source: it
    builds Nightscout's `carbratio` array from `profiledata.carb_ratios
    .schedule[].ratio`, and never reads the top-level `carb_ratio` scalar at
    all. `merge_profile()` only updated that scalar, so `carb_ratios
    .schedule` silently kept shipping `current`'s old ratio on every stage.
    Fixed in `app/merge_profile.py#merge_profile`, which now also
    overwrites `carb_ratios.schedule[].ratio` to match. Safe because
    `nightscout-autotune`'s `profile_converter.js#ns_to_oaps` always
    produces exactly one `schedule` entry (a single day-wide weighted
    average — there's no per-slot carb-ratio schedule in this profile shape
    to begin with), so keeping that one entry in sync with the scalar is
    sufficient. See `docs/reference/app.md`'s `merge_profile` entry.
  - **Bugfix (2026-08-06), reported live by the user (Gitea issue #14)**:
    the ISF table/grid on "Overzicht resultaat" showed 3 decimal places of
    mg/dL/U precision, which isn't meaningful — `oref0-upload-profile`
    itself rounds to at most 1 decimal on the actual write (see §5's ISF
    notes). Display-only fix: `_render_schedule`/`_render_decision_grid`
    now accept a `decimals` parameter, ISF passes `decimals=1`; the
    underlying float values used for staging are unchanged. See
    `docs/reference/app.md`'s page 2 entry.
- `GET /v1/profiles` — thin passthrough listing NS profile-store names, so the frontend can offer a dropdown instead of a free-text field for FR3's "select a current profile."
- `GET /healthz` — liveness, no auth required (used by the frontend's connectivity check and Docker's own healthcheck).

### 3.4 Nightly scheduler (FR9)

`node-cron` inside the same process, firing daily at 04:00 (container
timezone set to `Europe/Amsterdam`). Calls the same code path as
`POST /v1/analyses` with `trigger: "nightly"`, `profile_name` omitted (always
tunes from whatever is currently active — correct behavior for an unattended
run), and `days` from `NIGHTLY_AUTOTUNE_DAYS` (env var, default **7** — a
reasonable middle ground between enough data for stable estimates and not
diluting recent pattern changes; the doc's own wording — "whatever gives
usually the most accurate results" — doesn't have one universally-correct
answer, so this is exposed as a tunable env var rather than a hardcoded
guess, and the user can adjust it after watching a few nights of real
output). No result is ever auto-staged; a nightly run populates a `done`/
`failed` row exactly like a manual one, staging is always a separate FR6
action.

### 3.5 Logging (NFR "production grade")

Structured JSON lines to stdout via `pino`, one line per job lifecycle event
(`job.started`, `job.finished`, `job.failed` with `id`/`duration_ms`), `WARN`
for FR8 large-jump flags, `ERROR` for NS/upload failures — **never** logging
the raw token/secret. Captured by Docker's `json-file` driver with
`max-size`/`max-file` set in `docker-compose.yml` (no external log
aggregator exists in the homelab today per inspection of the `monitoring`
LXC, so this is deliberately self-contained rather than assuming a
Loki/Elastic-style sink that isn't there).

## 4. `autotune-app` (LXC 120, Streamlit)

### 4.1 Framework decision (NFR5)

**Streamlit**, not Shiny for Python. Reasons: every functional requirement
here (form inputs, polling with a spinner, a comparison table, an editable
grid, history lists) is already something `glucose-dashboard` does or
Streamlit does natively — `st.data_editor` with
`column_config.NumberColumn(step=0.01)` directly implements FR5's "editable
numeric fields, 0.01 steps" requirement without extra code. Shiny's reactive
model would add a second UI paradigm for the user to maintain with no
functional gain here. The password-gate (`auth.py`), theming, and
`AppTest`-based testing conventions from `glucose-dashboard` carry over
directly (copied into this new repo, not imported cross-repo, per NFR1's
isolation).

### 4.2 Pages

1. **`app.py`** — landing page, `require_auth()`, reads
   `AUTOTUNE_SERVICE_URL` + `AUTOTUNE_SERVICE_API_KEY` from env, shows a
   connectivity check against `GET /healthz`.
2. **`pages/1_Nieuwe_Analyse.py`** (FR3) — form: days, starting profile
   (dropdown from `GET /v1/profiles`), the values from the chosen profile should be shown below the dropdonw, an expander for advanced overrides
   (autosens min/max, insulin type, min 5-min carb impact). Submits
   `POST /v1/analyses`, then polls `GET /v1/analyses/{id}` (via
   `st.spinner` + a rerun loop) until `done`/`failed`; a clear NS-connection
   error surfaces the service's `error_message` verbatim (FR3 acceptance:
   fail loud, don't hang).
3. **`pages/2_Overzicht_Resultaat.py`** (FR4 + FR5 + FR6 + FR8) — given a job
   id: `autosens_min`/`max` bounds shown as a caption (FR8), summary metrics
   (ISF/CR pump vs. autotune), a raw `autotune_recommendations.log` expander
   for the underlying estimation detail, then four `st.data_editor` grids
   (basal, ISF — both per time-slot; carb ratio, DIA — both single-value,
   see FR4/§4.3's note on why carb ratio isn't a per-hour schedule) with
   columns *time-slot*, *huidig*, *voorstel*, *grote sprong* (FR8 flag),
   *bron* (select: Huidig/Voorstel/Aangepast), *definitieve waarde*
   (editable number, step 0.01).
   **Built differently than described above, discovered during
   implementation (2026-07-31):** `st.data_editor`'s `column_config`
   `disabled` is always column-wide, never per-row, so "definitieve waarde,
   disabled unless bron = custom" isn't actually buildable in Streamlit.
   Built instead as a sync mechanism (`_sync_grid_state`, see
   `docs/reference/app.md`'s page 2 entry): choosing "Huidig"/"Voorstel" in
   *bron* forces *waarde* to follow; typing directly into *waarde* instead
   promotes *bron* to "Aangepast". Same functional result (reject/accept/
   fine-tune), different mechanism — verified against a standalone AppTest
   probe before being written into the page. Rows whose *decided* value
   (not the raw proposal — so a rejected row is never flagged, but a wild
   custom edit is) differs from current by more than a configurable
   threshold (basal: 20% relative or 0.1 U/hr absolute, whichever is
   smaller magnitude; other fields: 20% relative only, since the doc's
   "0.1 U/hr" is basal-specific and there's no equivalent stated for
   ISF/CR/DIA) are flagged *grote sprong* (FR8). A "Stage to Nightscout"
   section requires an explicit confirmation checkbox before
   `POST /v1/analyses/{id}/stage` fires (FR8: no silent staging), with a
   separate "ook direct activeren (Profile Switch)" checkbox controlling
   `switch`. Grid state resets per job id, so switching to a different
   analysis doesn't inherit stale decisions.
4. **`pages/3_Nachtelijke_Runs.py`** (FR9) — `GET /v1/analyses?trigger=nightly`,
   latest first; failed rows show `error_message` inline; clicking a row
   opens it in the same view as page 2.
5. **`pages/4_Geschiedenis.py`** (FR7) — full audit list (manual + nightly),
   filterable by status/trigger, showing staged/switched state — this *is*
   the audit trail; no separate mechanism needed since every run (and every
   staging decision) is already a row in `autotune-service`'s database.

### 4.3 Merge logic (the one piece of real business logic on this side)

`merge_profile(current, proposed, decisions) -> final_profile` — a pure
function (`app/merge_profile.py`), unit-tested exactly like `reporting.py`'s
style in `glucose-dashboard`: for each slot, `decisions[slot]["source"]` is
`"current"`/`"suggested"`/`"custom"` (+ `"value"`, the decided number);
rejecting a slot must leave `current`'s value byte-for-byte in
`final_profile` (FR5 acceptance criterion) — confirmed with an
AppTest-level end-to-end check, not just the pure-function unit tests, that
a rejected slot really does survive all the way through to the payload
`service_client.stage_analysis()` sends. This function, plus the
large-jump-flagging function (`is_large_jump`), are the only two pieces of
logic in this app worth unit tests beyond `AppTest` page smoke tests.

`merge_profile` also always sets `isfProfile.units = "mg/dl"` on its
output, regardless of `decisions` — not part of the original design, added
once real analysis output showed `current`/`settings/profile.json` never
sets this field, which would otherwise make `oref0-upload-profile` skip
its own mg/dL↔mmol conversion (see §3.3's resolved ISF-units item).
`carb_ratio` and `dia` are merged as single values
(`profile_compare.py#compare_scalar`), not per-slot schedules — see §3.3's
note on why `carb_ratio` in particular can't be a per-hour comparison.

## 5. Nightscout token (NFR2)

A new Subject/Access Token created in Nightscout's Admin Tools, distinct from
`glucose-dashboard`'s existing read-only token. Only `autotune-service`'s
environment ever holds this token; it is never sent to or stored in the
browser/frontend.

**Resolved (2026-08-01), against the real Nightscout instance, not
assumed**: the original plan here (role: `careportal`) turned out wrong.
The user hit a live 401 staging a profile (Gitea issue #7) with a
`careportal`-role token, confirmed against real
`nightscout/cgm-remote-monitor` source
(`lib/authorization/storage.js#defaultRoles`):

```js
{ name: 'careportal', permissions: [ 'api:treatments:create' ] }
```

`careportal`'s default permission set is **treatments-only** — it was
never meant to cover profile writes. `POST /api/v1/profile` requires the
separate `api:profile:create` permission (`lib/api/profile/index.js`; the
whole profile router additionally gates on `api:profile:read`), which no
built-in role except `admin` (`permissions: ['*']`) includes by default.
The user confirmed an `admin`-role token *does* stage successfully — but
`admin` grants unrestricted instance control, exactly the blast radius
this section originally chose to avoid, so it's not the recommended fix.

**Actual guidance**: create a custom Nightscout role (e.g.
`autotune-profile-writer`, via Admin Tools → Roles) with exactly:

- `api:profile:read`
- `api:profile:create`
- `api:treatments:create` (keeps `--switch`'s Profile Switch event
  working, same permission `careportal` already provided)

and assign it to `autotune-service`'s token instead of `careportal`. No
code changes were needed for this — `oref0-upload-profile`'s auth-header
construction was already correct (confirmed by re-reading its source
during the same investigation); this was purely a Nightscout-side
permission gap.

## 6. Data requirements — resolved vs. the original doc

The original requirements doc's §6 assumed `nightscout_client.py`-style
`GET`/`POST /api/v1/profile.json` functions would need to be written. With
the LXC 102 findings, that's no longer true for the write direction
(`oref0-upload-profile` already does it) or the analysis-time read direction
(`nightscout-autotune` already does it). The frontend's only remaining NS-ish
need is the profile-name dropdown, served via `autotune-service`'s
`GET /v1/profiles` passthrough — so **no Nightscout client code is written in
Python at all** for this feature. All NS-format handling stays inside the
existing, already-proven Node/oref0 tooling.

## 7. Testing strategy (NFR3)

- **`service/`**: unit tests mock `child_process.spawn` and the filesystem —
  never invoke the real `nightscout-autotune`/`oref0-upload-profile` binaries
  or a real Nightscout in CI. Cover: job state transitions, the
  pending/running 409 guard, SQLite persistence (temp-file DB per test),
  route handlers, and the large-jump/merge-adjacent logic that lives here
  (none currently — kept in the frontend, see §4.3).
- **`app/`**: `merge_profile`/large-jump pure-function unit tests; `AppTest`
  page tests mocking `requests` against `autotune-service` (same
  `FakeResponse`/`monkeypatch` pattern as `glucose-dashboard`'s suite);
  `auth.py` tests copied from the existing suite.
- **UAT** (post-implementation, against the real LXC 102 service and the
  user's real Nightscout): trigger a manual analysis → review the
  comparison/flagged-jump view → reject a slot and confirm it stays at the
  current value → accept + custom-edit others → stage without switch →
  manually confirm in Nightscout the new profile appears correctly and the
  previously active one is untouched → separately test staging *with*
  switch → confirm a nightly run appears on the nightly page the next
  morning, including a deliberately-forced-failure case showing a clear
  reason.

## 8. CI/CD (NFR1, NFR4)

New Gitea repo `glucose-profile-tuning`, pipeline modeled on
`glucose-dashboard/.gitea/workflows/pipeline.yml` with two differences:
- **Two build targets**: `service/Dockerfile` (deploy → LXC 102) and
  `app/Dockerfile` (deploy → LXC 120, second compose service alongside
  `glucose-dashboard`), each independently Trivy-scanned and pushed to
  `gitea.zb-kw.duckdns.org`.
- **`pull_request` trigger added to the test/lint job** (NFR4) — unlike
  `glucose-dashboard`'s current `push`-only pipeline, this one can end in a
  write to a real medical-data store, so tests must gate merge, not just run
  after the fact.

New secrets/variables to provision (mirroring the existing dashboard's
setup): SSH deploy credentials for both target hosts, the new NS token
(custom `autotune-profile-writer` role — see §5, not `careportal`), and a
freshly generated `AUTOTUNE_SERVICE_API_KEY` shared between the two new
containers.

## 9. Implementation phasing

Same incremental, ship-behind-CI approach used for the reporting feature —
each phase is a separate PR, merged only once green:

1. **Scaffold** — both Dockerfiles building, empty pipeline green end-to-end
   (test → Trivy → deploy to both LXCs), before any real feature — this
   phase alone would have caught the hostname/secret/token issues the
   reporting feature's deployment hit, ahead of time.
2. **Microservice core** (FR2) — SQLite schema, job runner wrapping
   `nightscout-autotune`, `POST`/`GET /v1/analyses` only, unit-tested with
   mocked `spawn`. No frontend yet — verified via `curl` against the real
   LXC 102 (matches FR2's own acceptance criterion).
3. **Frontend read path** (FR3 + FR4) — pages 1 + 2 up to the comparison
   view, no staging yet.
4. **Staging** (FR5 + FR6 + FR8) — `st.data_editor` merge grid, `/stage`
   endpoint, confirmation gating, large-jump flags.
5. **Nightly + audit** (FR9 + FR7) — scheduler, nightly-runs page, history
   page.

## 10. Open items carried into implementation (not blocking doc approval)

- **Resolved (§3.3)**: verified `oref0-upload-profile`'s secret-vs-token
  argument behavior against real source.
- **Resolved (§5, 2026-08-01)**: verified `careportal` does *not* permit
  profile writes on this Nightscout version — needs a custom role with
  `api:profile:read`/`api:profile:create` instead.
- Confirm the default `NIGHTLY_AUTOTUNE_DAYS=7` after watching real output
  for a week or two; it's a tunable, not a fixed clinical constant (§3.4).
- **Resolved during Phase 0**: the base image
  (`ghcr.io/houthacker/nightscout-autotune:latest`) carries HIGH/CRITICAL
  Trivy findings of its own (98 as of the 2026-07-28 review: 27 Alpine OS
  packages, 71 in its bundled Node toolkit; two more, CVE-2026-69192 and
  CVE-2026-69152, followed on 2026-08-06) — none from our own added code,
  and the image publishes no other tag to move to. Documented and scoped
  out via `service/.trivyignore` (dated, with rationale per finding as needed)
  rather than blocking the pipeline indefinitely or risking FR1's validated
  toolkit behavior by bumping its pinned dependencies ourselves. Re-review
  whenever the upstream image changes.
