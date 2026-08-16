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
    return source_data, "verbatim"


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
