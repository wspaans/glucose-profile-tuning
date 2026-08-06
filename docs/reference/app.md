# Function reference — `app/` (autotune-app, Streamlit)

Living document, same convention as
[reference/service.md](service.md): updated in the same PR as any function
addition/change, kept in sync with the docstrings in the source rather than
duplicating "why" (that's in
[design-profile-tuning.md](../design-profile-tuning.md)).

## `auth.py`

Copied (not imported — see NFR1 isolation) from `glucose-dashboard`'s
`auth.py`, with its own env var so the two apps' passwords are independent
even though they'll run as sibling containers on the same LXC.

### `require_auth() -> None`
Page-level gate: returns immediately if `st.session_state["authenticated"]`
is already `True`; otherwise renders a password field and calls
`st.stop()` to halt the rest of the page's script from running. On a
correct password, sets the session flag and calls `st.rerun()` so the page
re-executes in its authenticated state. Must be the first statement in
every page file, since Streamlit re-runs each page as an independent
script on every interaction.

### `verify_password(password, expected_hash) -> bool`
Pure comparison: `sha256(password).hexdigest() == expected_hash`. Returns
`False` (never raises) if `expected_hash` is empty — an unconfigured
password hash must fail closed, not open.

## `service_client.py`

The only module in this app that knows how to reach `autotune-service`.
Every function raises `AutotuneServiceError` for configuration problems
(missing env vars) rather than letting a raw `requests` exception or a
`KeyError` surface to a page.

### `_base_url() -> str`
Reads `AUTOTUNE_SERVICE_URL`, strips a trailing slash, raises
`AutotuneServiceError` if unset. Private — pages never call this directly,
only the public functions in this module do.

### `_headers() -> dict[str, str]`
Reads `AUTOTUNE_SERVICE_API_KEY` and builds the `{"Authorization": "Bearer
<key>"}` header dict, raising `AutotuneServiceError` if unset.

### `check_health() -> bool`
Calls `GET /healthz` (no auth header needed for that endpoint) and returns
`True` only on HTTP 200 with `{"status": "ok"}`. Network failures
(`requests.RequestException`) are treated as "not healthy" (`False`), not
re-raised — an unreachable service is an expected, displayable state for a
health check, not an exceptional one. Still raises `AutotuneServiceError`
if `AUTOTUNE_SERVICE_URL` itself isn't configured, since that's a
configuration bug rather than a runtime connectivity state.

### `list_profiles() -> list[dict]`
Calls `GET /v1/profiles`, for FR3's profile-select dropdown **and** its
live details preview. Returns profiles alphabetically sorted by name
(`[]` if Nightscout has none), each a dict with `name`, `dia`, `units`,
and `basal`/`sens`/`carbratio` (lists of `{time, value}`) — Nightscout's
own native profile shape, passed through as-is from
`service/src/nightscoutClient.js#listProfiles`; **not** the oref0-converted
shape `profile_compare.py` works with.

### `start_analysis(days, *, profile_name=None, autosens_min=None, autosens_max=None, insulin_type=None, min_5m_carb_impact=None, uam_as_basal=False) -> str`
Calls `POST /v1/analyses` and returns the new run's id. Request body keys
are **camelCase** (`profileName`, `autosensMin`, …) — matching what
`service/src/routes/analyses.js#parseAnalysisRequest` actually expects,
not the snake_case in the design doc's illustrative example (see that
file's own docstring for why). Optional args that are left `None` are
omitted from the body entirely rather than sent as `null` — the server
would reject a wrong-typed `null` for an optional field it doesn't
recognize as "absent." Raises `AutotuneServiceError` with a specific
message on a `409` (an analysis is already running) as well as on any
other non-`202` response or network failure.

### `get_analysis(job_id) -> dict`
Calls `GET /v1/analyses/{id}`. Returns the response body as-is: **snake_case**
keys (`current_profile`, `proposed_profile`, `staged_profile`,
`staging_decisions`, plus the raw `analysis_runs` column names) — this
asymmetry with `start_analysis`'s camelCase request already exists in the
service's own API (see `service/src/routes/analyses.js#serializeRun`), not
something invented on this side. Raises `AutotuneServiceError` on a `404`
(unknown id) or any other non-`200` response or network failure.

