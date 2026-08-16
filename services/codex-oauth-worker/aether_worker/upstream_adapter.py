from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .models import OAuthCredentials, RecoveryRequest, RecoveryStage, WorkerFailure
from .outlook import fetch_otp
from .preflight import run_full_preflight
from .upstream_loader import load_upstream


run_codex_oauth = load_upstream().codex_oauth.run_codex_oauth

_STAGE_MESSAGES = {
    RecoveryStage.NETWORK_PREFLIGHT: "正在检查 ChatGPT、Auth 和 Sentinel",
    RecoveryStage.SENDING_OTP: "正在发送邮箱验证码",
    RecoveryStage.WAITING_MAIL: "正在等待 Outlook 验证码",
    RecoveryStage.VALIDATING_OTP: "正在验证邮箱验证码",
    RecoveryStage.EXCHANGING_TOKEN: "正在交换 OAuth token",
}

_FAILURE_MESSAGES = {
    "account_banned": "OpenAI 账号已封禁",
    "account_deactivated": "OpenAI 账号已停用",
    "account_deleted": "OpenAI 账号已删除",
    "mail_auth_401": "Outlook 邮箱授权失败（HTTP 401）",
    "mail_forbidden_403": "Outlook 邮件读取被拒绝（HTTP 403）",
    "network_chatgpt_403": "ChatGPT 网络预检返回 403",
    "network_auth_403": "Auth 网络预检返回 403",
    "network_sentinel_403": "Sentinel 网络预检返回 403",
    "network_proxy_unreachable": "Worker 代理不可达，未回退直连",
    "phone_verification_required": "该账号需要手机号验证，无法自动恢复",
    "otp_timeout": "等待 Outlook 验证码超时",
    "otp_invalid": "邮箱验证码无效或已过期",
    "otp_send_failed": "发送邮箱验证码失败",
    "oauth_state_invalid": "OAuth state 校验失败",
    "callback_failed": "OAuth callback 处理失败",
    "token_exchange_failed": "OAuth token 交换失败",
    "oauth_skipped": "OAuth 恢复任务被跳过",
    "risk_controlled": "OpenAI 请求被风控拦截",
    "internal_error": "OAuth Worker 内部错误",
}


def build_otp_provider(request: RecoveryRequest):
    def otp_provider(_email: str, *, after_ts: float) -> str:
        return fetch_otp(request, after_timestamp=after_ts)

    return otp_provider


def _failure_code(result: dict[str, Any], stage: str) -> str:
    explicit = str(result.get("error_code") or "").strip()
    if explicit:
        return explicit
    status = str(result.get("status") or "").lower()
    http_status = result.get("http_status")
    if status == "skipped":
        return "oauth_skipped"
    if status == "deactivated":
        return "account_banned" if http_status == 403 else "account_deactivated"
    if http_status == 403:
        return "risk_controlled"
    return {
        RecoveryStage.NETWORK_PREFLIGHT: "network_proxy_unreachable",
        RecoveryStage.SENDING_OTP: "otp_send_failed",
        RecoveryStage.WAITING_MAIL: "otp_timeout",
        RecoveryStage.VALIDATING_OTP: "otp_invalid",
        RecoveryStage.EXCHANGING_TOKEN: "token_exchange_failed",
    }.get(stage, "internal_error")


def map_upstream_result(result: Any, *, stage: str = RecoveryStage.FAILED) -> OAuthCredentials:
    if not isinstance(result, dict):
        raise WorkerFailure(
            "internal_error",
            _FAILURE_MESSAGES["internal_error"],
            stage=RecoveryStage.FAILED,
        )

    credentials = result.get("credentials")
    if result.get("ok") is True and result.get("status") == "success":
        if not isinstance(credentials, dict):
            credentials = {}
        access_token = str(credentials.get("access_token") or "")
        refresh_token = str(credentials.get("refresh_token") or "")
        id_token = str(credentials.get("id_token") or "")
        if not access_token or not refresh_token or not id_token:
            raise WorkerFailure(
                "token_exchange_failed",
                _FAILURE_MESSAGES["token_exchange_failed"],
                stage=RecoveryStage.EXCHANGING_TOKEN,
            )
        expires_in = credentials.get("expires_in")
        if expires_in is None:
            expires_at = credentials.get("expires_at")
            if isinstance(expires_at, (int, float)):
                import time

                expires_in = max(0, int(expires_at - time.time()))
        return OAuthCredentials(
            access_token=access_token,
            refresh_token=refresh_token,
            id_token=id_token,
            expires_in=int(expires_in) if isinstance(expires_in, (int, float)) else None,
        )

    failure_stage = str(result.get("error_stage") or stage)
    code = _failure_code(result, failure_stage)
    http_status = result.get("http_status")
    manual_required = code == "phone_verification_required"
    raise WorkerFailure(
        code,
        _FAILURE_MESSAGES.get(code, _FAILURE_MESSAGES["internal_error"]),
        stage=failure_stage,
        http_status=int(http_status) if isinstance(http_status, int) else None,
        manual_required=manual_required,
    )


def run_recovery(
    request: RecoveryRequest,
    report_stage: Callable[[str, str | None], None],
) -> OAuthCredentials:
    current_stage = RecoveryStage.NETWORK_PREFLIGHT

    def stage_callback(stage: str) -> None:
        nonlocal current_stage
        current_stage = stage
        report_stage(stage, _STAGE_MESSAGES.get(stage))

    result = run_codex_oauth(
        request.email,
        otp_provider=build_otp_provider(request),
        proxy=request.proxy,
        force=True,
        persist_local=False,
        deactivate_on_post_otp_403=False,
        deactivate_on_otp_timeout=False,
        driver_override="protocol",
        auth_source_override="local",
        aether_preflight=run_full_preflight,
        aether_stage_callback=stage_callback,
    )
    return map_upstream_result(result, stage=current_stage)
