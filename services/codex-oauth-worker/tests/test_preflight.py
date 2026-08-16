import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import WorkerFailure
from aether_worker.preflight import run_full_preflight
from aether_worker.protocol_session import create_protocol_session


class Response:
    def __init__(self, status_code):
        self.status_code = status_code
        self.text = "blocked" if status_code >= 400 else "ok"


class Session:
    def __init__(self, statuses):
        self.statuses = iter(statuses)
        self.urls = []

    def get(self, url, **_kwargs):
        self.urls.append(url)
        return Response(next(self.statuses))

    def close(self):
        pass


def test_auth_403_reports_exact_preflight_node(monkeypatch):
    session = Session([200, 403])
    from aether_worker import preflight

    monkeypatch.setattr(preflight, "_network_preflight", lambda _session: (_ for _ in ()).throw(RuntimeError("auth-login status=403")))

    with pytest.raises(WorkerFailure) as error:
        run_full_preflight(session)

    assert error.value.code == "network_auth_403"
    assert error.value.http_status == 403


def test_sentinel_403_reports_exact_preflight_node(monkeypatch):
    session = Session([200, 200, 403])
    from aether_worker import preflight

    monkeypatch.setattr(preflight, "_network_preflight", lambda _session: (("chatgpt-login", 200), ("auth-login", 200), ("sentinel-frame", 200)))
    monkeypatch.setattr(preflight, "_request_sentinel", lambda *_args: (_ for _ in ()).throw(RuntimeError("HTTP 403")))

    with pytest.raises(WorkerFailure) as error:
        run_full_preflight(session)

    assert error.value.code == "network_sentinel_403"


def test_sentinel_requirements_403_is_part_of_preflight(monkeypatch):
    session = Session([200, 200, 200])
    from aether_worker import preflight

    monkeypatch.setattr(preflight, "_network_preflight", lambda _session: (("chatgpt-login", 200), ("auth-login", 200), ("sentinel-frame", 200)))
    monkeypatch.setattr(preflight, "_request_sentinel", lambda *_args: {"token": "challenge"})
    monkeypatch.setattr(preflight, "_build_sentinel", lambda *_args: (_ for _ in ()).throw(RuntimeError("status=403")))
    with pytest.raises(WorkerFailure) as error:
        run_full_preflight(session)

    assert error.value.code == "network_sentinel_403"
    assert error.value.stage == "network_preflight"


def test_session_factory_uses_explicit_direct_mode(monkeypatch):
    from aether_worker import protocol_session

    seen = []
    monkeypatch.setattr(protocol_session, "_browser_session", lambda **kwargs: seen.append(kwargs) or object())

    create_protocol_session(None)
    create_protocol_session("http://proxy:8080")

    assert seen == [
        {"proxy": "", "detect_exit_geo": True},
        {"proxy": "http://proxy:8080", "detect_exit_geo": True},
    ]
