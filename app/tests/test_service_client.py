import pytest

import service_client as sc


class FakeResponse:
    def __init__(self, payload, status_code=200, text=""):
        self._payload = payload
        self.status_code = status_code
        self.text = text or str(payload)

    def json(self):
        return self._payload


def _recording(response):
    """Wraps a FakeResponse in a callable that records every call's args/kwargs."""
    calls = []

    def fn(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        return response

    fn.calls = calls
    return fn


def test_base_url_strips_trailing_slash(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_SERVICE_URL", "http://example.com/")
    assert sc._base_url() == "http://example.com"


def test_base_url_raises_when_unset(monkeypatch):
    monkeypatch.delenv("AUTOTUNE_SERVICE_URL", raising=False)
    with pytest.raises(sc.AutotuneServiceError):
        sc._base_url()


def test_headers_raises_when_api_key_unset(monkeypatch):
    monkeypatch.delenv("AUTOTUNE_SERVICE_API_KEY", raising=False)
    with pytest.raises(sc.AutotuneServiceError):
        sc._headers()


def test_headers_builds_bearer_token(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_SERVICE_API_KEY", "abc123")
    assert sc._headers() == {"Authorization": "Bearer abc123"}


def test_check_health_true_on_ok_status(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_SERVICE_URL", "http://example.com")
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"status": "ok"}))
    assert sc.check_health() is True


def test_check_health_false_on_bad_payload(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_SERVICE_URL", "http://example.com")
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"status": "boot"}))
    assert sc.check_health() is False


def test_check_health_false_on_request_exception(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_SERVICE_URL", "http://example.com")

    def raise_error(*_a, **_k):
        raise sc.requests.RequestException("boom")

    monkeypatch.setattr(sc.requests, "get", raise_error)
    assert sc.check_health() is False


def test_check_health_raises_when_url_unset(monkeypatch):
    monkeypatch.delenv("AUTOTUNE_SERVICE_URL", raising=False)
    with pytest.raises(sc.AutotuneServiceError):
        sc.check_health()


def _configure(monkeypatch):
    monkeypatch.setenv("AUTOTUNE_SERVICE_URL", "http://example.com")
    monkeypatch.setenv("AUTOTUNE_SERVICE_API_KEY", "abc123")


def test_list_profiles_returns_details(monkeypatch):
    _configure(monkeypatch)
    profile = {"name": "Default", "dia": 5, "units": "mmol", "basal": [{"time": "00:00", "value": 0.25}]}
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"profiles": [profile]}))
    assert sc.list_profiles() == [profile]


def test_list_profiles_raises_on_non_200(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"error": "boom"}, status_code=502))
    with pytest.raises(sc.AutotuneServiceError):
        sc.list_profiles()


def test_list_profiles_raises_on_request_exception(monkeypatch):
    _configure(monkeypatch)

    def raise_error(*_a, **_k):
        raise sc.requests.RequestException("boom")

    monkeypatch.setattr(sc.requests, "get", raise_error)
    with pytest.raises(sc.AutotuneServiceError):
        sc.list_profiles()


def test_list_analyses_returns_the_runs_newest_first(monkeypatch):
    _configure(monkeypatch)
    runs = [{"id": "run-2", "status": "done"}, {"id": "run-1", "status": "failed"}]
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse(runs))
    assert sc.list_analyses() == runs


def test_list_analyses_omits_unset_filters(monkeypatch):
    _configure(monkeypatch)
    fn = _recording(FakeResponse([]))
    monkeypatch.setattr(sc.requests, "get", fn)

    sc.list_analyses()

    assert fn.calls[0]["kwargs"]["params"] == {}


def test_list_analyses_passes_trigger_and_limit_through_as_query_params(monkeypatch):
    _configure(monkeypatch)
    fn = _recording(FakeResponse([]))
    monkeypatch.setattr(sc.requests, "get", fn)

    sc.list_analyses(trigger="nightly", limit=5)

    assert fn.calls[0]["kwargs"]["params"] == {"trigger": "nightly", "limit": 5}


def test_list_analyses_raises_on_non_200(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"error": "bad trigger"}, status_code=400))
    with pytest.raises(sc.AutotuneServiceError):
        sc.list_analyses(trigger="invalid")


def test_list_analyses_raises_on_request_exception(monkeypatch):
    _configure(monkeypatch)

    def raise_error(*_a, **_k):
        raise sc.requests.RequestException("boom")

    monkeypatch.setattr(sc.requests, "get", raise_error)
    with pytest.raises(sc.AutotuneServiceError):
        sc.list_analyses()


