import pytest

import service_client as sc


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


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
