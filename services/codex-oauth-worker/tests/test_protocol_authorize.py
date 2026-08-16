import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import RecoveryRequest, WorkerFailure
from aether_worker.protocol.authorize import run_protocol_oauth


class Response:
    def __init__(self, status=200, payload=None, *, url="", headers=None):
        self.status_code = status
        self._payload = payload or {}
        self.text = ""
        self.url = url
        self.headers = headers or {}

    def json(self):
        return self._payload


class Session:
    def __init__(self):
        self.cookies = {}
        self.posts = []

    def get(self, url, **kwargs):
        if "oauth/authorize" in url:
            return Response(url="https://auth.openai.com/log-in")
        if "callback-step" in url:
            return Response(302, headers={"location": "http://localhost:1455/auth/callback?code=auth-code&state=test-state"})
        raise AssertionError(url)

    def post(self, url, **kwargs):
        self.posts.append(url)
        if url.endswith("/authorize/continue"):
            return Response(200)
        if url.endswith("/passwordless/send-otp"):
            return Response(200)
        if url.endswith("/email-otp/validate"):
            return Response(200, {"continue_url": "https://auth.openai.com/callback-step"})
        if url.endswith("/oauth/token"):
            return Response(200, {"access_token": "access", "refresh_token": "refresh", "id_token": "id", "expires_in": 3600})
        raise AssertionError(url)


def test_protocol_flow_sends_otp_after_bootstrap_and_returns_complete_tokens(monkeypatch):
    request = RecoveryRequest("mail@example.com", "pw", "client", "outlook-refresh")
    session = Session()
    stages = []
    monkeypatch.setattr("aether_worker.protocol.authorize.generate_state", lambda: "test-state")
    monkeypatch.setattr("aether_worker.protocol.authorize.build_sentinel_headers", lambda *_: {})
    monkeypatch.setattr("aether_worker.protocol.authorize.fetch_otp", lambda *_args, **_kwargs: "123456")

    result = run_protocol_oauth(request, session, lambda stage, _message=None: stages.append(str(stage)))

    assert result.access_token == "access"
    assert result.refresh_token == "refresh"
    assert result.id_token == "id"
    assert session.posts.index("https://auth.openai.com/api/accounts/authorize/continue") < session.posts.index("https://auth.openai.com/api/accounts/passwordless/send-otp")
    assert "waiting_mail" in stages


def test_protocol_flow_records_mail_cutoff_before_sending_otp(monkeypatch):
    request = RecoveryRequest("mail@example.com", "pw", "client", "outlook-refresh")
    session = Session()
    events = []
    original_post = session.post

    def timed_post(url, **kwargs):
        if url.endswith("/passwordless/send-otp"):
            events.append("send_otp")
        return original_post(url, **kwargs)

    session.post = timed_post
    monkeypatch.setattr("aether_worker.protocol.authorize.generate_state", lambda: "test-state")
    monkeypatch.setattr("aether_worker.protocol.authorize.build_sentinel_headers", lambda *_: {})
    monkeypatch.setattr("aether_worker.protocol.authorize.time.time", lambda: events.append("mail_cutoff") or 123.0)
    monkeypatch.setattr(
        "aether_worker.protocol.authorize.fetch_otp",
        lambda *_args, **_kwargs: events.append("fetch_otp") or "123456",
    )

    run_protocol_oauth(request, session, lambda *_: None)

    assert events.index("mail_cutoff") < events.index("send_otp") < events.index("fetch_otp")


def test_protocol_flow_rejects_callback_without_state(monkeypatch):
    request = RecoveryRequest("mail@example.com", "pw", "client", "outlook-refresh")
    session = Session()
    original_get = session.get

    def get_without_state(url, **kwargs):
        if "callback-step" in url:
            return Response(302, headers={"location": "http://localhost:1455/auth/callback?code=auth-code"})
        return original_get(url, **kwargs)

    session.get = get_without_state
    monkeypatch.setattr("aether_worker.protocol.authorize.generate_state", lambda: "test-state")
    monkeypatch.setattr("aether_worker.protocol.authorize.build_sentinel_headers", lambda *_: {})
    monkeypatch.setattr("aether_worker.protocol.authorize.fetch_otp", lambda *_args, **_kwargs: "123456")

    with pytest.raises(WorkerFailure) as error:
        run_protocol_oauth(request, session, lambda *_: None)

    assert error.value.code == "oauth_state_invalid"
