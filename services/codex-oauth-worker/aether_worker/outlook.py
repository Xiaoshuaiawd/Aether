from __future__ import annotations

import html
import re
import time
from datetime import datetime
from typing import Protocol
from urllib.parse import urlencode

from curl_cffi.requests import Session

from .models import RecoveryRequest, RecoveryStage, WorkerFailure


OTP_PATTERNS = (
    re.compile(r"(?:verification|security|验证码|驗證碼|code)[^0-9]{0,40}([0-9]{6})", re.I),
    re.compile(r"\b([0-9]{6})\b"),
)
DIRECT_PROXIES = {"all": ""}


class GraphSession(Protocol):
    proxies: dict | None
    def post(self, url: str, **kwargs): ...
    def get(self, url: str, **kwargs): ...
    def close(self) -> None: ...


def create_graph_session() -> Session:
    session = Session(proxies=DIRECT_PROXIES)
    session.timeout = 30
    return session


def _error_for_status(status: int, message: str) -> WorkerFailure:
    if status == 401:
        code = "mail_auth_401"
    elif status == 403:
        code = "mail_forbidden_403"
    else:
        code = "internal_error"
    return WorkerFailure(
        code,
        message,
        stage=RecoveryStage.WAITING_MAIL,
        http_status=status,
    )


def _message_timestamp(value: str) -> float:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0


def _extract_otp(message: dict, after_timestamp: float) -> str | None:
    received = _message_timestamp(str(message.get("receivedDateTime") or ""))
    if after_timestamp and received and received + 2 < after_timestamp:
        return None
    sender = ((message.get("from") or {}).get("emailAddress") or {}).get("address", "")
    subject = str(message.get("subject") or "")
    body = str((message.get("body") or {}).get("content") or "")
    preview = str(message.get("bodyPreview") or "")
    text = html.unescape(re.sub(r"<[^>]+>", " ", f"{subject} {preview} {body}"))
    if "openai" not in sender.lower() and "openai" not in text.lower() and "chatgpt" not in text.lower():
        return None
    for pattern in OTP_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def fetch_otp(
    request: RecoveryRequest,
    *,
    after_timestamp: float,
    max_wait: int = 90,
    poll_interval: float = 3,
    session: GraphSession | None = None,
) -> str:
    own_session = session is None
    graph = session or create_graph_session()
    graph.proxies = DIRECT_PROXIES.copy()
    try:
        token_response = graph.post(
            "https://login.microsoftonline.com/common/oauth2/v2.0/token",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            data=urlencode(
                {
                    "client_id": request.client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": request.outlook_refresh_token,
                    "scope": "https://graph.microsoft.com/Mail.Read offline_access",
                }
            ),
            proxies=DIRECT_PROXIES,
            timeout=30,
        )
        token_status = int(token_response.status_code)
        if token_status != 200:
            raise _error_for_status(token_status, f"Outlook 授权失败（HTTP {token_status}）")
        token_payload = token_response.json()
        access_token = str(token_payload.get("access_token") or "")
        if not access_token:
            raise WorkerFailure(
                "mail_auth_401",
                "Outlook 授权响应缺少 access token",
                stage=RecoveryStage.WAITING_MAIL,
                http_status=401,
            )

        deadline = time.monotonic() + max(0, max_wait)
        while True:
            response = graph.get(
                "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                    "Prefer": 'outlook.body-content-type="html"',
                },
                params={
                    "$top": "20",
                    "$orderby": "receivedDateTime desc",
                    "$select": "subject,from,receivedDateTime,bodyPreview,body",
                },
                proxies=DIRECT_PROXIES,
                timeout=30,
            )
            status = int(response.status_code)
            if status != 200:
                raise _error_for_status(status, f"Outlook 邮件读取失败（HTTP {status}）")
            payload = response.json()
            for message in payload.get("value", []) if isinstance(payload, dict) else []:
                if isinstance(message, dict) and (otp := _extract_otp(message, after_timestamp)):
                    return otp
            if time.monotonic() >= deadline:
                raise WorkerFailure(
                    "otp_timeout",
                    "等待 Outlook 验证码超时",
                    stage=RecoveryStage.WAITING_MAIL,
                )
            time.sleep(min(poll_interval, max(0, deadline - time.monotonic())))
    finally:
        if own_session:
            graph.close()
