from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from .models import OAuthCredentials, RecoveryRequest, RecoveryStage, WorkerFailure
from .preflight import run_preflight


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
    *,
    preflight_runner=run_preflight,
    protocol_runner=None,
) -> OAuthCredentials:
    report_stage(RecoveryStage.NETWORK_PREFLIGHT, "正在检查 ChatGPT、Auth 和 Sentinel")
    preflight = preflight_runner(request.proxy)
    try:
        if protocol_runner is None:
            from .protocol.authorize import run_protocol_oauth

            protocol_runner = run_protocol_oauth
        credentials = protocol_runner(request, preflight.session, report_stage)
        if isinstance(credentials, OAuthCredentials):
            return credentials
        if isinstance(credentials, dict):
            return OAuthCredentials(
                access_token=str(credentials.get("access_token") or ""),
                refresh_token=str(credentials.get("refresh_token") or ""),
                id_token=str(credentials.get("id_token") or ""),
                expires_in=credentials.get("expires_in"),
            )
        raise WorkerFailure("internal_error", "OAuth 返回格式无效", stage=RecoveryStage.FAILED)
    finally:
        preflight.session.close()