### `stage_analysis(job_id, profile, *, switch=False, decisions=None, label=None) -> dict`
Calls `POST /v1/analyses/{id}/stage` (FR6). Uses a longer timeout (60s)
than the other calls — `oref0-upload-profile` itself makes a couple of
Nightscout round-trips server-side, unlike `POST /v1/analyses` which just
inserts a database row and returns immediately. Returns
`{"id", "staged", "switched", "label", "output"}` — `output` is the CLI's
own stdout/stderr tail (e.g. "Profile uploaded to Nightscout" or "Profiles
match, no upload needed"), shown to the user as confirmation of what
actually happened. `label` (Gitea issue #8) is an optional free-text note,
stored only in `autotune-service`'s own database (`staged_label`) for the
Geschiedenis page — it never reaches Nightscout, which always names the
staged profile "OpenAPS Autosync" regardless of what's passed here (see
design-profile-tuning.md §3.3). Raises `AutotuneServiceError` with a
specific message on a `409` (the run isn't `done` yet), or on a
`400`/`502`/network failure.

### `list_analyses(*, trigger=None, limit=None) -> list[dict]`
Calls `GET /v1/analyses?trigger=&limit=`, backing both FR9's nightly-runs
page (`trigger="nightly"`) and FR7's full history page (no filter, higher
limit) — both read the same `analysis_runs` table through this one
function. `trigger`/`limit` are omitted from the query params entirely
when `None`, rather than sent as literal `"None"` strings. Each element has
the same shape as `get_analysis()`'s single run (snake_case keys,
`staged_at`/`switched`/`staging_decisions` included), newest-first
(service-side sorted). Raises `AutotuneServiceError` on a non-`200`
response (e.g. `400` for an invalid `trigger` value) or network failure.

## `profile_compare.py`

Pure comparison functions backing FR4's "every changed value is visually
distinguishable" requirement — no Streamlit imports, so they're tested
directly (`tests/test_profile_compare.py`) without needing a page harness.
The oref0 profile shape these functions read was verified against a real,
completed analysis run on LXC 102 (2026-07-31), not just a generic fixture
— that pass caught two real bugs (see `compare_carb_ratio` and
`service/src/jobRunner.js#runJob`'s reference entry) a fixture-only pass
had missed.

### `compare_schedule(current_entries, proposed_entries, value_key) -> list[dict]`
Aligns two lists of schedule entries (e.g. `basalprofile`) by time-of-day
into rows of `{time, current, proposed, changed}`. Takes the **union** of
every time slot appearing in either side (not just the current profile's
slots), so a slot only autotune proposes — or only the current profile
has — still shows up, correctly flagged `changed`, instead of silently
being dropped from the comparison.

### `compare_scalar(current, proposed, key) -> dict`
Single-value equivalent of `compare_schedule`, for profile fields that
aren't a time schedule at all: `{current, proposed, changed}`.

### `compare_basal(current, proposed) -> list[dict]`
`compare_schedule` over `basalprofile[].rate` (U/hr).

### `compare_isf(current, proposed) -> list[dict]`
`compare_schedule` over `isfProfile.sensitivities[].sensitivity`. Unit:
confirmed against a real analysis (2026-07-31) that this value is **not**
converted to the profile's own `out_units` (e.g. mmol) —
`autotune_recommendations.log` always labels this `[mg/dL/U]`, and the raw
numbers in `isfProfile.sensitivities` (both current and proposed) matched
that log exactly. Render `"mg/dL/U"` as the unit, not
`profile.get("out_units")` — that field describes the Nightscout instance's
own settings, not the scale of this number. (Previously documented as an
open uncertainty; resolved now that real output has been inspected.)

### `compare_carb_ratio(current, proposed) -> dict`
Single-value comparison (`compare_scalar` over the top-level `carb_ratio`
key) — **not** `compare_schedule` over `carb_ratios.schedule[].ratio` as
originally implemented. Bugfix (2026-07-31): a real analysis run showed
that autotune only ever adjusts one overall carb ratio, updating the
top-level `carb_ratio` field — the nested `carb_ratios.schedule[].ratio`
field is left at the *current* value even in the proposed profile, so
comparing on that nested field always showed "unchanged" regardless of
what autotune actually recommended.

### `compare_dia(current, proposed) -> dict`
`compare_scalar` over `dia` (DIA has no time schedule).

## `merge_profile.py`

Merge and safety logic backing FR5 (selective accept/reject/adjust) and
FR8 (large-jump flagging, ISF-unit safety). Pure functions, same testing
philosophy as `profile_compare.py`.

### `merge_profile(current, _proposed, decisions) -> dict`
Builds the final profile to stage. Starts from a **deep copy of
`current`** (never mutates it) and overwrites only
`basalprofile`/`isfProfile.sensitivities`/`carb_ratio`/`dia` per
`decisions`; every other field (`bg_targets`, `autosens_min`/`max`,
`timezone`, …) passes through from `current` unchanged, since the UI never
lets the user touch them but `oref0-upload-profile` requires them present.
`decisions` shape: `{"basalprofile": {time: {"source", "value"}},
"isfProfile": {time: {...}}, "carb_ratio": {"source", "value"}, "dia":
{"source", "value"}}` — a missing key/time-slot means "unchanged," which
is FR5's rejection acceptance criterion (current's value survives
byte-for-byte). `_proposed` is unused (`decisions` already carries the
actual values the UI resolved) but kept in the signature — `_`-prefixed
per this project's convention for intentionally-unused parameters (matches
`_req` in the JS routes) — to match
[design-profile-tuning.md §4.3](../design-profile-tuning.md)'s
`merge_profile(current, proposed, decisions)` and stay symmetric with
`profile_compare.py`'s `compare_*(current, proposed)` functions.

