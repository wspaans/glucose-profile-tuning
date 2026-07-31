"""
Smoke tests for pages/2_Overzicht_Resultaat.py via Streamlit's AppTest
harness — see test_page_nieuwe_analyse.py's module docstring for why these
exist (real per-status branching worth verifying renders without crashing)
and why a generous `default_timeout` is used (one-off pyarrow warmup cost
on the first `st.dataframe` call in a fresh interpreter).

The profile_compare.py logic itself (diffing, unit handling) is already
covered by test_profile_compare.py; these only check the page wires it up
without crashing.
"""

import hashlib

from streamlit.testing.v1 import AppTest

import service_client

PASSWORD_HASH = hashlib.sha256(b"testpw").hexdigest()

CURRENT_PROFILE = {
    "basalprofile": [{"time": "00:00", "rate": 0.25}, {"time": "01:00", "rate": 0.25}],
    "isfProfile": {"sensitivities": [{"start": "00:00:00", "sensitivity": 14.2}]},
    "carb_ratio": 13.3,
    "dia": 5,
}
PROPOSED_PROFILE = {
    "basalprofile": [{"time": "00:00", "rate": 0.30}, {"time": "01:00", "rate": 0.25}],
    "isfProfile": {"sensitivities": [{"start": "00:00:00", "sensitivity": 15.0}]},
    "carb_ratio": 12.0,
    "dia": 5,
}
DONE_JOB = {
    "id": "run-123",
    "status": "done",
    "trigger_type": "manual",
    "days": 10,
    "requested_at": "2026-07-30T04:00:00.000Z",
    "current_profile": CURRENT_PROFILE,
    "proposed_profile": PROPOSED_PROFILE,
    "recommendations_log": "Parameter | Pump | Autotune | Days Missing",
}


def _run(monkeypatch, *, job_id=None):
    monkeypatch.setenv("AUTOTUNE_APP_PASSWORD_HASH", PASSWORD_HASH)
    at = AppTest.from_file("pages/2_Overzicht_Resultaat.py", default_timeout=10)
    at.session_state["authenticated"] = True
    if job_id is not None:
        at.session_state["current_job_id"] = job_id
    at.run()
    return at


def test_shows_info_when_no_job_selected(monkeypatch):
    at = _run(monkeypatch)

    assert not at.exception
    assert any("Geen analyse geselecteerd" in i.value for i in at.info)


def test_shows_info_when_job_not_yet_done(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: {"status": "running"})

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("nog geen resultaat" in i.value for i in at.info)


def test_renders_comparison_when_done(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert len(at.dataframe) == 2  # basal, ISF — carb ratio is a single value, not a schedule table

    basal_rows = at.dataframe[0].value.to_dict("records")
    assert basal_rows[0]["current"] == 0.25
    assert basal_rows[0]["proposed"] == 0.30
    assert basal_rows[0]["changed"] is True
    assert basal_rows[1]["changed"] is False

    metric_values = {m.label: m.value for m in at.metric}
    assert metric_values["DIA — huidig"] == "5.0 uur"
    assert metric_values["Koolhydraatratio — huidig"] == "13.30 g/U"
    assert metric_values["Koolhydraatratio — voorstel"] == "12.00 g/U"


def test_shows_error_when_service_unreachable(monkeypatch):
    monkeypatch.setattr(
        service_client,
        "get_analysis",
        lambda job_id: (_ for _ in ()).throw(service_client.AutotuneServiceError("Kon analyse niet ophalen")),
    )

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("niet ophalen" in e.value for e in at.error)
