#!/usr/bin/env python3
"""Vendor the audited Codex protocol dependency closure into the Worker."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path, PurePosixPath


SOURCE_COMMIT = "e04d1c67b069e14683500209679ffbd085e2512c"
FILES = (
    "config/__init__.py",
    "config/browser.py",
    "config/codex.py",
    "config/env_loader.py",
    "config/humanize.py",
    "config/openai_protocol.py",
    "config/proxy.py",
    "core/__init__.py",
    "core/codex_oauth.py",
    "core/humanize.py",
    "core/openai_auth.py",
    "core/otp_utils.py",
    "core/session.py",
    "core/sentinel.py",
    "core/sentinel_runner.py",
    "sentinel/sdk.js",
    "sentinel/sentinel-runner.js",
    "LICENSE",
)

WORKER_ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_ROOT = WORKER_ROOT / "aether_worker" / "upstream"
MANIFEST_PATH = UPSTREAM_ROOT / "UPSTREAM_MANIFEST.json"

COMPAT_CONFIG_INIT = '''# -*- coding: utf-8 -*-
"""Minimal Aether compatibility exports for the vendored protocol modules.

This package intentionally excludes registration, browser-driver, mailbox-pool,
CPA, Sub2, database, and WebUI configuration entry points.
"""

from . import browser, codex, humanize, openai_protocol, proxy
from .browser import (
    ACCEPT_LANGUAGE,
    CHROME_FULL_VERSION,
    CHROME_MAJOR,
    DEVICE_MEMORY,
    DOCUMENT_KEY_SAMPLES,
    HARDWARE_CONCURRENCY,
    IMPERSONATE,
    JS_HEAP_SIZE_LIMIT,
    NAVIGATOR_LANGUAGE,
    NAVIGATOR_LANGUAGES,
    NAVIGATOR_PROTO_SAMPLES,
    REQUEST_TIMEOUT,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    SEC_CH_UA,
    SEC_CH_UA_ARCH,
    SEC_CH_UA_BITNESS,
    SEC_CH_UA_FULL_VERSION_LIST,
    SEC_CH_UA_MOBILE,
    SEC_CH_UA_MODEL,
    SEC_CH_UA_PLATFORM,
    SEC_CH_UA_PLATFORM_VERSION,
    SEND_HIGH_ENTROPY_CLIENT_HINTS,
    TIMEZONE_IANA,
    TIMEZONE_NAME,
    TIMEZONE_OFFSET_MINUTES,
    USER_AGENT,
    WINDOW_FEATURE_FLAGS,
    WINDOW_KEY_SAMPLES,
    pick_browser_profile,
    validate_browser_profile,
)
from .openai_protocol import (
    OAI_CLIENT_BUILD_NUMBER,
    OAI_CLIENT_VERSION,
    OPENAI_BUILD_ID,
    SENTINEL_SV,
)
from .proxy import pick_proxy

__all__ = [name for name in globals() if not name.startswith("_")]
'''.encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(source: Path, *args: str) -> str:
    result = subprocess.run(
        ("git", "-C", str(source), *args),
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _validate_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise ValueError(f"unsafe allowlisted path: {value}")
    return path


def _source_bytes(source: Path, relative: str) -> bytes:
    safe_path = _validate_relative_path(relative)
    path = source.joinpath(*safe_path.parts)
    if path.is_symlink():
        raise RuntimeError(f"refusing symlinked source file: {relative}")
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.read_bytes()


def _vendored_bytes(relative: str, source_data: bytes) -> tuple[bytes, str]:
    if relative == "config/__init__.py":
        return COMPAT_CONFIG_INIT, "patched"
    if relative == "core/openai_auth.py":
        text = source_data.decode("utf-8")
        text = _replace_once(
            text,
            "def network_preflight(session: BrowserSession) -> None:\n",
            "def network_preflight(session: BrowserSession) -> tuple[tuple[str, int], ...]:\n",
            relative,
        )
        text = _replace_once(
            text,
            "    for label, fn in checks:\n",
            "    completed = []\n    for label, fn in checks:\n",
            relative,
        )
        text = _replace_once(
            text,
            "                    raise RuntimeError(f\"{label} status={resp.status_code}, body={(getattr(resp, 'text', '') or '')[:180]}\")\n                break\n",
            "                    raise RuntimeError(f\"{label} status={resp.status_code}, body={(getattr(resp, 'text', '') or '')[:180]}\")\n                completed.append((label, int(resp.status_code)))\n                break\n",
            relative,
        )
        text = _replace_once(
            text,
            "        else:\n            raise last_exc if last_exc else RuntimeError(f\"[预检] {label} 未完成\")\n\n\ndef follow_authorize",
            "        else:\n            raise last_exc if last_exc else RuntimeError(f\"[预检] {label} 未完成\")\n    return tuple(completed)\n\n\ndef follow_authorize",
            relative,
        )
        return text.encode("utf-8"), "patched"
    if relative == "core/codex_oauth.py":
        text = source_data.decode("utf-8")
        replacements = (
            (
                "    except Exception:\n        pass\n\n\ndef _bootstrap_session_with_retry(",
                "    except Exception:\n        pass\n\n\ndef _report_aether_stage(callback, stage: str) -> None:\n    if callback is not None:\n        callback(stage)\n\n\ndef _bootstrap_session_with_retry(",
            ),
            ("    proxy: str | None,\n) -> BrowserSession:\n", "    proxy: str | None,\n    aether_preflight=None,\n) -> BrowserSession:\n"),
            ("        session = BrowserSession(proxy=proxy)\n", "        session = BrowserSession(proxy=proxy if proxy is not None else \"\")\n"),
            ("        try:\n            _bootstrap_authorize(session, state, code_challenge, auth_url=auth_url)\n", "        try:\n            if aether_preflight is not None:\n                aether_preflight(session)\n            _bootstrap_authorize(session, state, code_challenge, auth_url=auth_url)\n"),
            ("    otp_fetch_delay_seconds: float = 0,\n) -> dict:\n", "    otp_fetch_delay_seconds: float = 0,\n    aether_preflight=None,\n    aether_stage_callback=None,\n) -> dict:\n"),
            ("        # 2. 直接建立 Codex 授权会话。避免额外请求 chatgpt.com/login 被边缘拦截。\n        human_delay(\"navigate\")\n", "        # 2. 直接建立 Codex 授权会话。避免额外请求 chatgpt.com/login 被边缘拦截。\n        _report_aether_stage(aether_stage_callback, \"network_preflight\")\n        human_delay(\"navigate\")\n"),
            ("            proxy=proxy,\n        )\n", "            proxy=proxy,\n            aether_preflight=aether_preflight,\n        )\n"),
            ("        # 3. 提交邮箱（触发邮箱 OTP）\n        otp_after_ts = time.time()\n", "        # 3. 提交邮箱（触发邮箱 OTP）\n        _report_aether_stage(aether_stage_callback, \"sending_otp\")\n        otp_after_ts = time.time()\n"),
            ("        for email_otp_attempt in range(1, max_email_otp_attempts + 1):\n            logger.info", "        for email_otp_attempt in range(1, max_email_otp_attempts + 1):\n            _report_aether_stage(aether_stage_callback, \"waiting_mail\")\n            logger.info"),
            ("        # 5. 纯协议邮箱 OTP 验证成功后直接跟随响应返回的授权链接，不申请手机号。\n        otp_response", "        # 5. 纯协议邮箱 OTP 验证成功后直接跟随响应返回的授权链接，不申请手机号。\n        _report_aether_stage(aether_stage_callback, \"validating_otp\")\n        otp_response"),
            ("    credentials: dict | None = None,\n) -> dict:\n", "    credentials: dict | None = None,\n    error_code: str | None = None,\n    error_stage: str | None = None,\n) -> dict:\n"),
            ("        \"credentials\": credentials,\n    }\n", "        \"credentials\": credentials,\n        \"error_code\": error_code,\n        \"error_stage\": error_stage,\n    }\n"),
            ("    logger.info(f\"[Codex] 完整授权地址: {auth_url}\")\n", "    logger.info(\"[Codex] 授权地址已生成\")\n"),
            ("            \"[Codex] 授权会话创建完成：proxy=%s device_id=%s（网络预检第 %s/%s 次）\",\n            session.proxy or \"配置随机/直连\",\n            session.device_id,\n", "            \"[Codex] 授权会话创建完成：proxy_configured=%s（网络预检第 %s/%s 次）\",\n            bool(session.proxy),\n"),
            ("                str(exc)[:200],\n", "                type(exc).__name__,\n"),
            ("        raise RuntimeError(\n            f\"[Codex] 换 token 失败 status={http_status}: {(resp.text or '')[:300]}\"\n        )\n", "        raise RuntimeError(f\"[Codex] 换 token 失败 status={http_status}\")\n"),
            ("        raise RuntimeError(f\"[Codex] token 响应缺少 access_token: {token_resp}\")\n", "        raise RuntimeError(\"[Codex] token 响应缺少 access_token\")\n"),
            ("    logger.info(\n        f\"[Codex] 换 token 成功，expires_in={token_resp.get('expires_in')}, \"\n        f\"access_token={token_resp['access_token'][:16]}...\"\n    )\n", "    logger.info(\"[Codex] 换 token 成功，expires_in=%s\", token_resp.get(\"expires_in\"))\n"),
            ("        logger.info(f\"[Codex] 邮箱 OTP 收到：{email_otp}\")\n", "        logger.info(\"[Codex] 邮箱 OTP 已收到\")\n"),
            ("        logger.info(f\"[Codex] 已拿到 authorization code：{code[:24]}...\")\n", "        logger.info(\"[Codex] 已拿到 authorization code\")\n"),
            ("        token_resp = exchange_codex_token(session, code, code_verifier)\n", "        _report_aether_stage(aether_stage_callback, \"exchanging_token\")\n        token_resp = exchange_codex_token(session, code, code_verifier)\n"),
            ("            message=f\"账号已废（{exc.error_code}）\",\n", "            message=\"OpenAI 账号不可用\",\n            error_code=exc.error_code or \"account_deactivated\",\n            error_stage=\"validating_otp\",\n"),
            ("        logger.warning(f\"[Codex] 失败：{email}，{type(exc).__name__}: {str(exc)[:200]}\")\n        logger.debug(\"[Codex] 失败详情:\", exc_info=True)\n        return _codex_result(\n            status=\"failed\",\n            email=email,\n            message=f\"{type(exc).__name__}: {str(exc)[:200]}\",\n        )\n", "        error_code = str(getattr(exc, \"code\", \"\") or \"\").strip()\n        error_stage = str(getattr(exc, \"stage\", \"\") or \"\").strip()\n        http_status = getattr(exc, \"http_status\", None)\n        if not error_code:\n            text = str(exc).lower()\n            if \"state\" in text and (\"不匹配\" in text or \"missing\" in text or \"缺少\" in text):\n                error_code = \"oauth_state_invalid\"\n            elif \"未返回授权链接\" in text or \"手机号验证\" in text:\n                error_code = \"phone_verification_required\"\n            elif \"403\" in text:\n                error_code = \"risk_controlled\"\n                http_status = 403\n            elif \"token\" in text or error_stage == \"exchanging_token\":\n                error_code = \"token_exchange_failed\"\n            else:\n                error_code = \"internal_error\"\n        logger.warning(\"[Codex] 失败：%s，%s code=%s\", email, type(exc).__name__, error_code)\n        logger.debug(\"[Codex] 失败详情:\", exc_info=True)\n        return _codex_result(\n            status=\"failed\",\n            http_status=http_status if isinstance(http_status, int) else None,\n            email=email,\n            message=\"Codex OAuth 执行失败\",\n            error_code=error_code,\n            error_stage=error_stage or None,\n        )\n"),
        )
        for old, new in replacements:
            text = _replace_once(text, old, new, relative)
        return text.encode("utf-8"), "patched"
    if relative == "core/session.py":
        text = source_data.decode("utf-8")
        text = _replace_once(
            text,
            "        return out\n\n    def _observe_cf_cookie_changes",
            "        return out\n\n    def close(self) -> None:\n        \"\"\"Close the underlying curl Session through the Aether ownership boundary.\"\"\"\n        self.session.close()\n\n    def _observe_cf_cookie_changes",
            relative,
        )
        return text.encode("utf-8"), "patched"
    if relative == "core/sentinel_runner.py":
        text = source_data.decode("utf-8")
        text = _replace_once(
            text,
            "        logger.info(f\"[SentinelRunner] 调用 Node 生成 token, flow={flow}\")\n        logger.debug(f\"[SentinelRunner] 命令: {' '.join(cmd)}\")\n",
            "        logger.info(\n            \"[SentinelRunner] 调用 Node 生成 token, flow=%s executable=%s\",\n            flow,\n            Path(cmd[0]).name,\n        )\n",
            relative,
        )
        return text.encode("utf-8"), "patched"
    if relative == "sentinel/sentinel-runner.js":
        text = source_data.decode("utf-8")
        text = _replace_once(
            text,
            "  const tokenText = await context.SentinelSDK.token(flow);\n",
            "  let tokenText = await context.SentinelSDK.token(flow);\n  if (cachedChallenge?.so?.required && context.SentinelSDK.sessionObserverToken) {\n    const tokenPayload = JSON.parse(tokenText);\n    const soText = await context.SentinelSDK.sessionObserverToken(flow);\n    const soPayload = typeof soText === \"string\" && soText.startsWith(\"{\")\n      ? JSON.parse(soText)\n      : null;\n    tokenPayload.so = soPayload?.so ?? soText ?? null;\n    tokenText = JSON.stringify(tokenPayload);\n  }\n",
            relative,
        )
        return text.encode("utf-8"), "patched"
    return source_data, "verbatim"


def _replace_once(text: str, old: str, new: str, relative: str) -> str:
    if text.count(old) != 1:
        raise RuntimeError(f"expected exactly one patch anchor in {relative}: {old[:80]!r}")
    return text.replace(old, new, 1)


def _expected_manifest(source: Path) -> dict:
    files = []
    for relative in sorted(FILES):
        source_data = _source_bytes(source, relative)
        vendored_data, status = _vendored_bytes(relative, source_data)
        files.append(
            {
                "source_path": relative,
                "vendored_path": f"aether_worker/upstream/{relative}",
                "source_sha256": _sha256(source_data),
                "vendored_sha256": _sha256(vendored_data),
                "status": status,
            }
        )
    return {
        "source_commit": SOURCE_COMMIT,
        "files": files,
    }


def _verify_source(source: Path) -> None:
    if _git(source, "rev-parse", "HEAD") != SOURCE_COMMIT:
        raise RuntimeError(f"source checkout must be exactly {SOURCE_COMMIT}")

    subprocess.run(
        ("git", "-C", str(source), "diff", "--quiet", "HEAD", "--", *FILES),
        check=True,
    )


def _write_snapshot(source: Path, manifest: dict) -> None:
    for item in manifest["files"]:
        relative = item["source_path"]
        source_data = _source_bytes(source, relative)
        vendored_data, _ = _vendored_bytes(relative, source_data)
        destination = WORKER_ROOT / item["vendored_path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(vendored_data)

    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _verify_snapshot(source: Path, manifest: dict) -> None:
    if not MANIFEST_PATH.is_file():
        raise RuntimeError(f"missing manifest: {MANIFEST_PATH}")
    actual_manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if actual_manifest != manifest:
        raise RuntimeError("vendored manifest does not match the fixed source snapshot")

    for item in manifest["files"]:
        destination = WORKER_ROOT / item["vendored_path"]
        if destination.is_symlink() or not destination.is_file():
            raise RuntimeError(f"missing or symlinked vendored file: {destination}")
        if _sha256(destination.read_bytes()) != item["vendored_sha256"]:
            raise RuntimeError(f"vendored file hash mismatch: {destination}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    source = args.source.resolve(strict=True)
    _verify_source(source)
    manifest = _expected_manifest(source)
    if args.verify_only:
        _verify_snapshot(source, manifest)
    else:
        _write_snapshot(source, manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
