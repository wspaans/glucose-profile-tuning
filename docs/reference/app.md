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
message and stops if unset or if the run isn't `done` yet. Otherwise
fetches the run and renders, via the shared `_render_scalar`/
`_render_schedule` helpers: two single-value comparisons as `st.metric`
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

Staging (accept/reject/adjust per slot, `st.data_editor`, `/stage`, FR5/
FR6/FR8) is **not** in this page yet — a later phase adds it to the same
file, per `design-profile-tuning.md` §9's phasing.

---

*Phase 1/2 (`list_profiles`/`start_analysis`/`get_analysis` in
`service_client.py`, `profile_compare.py`, both pages above) are done —
FR3 and FR4's read path, per
[design-profile-tuning.md §9](../design-profile-tuning.md). A small
follow-up after Phase 2 shipped added the profile-details preview on page
1 (design-profile-tuning.md §4.2 point 2, added by user edit) —
`list_profiles()` grew from returning bare names to full profile detail,
and `_render_profile_preview` renders it live as the dropdown selection
changes. Phase 3 adds `merge_profile()` (pure function, the one piece of
real editing/merge logic on this side of the system — see
`design-profile-tuning.md` §4.3), an `st.data_editor` staging grid on page
2, and the `/stage` call. Phase 4 adds the nightly-runs and history pages.
Each addition gets its own section above in the same PR that introduces
it.*
