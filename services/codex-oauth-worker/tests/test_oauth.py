import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import RecoveryRequest, WorkerFailure
from aether_worker.oauth import classify_openai_failure, recover_codex


REQUEST = RecoveryRequest(
    email="mail@example.com",
    password="pw",
    client_id="9188040d-6c67-4c5b-b112-36a304b66dad",
    outlook_refresh_token="refresh",
)


def test_preflight_failure_stops_before_submit_email():
    calls = []

    def failed_preflight(_proxy):
        calls.append("preflight")
        raise WorkerFailure("network_auth_403", "Auth 出口 403", stage="network_preflight", http_status=403)

    with pytest.raises(WorkerFailure):
        recover_codex(
            REQUEST,
            lambda *_: None,
            preflight_runner=failed_preflight,
            protocol_runner=lambda *_: calls.append("oauth"),
        )
    assert calls == ["preflight"]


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
