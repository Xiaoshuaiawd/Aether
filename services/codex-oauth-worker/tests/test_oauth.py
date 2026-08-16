import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import OAuthCredentials, RecoveryRequest, WorkerFailure
from aether_worker.oauth import classify_openai_failure, recover_codex


REQUEST = RecoveryRequest(
    email="mail@example.com",
    password="pw",
    client_id="9188040d-6c67-4c5b-b112-36a304b66dad",
    outlook_refresh_token="refresh",
)


SUCCESS = {
    "status": "success",
    "ok": True,
    "credentials": {
        "access_token": "access",
        "refresh_token": "refresh",
        "id_token": "identity",
        "expires_in": 3600,
    },
}


def test_production_recovery_uses_vendored_adapter(monkeypatch):
    from aether_worker import upstream_adapter

    monkeypatch.setattr(upstream_adapter, "run_recovery", lambda *_args: OAuthCredentials("a", "r", "i", 1))

    assert recover_codex(REQUEST, lambda *_: None) == OAuthCredentials("a", "r", "i", 1)


def test_adapter_forces_protocol_local_without_persistence(monkeypatch):
    from aether_worker import upstream_adapter

    captured = {}
    monkeypatch.setattr(
        upstream_adapter,
        "run_codex_oauth",
        lambda email, **kwargs: captured.update({"email": email, **kwargs}) or SUCCESS,
    )

    result = upstream_adapter.run_recovery(REQUEST, lambda *_: None)

    assert result == OAuthCredentials("access", "refresh", "identity", 3600)
    assert captured["email"] == REQUEST.email
    assert captured["proxy"] is None
    assert captured["force"] is True
    assert captured["persist_local"] is False
    assert captured["driver_override"] == "protocol"
    assert captured["auth_source_override"] == "local"
    assert callable(captured["aether_preflight"])


def test_adapter_binds_graph_otp_to_recovery_request(monkeypatch):
    from aether_worker import upstream_adapter

    captured = {}
    monkeypatch.setattr(
        upstream_adapter,
        "fetch_otp",
        lambda request, *, after_timestamp: captured.update(
            {"request": request, "after_timestamp": after_timestamp}
        )
        or "123456",
    )

    provider = upstream_adapter.build_otp_provider(REQUEST)

    assert provider(REQUEST.email, after_ts=123.0) == "123456"
    assert captured == {"request": REQUEST, "after_timestamp": 123.0}


@pytest.mark.parametrize(
    "result,code,http_status",
    [
        ({"status": "deactivated", "error_code": "account_banned"}, "account_banned", None),
        ({"status": "failed", "error_code": "mail_auth_401", "http_status": 401}, "mail_auth_401", 401),
        ({"status": "failed", "error_code": "network_auth_403", "http_status": 403}, "network_auth_403", 403),
        ({"status": "skipped"}, "oauth_skipped", None),
    ],
)
def test_adapter_preserves_precise_upstream_failure(result, code, http_status):
    from aether_worker.upstream_adapter import map_upstream_result

    with pytest.raises(WorkerFailure) as error:
        map_upstream_result(result)

    assert error.value.code == code
    assert error.value.http_status == http_status


def test_adapter_rejects_incomplete_success():
    from aether_worker.upstream_adapter import map_upstream_result

    with pytest.raises(WorkerFailure) as error:
        map_upstream_result({"status": "success", "ok": True, "credentials": {"access_token": "only"}})

    assert error.value.code == "token_exchange_failed"


def test_adapter_uses_upstream_error_stage_for_classification():
    from aether_worker.upstream_adapter import map_upstream_result

    with pytest.raises(WorkerFailure) as error:
        map_upstream_result({"status": "failed", "error_stage": "sending_otp"})

    assert error.value.code == "otp_send_failed"
    assert error.value.stage == "sending_otp"


@pytest.mark.parametrize(
    "payload,expected",
    [
        ({"error": {"code": "account_banned"}}, "account_banned"),
        ({"error": {"code": "account_deactivated"}}, "account_deactivated"),
        ({"error": {"code": "account_deleted"}}, "account_deleted"),
    ],
)
def test_explicit_account_codes_are_preserved(payload, expected):
    assert classify_openai_failure("validating_otp", 403, payload) == expected


def test_plain_403_is_risk_control_not_account_ban():
    assert classify_openai_failure("validating_otp", 403, {"error": "blocked"}) == "risk_controlled"


def test_phone_requirement_is_manual_required():
    assert classify_openai_failure("validating_otp", 200, {"next": "phone-verification"}) == "phone_verification_required"


def test_send_otp_failure_has_precise_code():
    assert classify_openai_failure("sending_otp", 500, {"error": "upstream"}) == "otp_send_failed"
