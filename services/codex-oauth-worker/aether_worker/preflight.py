from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from curl_cffi.requests import Session

from .models import RecoveryStage, WorkerFailure


SENTINEL_VERSION = "20260219f9f6"
PREFLIGHT_TARGETS = (
    ("chatgpt", "https://chatgpt.com/login", "network_chatgpt_403"),
    ("auth", "https://auth.openai.com/log-in", "network_auth_403"),
    (
        "sentinel",
        f"https://sentinel.openai.com/backend-api/sentinel/frame.html?sv={SENTINEL_VERSION}",
        "network_sentinel_403",
    ),
)


class HttpSession(Protocol):
    def get(self, url: str, **kwargs): ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class PreflightCheck:
    name: str
    ok: bool
    http_status: int | None


@dataclass(frozen=True)
class PreflightResult:
    checks: tuple[PreflightCheck, ...]
    session: HttpSession


def create_openai_session(proxy: str | None) -> Session:
    session = Session(
        impersonate="chrome",
        proxies={"http": proxy, "https": proxy} if proxy else {"all": ""},
    )
    session.timeout = 30
    return session


def run_preflight(
    proxy: str | None,
    *,
    session_factory: Callable[[str | None], HttpSession] = create_openai_session,
    sentinel_runner: Callable[[HttpSession], object] | None = None,
) -> PreflightResult:
    try:
        session = session_factory(proxy)
    except Exception as error:
        raise WorkerFailure(
            "network_proxy_unreachable",
            "OAuth Worker 代理连接失败" if proxy else "服务器网络连接失败",
            stage=RecoveryStage.NETWORK_PREFLIGHT,
        ) from error

    checks: list[PreflightCheck] = []
    try:
        for name, url, forbidden_code in PREFLIGHT_TARGETS:
            try:
                response = session.get(
                    url,
                    headers={"Accept": "text/html,application/xhtml+xml"},
                    allow_redirects=True,
                    timeout=30,
                )
            except Exception as error:
                raise WorkerFailure(
                    "network_proxy_unreachable",
                    f"{name} 网络连接失败",
                    stage=RecoveryStage.NETWORK_PREFLIGHT,
                ) from error
            status = int(getattr(response, "status_code", 0) or 0)
            checks.append(PreflightCheck(name, status < 400, status or None))
            if status == 403:
                raise WorkerFailure(
                    forbidden_code,
                    f"{name} 出口返回 403",
                    stage=RecoveryStage.NETWORK_PREFLIGHT,
                    http_status=403,
                )
            if status >= 400:
                raise WorkerFailure(
                    "network_proxy_unreachable",
                    f"{name} 预检失败（HTTP {status}）",
                    stage=RecoveryStage.NETWORK_PREFLIGHT,
                    http_status=status,
                )
        if sentinel_runner is None:
            from .protocol.sentinel import build_sentinel_headers

            sentinel_runner = build_sentinel_headers
        try:
            sentinel_runner(session)
        except WorkerFailure as error:
            if error.http_status == 403 or error.code == "risk_controlled":
                raise WorkerFailure(
                    "network_sentinel_403",
                    "sentinel requirements 出口返回 403",
                    stage=RecoveryStage.NETWORK_PREFLIGHT,
                    http_status=error.http_status or 403,
                ) from error
            raise
        return PreflightResult(tuple(checks), session)
    except Exception:
        session.close()
        raise