def test_start_analysis_returns_id_and_sends_camel_case_body(monkeypatch):
    _configure(monkeypatch)
    fn = _recording(FakeResponse({"id": "run-1", "status": "pending"}, status_code=202))
    monkeypatch.setattr(sc.requests, "post", fn)

    run_id = sc.start_analysis(10, profile_name="Default", autosens_min=0.6, uam_as_basal=True)

    assert run_id == "run-1"
    assert fn.calls[0]["kwargs"]["json"] == {
        "days": 10,
        "uamAsBasal": True,
        "profileName": "Default",
        "autosensMin": 0.6,
    }


def test_start_analysis_omits_unset_optional_fields(monkeypatch):
    _configure(monkeypatch)
    fn = _recording(FakeResponse({"id": "run-1", "status": "pending"}, status_code=202))
    monkeypatch.setattr(sc.requests, "post", fn)

    sc.start_analysis(5)

    assert fn.calls[0]["kwargs"]["json"] == {"days": 5, "uamAsBasal": False}


def test_start_analysis_raises_clear_error_on_409(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "post", lambda *a, **k: FakeResponse({"error": "conflict"}, status_code=409))
    with pytest.raises(sc.AutotuneServiceError, match="loopt al"):
        sc.start_analysis(5)


def test_start_analysis_raises_on_unexpected_status(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "post", lambda *a, **k: FakeResponse({"error": "bad"}, status_code=400))
    with pytest.raises(sc.AutotuneServiceError):
        sc.start_analysis(5)


def test_start_analysis_raises_on_request_exception(monkeypatch):
    _configure(monkeypatch)

    def raise_error(*_a, **_k):
        raise sc.requests.RequestException("boom")

    monkeypatch.setattr(sc.requests, "post", raise_error)
    with pytest.raises(sc.AutotuneServiceError):
        sc.start_analysis(5)


def test_get_analysis_returns_payload(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"id": "run-1", "status": "done"}))
    assert sc.get_analysis("run-1") == {"id": "run-1", "status": "done"}


def test_get_analysis_raises_on_404(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "get", lambda *a, **k: FakeResponse({"error": "not found"}, status_code=404))
    with pytest.raises(sc.AutotuneServiceError):
        sc.get_analysis("unknown-id")


def test_get_analysis_raises_on_request_exception(monkeypatch):
    _configure(monkeypatch)

    def raise_error(*_a, **_k):
        raise sc.requests.RequestException("boom")

    monkeypatch.setattr(sc.requests, "get", raise_error)
    with pytest.raises(sc.AutotuneServiceError):
        sc.get_analysis("run-1")


def test_stage_analysis_returns_payload_and_sends_the_full_body(monkeypatch):
    _configure(monkeypatch)
    fn = _recording(FakeResponse({"id": "run-1", "staged": True, "switched": True, "output": "ok"}))
    monkeypatch.setattr(sc.requests, "post", fn)

    profile = {"dia": 5, "basalprofile": []}
    result = sc.stage_analysis("run-1", profile, switch=True, decisions=[{"time": "00:00"}], label="Winter tuning")

    assert result == {"id": "run-1", "staged": True, "switched": True, "output": "ok"}
    call = fn.calls[0]
    assert call["args"][0] == "http://example.com/v1/analyses/run-1/stage"
    assert call["kwargs"]["json"] == {
        "profile": profile,
        "switch": True,
        "decisions": [{"time": "00:00"}],
        "label": "Winter tuning",
    }


def test_stage_analysis_defaults_switch_to_false_decisions_to_none_and_label_to_none(monkeypatch):
    _configure(monkeypatch)
    fn = _recording(FakeResponse({"id": "run-1", "staged": True, "switched": False, "output": ""}))
    monkeypatch.setattr(sc.requests, "post", fn)

    sc.stage_analysis("run-1", {"dia": 5})

    assert fn.calls[0]["kwargs"]["json"] == {
        "profile": {"dia": 5},
        "switch": False,
        "decisions": None,
        "label": None,
    }


def test_stage_analysis_raises_a_clear_error_on_409(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(
        sc.requests, "post", lambda *a, **k: FakeResponse({"error": "cannot stage a run with status 'pending'"}, status_code=409)
    )
    with pytest.raises(sc.AutotuneServiceError, match="pending"):
        sc.stage_analysis("run-1", {"dia": 5})


def test_stage_analysis_raises_on_502_from_a_failed_upload(monkeypatch):
    _configure(monkeypatch)
    monkeypatch.setattr(sc.requests, "post", lambda *a, **k: FakeResponse({"error": "boom"}, status_code=502))
    with pytest.raises(sc.AutotuneServiceError):
        sc.stage_analysis("run-1", {"dia": 5})


def test_stage_analysis_raises_on_request_exception(monkeypatch):
    _configure(monkeypatch)

    def raise_error(*_a, **_k):
        raise sc.requests.RequestException("boom")

    monkeypatch.setattr(sc.requests, "post", raise_error)
    with pytest.raises(sc.AutotuneServiceError):
        sc.stage_analysis("run-1", {"dia": 5})
