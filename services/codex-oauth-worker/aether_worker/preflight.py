from __future__ import annotations

from dataclasses import dataclass

from .models import RecoveryStage, WorkerFailure
from .protocol_session import create_protocol_session
from .upstream_loader import load_upstream


_upstream = load_upstream()
_network_preflight = _upstream.openai_auth.network_preflight
_request_sentinel = _upstream.openai_auth.request_sentinel_token
_build_sentinel = _upstream.openai_auth.build_sentinel_header


@dataclass(frozen=True)
class PreflightCheck:
    name: str
    ok: bool
    http_status: int | None


@dataclass(frozen=True)
class PreflightResult:
    checks: tuple[PreflightCheck, ...]
    session: object


def _network_failure(error: Exception) -> WorkerFailure:
    text = str(error).lower()
    if "403" in text:
        if "chatgpt" in text:
            code = "network_chatgpt_403"
        elif "sentinel" in text:
            code = "network_sentinel_403"
        else:
            code = "network_auth_403"
        return WorkerFailure(
            code,
            "OpenAI 网络预检返回 403",
            stage=RecoveryStage.NETWORK_PREFLIGHT,
            http_status=403,
        )
    return WorkerFailure(
        "network_proxy_unreachable",
        "OpenAI 网络预检连接失败",
        stage=RecoveryStage.NETWORK_PREFLIGHT,
    )


def run_full_preflight(session) -> tuple[PreflightCheck, ...]:
    """Run the full vendored preflight without taking ownership of the Session."""
    try:
        source_checks = _network_preflight(session) or ()
    except WorkerFailure:
        raise
    except Exception as error:
        raise _network_failure(error) from error

    checks = tuple(
        PreflightCheck(name=str(name).removesuffix("-login").removesuffix("-frame"), ok=True, http_status=int(status))
        for name, status in source_checks
    )
    try:
        challenge = _request_sentinel(session, "authorize_continue")
        _build_sentinel(session, challenge, "authorize_continue")
    except WorkerFailure as error:
        if error.http_status == 403 or error.code == "risk_controlled":
            raise WorkerFailure(
                "network_sentinel_403",
                "Sentinel requirements 出口返回 403",
                stage=RecoveryStage.NETWORK_PREFLIGHT,
                http_status=error.http_status or 403,
            ) from error
        raise
    except Exception as error:
        text = str(error).lower()
        if "403" in text:
            raise WorkerFailure(
                "network_sentinel_403",
                "Sentinel requirements 出口返回 403",
                stage=RecoveryStage.NETWORK_PREFLIGHT,
                http_status=403,
            ) from error
        raise WorkerFailure(
            "network_proxy_unreachable",
            "Sentinel requirements 请求失败",
            stage=RecoveryStage.NETWORK_PREFLIGHT,
        ) from error

    return (*checks, PreflightCheck("sentinel-requirements", True, 200))


def run_preflight(proxy: str | None) -> PreflightResult:
    """Standalone preflight entry point; caller owns and closes the returned Session."""
    try:
        session = create_protocol_session(proxy)
    except Exception as error:
        raise WorkerFailure(
            "network_proxy_unreachable",
            "OAuth Worker 代理连接失败" if proxy else "服务器网络连接失败",
            stage=RecoveryStage.NETWORK_PREFLIGHT,
        ) from error
    try:
        return PreflightResult(run_full_preflight(session), session)
    except Exception:
        session.session.close()
        raise
