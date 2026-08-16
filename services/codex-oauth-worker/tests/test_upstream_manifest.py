import hashlib
import json
from pathlib import Path


WORKER_ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_ROOT = WORKER_ROOT / "aether_worker" / "upstream"
MANIFEST = UPSTREAM_ROOT / "UPSTREAM_MANIFEST.json"
PATCH_LEDGER = UPSTREAM_ROOT / "UPSTREAM_PATCHES.md"
EXPECTED_COMMIT = "e04d1c67b069e14683500209679ffbd085e2512c"

REQUIRED_SOURCE_PATHS = {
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
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_covers_the_complete_protocol_dependency_closure():
    manifest = _manifest()

    assert manifest["source_commit"] == EXPECTED_COMMIT
    assert {item["source_path"] for item in manifest["files"]} >= REQUIRED_SOURCE_PATHS


def test_manifest_hashes_match_vendored_files():
    for item in _manifest()["files"]:
        vendored_path = Path(item["vendored_path"])
        assert not vendored_path.is_absolute()
        assert ".." not in vendored_path.parts
        assert vendored_path.parts[:2] == ("aether_worker", "upstream")

        vendored = WORKER_ROOT / vendored_path
        assert vendored.is_file()
        assert _sha256(vendored) == item["vendored_sha256"]
        assert len(item["source_sha256"]) == 64
        assert item["status"] in {"verbatim", "patched"}


def test_every_patched_file_has_a_patch_ledger_entry():
    ledger = PATCH_LEDGER.read_text(encoding="utf-8")

    for item in _manifest()["files"]:
        if item["status"] == "patched":
            assert f"`{item['source_path']}`" in ledger


def test_worker_tree_excludes_source_runtime_data():
    forbidden_parts = {
        ".env",
        "accounts",
        "codex_accounts",
        "注册日志",
        "logs",
        "__pycache__",
    }

    assert not any(
        part in forbidden_parts
        for path in UPSTREAM_ROOT.rglob("*")
        for part in path.relative_to(UPSTREAM_ROOT).parts
    )


def test_sms_provider_is_an_aether_guard_not_an_upstream_manifest_entry():
    guard = UPSTREAM_ROOT / "core" / "sms_provider.py"
    assert guard.is_file()
    assert "SMS/phone flow is disabled" in guard.read_text(encoding="utf-8")
    assert "core/sms_provider.py" not in {
        item["source_path"] for item in _manifest()["files"]
    }
