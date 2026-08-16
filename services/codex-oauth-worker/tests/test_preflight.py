import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import WorkerFailure
from aether_worker.preflight import create_openai_session, run_preflight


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


def test_auth_403_reports_exact_preflight_node():
    session = Session([200, 403])

    with pytest.raises(WorkerFailure) as error:
        run_preflight("socks5h://proxy:1080", session_factory=lambda _proxy: session)

    assert error.value.code == "network_auth_403"
    assert error.value.http_status == 403
    assert len(session.urls) == 2


def test_sentinel_403_reports_exact_preflight_node():
    session = Session([200, 200, 403])

    with pytest.raises(WorkerFailure) as error:
        run_preflight(None, session_factory=lambda _proxy: session)

    assert error.value.code == "network_sentinel_403"


def test_sentinel_requirements_403_is_part_of_preflight():
    session = Session([200, 200, 200])
    calls = []

    def requirements(_session):
        calls.append("requirements")
        raise WorkerFailure(
            "risk_controlled",
            "Sentinel challenge 被拒绝",
            stage="sending_otp",
            http_status=403,
            manual_required=True,
        )

    with pytest.raises(WorkerFailure) as error:
        run_preflight(None, session_factory=lambda _proxy: session, sentinel_runner=requirements)

    assert calls == ["requirements"]
    assert error.value.code == "network_sentinel_403"
    assert error.value.stage == "network_preflight"


def test_configured_proxy_failure_never_retries_direct():
    requested_proxies = []

    def factory(proxy):
        requested_proxies.append(proxy)
        raise RuntimeError("proxy connect failed")

    with pytest.raises(WorkerFailure) as error:
        run_preflight("http://user:pass@proxy:8080", session_factory=factory)

    assert error.value.code == "network_proxy_unreachable"
    assert requested_proxies == ["http://user:pass@proxy:8080"]


def test_openai_session_ignores_environment_proxy_fallback():
    session = create_openai_session("http://proxy:8080")
    try:
        assert session.proxies == {"http": "http://proxy:8080", "https": "http://proxy:8080"}
    finally:
        session.close()

    direct = create_openai_session(None)
    try:
        assert direct.proxies == {"all": ""}
    finally:
        direct.close()
