"""
Smoke + behavior tests for pages/4_Geschiedenis.py via Streamlit's AppTest
harness — see test_page_nieuwe_analyse.py's module docstring for why these
exist and why a generous `default_timeout` is used.

Like test_page_nachtelijke_runs.py, clicking "Bekijken" isn't exercised
(AppTest doesn't simulate real multipage `st.switch_page` navigation) — these
tests cover FR7's own scope instead: the full manual+nightly list, the
trigger/status filters, and the staged/switched audit columns.
"""

import hashlib
from pathlib import Path

from streamlit.testing.v1 import AppTest

import service_client

PAGE_FILE = Path(__file__).resolve().parent.parent / "pages" / "4_Geschiedenis.py"
PASSWORD_HASH = hashlib.sha256(b"testpw").hexdigest()

MANUAL_DONE = {
    "id": "run-1",
    "trigger_type": "manual",
    "status": "done",
    "requested_at": "2026-07-29T10:00:00.000Z",
    "days": 10,
    "staged_at": "2026-07-29T10:30:00.000Z",
    "switched": True,
}
NIGHTLY_FAILED = {
    "id": "run-2",
    "trigger_type": "nightly",
    "status": "failed",
    "requested_at": "2026-07-30T04:00:00.000Z",
    "days": 7,
    "staged_at": None,
    "switched": None,
}
NIGHTLY_DONE_UNSTAGED = {
    "id": "run-3",
    "trigger_type": "nightly",
    "status": "done",
    "requested_at": "2026-07-31T04:00:00.000Z",
    "days": 7,
    "staged_at": None,
    "switched": None,
}


def _run(monkeypatch, runs):
    monkeypatch.setenv("AUTOTUNE_APP_PASSWORD_HASH", PASSWORD_HASH)
    monkeypatch.setattr(service_client, "list_analyses", lambda **kwargs: runs)
    at = AppTest.from_file(PAGE_FILE, default_timeout=10)
    at.session_state["authenticated"] = True
    at.run()
    return at


def test_shows_info_message_when_there_is_no_history(monkeypatch):
    at = _run(monkeypatch, [])

    assert not at.exception
    assert any("Nog geen" in i.value for i in at.info)


def test_all_runs_shown_by_default(monkeypatch):
    at = _run(monkeypatch, [MANUAL_DONE, NIGHTLY_FAILED, NIGHTLY_DONE_UNSTAGED])

    assert not at.exception
    assert len(at.dataframe) == 1
    rows = at.dataframe[0].value.to_dict("records")
    assert len(rows) == 3
    assert {r["Trigger"] for r in rows} == {"Handmatig", "Nachtelijk"}


def test_staged_column_reflects_switched_state(monkeypatch):
    at = _run(monkeypatch, [MANUAL_DONE, NIGHTLY_DONE_UNSTAGED])

    rows = at.dataframe[0].value.to_dict("records")
    by_id_staged = {"run-1": "Staged + geactiveerd", "run-3": "—"}
    for row in rows:
        # "id" isn't in column_order so it's not a dataframe column; match by date instead.
        if row["Datum"] == MANUAL_DONE["requested_at"][:16].replace("T", " "):
            assert row["Staged"] == by_id_staged["run-1"]
        else:
            assert row["Staged"] == by_id_staged["run-3"]


def test_label_column_shows_the_staged_label_or_a_dash(monkeypatch):
    labeled = {**MANUAL_DONE, "staged_label": "Winter tuning"}
    at = _run(monkeypatch, [labeled, NIGHTLY_DONE_UNSTAGED])

    rows = at.dataframe[0].value.to_dict("records")
    by_date = {row["Datum"]: row["Label"] for row in rows}
    assert by_date[labeled["requested_at"][:16].replace("T", " ")] == "Winter tuning"
    assert by_date[NIGHTLY_DONE_UNSTAGED["requested_at"][:16].replace("T", " ")] == "—"


def test_filtering_to_nightly_only_excludes_the_manual_run(monkeypatch):
    at = _run(monkeypatch, [MANUAL_DONE, NIGHTLY_FAILED])

    trigger_multiselect = next(m for m in at.multiselect if m.label == "Trigger")
    trigger_multiselect.set_value(["nightly"]).run()

    rows = at.dataframe[0].value.to_dict("records")
    assert len(rows) == 1
    assert rows[0]["Trigger"] == "Nachtelijk"


def test_filtering_to_failed_only_excludes_done_runs(monkeypatch):
    at = _run(monkeypatch, [MANUAL_DONE, NIGHTLY_FAILED])

    status_multiselect = next(m for m in at.multiselect if m.label == "Status")
    status_multiselect.set_value(["failed"]).run()

    rows = at.dataframe[0].value.to_dict("records")
    assert len(rows) == 1
    assert rows[0]["Status"] == "Mislukt"


def test_filters_that_match_nothing_show_an_info_message(monkeypatch):
    at = _run(monkeypatch, [MANUAL_DONE])

    status_multiselect = next(m for m in at.multiselect if m.label == "Status")
    status_multiselect.set_value(["failed"]).run()

    assert not at.exception
    assert any("filters" in i.value for i in at.info)
    assert len(at.dataframe) == 0


def test_page_still_renders_when_list_analyses_fails(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_APP_PASSWORD_HASH", PASSWORD_HASH)

    def raise_error(**_kwargs):
        raise service_client.AutotuneServiceError("Kon analysegeschiedenis niet ophalen: connection refused")

    monkeypatch.setattr(service_client, "list_analyses", raise_error)
    at = AppTest.from_file(PAGE_FILE, default_timeout=10)
    at.session_state["authenticated"] = True
    at.run()

    assert not at.exception
    assert any("connection refused" in e.value for e in at.error)
