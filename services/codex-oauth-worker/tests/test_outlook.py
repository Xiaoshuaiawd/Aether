import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import RecoveryRequest, WorkerFailure
from aether_worker.outlook import create_graph_session, fetch_otp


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
        self.request_proxies = []

    def post(self, *_args, **kwargs):
        self.request_proxies.append(kwargs.get("proxies"))
        if self.token_status == 200:
            return Response(200, {"access_token": "graph-access", "expires_in": 3600})
        return Response(self.token_status, {"error": "invalid_grant"})

    def get(self, *_args, **kwargs):
        self.request_proxies.append(kwargs.get("proxies"))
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
    assert graph.proxies == {"all": ""}
    assert graph.request_proxies == [{"all": ""}, {"all": ""}]


def test_default_graph_session_ignores_environment_proxies():
    graph = create_graph_session()
    try:
        assert graph.proxies == {"all": ""}
    finally:
        graph.close()


def test_graph_direct_request_bypasses_environment_proxy(monkeypatch):
    hits = {"origin": 0, "proxy": 0}

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            hits["origin"] += 1
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *_args):
            pass

    class Proxy(BaseHTTPRequestHandler):
        def do_GET(self):
            hits["proxy"] += 1
            self.send_response(502)
            self.end_headers()

        def log_message(self, *_args):
            pass

    origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    for server in (origin, proxy):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy.server_port}")
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{proxy.server_port}")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    graph = create_graph_session()
    try:
        response = graph.get(
            f"http://127.0.0.1:{origin.server_port}/",
            proxies={"all": ""},
            timeout=3,
        )
        assert response.status_code == 200
        assert hits == {"origin": 1, "proxy": 0}
    finally:
        graph.close()
        origin.shutdown()
        proxy.shutdown()
