import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aether_worker.models import WorkerFailure
from aether_worker.upstream_loader import load_upstream


def _run_with_bootstrap_error(monkeypatch, error):
    oauth = load_upstream().codex_oauth
    monkeypatch.setattr(oauth, "human_delay", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        oauth,
        "_bootstrap_session_with_retry",
        lambda **_kwargs: (_ for _ in ()).throw(error),
    )
    return oauth.run_codex_oauth(
        "mail@example.com",
        otp_provider=lambda *_args, **_kwargs: "123456",
        proxy="http://proxy:8080",
        force=True,
        persist_local=False,
        driver_override="protocol",
        auth_source_override="local",
    )


def test_vendored_flow_preserves_worker_failure_identity(monkeypatch):
    result = _run_with_bootstrap_error(
        monkeypatch,
        WorkerFailure(
            "mail_auth_401",
            "Outlook 授权失败（HTTP 401）",
            stage="waiting_mail",
            http_status=401,
        ),
    )

    assert result["status"] == "failed"
    assert result["error_code"] == "mail_auth_401"
    assert result["http_status"] == 401


def test_vendored_flow_preserves_account_ban_code(monkeypatch):
    oauth = load_upstream().codex_oauth
    result = _run_with_bootstrap_error(
        monkeypatch,
        oauth.AccountUnusableError("account banned", "account_banned"),
    )

    assert result["status"] == "deactivated"
    assert result["error_code"] == "account_banned"


def test_compressed_protocol_modules_are_not_present():
    assert not (ROOT / "aether_worker/protocol/authorize.py").exists()
    assert not (ROOT / "aether_worker/protocol/sentinel.py").exists()


def test_production_sources_do_not_import_compressed_protocol():
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "aether_worker").glob("*.py")
    )
    assert "protocol.authorize" not in source
    assert "protocol.sentinel" not in source
