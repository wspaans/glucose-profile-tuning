"""
Smoke + behavior tests for pages/3_Nachtelijke_Runs.py via Streamlit's
AppTest harness — see test_page_nieuwe_analyse.py's module docstring for why
these exist and why a generous `default_timeout` is used.

Clicking "Bekijken" itself isn't exercised here (same reason
test_page_nieuwe_analyse.py never clicks "Bekijk resultaat": AppTest doesn't
simulate real multipage `st.switch_page` navigation) — only that it's
present exactly when FR9's acceptance criteria call for it (a `done` run can
be opened; a `failed` run instead shows its reason inline).
"""

import hashlib
from pathlib import Path

from streamlit.testing.v1 import AppTest

import service_client

PAGE_FILE = Path(__file__).resolve().parent.parent / "pages" / "3_Nachtelijke_Runs.py"
PASSWORD_HASH = hashlib.sha256(b"testpw").hexdigest()


def _run(monkeypatch, runs):
    monkeypatch.setenv("AUTOTUNE_APP_PASSWORD_HASH", PASSWORD_HASH)
    monkeypatch.setattr(service_client, "list_analyses", lambda **kwargs: runs)
    at = AppTest.from_file(PAGE_FILE, default_timeout=10)
    at.session_state["authenticated"] = True
    at.run()
    return at


def test_shows_info_message_when_there_are_no_nightly_runs(monkeypatch):
    at = _run(monkeypatch, [])

    assert not at.exception
    assert any("Nog geen" in i.value for i in at.info)


def test_done_run_shows_a_view_button(monkeypatch):
    at = _run(
        monkeypatch,
        [{"id": "run-1", "status": "done", "requested_at": "2026-07-31T04:00:00.000Z", "days": 7, "staged_at": None}],
    )

    assert not at.exception
    assert any("Voltooid" in m.value for m in at.markdown)
    assert any(b.label == "Bekijken" for b in at.button)


def test_failed_run_shows_error_message_inline_without_a_view_button(monkeypatch):
    at = _run(
        monkeypatch,
        [
            {
                "id": "run-1",
                "status": "failed",
                "requested_at": "2026-07-31T04:00:00.000Z",
                "days": 7,
                "staged_at": None,
                "error_message": "Nightscout unreachable: ECONNREFUSED",
            }
        ],
    )

    assert not at.exception
    assert any("ECONNREFUSED" in e.value for e in at.error)
    assert len(at.button) == 0


def test_active_run_shows_still_running_caption(monkeypatch):
    at = _run(
        monkeypatch,
        [{"id": "run-1", "status": "running", "requested_at": "2026-07-31T04:00:00.000Z", "days": 7, "staged_at": None}],
    )

    assert not at.exception
    assert any("Loopt nog" in c.value for c in at.caption)
    assert len(at.button) == 0


def test_staged_run_shows_staged_caption(monkeypatch):
    at = _run(
        monkeypatch,
        [
            {
                "id": "run-1",
                "status": "done",
                "requested_at": "2026-07-31T04:00:00.000Z",
                "days": 7,
                "staged_at": "2026-07-31T06:00:00.000Z",
                "switched": True,
            }
        ],
    )

    assert not at.exception
    assert any("staged op" in c.value and "met activering" in c.value for c in at.caption)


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
