import os
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("AETHER_OAUTH_WORKER_SHARED_SECRET", "test-worker-secret")
    from app import create_app

    application = create_app(testing=True)
    return application.test_client()


@pytest.fixture()
def auth_headers():
    return {"Authorization": "Bearer test-worker-secret"}


def test_health_is_public_and_does_not_expose_environment(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "service": "aether-codex-oauth-worker"}
    assert "test-worker-secret" not in response.get_data(as_text=True)


def test_private_routes_require_bearer_secret(client):
    response = client.post("/v1/preflight", json={})

    assert response.status_code == 401
    assert response.get_json()["error_code"] == "worker_unauthorized"


def test_recovery_request_rejects_missing_fields_without_echoing_body(client, auth_headers):
    response = client.post(
        "/v1/recoveries",
        headers=auth_headers,
        json={"email": "mail@example.com", "password": "mail-password"},
    )

    assert response.status_code == 400
    body = response.get_data(as_text=True)
    assert "mail-password" not in body
    assert response.get_json()["error_code"] == "invalid_request"


def test_recovery_job_status_never_serializes_input_secrets(client, auth_headers, monkeypatch):
    from aether_worker import jobs
    from aether_worker.models import OAuthCredentials

    def fake_recovery(_request, report_stage):
        report_stage("network_preflight", "正在检查网络")
        return OAuthCredentials(
            access_token="openai-access",
            refresh_token="openai-refresh",
            id_token="openai-id",
            expires_in=3600,
        )

    monkeypatch.setattr(jobs, "run_recovery", fake_recovery)
    response = client.post(
        "/v1/recoveries",
        headers=auth_headers,
        json={
            "email": "mail@example.com",
            "password": "mail-password",
            "client_id": "9188040d-6c67-4c5b-b112-36a304b66dad",
            "outlook_refresh_token": "outlook-refresh",
            "proxy": "socks5h://proxy-user:proxy-password@proxy:1080",
        },
    )

    assert response.status_code == 202
    job_id = response.get_json()["job_id"]
    payload = client.get(f"/v1/recoveries/{job_id}", headers=auth_headers).get_json()
    rendered = str(payload)
    for secret in (
        "mail-password",
        "outlook-refresh",
        "proxy-password",
        "openai-access",
        "openai-refresh",
        "openai-id",
    ):
        assert secret not in rendered
    assert payload["status"] in {"queued", "running", "succeeded"}


def test_terminal_credentials_are_returned_once_then_consumed(client, auth_headers, monkeypatch):
    from aether_worker import jobs
    from aether_worker.models import OAuthCredentials

    monkeypatch.setattr(
        jobs,
        "run_recovery",
        lambda _request, _report: OAuthCredentials("a", "r", "i", 3600),
    )
    created = client.post(
        "/v1/recoveries",
        headers=auth_headers,
        json={
            "email": "mail@example.com",
            "password": "pw",
            "client_id": "9188040d-6c67-4c5b-b112-36a304b66dad",
            "outlook_refresh_token": "refresh",
        },
    )
    job_id = created.get_json()["job_id"]

    import time

    for _ in range(50):
        result = client.delete(f"/v1/recoveries/{job_id}", headers=auth_headers)
        if result.status_code == 200:
            break
        time.sleep(0.01)
    assert result.status_code == 200
    assert result.get_json()["credentials"] == {
        "access_token": "a",
        "refresh_token": "r",
        "id_token": "i",
        "expires_in": 3600,
    }
    assert client.get(f"/v1/recoveries/{job_id}", headers=auth_headers).status_code == 404
