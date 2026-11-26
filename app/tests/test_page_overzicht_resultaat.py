"""
Smoke + behavior tests for pages/2_Overzicht_Resultaat.py via Streamlit's
AppTest harness — see test_page_nieuwe_analyse.py's module docstring for why
these exist and why a generous `default_timeout` is used.

The staging grid's Bron/Waarde sync (`_sync_grid_state`) is the riskiest
part of this page — st.data_editor has no per-row conditional `disabled`,
so a "disabled unless custom" column (as design-profile-tuning.md §4.2
originally described) isn't buildable; the page instead auto-promotes a
row to "Aangepast" when its value is edited directly, and auto-follows
Bron otherwise. These tests simulate edits by writing directly into
`st.session_state[editor_key]` in the same `{"edited_rows": {...}}` shape
Streamlit itself uses (confirmed against a throwaway probe script before
writing this page, to avoid guessing at the mechanism).
"""

import hashlib
from pathlib import Path

from streamlit.testing.v1 import AppTest

import merge_profile
import service_client

PAGE_FILE = Path(__file__).resolve().parent.parent / "pages" / "2_Overzicht_Resultaat.py"
PASSWORD_HASH = hashlib.sha256(b"testpw").hexdigest()

CURRENT_PROFILE = {
    "basalprofile": [
        {"i": 0, "time": "00:00", "start": "00:00:00", "minutes": 0, "value": 0.25, "rate": 0.25},
        {"i": 1, "time": "01:00", "start": "01:00:00", "minutes": 60, "value": 0.25, "rate": 0.25},
    ],
    "isfProfile": {"sensitivities": [{"i": 0, "start": "00:00:00", "offset": 0, "sensitivity": 14.2}]},
    "carb_ratio": 13.3,
    "dia": 5.0,
    "bg_targets": {"units": "mmol", "targets": []},
    "autosens_min": 0.7,
    "autosens_max": 1.2,
    "timezone": "Europe/Amsterdam",
}
PROPOSED_PROFILE = {
    "basalprofile": [
        {"i": 0, "time": "00:00", "rate": 0.30},
        {"i": 1, "time": "01:00", "rate": 0.25},
    ],
    "isfProfile": {"sensitivities": [{"i": 0, "start": "00:00:00", "offset": 0, "sensitivity": 15.0}]},
    "carb_ratio": 12.0,
    "dia": 5.0,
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
    "staged_at": None,
}
# Index layout of at.dataframe for a "done" job: 0/1 are the read-only FR4
# comparison tables (basal, ISF); 2-5 are the editable FR5 staging grids
# (basal, ISF, carb ratio, DIA), in the order the page renders them.
BASAL_GRID = 2
ISF_GRID = 3
CARB_RATIO_GRID = 4
DIA_GRID = 5


def _run(monkeypatch, *, job_id=None):
    monkeypatch.setenv("AUTOTUNE_APP_PASSWORD_HASH", PASSWORD_HASH)
    at = AppTest.from_file(PAGE_FILE, default_timeout=20)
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


def test_shows_info_when_already_staged(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: {**DONE_JOB, "staged_at": "2026-07-30T05:00:00"})

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("al eerder staged" in i.value for i in at.info)


