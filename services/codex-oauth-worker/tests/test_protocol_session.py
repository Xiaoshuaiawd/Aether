import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.protocol_session import create_protocol_session
from aether_worker.upstream_loader import load_upstream


class FakeCookies:
    def __init__(self):
        self.jar = []
        self.values = []

    def set(self, name, value, **kwargs):
        self.values.append((name, value, kwargs))


class FakeCurlSession:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.proxies = {}
        self.cookies = FakeCookies()
        self.timeout = None
        self.closed = False

    def close(self):
        self.closed = True


def _replace_curl_session(monkeypatch):
    modules = load_upstream()
    created = []

    def factory(**kwargs):
        session = FakeCurlSession(**kwargs)
        created.append(session)
        return session

    monkeypatch.setattr(modules.session, "Session", factory)
    monkeypatch.setattr(modules.session.BrowserSession, "_detect_exit_geo", lambda _self: {})
    return modules, created


def test_protocol_session_preserves_configured_proxy_without_fallback(monkeypatch):
    _modules, created = _replace_curl_session(monkeypatch)
    proxy = "socks5h://user:pass@proxy:1080"

    session = create_protocol_session(proxy)

    assert session.proxy == proxy
    assert created[0].proxies == {"http": proxy, "https": proxy}


def test_direct_mode_is_explicit_and_does_not_pick_a_proxy(monkeypatch):
    modules, created = _replace_curl_session(monkeypatch)

    def unexpected_pick():
        pytest.fail("direct mode must not call pick_proxy")

    monkeypatch.setattr(modules.session, "pick_proxy", unexpected_pick)
    session = create_protocol_session(None)

    assert session.proxy == ""
    assert created[0].proxies == {}


def test_complete_session_keeps_identity_fingerprint_cookies_and_headers(monkeypatch):
    _modules, created = _replace_curl_session(monkeypatch)

    session = create_protocol_session("http://proxy:8080")

    assert session.device_id
    assert session.sentinel_sid
    assert session.device_id != session.sentinel_sid
    assert session.browser_profile
    assert {value[2]["domain"] for value in created[0].cookies.values} == {
        "chatgpt.com",
        "auth.openai.com",
        "sentinel.openai.com",
    }
    assert session.get_auth_headers()["origin"] == "https://auth.openai.com"
    assert session.get_chatgpt_headers()["oai-device-id"] == session.device_id
    assert session.get_sentinel_headers()["oai-session-id"] == session.oai_session_id

    session.close()
    assert created[0].closed is True


def test_circuit_breaker_stops_requests_after_a_403(monkeypatch):
    modules, _created = _replace_curl_session(monkeypatch)
    session = create_protocol_session(None)

    class Response:
        status_code = 403
        headers = {}

    session.session.get = lambda *_args, **_kwargs: Response()
    session.get("https://auth.openai.com/log-in")

    with pytest.raises(RuntimeError, match="熔断"):
        session.get("https://auth.openai.com/log-in")


def test_recovery_preflight_and_authorize_share_the_same_browser_session(monkeypatch):
    modules = load_upstream()
    seen = []

    class Session:
        proxy = "http://proxy:8080"
        device_id = "device"

        class Inner:
            def close(self):
                pass

        session = Inner()

    shared = Session()
    monkeypatch.setattr(modules.codex_oauth, "BrowserSession", lambda **_kwargs: shared)
    monkeypatch.setattr(
        modules.codex_oauth,
        "_bootstrap_authorize",
        lambda session, *_args, **_kwargs: seen.append(("authorize", id(session))),
    )

    result = modules.codex_oauth._bootstrap_session_with_retry(
        state="state",
        code_challenge="challenge",
        auth_url=None,
        proxy="http://proxy:8080",
        aether_preflight=lambda session: seen.append(("preflight", id(session))),
    )

    assert result is shared
    assert seen == [("preflight", id(shared)), ("authorize", id(shared))]