Always sets `isfProfile.units = ISF_UNIT_FOR_UPLOAD` ("mg/dl") regardless
of `decisions` — a safety fix, not a pass-through. Confirmed against a
real analysis (2026-07-31, see `compare_isf`'s reference entry) that
`current`/`settings/profile.json` never sets this field; without it,
`oref0-upload-profile` skips its own mg/dL↔mmol conversion and would write
the raw mg/dL/U-scale ISF value straight into a mmol-configured Nightscout,
unconverted (~18x off). Setting an explicit, non-"mmol" unit string here
is what makes that conversion actually fire.

Also keeps `carb_ratios.schedule[].ratio` in sync with the merged
`carb_ratio` scalar (bugfix, Gitea #12, 2026-08-06). Confirmed against the
real `oref0-upload-profile.js` source: it builds Nightscout's `carbratio`
array from `profiledata.carb_ratios.schedule[]` and never reads the
top-level `carb_ratio` field at all — a merge that only updated the scalar
silently uploaded the *old* ratio every time. `profile_converter.js`'s
`ns_to_oaps` always produces exactly one `schedule` entry (a single
day-wide weighted average — see its own source comment), so overwriting
that one entry's `ratio` is sufficient; no per-slot carb-ratio schedule
exists in this profile shape to lose.

### `is_large_jump(current_value, proposed_value, *, relative_threshold=0.20, absolute_threshold=None) -> bool`
FR8's "unusually large jump" check. Per
[design-profile-tuning.md §4.2](../design-profile-tuning.md): "20%
relative or 0.1 U/hr absolute, whichever is smaller magnitude" — the
*stricter* (smaller) of the two effective thresholds wins, which matters
most for small current values (a small absolute change is a big relative
one). That "0.1 U/hr" is explicitly basal-specific in the spec; ISF/carb
ratio/DIA have no stated absolute threshold, so callers for those fields
leave `absolute_threshold=None` (relative-only) rather than reusing a
basal-shaped number that isn't meaningful in their units. Returns `False`
if either value is `None` (a slot that only exists on one side has no
meaningful "how big is the jump").

## `app.py`

### Module-level script (Streamlit entrypoint, no importable functions)
Sets page config, calls `require_auth()`, renders the title/caption, and
shows a connected/not-connected banner driven by `check_health()`. This is
the landing page shown before any pages/*.py page is selected.

## `pages/1_Nieuwe_Analyse.py` (FR3)

Module-level script, no importable functions — smoke-tested via
`streamlit.testing.v1.AppTest` in `tests/test_page_nieuwe_analyse.py`
(mocking `service_client`) rather than left untested like
`glucose-dashboard`'s pages, since this one has real per-status branching
worth verifying actually renders (see that test file's docstring).

Profile dropdown (`list_profiles()`) + its live preview
(`_render_profile_preview`) are rendered **outside** `st.form` — a form
only reruns on submit, so a selectbox inside one can't drive a live
preview of the selection (matches `developing-with-streamlit`'s guidance
against forms for "inputs that depend on each other"). Selecting a
profile immediately shows three small tables (basal/ISF/carb-ratio,
`{time, value}`) plus a DIA/units caption, sourced straight from
`list_profiles()`'s response — no extra network round-trip on selection
change, since all profiles' details were already fetched once up front.

The rest of the form (days, UAM checkbox, an expander with
autosens/insulin-type/carb-impact overrides) stays inside `st.form` as
before — on submit, `start_analysis(...)` and store the returned id in
`st.session_state["current_job_id"]` → `st.rerun()`. Once a job id is set,
re-fetches it on every full rerun and branches on `status`:
`pending`/`running` mounts `_poll()`, an `@st.fragment(run_every="5s")`
that re-fetches on its own timer and shows a spinner-equivalent info
message, calling bare `st.rerun()` (full-app scope) once the status turns
terminal so the outer script's branch takes over instead of the fragment
re-mounting. `done` shows a "Bekijk resultaat" button
(`st.switch_page("pages/2_Overzicht_Resultaat.py")`) and a reset button.
`failed` shows `job["error_message"]` verbatim (FR3's "fail loud, don't
hang" acceptance criterion) with a retry button. A profile-fetch failure
degrades gracefully (error shown, form still usable with the default
profile) rather than blocking the page — the hard failure surface for bad
Nightscout credentials is the actual analysis start, not the dropdown.

## `pages/2_Overzicht_Resultaat.py` (FR4)

Module-level script, no importable functions — smoke-tested the same way
as page 1, in `tests/test_page_overzicht_resultaat.py`.

Reads `st.session_state["current_job_id"]` (set by page 1); shows an info
message and stops if unset or if the run isn't `done` yet. Otherwise shows
`current_profile`'s `autosens_min`/`autosens_max` as a caption (FR8:
"surface oref0-autotune's own safety rails," skipped if either is absent)
and renders, via the shared `_render_scalar`/`_render_schedule` helpers:
two single-value comparisons as `st.metric`
pairs (DIA via `compare_dia`, carb ratio via `compare_carb_ratio` — both
scalar, not a time schedule, see that function's reference entry above),
then one `st.dataframe` per actual schedule (`compare_basal`/`compare_isf`)
with columns time/current/proposed/`changed` — the `changed` boolean
column renders as Streamlit's default read-only checkbox glyph, satisfying
FR4's "visually distinguishable" requirement without a `pandas.Styler`
(column_config is enough; Styler is reserved for cases that need actual
color, per the project's Streamlit conventions) — then the raw
`autotune_recommendations.log` in an expander, exactly as
`design-profile-tuning.md` §4.2 specifies (not parsed/joined per-row; the
log's real format was confirmed via a real analysis run, but joining it
against specific rows is deferred, not attempted here). ISF's unit is
hardcoded `"mg/dL/U"`, not read from the profile — see `compare_isf`'s
reference entry above for why.

**ISF display precision (bugfix, Gitea #14, 2026-08-06)**: `_render_schedule`
and `_render_decision_grid` both gained an optional `decimals` parameter
(default `3`, unchanged for basal) so the ISF table/grid can pass
`decimals=1` — 3-decimal mg/dL/U precision read as noise to the user, and
`oref0-upload-profile` rounds to at most 1 decimal on the actual write
anyway (see `merge_profile`'s `ISF_UNIT_FOR_UPLOAD` entry), so showing more
here was misleadingly precise. Display-only change — the underlying float
values passed to `merge_profile`/staging are untouched.

### Staging section (FR5, FR6, FR8)

Below the read-only comparison, the rest of the page is four editable
`st.data_editor` grids (basal, ISF, carb ratio, DIA — the latter two
single-row) plus a confirmation gate and a stage button.

**Bron/Waarde sync (`_sync_grid_state`)**: the design doc originally
specified a "Bron" (source: current/suggested/custom) selectbox column
plus a "Definitieve waarde" number column that's "disabled unless bron ==
custom." That's not buildable as described — `st.column_config`'s
`disabled` is always column-wide, never per-row — so this page uses a
different mechanism that gives the same functional result: `st.data_editor`
is called with a `key`, and *before* each render, `_sync_grid_state` reads
that key's `edited_rows` from the previous run and reconciles two edit
shapes:
- **Bron changed** → `waarde` is force-set to follow it (`current`'s or
  `proposed`'s value).
- **Waarde edited directly** (no `bron` change in the same delta) → `bron`
  is promoted to `"Aangepast"`, and the typed value is kept.

Grid state lives in `st.session_state[f"stage_{field}_{job_id}"]` (keyed by
job id, so switching to a different analysis doesn't inherit stale
decisions) — a *different* key from the `st.data_editor`'s own `key`
(`..._editor`), deliberately avoiding the "double-input anti-pattern"
(assigning a widget's return value back onto the same key used as its
input, which silently drops edits on every other interaction). This
sync mechanism was verified against a standalone AppTest probe *before*
being written into this page, simulating both edit shapes by writing
directly into `st.session_state[editor_key]` in the same `{"edited_rows":
{...}}` shape Streamlit itself uses.

**Rows default to accepting the proposal** (`_initial_rows`: `bron =
"Voorstel"`, i.e. autotune's suggestion, wherever one exists) rather than
requiring the user to opt into every one of 24+ basal slots individually —
review-and-reject is the intended flow, not approve-everything-by-hand.
A slot that only exists on the current side (no proposal) starts at
`"Huidig"` instead, since there's nothing to accept.

**`large_jump` (FR8)** is computed per row via `is_large_jump(row["current"],
row["waarde"], ...)` — against the *actually decided* value, not the raw
proposal, so a rejected row (`waarde == current`) is never flagged, and a
wild custom-typed number is, even if it happens to be close to the
proposal. Rendered as a disabled `CheckboxColumn`, same reasoning as the
read-only `changed` column above (no per-row background color available).
Basal passes `absolute_threshold=0.1`; the other three fields don't (see
`is_large_jump`'s reference entry). A summary `st.warning` appears above
the confirmation section if any row across all four grids is flagged.

**Confirmation gating (FR8)**: the "Stage naar Nightscout" button has
`disabled=not confirmed`, where `confirmed` is a required checkbox — no
path to staging without it. A second, independent checkbox controls
`switch` (whether to also issue a Profile Switch treatment). An optional
`st.text_input` ("Label voor deze staging") above the checkboxes lets the
user attach a free-text note (Gitea issue #8) — sent as `label=label or
None` so an empty input collapses to `None` rather than `""`; purely for
the Geschiedenis page's own record-keeping, it has no effect on
Nightscout, which always names the staged profile "OpenAPS Autosync"
regardless (§3.3). On click: each grid's current rows are converted to a
`decisions` dict (`_rows_to_decisions` for the schedules, `_scalar_decision`
for the two single-row grids — mapping the Dutch UI labels
`Huidig`/`Voorstel`/`Aangepast` to the neutral `current`/`suggested`/
`custom` vocabulary design-profile-tuning.md §4.3 uses), passed to
`merge_profile.merge_profile()`, and the result staged via
`service_client.stage_analysis()`. A `staged_at` already set on the run
shows an info banner (re-staging is allowed, e.g. to adjust decisions
after seeing a first result — the service doesn't forbid it — but the
banner gives context).

Smoke- and behavior-tested in `tests/test_page_overzicht_resultaat.py`
(reject/accept/custom-edit sync, confirmation gating, large-jump warning,
staging success/failure, `switch` pass-through) using the same
session-state-injection technique the probe verified.

## `pages/3_Nachtelijke_Runs.py` (FR9)

Module-level script, no importable functions — smoke-tested in
`tests/test_page_nachtelijke_runs.py`.

Calls `list_analyses(trigger="nightly")` and renders each run, newest
first, in its own bordered container (`st.container(border=True)`): a
date/status line (`st.markdown`), a caption with the day count and (once
staged) the staging time plus whether it was activated, and per status —
`done` shows a "Bekijken" button that sets
`st.session_state["current_job_id"]` and calls
`st.switch_page("pages/2_Overzicht_Resultaat.py")` (the same handoff
mechanism page 1 uses for a manual run — page 2 doesn't distinguish where
the id came from); `failed` shows `error_message` inline via `st.error`
rather than requiring a click-through, satisfying FR9's "when the analysis
failed a reason for failure must be shown" acceptance criterion directly
on this list; `pending`/`running` shows a "Loopt nog..." caption instead of
a button (page 2 would just bounce it back with an info message, since it
requires `status == "done"`). A `list_analyses` failure degrades to a
single `st.error`, same pattern as the other pages.

## `pages/4_Geschiedenis.py` (FR7)

Module-level script, no importable functions — smoke-tested in
`tests/test_page_geschiedenis.py`.

This *is* the audit trail — no separate storage, since every run and every
staging decision is already a row in `analysis_runs`
(`staged_at`/`switched`/`staging_decisions_json`). Calls
`list_analyses(limit=200)` (both triggers, no server-side filter — filtering
happens client-side below so switching a filter doesn't re-fetch), then two
`st.multiselect` widgets (trigger, status; both default to "everything")
narrow the list. Matching rows render as `st.dataframe` columns *Datum,
Trigger, Status, Dagen, Staged, Label* — `Staged` is `"—"` (never staged),
`"Staged"`, or `"Staged + geactiveerd"` (`switched` true), covering FR7's
"what was accepted vs. rejected" at the run level (per-slot decisions live
in `staging_decisions` but aren't unpacked into this table — that detail is
one click away); `Label` shows `run.get("staged_label") or "—"` (Gitea
issue #8's own-record-keeping note from page 2's staging form). Below the
table, a single `st.selectbox` (keyed by a
`"{datum} — {trigger} ({status})"` label built from the already-filtered
rows) plus a "Bekijken" button hand off to page 2 the same way page 3 does.
A selectbox-plus-button was chosen over a per-row button (page 3's
approach) since this list can hold up to 200 rows — one button per row
doesn't scale the same way a short nightly-only list does. An empty result
(no runs at all, or a filter combination matching nothing) shows
`st.info` rather than an empty table.

---

*Phase 1/2 (`list_profiles`/`start_analysis`/`get_analysis` in
`service_client.py`, `profile_compare.py`, both pages' read paths) covered
FR3 and FR4. A small follow-up after Phase 2 shipped added the
profile-details preview on page 1 (design-profile-tuning.md §4.2 point 2,
added by user edit) — `list_profiles()` grew from returning bare names to
full profile detail, and `_render_profile_preview` renders it live as the
dropdown selection changes. Phase 3 (`stage_analysis` above,
`merge_profile.py`, page 2's staging section) is also done — FR5, FR6,
FR8. Phase 4 (`list_analyses` above, `pages/3_Nachtelijke_Runs.py`,
`pages/4_Geschiedenis.py`) is also done — FR9 and FR7, completing every
functional requirement in
[design-profile-tuning.md §9](../design-profile-tuning.md)'s phase plan.
Both new pages reuse the `st.session_state["current_job_id"]` +
`st.switch_page("pages/2_Overzicht_Resultaat.py")` handoff pattern page 1
established, rather than inventing a second navigation mechanism. Each
addition gets its own section above in the same PR that introduces it.*
