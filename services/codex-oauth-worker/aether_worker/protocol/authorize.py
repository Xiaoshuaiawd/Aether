from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import uuid
from urllib.parse import parse_qs, urlencode, urlparse

from ..models import OAuthCredentials, RecoveryRequest, RecoveryStage, WorkerFailure
from ..oauth import classify_openai_failure
from ..outlook import fetch_otp
from .sentinel import USER_AGENT, build_sentinel_headers


CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
AUTHORIZE_URL = "https://auth.openai.com/oauth/authorize"
TOKEN_URL = "https://auth.openai.com/oauth/token"
REDIRECT_URI = "http://localhost:1455/auth/callback"
SCOPE = "openid email profile offline_access"


def generate_state() -> str:
    return secrets.token_urlsafe(24)


def generate_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def _json(response) -> dict:
    try:
        payload = response.json()
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _auth_headers(referer: str) -> dict[str, str]:
    return {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": "https://auth.openai.com",
        "Referer": referer,
        "User-Agent": USER_AGENT,
    }


def _post_json(session, url: str, payload: dict, referer: str, sentinel: bool = False):
    headers = _auth_headers(referer)
    if sentinel:
        headers.update(build_sentinel_headers(session))
    return session.post(
        url,
        headers=headers,
        data=json.dumps(payload, separators=(",", ":")),
        allow_redirects=False,
        timeout=30,
    )


def _raise_openai(stage: str, response, fallback: str) -> None:
    status = int(response.status_code)
    payload = _json(response)
    code = classify_openai_failure(stage, status, payload)
    manual = code in {"phone_verification_required", "risk_controlled"}
    raise WorkerFailure(
        code,
        fallback,
        stage=stage,
        http_status=status,
        manual_required=manual,
    )


def _find_link(payload) -> str:
    keys = ("callback_url", "redirect_url", "authorization_url", "auth_url", "continue_url", "url", "next", "location")
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, str) and value:
                return "https://auth.openai.com" + value if value.startswith("/") else value
        for value in payload.values():
            if found := _find_link(value):
                return found
    if isinstance(payload, list):
        for value in payload:
            if found := _find_link(value):
                return found
    return ""


def _callback(session, url: str, expected_state: str) -> str:
    for _ in range(20):
        parsed = urlparse(url)
        if parsed.hostname in {"localhost", "127.0.0.1"} and parsed.path == "/auth/callback":
            query = parse_qs(parsed.query)
            if query.get("state", [""])[0] != expected_state:
                raise WorkerFailure("oauth_state_invalid", "OAuth state 不匹配", stage="callback")
            code = query.get("code", [""])[0]
            if not code:
                raise WorkerFailure("callback_failed", "OAuth callback 缺少 code", stage="callback")
            return code
        response = session.get(url, headers={"User-Agent": USER_AGENT}, allow_redirects=False, timeout=30)
        location = response.headers.get("location") or response.headers.get("Location")
        if not location:
            _raise_openai("callback", response, "无法取得 OAuth callback")
        url = location if location.startswith("http") else "https://auth.openai.com" + location
    raise WorkerFailure("callback_failed", "OAuth callback 重定向过多", stage="callback")


def run_protocol_oauth(request: RecoveryRequest, session, report_stage) -> OAuthCredentials:
    state = generate_state()
    verifier, challenge = generate_pkce()
    device_id = getattr(session, "aether_device_id", None) or str(uuid.uuid4())
    setattr(session, "aether_device_id", device_id)
    authorize = AUTHORIZE_URL + "?" + urlencode(
        {
            "client_id": CLIENT_ID,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPE,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "login",
            "id_token_add_organizations": "true",
            "codex_cli_simplified_flow": "true",
            "ext-oai-did": device_id,
            "screen_hint": "login_or_signup",
        }
    )
    bootstrap = session.get(authorize, headers={"User-Agent": USER_AGENT}, allow_redirects=True, timeout=30)
    if int(bootstrap.status_code) >= 400:
        _raise_openai("network_preflight", bootstrap, "Codex authorize 初始化失败")

    report_stage(RecoveryStage.SENDING_OTP, "正在发送邮箱验证码")
    submitted = _post_json(
        session,
        "https://auth.openai.com/api/accounts/authorize/continue",
        {"username": {"kind": "email", "value": request.email}},
        "https://auth.openai.com/log-in",
        sentinel=True,
    )
    if int(submitted.status_code) not in (200, 204):
        _raise_openai("sending_otp", submitted, "提交邮箱失败")
    otp_requested_after = time.time()
    sent = session.post(
        "https://auth.openai.com/api/accounts/passwordless/send-otp",
        headers=_auth_headers("https://auth.openai.com/log-in"),
        data=None,
        allow_redirects=False,
        timeout=30,
    )
    if int(sent.status_code) >= 300:
        _raise_openai("sending_otp", sent, "发送邮箱验证码失败")

    report_stage(RecoveryStage.WAITING_MAIL, "正在等待 Outlook 验证码")
    otp = fetch_otp(request, after_timestamp=otp_requested_after, max_wait=90)
    report_stage(RecoveryStage.VALIDATING_OTP, "正在验证邮箱验证码")
    validated = _post_json(
        session,
        "https://auth.openai.com/api/accounts/email-otp/validate",
        {"code": otp},
        "https://auth.openai.com/email-verification",
        sentinel=False,
    )
    if int(validated.status_code) != 200:
        _raise_openai("validating_otp", validated, "邮箱验证码验证失败")
    payload = _json(validated)
    link = _find_link(payload)
    if not link:
        link = validated.headers.get("location") or validated.headers.get("Location") or ""
    if not link:
        code = classify_openai_failure("validating_otp", 200, payload)
        manual = code in {"phone_verification_required", "risk_controlled"}
        raise WorkerFailure(code, "验证码通过但未返回授权链接", stage="callback", manual_required=manual)
    code = _callback(session, link, state)

    report_stage(RecoveryStage.EXCHANGING_TOKEN, "正在交换 OAuth token")
    token_response = session.post(
        TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json", "User-Agent": USER_AGENT},
        data=urlencode(
            {
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
            }
        ),
        timeout=30,
    )
    if int(token_response.status_code) != 200:
        _raise_openai("exchanging_token", token_response, "OAuth token 交换失败")
    tokens = _json(token_response)
    required = ("access_token", "refresh_token", "id_token")
    if any(not str(tokens.get(key) or "") for key in required):
        raise WorkerFailure("token_exchange_failed", "OAuth token 响应不完整", stage=RecoveryStage.EXCHANGING_TOKEN)
    return OAuthCredentials(
        str(tokens["access_token"]),
        str(tokens["refresh_token"]),
        str(tokens["id_token"]),
        int(tokens.get("expires_in") or 0) or None,
    )