def test_renders_comparison_when_done(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert len(at.dataframe) == 6  # 2 read-only comparisons + 4 editable staging grids

    basal_rows = at.dataframe[0].value.to_dict("records")
    assert basal_rows[0]["current"] == 0.25
    assert basal_rows[0]["proposed"] == 0.30
    assert basal_rows[0]["changed"] is True
    assert basal_rows[1]["changed"] is False

    metric_values = {m.label: m.value for m in at.metric}
    assert metric_values["DIA — huidig"] == "5.0 uur"
    assert metric_values["Koolhydraatratio — huidig"] == "13.30 g/U"
    assert metric_values["Koolhydraatratio — voorstel"] == "12.00 g/U"


def test_shows_autosens_bounds_from_the_current_profile(monkeypatch):
    profile_with_bounds = {**CURRENT_PROFILE, "autosens_min": 0.7, "autosens_max": 1.2}
    monkeypatch.setattr(
        service_client, "get_analysis", lambda job_id: {**DONE_JOB, "current_profile": profile_with_bounds}
    )

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("autosens 0.70" in c.value and "1.20" in c.value for c in at.caption)


def test_shows_error_when_service_unreachable(monkeypatch):
    monkeypatch.setattr(
        service_client,
        "get_analysis",
        lambda job_id: (_ for _ in ()).throw(service_client.AutotuneServiceError("Kon analyse niet ophalen")),
    )

    at = _run(monkeypatch, job_id="run-123")

    assert not at.exception
    assert any("niet ophalen" in e.value for e in at.error)


def test_staging_grids_default_to_accepting_the_proposal(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")

    basal = at.dataframe[BASAL_GRID].value.to_dict("records")
    assert basal[0] == {
        "time": "00:00",
        "current": 0.25,
        "proposed": 0.30,
        "changed": True,
        "bron": "Voorstel",
        "waarde": 0.30,
        "large_jump": False,
    }


def test_stage_button_is_disabled_until_the_confirmation_checkbox_is_checked(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")
    assert at.button[0].disabled is True

    at.checkbox[0].check().run()
    assert not at.exception
    assert at.button[0].disabled is False


def test_rejecting_a_basal_slot_keeps_current_value_and_clears_large_jump_flag(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")
    at.session_state["stage_basal_run-123_editor"] = {"edited_rows": {0: {"bron": "Huidig"}}, "added_rows": [], "deleted_rows": []}
    at.run()

    assert not at.exception
    row = at.dataframe[BASAL_GRID].value.to_dict("records")[0]
    assert row["bron"] == "Huidig"
    assert row["waarde"] == 0.25  # current's value, byte-for-byte — FR5's rejection acceptance criterion
    assert row["large_jump"] is False


def test_editing_a_value_directly_promotes_the_row_to_custom(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")
    at.session_state["stage_isf_run-123_editor"] = {"edited_rows": {0: {"waarde": 20.0}}, "added_rows": [], "deleted_rows": []}
    at.run()

    assert not at.exception
    row = at.dataframe[ISF_GRID].value.to_dict("records")[0]
    assert row["bron"] == "Aangepast"
    assert row["waarde"] == 20.0


def test_large_jump_warning_shown_for_a_wild_custom_value(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)

    at = _run(monkeypatch, job_id="run-123")
    assert not any("Grote sprong" in w.value for w in at.warning)

    at.session_state["stage_basal_run-123_editor"] = {"edited_rows": {0: {"waarde": 50.0}}, "added_rows": [], "deleted_rows": []}
    at.run()

    assert not at.exception
    assert any("Grote sprong" in w.value for w in at.warning)


def test_staging_success_sends_the_merged_profile_and_shows_the_cli_output(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)
    captured = {}

    def fake_stage(job_id, profile, switch=False, decisions=None, label=None):
        captured.update(job_id=job_id, profile=profile, switch=switch, decisions=decisions, label=label)
        return {"id": job_id, "staged": True, "switched": switch, "output": "Profile uploaded to Nightscout"}

    monkeypatch.setattr(service_client, "stage_analysis", fake_stage)

    at = _run(monkeypatch, job_id="run-123")
    # Reject 00:00, accept 01:00 (default), leave ISF/carb-ratio/DIA at their defaults.
    at.session_state["stage_basal_run-123_editor"] = {"edited_rows": {0: {"bron": "Huidig"}}, "added_rows": [], "deleted_rows": []}
    at.run()
    at.checkbox[0].check().run()
    at.button[0].click().run()

    assert not at.exception
    assert any("uploaded to Nightscout" in s.value for s in at.success)

    assert captured["job_id"] == "run-123"
    assert captured["switch"] is False
    assert captured["decisions"]["basalprofile"]["00:00"] == {"source": "current", "value": 0.25}
    assert captured["decisions"]["basalprofile"]["01:00"] == {"source": "suggested", "value": 0.25}
    # The merged profile actually sent: rejection preserved byte-for-byte,
    # and merge_profile.merge_profile's forced ISF upload unit is present.
    assert captured["profile"]["basalprofile"][0]["rate"] == 0.25
    assert captured["profile"]["isfProfile"]["units"] == merge_profile.ISF_UNIT_FOR_UPLOAD


def test_staging_failure_shows_error(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)
    monkeypatch.setattr(
        service_client,
        "stage_analysis",
        lambda *a, **k: (_ for _ in ()).throw(service_client.AutotuneServiceError("oref0-upload-profile faalde")),
    )

    at = _run(monkeypatch, job_id="run-123")
    at.checkbox[0].check().run()
    at.button[0].click().run()

    assert not at.exception
    assert any("faalde" in e.value for e in at.error)


def test_label_is_passed_through_to_stage_analysis(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)
    captured = {}

    def fake_stage(job_id, profile, switch=False, decisions=None, label=None):
        captured.update(label=label)
        return {"id": job_id, "staged": True, "switched": switch, "output": ""}

    monkeypatch.setattr(service_client, "stage_analysis", fake_stage)

    at = _run(monkeypatch, job_id="run-123")
    at.text_input[0].set_value("Winter tuning").run()
    at.checkbox[0].check().run()
    at.button[0].click().run()

    assert not at.exception
    assert captured["label"] == "Winter tuning"


def test_empty_label_is_sent_as_none(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)
    captured = {}

    def fake_stage(job_id, profile, switch=False, decisions=None, label=None):
        captured.update(label=label)
        return {"id": job_id, "staged": True, "switched": switch, "output": ""}

    monkeypatch.setattr(service_client, "stage_analysis", fake_stage)

    at = _run(monkeypatch, job_id="run-123")
    at.checkbox[0].check().run()
    at.button[0].click().run()

    assert not at.exception
    assert captured["label"] is None


def test_switch_checkbox_is_passed_through_to_stage_analysis(monkeypatch):
    monkeypatch.setattr(service_client, "get_analysis", lambda job_id: DONE_JOB)
    captured = {}
    monkeypatch.setattr(
        service_client,
        "stage_analysis",
        lambda job_id, profile, switch=False, decisions=None, label=None: captured.update(switch=switch)
        or {"id": job_id, "staged": True, "switched": switch, "output": ""},
    )

    at = _run(monkeypatch, job_id="run-123")
    at.checkbox[0].check().run()
    at.checkbox[1].check().run()
    at.button[0].click().run()

    assert not at.exception
    assert captured["switch"] is True
