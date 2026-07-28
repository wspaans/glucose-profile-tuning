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

## `app.py`

### Module-level script (Streamlit entrypoint, no importable functions)
Sets page config, calls `require_auth()`, renders the title/caption, and
shows a connected/not-connected banner driven by `check_health()`. This is
the landing page shown before any pages/*.py page is selected.

---

*Phase 2 will add: `pages/1_Nieuwe_Analyse.py` (trigger + poll a job) and
the `POST /v1/analyses` / `GET /v1/analyses/{id}` functions in
`service_client.py`. Phase 3 adds `merge_profile()` (pure function, the one
piece of real business logic on this side of the system — see
`design-profile-tuning.md` §4.3) and the staging call. Phase 4 adds the
nightly-runs and history pages. Each addition gets its own section above in
the same PR that introduces it.*
