from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .models import OAuthCredentials, RecoveryRequest


ACCOUNT_ERROR_CODES = {
    "account_banned",
    "account_deactivated",
    "account_deleted",
}


def _walk_text(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(_walk_text(item) for item in value.values())
    if isinstance(value, list):
        return " ".join(_walk_text(item) for item in value)
    return str(value or "")


def classify_openai_failure(stage: str, status: int, payload: Any) -> str:
    error_code = ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            error_code = str(error.get("code") or "").lower()
        if not error_code:
            error_code = str(payload.get("code") or payload.get("error_code") or "").lower()
    if error_code in ACCOUNT_ERROR_CODES:
        return error_code
    text = _walk_text(payload).lower()
    if "phone-verification" in text or "phone_verification" in text or "verify phone" in text:
        return "phone_verification_required"
    if status == 403:
        return "risk_controlled"
    return {
        "sending_otp": "otp_send_failed",
        "validating_otp": "otp_invalid",
        "exchanging_token": "token_exchange_failed",
        "callback": "callback_failed",
    }.get(stage, "internal_error")


def recover_codex(
    request: RecoveryRequest,
    report_stage: Callable[[str, str | None], None],
) -> OAuthCredentials:
    from .upstream_adapter import run_recovery

    return run_recovery(request, report_stage)
