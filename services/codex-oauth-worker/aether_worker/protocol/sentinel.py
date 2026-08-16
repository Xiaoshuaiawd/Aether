from __future__ import annotations

import base64
import json
import random
import time
import uuid

from ..models import RecoveryStage, WorkerFailure
from ..preflight import SENTINEL_VERSION


USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36"
)
ERROR_PREFIX = "wQ8Lk5FbGpA2NcR9dShT6gYjU7VxZ4D"


def _encode(value) -> str:
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.b64encode(raw).decode()


def _fingerprint(device_id: str, attempt: int = 1, elapsed_ms: int = 0) -> list:
    now_ms = time.time() * 1000
    return [
        2560,
        time.strftime("%a %b %d %Y %H:%M:%S GMT+0000 (UTC)"),
        4294705152,
        attempt,
        USER_AGENT,
        f"https://sentinel.openai.com/sentinel/{SENTINEL_VERSION}/sdk.js",
        None,
        "en-US",
        "en-US,en",
        elapsed_ms or random.randint(1, 100),
        "webdriver−undefined",
        "cookie",
        "fetch",
        random.uniform(1000, 8000),
        device_id,
        "",
        8,
        now_ms - random.uniform(1000, 8000),
        0,
        0,
        1,
        0,
        0,
        0,
        1,
    ]


def _fnv1a(text: str) -> str:
    value = 2166136261
    for char in text:
        value ^= ord(char)
        value = (value * 16777619) & 0xFFFFFFFF
    value ^= value >> 16
    value = (value * 2246822507) & 0xFFFFFFFF
    value ^= value >> 13
    value = (value * 3266489909) & 0xFFFFFFFF
    value ^= value >> 16
    return f"{value & 0xFFFFFFFF:08x}"


def _requirements_token(device_id: str) -> str:
    return "gAAAAAC" + _encode(_fingerprint(device_id)) + "~S"


def _proof(seed: str, difficulty: str, device_id: str) -> str:
    started = time.monotonic()
    config = _fingerprint(device_id, 0, 0)
    for attempt in range(500_000):
        config[3] = attempt
        config[9] = round((time.monotonic() - started) * 1000)
        encoded = _encode(config)
        if _fnv1a(seed + encoded)[: len(difficulty)] <= difficulty:
            return "gAAAAAB" + encoded + "~S"
    return ERROR_PREFIX + _encode(["e"])


def build_sentinel_headers(session, flow: str = "authorize_continue") -> dict[str, str]:
    device_id = getattr(session, "aether_device_id", None) or str(uuid.uuid4())
    setattr(session, "aether_device_id", device_id)
    payload = {"p": _requirements_token(device_id), "id": device_id, "flow": flow}
    response = session.post(
        "https://sentinel.openai.com/backend-api/sentinel/req",
        headers={
            "Content-Type": "text/plain;charset=UTF-8",
            "Accept": "*/*",
            "Origin": "https://auth.openai.com",
            "Referer": "https://auth.openai.com/",
            "User-Agent": USER_AGENT,
        },
        data=json.dumps(payload, separators=(",", ":")),
        timeout=30,
    )
    status = int(response.status_code)
    if status == 403:
        raise WorkerFailure(
            "risk_controlled",
            "Sentinel challenge 被拒绝",
            stage=RecoveryStage.SENDING_OTP,
            http_status=403,
            manual_required=True,
        )
    if status != 200:
        raise WorkerFailure(
            "internal_error",
            f"Sentinel challenge 失败（HTTP {status}）",
            stage=RecoveryStage.SENDING_OTP,
            http_status=status,
        )
    challenge = response.json()
    if (challenge.get("turnstile") or {}).get("required") or (challenge.get("so") or {}).get("required"):
        raise WorkerFailure(
            "risk_controlled",
            "Sentinel 要求交互式风控验证",
            stage=RecoveryStage.SENDING_OTP,
            manual_required=True,
        )
    pow_data = challenge.get("proofofwork") or {}
    proof = (
        _proof(str(pow_data.get("seed") or ""), str(pow_data.get("difficulty") or ""), device_id)
        if pow_data.get("required")
        else _requirements_token(device_id)
    )
    header = json.dumps(
        {
            "p": proof,
            "t": "",
            "c": str(challenge.get("token") or ""),
            "id": device_id,
            "flow": flow,
        },
        separators=(",", ":"),
    )
    return {"openai-sentinel-token": header}

