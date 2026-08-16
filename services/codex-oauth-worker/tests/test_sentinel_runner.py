import json
import logging
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "sentinel"
sys.path.insert(0, str(ROOT))

from aether_worker.upstream_loader import load_upstream


DEVICE_ID = "00000000-0000-4000-8000-000000000001"
SENTINEL_SID = "00000000-0000-4000-8000-000000000002"
COOKIE = f"oai-did={DEVICE_ID}; secret_fixture_cookie=do-not-log"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _generate(name: str) -> str:
    return load_upstream().sentinel_runner.generate_sentinel_token(
        challenge=_fixture(name),
        flow="authorize_continue",
        device_id=DEVICE_ID,
        sentinel_sid=SENTINEL_SID,
        cookie=COOKIE,
    )


def test_vendored_runner_loads_real_sdk_and_generates_pow_token():
    payload = json.loads(_generate("pow.json"))

    assert payload["id"] == DEVICE_ID
    assert payload["flow"] == "authorize_continue"
    assert payload["p"]
    assert payload["c"] == "fixture-challenge-token-pow"


def test_vendored_runner_preserves_turnstile_and_so_fields():
    payload = json.loads(_generate("turnstile_so.json"))

    assert "t" in payload
    assert "so" in payload


def test_runner_logs_exclude_challenge_cookie_and_output_token(caplog):
    caplog.set_level(logging.DEBUG)
    token = _generate("pow.json")
    logs = caplog.text

    assert "fixture-challenge-token-pow" not in logs
    assert "secret_fixture_cookie" not in logs
    assert token not in logs
    assert "--cookie" not in logs
