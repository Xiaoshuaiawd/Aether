import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import RecoveryRequest, WorkerFailure
from aether_worker.outlook import fetch_otp


REQUEST = RecoveryRequest(
    email="mail@example.com",
    password="pw",
    client_id="9188040d-6c67-4c5b-b112-36a304b66dad",
    outlook_refresh_token="refresh",
    proxy="socks5h://proxy:1080",
)


class Response:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class GraphSession:
    def __init__(self, token_status=200, messages_status=200):
        self.token_status = token_status
        self.messages_status = messages_status
        self.proxies = None

    def post(self, *_args, **_kwargs):
        if self.token_status == 200:
            return Response(200, {"access_token": "graph-access", "expires_in": 3600})
        return Response(self.token_status, {"error": "invalid_grant"})

    def get(self, *_args, **_kwargs):
        if self.messages_status == 200:
            return Response(200, {"value": []})
        return Response(self.messages_status, {"error": "forbidden"})

    def close(self):
        pass


@pytest.mark.parametrize("status,code", [(401, "mail_auth_401"), (403, "mail_forbidden_403")])
def test_graph_token_errors_are_classified(status, code):
    with pytest.raises(WorkerFailure) as error:
        fetch_otp(REQUEST, after_timestamp=0, max_wait=0, session=GraphSession(status))
    assert error.value.code == code


def test_graph_session_is_forced_direct():
    graph = GraphSession()
    with pytest.raises(WorkerFailure) as error:
        fetch_otp(REQUEST, after_timestamp=0, max_wait=0, session=graph)
    assert error.value.code == "otp_timeout"
    assert graph.proxies == {}

