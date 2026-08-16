from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any


class RecoveryStage(StrEnum):
    QUEUED = "queued"
    NETWORK_PREFLIGHT = "network_preflight"
    SENDING_OTP = "sending_otp"
    WAITING_MAIL = "waiting_mail"
    VALIDATING_OTP = "validating_otp"
    EXCHANGING_TOKEN = "exchanging_token"
    SUCCEEDED = "succeeded"
    MANUAL_REQUIRED = "manual_required"
    FAILED = "failed"


class RecoveryStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    MANUAL_REQUIRED = "manual_required"
    FAILED = "failed"


TERMINAL_STATUSES = {
    RecoveryStatus.SUCCEEDED,
    RecoveryStatus.MANUAL_REQUIRED,
    RecoveryStatus.FAILED,
}


@dataclass(frozen=True)
class RecoveryRequest:
    email: str
    password: str
    client_id: str
    outlook_refresh_token: str
    proxy: str | None = None

    @classmethod
    def from_json(cls, payload: Any) -> "RecoveryRequest":
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        values: dict[str, str | None] = {}
        for field in ("email", "password", "client_id", "outlook_refresh_token"):
            value = payload.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"缺少必填字段: {field}")
            values[field] = value.strip()
        proxy = payload.get("proxy")
        if proxy is not None and not isinstance(proxy, str):
            raise ValueError("proxy 必须是字符串或 null")
        values["proxy"] = proxy.strip() if isinstance(proxy, str) and proxy.strip() else None
        return cls(**values)


@dataclass(frozen=True)
class OAuthCredentials:
    access_token: str
    refresh_token: str
    id_token: str
    expires_in: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class WorkerFailure(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        stage: str,
        http_status: int | None = None,
        manual_required: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message
        self.stage = stage
        self.http_status = http_status
        self.manual_required = manual_required


def safe_error_message(error: BaseException) -> str:
    if isinstance(error, WorkerFailure):
        return error.safe_message[:500]
    return "Worker 内部错误"

