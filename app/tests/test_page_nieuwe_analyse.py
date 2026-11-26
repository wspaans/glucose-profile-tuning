"""
Smoke tests for pages/1_Nieuwe_Analyse.py via Streamlit's AppTest harness.

Unlike glucose-dashboard's pages (thin compositions of already-tested logic
with little branching of their own), this page has real per-status branching
(pending/running/done/failed) that's worth verifying actually renders
without crashing — the underlying logic it calls
(service_client.start_analysis/get_analysis) is already covered by
test_service_client.py, so these tests mock that module rather than
re-testing its behavior.

A generous `default_timeout` is used throughout: the first `st.*` call in a
fresh interpreter has a one-off pyarrow/serialization warmup cost that can
exceed AppTest's 3s default, unrelated to the app itself.
"""

import hashlib
from pathlib import Path

from streamlit.testing.v1 import AppTest

import service_client

PAGE_FILE = Path(__file__).resolve().parent.parent / "pages" / "1_Nieuwe_Analyse.py"
PASSWORD_HASH = hashlib.sha256(b"testpw").hexdigest()


def _run(monkeypatch, *, job_id=None):
    monkeypatch.setenv("AUTOTUNE_APP_PASSWORD_HASH", PASSWORD_HASH)
    at = AppTest.from_file(PAGE_FILE, default_timeout=10)
    at.session_state["authenticated"] = True
    if job_id is not None:
        at.session_state["current_job_id"] = job_id
    at.run()
    return at


DEFAULT_PROFILE = {
    "name": "Default",
    "dia": 5,
    "units": "mmol",
    "basal": [{"time": "00:00", "value": 0.25}],
    "sens": [{"time": "00:00", "value": 3.0}],
    "carbratio": [{"time": "00:00", "value": 10}],
}
WINTER_PROFILE = {
    "name": "Winter",
    "dia": 6,
    "units": "mmol",
    "basal": [{"time": "00:00", "value": 0.30}],
    "sens": [{"time": "00:00", "value": 3.2}],
    "carbratio": [{"time": "00:00", "value": 9}],
}


def test_form_renders_with_profile_options(monkeypatch):
    monkeypatch.setattr(service_client, "list_profiles", lambda: [DEFAULT_PROFILE, WINTER_PROFILE])

    at = _run(monkeypatch)

    assert not at.exception
    assert [s.label for s in at.selectbox] == ["Huidig profiel om vanuit te tunen", "Insulinetype"]
    assert "Default" in at.selectbox[0].options
    assert any(b.label == "Analyse starten" for b in at.button)
    # Default selection is "(standaardprofiel)" — no preview shown yet.
    assert len(at.dataframe) == 0


def test_selecting_a_profile_shows_its_own_details_immediately(monkeypatch):
    monkeypatch.setattr(service_client, "list_profiles", lambda: [DEFAULT_PROFILE, WINTER_PROFILE])

    at = _run(monkeypatch)
    at.selectbox[0].set_value("Winter").run()

    assert not at.exception
    assert any("6 uur" in c.value for c in at.caption)  # Winter's dia, not Default's
    assert len(at.dataframe) == 3  # basal, ISF, carb ratio
    basal_rows = at.dataframe[0].value.to_dict("records")
    assert basal_rows[0]["value"] == 0.30  # Winter's basal, not Default's 0.25


def test_form_still_renders_when_profile_fetch_fails(monkeypatch):
    monkeypatch.setattr(
        service_client,
        "list_profiles",
        lambda: (_ for _ in ()).throw(service_client.AutotuneServiceError("Nightscout onbereikbaar")),
    )

    at = _run(monkeypatch)

    assert not at.exception
    assert any("Nightscout" in e.value for e in at.error)
    # Only the insulin-type selectbox remains — no profile dropdown without options.
    assert [s.label for s in at.selectbox] == ["Insulinetype"]


def test_shows_polling_message_while_active(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: {"status": "running"})

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("loopt" in i.value for i in at.info)


def test_shows_success_and_buttons_when_done(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: {"status": "done"})

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("voltooid" in s.value for s in at.success)
    assert {b.label for b in at.button} == {"Bekijk resultaat", "Nieuwe analyse starten"}


def test_shows_error_message_when_failed(monkeypatch):
    monkeypatch.setattr(
        service_client,
        "get_analysis",
        lambda job_id: {"status": "failed", "error_message": "Nightscout unreachable: ECONNREFUSED"},
    )

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("ECONNREFUSED" in e.value for e in at.error)
    assert any(b.label == "Opnieuw proberen" for b in at.button)
