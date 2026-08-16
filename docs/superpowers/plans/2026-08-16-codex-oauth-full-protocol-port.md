# Codex OAuth Full Protocol Source Port Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the compressed Codex OAuth Worker protocol implementation with the supplied project's complete local/protocol OAuth dependency closure while preserving Aether's private Worker API, proxy isolation, error model, and in-place key recovery.

**Architecture:** Vendor a traceable upstream source snapshot under the Worker, record every file hash and runtime patch, and execute the vendored `BrowserSession`, Sentinel SDK Runner, and local Codex OAuth flow through a thin Aether adapter. Keep Gateway ownership, encrypted settings, background tasks, and CAS key updates unchanged; Microsoft Graph remains a separately isolated direct connection.

**Tech Stack:** Python 3.12, Flask/Gunicorn, `curl_cffi`, Node.js Sentinel VM Runner, pytest, Docker Compose, Rust Gateway tests.

## Global Constraints

- Source repository is `/Users/zhang/Downloads/turb-gpt-free-register-main` at commit `e04d1c67b069e14683500209679ffbd085e2512c`.
- Migrate the complete existing-account local/protocol Codex OAuth dependency closure; do not rewrite a smaller equivalent implementation.
- Do not copy `.env`, account files, OAuth result files, logs, caches, databases, registration UI, browser automation, SMS registration, CPA, or Sub2 runtime data/entry points.
- OpenAI, ChatGPT, Auth, and Sentinel use one configured proxy and never fall back to direct when a proxy is supplied.
- Each recovery job's preflight and OAuth use the same `BrowserSession`, Cookie Jar, device IDs, browser profile, and proxy.
- Microsoft token and Graph requests are direct and explicitly ignore upper- and lower-case environment proxy variables.
- The real vendored `sentinel/sdk.js` and `sentinel/sentinel-runner.js` execute under Node.js; the compressed Python Sentinel implementation must leave the production call path.
- The Worker never persists input credentials or output tokens and never logs passwords, refresh/access/ID tokens, OTPs, authenticated proxy URIs, cookies, Sentinel tokens, or shared secrets.
- Gateway HTTP interfaces, recovery task semantics, and CAS update of the original `key_id` remain unchanged.
- Use tests first for every behavioral change and observe the intended failure before changing production code.
- No real account OAuth or OTP send is run by automated verification.

---

### Task 1: Vendor and audit the upstream dependency closure

**Files:**
- Create: `services/codex-oauth-worker/tools/vendor_upstream.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_MANIFEST.json`
- Create: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_PATCHES.md`
- Create: `services/codex-oauth-worker/aether_worker/upstream/BEHAVIOR_MATRIX.md`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/__init__.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/browser.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/codex.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/env_loader.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/humanize.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/openai_protocol.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/config/proxy.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/__init__.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/codex_oauth.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/humanize.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/openai_auth.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/otp_utils.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/session.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/sentinel.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/sentinel_runner.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/sms_provider.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/sentinel/sdk.js`
- Create: `services/codex-oauth-worker/aether_worker/upstream/sentinel/sentinel-runner.js`
- Create: `services/codex-oauth-worker/aether_worker/upstream/LICENSE`
- Create: `services/codex-oauth-worker/tests/test_upstream_manifest.py`

**Interfaces:**
- Produces: `aether_worker.upstream` as the vendored import root.
- Produces: `UPSTREAM_MANIFEST.json` with `source_commit`, `source_path`, `vendored_path`, source/vendored SHA-256, and `verbatim|patched` status.
- Produces: `tools/vendor_upstream.py --source <path>` for deterministic re-vendoring from the fixed source checkout.
- Produces: an explicit `core.sms_provider` guard that raises if an excluded phone/SMS branch is invoked.

- [ ] **Step 1: Write failing manifest and forbidden-content tests**

Add tests which enumerate the required source paths and require a corresponding vendored path and manifest entry:

```python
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

def test_manifest_covers_the_complete_protocol_dependency_closure():
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["source_commit"] == "e04d1c67b069e14683500209679ffbd085e2512c"
    assert {item["source_path"] for item in manifest["files"]} >= REQUIRED_SOURCE_PATHS

def test_manifest_hashes_match_vendored_files():
    for item in manifest_items():
        vendored = WORKER_ROOT / item["vendored_path"]
        assert vendored.exists()
        assert sha256(vendored) == item["vendored_sha256"]
        assert item["status"] in {"verbatim", "patched"}

def test_worker_tree_excludes_source_runtime_data():
    forbidden = {".env", "accounts", "codex_accounts", "注册日志", "logs"}
    assert not any(part in forbidden for path in WORKER_ROOT.rglob("*") for part in path.parts)
```

Also assert that every `patched` manifest entry is named in `UPSTREAM_PATCHES.md` and that no manifest entry points outside `aether_worker/upstream`.

- [ ] **Step 2: Run the manifest tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_upstream_manifest.py -q
```

Expected: FAIL because the manifest and vendored source tree do not exist.

- [ ] **Step 3: Add the deterministic vendor tool**

Implement `vendor_upstream.py` with a fixed allowlist and no recursive directory copying:

```python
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
```

The script must:

1. verify `git -C <source> rev-parse HEAD` equals `SOURCE_COMMIT`;
2. verify all allowlisted files are clean with `git diff --quiet -- <FILES>`;
3. copy only allowlisted files under `aether_worker/upstream`;
4. calculate source and vendored SHA-256 values;
5. write a sorted JSON manifest;
6. reject symlinks and paths containing `..`;
7. never read `.env`, logs, account directories, or credential files.

- [ ] **Step 4: Vendor the exact source files**

Run:

```bash
cd services/codex-oauth-worker
python3 tools/vendor_upstream.py --source /Users/zhang/Downloads/turb-gpt-free-register-main
```

Expected: the allowlisted files are copied byte-for-byte and initially marked `verbatim`.

- [ ] **Step 5: Add explicit compatibility files and patch ledger**

Patch vendored `config/__init__.py` so it imports only the copied configuration modules and exports exactly the constants consumed by `core/session.py`, `core/sentinel.py`, `core/sentinel_runner.py`, and `core/codex_oauth.py`. It must not call `load_env()` or import registration/browser-driver modules.

Add `core/sms_provider.py` as a non-upstream Aether guard:

```python
def __getattr__(name: str):
    raise RuntimeError(f"SMS/phone flow is disabled in Aether OAuth recovery: {name}")
```

Record `config/__init__.py` as `patched`, its new hash, and the reason in `UPSTREAM_PATCHES.md`. Record `core/sms_provider.py` as an Aether compatibility file, not as a copied source file.

Populate `BEHAVIOR_MATRIX.md` with every source step from local/protocol `run_codex_oauth`: PKCE/state, session creation, preflight, authorize bootstrap, Sentinel, email submit, OTP send, mailbox cutoff, OTP validation, authorization-link extraction, workspace/consent, callback/state, token exchange, credential normalization, and close.

- [ ] **Step 6: Run manifest tests and verify GREEN**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_upstream_manifest.py -q
```

Expected: PASS with all required paths and hashes accounted for.

- [ ] **Step 7: Commit the audited source snapshot**

```bash
git add services/codex-oauth-worker/tools \
  services/codex-oauth-worker/aether_worker/upstream \
  services/codex-oauth-worker/tests/test_upstream_manifest.py
git commit -m "feat(codex): vendor complete protocol oauth sources"
```

---

### Task 2: Activate the complete BrowserSession and same-session preflight

**Files:**
- Create: `services/codex-oauth-worker/aether_worker/upstream_loader.py`
- Create: `services/codex-oauth-worker/aether_worker/protocol_session.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/core/codex_oauth.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/core/openai_auth.py`
- Modify: `services/codex-oauth-worker/aether_worker/preflight.py`
- Create: `services/codex-oauth-worker/tests/test_protocol_session.py`
- Modify: `services/codex-oauth-worker/tests/test_preflight.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_MANIFEST.json`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_PATCHES.md`

**Interfaces:**
- Produces: `load_upstream() -> UpstreamModules`, idempotently installing the vendored import root before importing `config` or `core`.
- Produces: `create_protocol_session(proxy: str | None) -> BrowserSession` with explicit `""` for direct mode and the exact supplied proxy otherwise.
- Produces: `run_full_preflight(session: BrowserSession) -> tuple[PreflightCheck, ...]` without closing the session.
- Changes: vendored `run_codex_oauth` gains keyword-only `aether_preflight` and `aether_stage_callback` callables while retaining the upstream body.

- [ ] **Step 1: Write failing complete-session tests**

Test the actual vendored `BrowserSession` constructor with a fake underlying curl session:

```python
def test_protocol_session_preserves_configured_proxy_without_fallback(monkeypatch):
    created = fake_curl_sessions(monkeypatch)
    session = create_protocol_session("socks5h://user:pass@proxy:1080")
    assert session.proxy == "socks5h://user:pass@proxy:1080"
    assert created.one.proxies == {
        "http": "socks5h://user:pass@proxy:1080",
        "https": "socks5h://user:pass@proxy:1080",
    }

def test_direct_mode_is_explicit_and_does_not_pick_a_proxy(monkeypatch):
    picked = monkeypatch.spy(upstream_config, "pick_proxy")
    session = create_protocol_session(None)
    assert session.proxy == ""
    picked.assert_not_called()
```

Test stable `device_id`, `sentinel_sid`, Cookie Jar, browser profile, Auth/ChatGPT/Sentinel headers, and circuit-breaker behavior from the vendored class rather than a mock replacement.

Add an orchestration test proving object identity:

```python
def test_recovery_preflight_and_authorize_share_the_same_browser_session():
    seen = []
    session = FakeVendoredBrowserSession()
    run_vendored_oauth(
        session_factory=lambda _: session,
        preflight=lambda value: seen.append(("preflight", id(value))),
        authorize=lambda value: seen.append(("authorize", id(value))),
    )
    assert seen == [("preflight", id(session)), ("authorize", id(session))]
```

- [ ] **Step 2: Run focused session/preflight tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_protocol_session.py tests/test_preflight.py -q
```

Expected: FAIL because production still constructs the compressed `curl_cffi.Session` and vendored hooks do not exist.

- [ ] **Step 3: Implement the idempotent upstream loader**

`load_upstream()` must insert only `aether_worker/upstream` at the front of `sys.path`, import `config` and `core` from that root, verify their resolved paths remain within the vendored directory, and return imported modules. Protect one-time loading with a lock because Gunicorn/job threads may call it concurrently.

- [ ] **Step 4: Replace the preflight session factory**

Implement:

```python
def create_protocol_session(proxy: str | None):
    modules = load_upstream()
    return modules.session.BrowserSession(
        proxy=proxy if proxy is not None else "",
        detect_exit_geo=True,
    )
```

`run_full_preflight(session)` must call vendored `network_preflight(session)`, then vendored `request_sentinel_token(session, "authorize_continue")` and `build_sentinel_header(session, challenge, "authorize_continue")`. It returns per-node checks but leaves the session open for OAuth.

Map ChatGPT/Auth/Sentinel 403 to the existing node-specific codes. Network exceptions map to `network_proxy_unreachable`; never create a second direct session.

- [ ] **Step 5: Add the narrow same-session hook to vendored OAuth**

Patch `_bootstrap_session_with_retry` to invoke `aether_preflight(session)` immediately after constructing `BrowserSession` and before `_bootstrap_authorize`. On retry it discards the failed Session, creates a new one with the same proxy, and repeats preflight and authorize together. It must never alter a supplied proxy to `None` or `""`.

Add optional `aether_stage_callback` calls before the existing source stages without removing upstream logic. Do not add Aether imports into the vendored module; pass hooks as callables.

Update `UPSTREAM_MANIFEST.json` hashes and document exact patch hunks and reasons in `UPSTREAM_PATCHES.md`.

- [ ] **Step 6: Run focused tests and verify GREEN**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_upstream_manifest.py tests/test_protocol_session.py tests/test_preflight.py -q
```

Expected: PASS; tests explicitly prove same object identity and no proxy fallback.

- [ ] **Step 7: Commit complete session activation**

```bash
git add services/codex-oauth-worker/aether_worker \
  services/codex-oauth-worker/tests/test_protocol_session.py \
  services/codex-oauth-worker/tests/test_preflight.py
git commit -m "feat(codex): activate complete protocol browser session"
```

---

### Task 3: Execute the real Sentinel SDK Runner

**Files:**
- Modify: `services/codex-oauth-worker/aether_worker/upstream/core/sentinel_runner.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_MANIFEST.json`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_PATCHES.md`
- Modify: `services/codex-oauth-worker/Dockerfile`
- Modify: `services/codex-oauth-worker/requirements.txt`
- Create: `services/codex-oauth-worker/tests/fixtures/sentinel/pow.json`
- Create: `services/codex-oauth-worker/tests/fixtures/sentinel/turnstile_so.json`
- Create: `services/codex-oauth-worker/tests/test_sentinel_runner.py`

**Interfaces:**
- Uses: vendored `core.sentinel_runner.generate_sentinel_token` unchanged at its public boundary.
- Produces: Node-backed Sentinel token strings from the vendored `sdk.js` and Runner.
- Produces: an image with `node` available to the non-root Worker user.

- [ ] **Step 1: Write failing Runner fixture tests**

Tests must invoke the actual Node subprocess and vendored assets:

```python
def test_vendored_runner_loads_real_sdk_and_generates_pow_token():
    value = generate_sentinel_token(
        challenge=load_fixture("pow.json"),
        flow="authorize_continue",
        device_id="00000000-0000-4000-8000-000000000001",
        sentinel_sid="00000000-0000-4000-8000-000000000002",
        cookie="oai-did=00000000-0000-4000-8000-000000000001",
    )
    payload = json.loads(value)
    assert payload["id"] == "00000000-0000-4000-8000-000000000001"
    assert payload["flow"] == "authorize_continue"
    assert payload["p"]

def test_vendored_runner_preserves_turnstile_and_so_fields():
    payload = json.loads(generate_from_fixture("turnstile_so.json"))
    assert "t" in payload
    assert "so" in payload
```

Capture logs and assert fixture challenge values, Cookie, and output token are absent.

- [ ] **Step 2: Run Runner tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_sentinel_runner.py -q
```

Expected: FAIL because the current Worker image/runtime path does not execute the vendored Node assets and current production Sentinel rejects Turnstile/SO.

- [ ] **Step 3: Remove sensitive Runner command logging**

Patch only the source log line that prints the full Node command; replace it with a safe event containing flow and executable name. Preserve the source subprocess arguments, SDK execution, VM environment, timeout, and temporary-file cleanup.

Update the manifest hash and patch ledger.

- [ ] **Step 4: Install Node.js in the Worker image**

Use a multi-stage copy from an explicitly pinned Node image rather than installing browser packages:

```dockerfile
FROM node:22-bookworm-slim AS node-runtime
FROM python:3.12-slim-bookworm
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
```

If `node` requires shared libraries beyond the copied binary, copy the exact `/usr/local/lib/node_modules`/runtime libraries identified by `ldd` and add a build assertion `node --version`. Do not install npm dependencies, Chromium, Selenium, or Playwright.

- [ ] **Step 5: Run Runner tests and verify GREEN**

Run locally with available Node:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_sentinel_runner.py tests/test_upstream_manifest.py -q
```

Then build and execute the same fixture test in the image:

```bash
docker build -t aether-codex-oauth-worker:test services/codex-oauth-worker
docker run --rm --entrypoint python aether-codex-oauth-worker:test \
  -m pytest tests/test_sentinel_runner.py -q
```

If tests are not copied into the production image, use a dedicated Docker build target that copies tests only into the test stage. Expected: PASS and `node --version` succeeds as the Worker user.

- [ ] **Step 6: Commit real Sentinel execution**

```bash
git add services/codex-oauth-worker
git commit -m "feat(codex): run vendored sentinel sdk"
```

---

### Task 4: Port the complete Microsoft Graph OTP behavior

**Files:**
- Replace: `services/codex-oauth-worker/aether_worker/outlook.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream/core/outlook_client.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_MANIFEST.json`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_PATCHES.md`
- Modify: `services/codex-oauth-worker/tests/test_outlook.py`

**Interfaces:**
- Produces: `fetch_otp(request: RecoveryRequest, after_timestamp: float, max_wait: int = 90) -> str`.
- Internal source mapping: `_ms_access_token`, `_normalize_ms_message`, `_fetch_graph_messages`, `_parse_email_ts`, `_is_after`, source OTP detection/selection, and fatal Microsoft OAuth classification from `core/outlook_client.py`.
- Guarantees: Microsoft requests never use the Worker OpenAI proxy or environment proxy variables.

- [ ] **Step 1: Expand failing Graph contract tests**

Add tests for:

```python
@pytest.mark.parametrize(
    "env_name",
    ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"],
)
def test_graph_session_ignores_every_environment_proxy(monkeypatch, env_name):
    monkeypatch.setenv(env_name, "http://environment-proxy.invalid:3128")
    session = create_graph_session()
    assert session.proxies in ({}, {"all": ""})

def test_graph_401_is_mail_auth_401():
    with pytest.raises(WorkerFailure) as error:
        fetch_otp(REQUEST, after_timestamp=100, session_factory=lambda: GraphSession(token_status=401))
    assert error.value.code == "mail_auth_401"

def test_graph_403_is_mail_forbidden_403():
    with pytest.raises(WorkerFailure) as error:
        fetch_otp(REQUEST, after_timestamp=100, session_factory=lambda: GraphSession(messages_status=403))
    assert error.value.code == "mail_forbidden_403"

def test_latest_valid_openai_otp_wins_across_candidates():
    graph = GraphSession(messages=[old_openai_mail("111111"), new_openai_mail("222222")])
    assert fetch_otp(REQUEST, after_timestamp=100, session_factory=lambda: graph) == "222222"
```

Add equally explicit assertions that the refresh request body uses `REQUEST.client_id` and `REQUEST.outlook_refresh_token`, old mail before the cutoff is ignored, non-OpenAI senders are ignored, pagination is followed, normalized HTML/text bodies are searched, and timeout/log output contains none of the request credentials or message bodies.

Use fake HTTP responses; never contact Microsoft.

- [ ] **Step 2: Run Outlook tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_outlook.py -q
```

Expected: new source-parity and all-environment-proxy assertions fail against the compressed implementation.

- [ ] **Step 3: Port the Graph dependency closure**

Move the listed source functions and their helpers into `aether_worker/outlook.py`, retaining control flow and candidate ordering. Replace only the account-pool lookup with `RecoveryRequest` fields and replace source exceptions with `WorkerFailure` at the outer boundary.

Create the curl session with explicit empty proxy settings and no environment trust. Verify both request objects and libcurl options bypass environment proxies; do not pass `request.proxy` to any Microsoft call.

Add vendored `upstream/core/outlook_client.py` to the source manifest as `patched`. Its `source_sha256` is the supplied project's complete `core/outlook_client.py`; its `vendored_sha256` is the Graph-only port. Make `aether_worker/outlook.py` a thin error-mapping adapter over this vendored module. Document retained/excluded functions with source line ranges in `UPSTREAM_PATCHES.md`.

- [ ] **Step 4: Run Outlook and manifest tests and verify GREEN**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_outlook.py tests/test_upstream_manifest.py -q
```

Expected: PASS with Graph source parity, precise 401/403 codes, cutoff filtering, and direct-only networking.

- [ ] **Step 5: Commit Graph source port**

```bash
git add services/codex-oauth-worker/aether_worker/outlook.py \
  services/codex-oauth-worker/aether_worker/upstream \
  services/codex-oauth-worker/tests/test_outlook.py
git commit -m "feat(codex): port complete graph otp flow"
```

---

### Task 5: Replace compressed OAuth orchestration with the vendored local/protocol flow

**Files:**
- Replace: `services/codex-oauth-worker/aether_worker/oauth.py`
- Create: `services/codex-oauth-worker/aether_worker/upstream_adapter.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/core/codex_oauth.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/core/sentinel_runner.py`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_MANIFEST.json`
- Modify: `services/codex-oauth-worker/aether_worker/upstream/UPSTREAM_PATCHES.md`
- Delete: `services/codex-oauth-worker/aether_worker/protocol/authorize.py`
- Delete: `services/codex-oauth-worker/aether_worker/protocol/sentinel.py`
- Modify: `services/codex-oauth-worker/tests/test_oauth.py`
- Replace: `services/codex-oauth-worker/tests/test_protocol_authorize.py`

**Interfaces:**
- Produces: `recover_codex(request, report_stage) -> OAuthCredentials` using vendored `run_codex_oauth` with `force=True`, `persist_local=False`, `driver_override="protocol"`, and `auth_source_override="local"`.
- Produces: `map_upstream_result(result: dict) -> OAuthCredentials` or a precise `WorkerFailure`.
- Consumes: Graph `fetch_otp` through the upstream `otp_provider(email, after_ts)` callback.

- [ ] **Step 1: Write failing vendored-flow tests**

Replace tests that target the compressed `run_protocol_oauth` with tests around the adapter and vendored entry point:

```python
def test_adapter_forces_protocol_local_without_persistence(monkeypatch):
    captured = {}
    monkeypatch.setattr(adapter, "run_codex_oauth", lambda email, **kwargs: captured.update({"email": email, **kwargs}) or SUCCESS)
    recover_codex(REQUEST, report_stage=lambda *_: None)
    assert captured["email"] == REQUEST.email
    assert captured["force"] is True
    assert captured["persist_local"] is False
    assert captured["driver_override"] == "protocol"
    assert captured["auth_source_override"] == "local"

def test_adapter_injects_graph_otp_provider_with_request_credentials(monkeypatch):
    captured = {}
    monkeypatch.setattr(adapter, "fetch_otp", lambda request, after_timestamp: captured.update({"request": request, "after": after_timestamp}) or "123456")
    provider = adapter.build_otp_provider(REQUEST)
    assert provider(REQUEST.email, after_ts=123.0) == "123456"
    assert captured == {"request": REQUEST, "after": 123.0}

def test_vendored_flow_returns_all_three_tokens_and_expiry(monkeypatch):
    monkeypatch.setattr(adapter, "run_codex_oauth", lambda email, **kwargs: SUCCESS)
    result = recover_codex(REQUEST, report_stage=lambda *_: None)
    assert result.as_dict() == {
        "access_token": "access",
        "refresh_token": "refresh",
        "id_token": "identity",
        "expires_in": 3600,
    }
```

Add complete fake-response tests which assert the mail cutoff event occurs before the passwordless send event, callback URLs with missing or mismatched state raise `oauth_state_invalid`, nested authorization links reach workspace/consent redirects, and CPA/Sub2/SMS/browser-driver/persistence functions remain uncalled.

Use fake vendored Sessions and upstream responses. Assert no CPA/Sub2/SMS/browser driver or persistence function is called.

- [ ] **Step 2: Run OAuth tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_oauth.py tests/test_protocol_authorize.py -q
```

Expected: FAIL because `recover_codex` still calls the compressed implementation.

- [ ] **Step 3: Add the thin upstream adapter**

The adapter must:

1. load the vendored modules once;
2. construct an OTP provider closure bound to the current `RecoveryRequest`;
3. call vendored `run_codex_oauth` with the forced local/protocol/no-persistence flags;
4. pass `run_full_preflight` as the same-session preflight hook;
5. translate Aether stages without placing credentials in messages;
6. normalize only `access_token`, `refresh_token`, `id_token`, and `expires_in`;
7. reject `skipped` or incomplete success results.

- [ ] **Step 4: Preserve structured error identity in vendored results**

Patch the upstream outer exception handling to include stable `error_code` and `http_status` fields without changing the internal protocol decisions. Explicit account codes remain `account_banned`, `account_deactivated`, and `account_deleted`; generic authorization 403 becomes `risk_controlled`; missing phone-free authorization link/phone branch becomes `phone_verification_required`; callback/state/token failures retain their precise Aether codes.

Patch unsafe upstream logging:

- do not log full authorize/callback URLs;
- do not log OTP values;
- do not log authorization code prefixes;
- do not log token prefixes or token payloads;
- do not log authenticated proxy URIs or Cookie values;
- do not log full Sentinel Runner commands.

Record every change and update hashes in the patch ledger/manifest.

- [ ] **Step 5: Switch production orchestration and delete compressed protocol files**

Replace `oauth.py` so it delegates only to `upstream_adapter`. Remove `protocol/authorize.py` and `protocol/sentinel.py`. Keep `protocol/__init__.py` only if imports require it; otherwise remove the directory.

Add a regression assertion:

```python
def test_compressed_protocol_modules_are_not_present_or_imported():
    assert not (WORKER_ROOT / "aether_worker/protocol/authorize.py").exists()
    assert not (WORKER_ROOT / "aether_worker/protocol/sentinel.py").exists()
```

- [ ] **Step 6: Run OAuth, Sentinel, Session, Outlook, and manifest tests**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest \
  tests/test_upstream_manifest.py \
  tests/test_protocol_session.py \
  tests/test_sentinel_runner.py \
  tests/test_outlook.py \
  tests/test_preflight.py \
  tests/test_oauth.py \
  tests/test_protocol_authorize.py -q
```

Expected: PASS and no test imports the deleted compressed implementation.

- [ ] **Step 7: Commit the production call-path replacement**

```bash
git add -A services/codex-oauth-worker
git commit -m "feat(codex): use complete vendored oauth flow"
```

---

### Task 6: Preserve private API, job behavior, and secret safety

**Files:**
- Modify: `services/codex-oauth-worker/app.py`
- Modify: `services/codex-oauth-worker/aether_worker/jobs.py`
- Modify: `services/codex-oauth-worker/aether_worker/models.py`
- Modify: `services/codex-oauth-worker/tests/test_api.py`
- Create: `services/codex-oauth-worker/tests/test_secret_safety.py`

**Interfaces:**
- Preserves: existing `/health`, `/v1/preflight`, `/v1/recoveries`, status, and consume response contracts.
- Preserves: terminal credentials returned once and removed from memory.
- Produces: safe structured error payloads without upstream secrets.

- [ ] **Step 1: Write failing API and secret-safety tests**

Add contract tests proving:

- public health exposes no environment values;
- private routes require the shared Bearer secret;
- preflight closes its Session in `finally`;
- recovery closes its Session on success and failure;
- status never contains input or output secrets;
- credentials are returned only by terminal consume and then erased;
- Worker error messages never contain email password, Outlook refresh token, proxy password, Cookie, OTP, Sentinel token, authorization code, OpenAI tokens, or shared secret;
- source logger capture for each patched log site contains only safe event metadata.

- [ ] **Step 2: Run API/safety tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_api.py tests/test_secret_safety.py -q
```

Expected: new close/finally and vendored-log assertions expose remaining gaps.

- [ ] **Step 3: Implement minimal API/job safety changes**

Use `try/finally` for standalone preflight session closing. Keep formal recovery Session ownership in the adapter/vendored flow and ensure every terminal path closes it. Apply `safe_error_message()` only after mapping upstream failures; never stringify arbitrary upstream response bodies.

Do not alter the public JSON field names consumed by the Rust Gateway.

- [ ] **Step 4: Run API/safety and full Worker tests**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_api.py tests/test_secret_safety.py -q
python3 -m pytest tests -q
```

Expected: all Worker tests pass with no live external network calls.

- [ ] **Step 5: Commit private API hardening**

```bash
git add services/codex-oauth-worker/app.py \
  services/codex-oauth-worker/aether_worker \
  services/codex-oauth-worker/tests
git commit -m "fix(codex): preserve worker secret boundaries"
```

---

### Task 7: Package, document, and verify the complete port

**Files:**
- Modify: `services/codex-oauth-worker/.dockerignore`
- Modify: `services/codex-oauth-worker/Dockerfile`
- Modify: `services/codex-oauth-worker/THIRD_PARTY_LICENSES.md`
- Modify: `README.md`
- Modify: `.env.example`
- Verify: `docker-compose.yml`
- Verify: `docker-compose.local.yml`
- Verify: `docker-compose.single-node.yml`
- Verify: `docker-compose.release-local.yml`

**Interfaces:**
- Produces: a reproducible Worker image containing Python, Node, vendored source, SDK/Runner, manifest, patch ledger, license, and no runtime account data.
- Preserves: internal-only port and matching Worker/Gateway shared secret.

- [ ] **Step 1: Add packaging assertions**

Extend manifest/package tests to inspect the Docker build context allowlist and Dockerfile:

```python
def test_dockerfile_installs_node_without_browser_runtime():
    dockerfile = DOCKERFILE.read_text()
    assert "node:22-bookworm-slim" in dockerfile
    assert "node --version" in dockerfile
    for forbidden in ("selenium", "playwright", "chromium", "google-chrome"):
        assert forbidden not in dockerfile.lower()

def test_docker_context_contains_sdk_runner_manifest_and_license():
    required = (SDK, RUNNER, MANIFEST, UPSTREAM_LICENSE)
    assert all(path.is_file() for path in required)

def test_worker_runs_as_non_root():
    dockerfile = DOCKERFILE.read_text()
    assert "USER aether" in dockerfile
```

Also parse each Compose file and assert the Worker has only `expose: 8090`, no `ports`, a read-only root filesystem, and a `/tmp` tmpfs. Inspect `.dockerignore` and the build-context file list to prove `.env`, account directories, logs, databases, caches, and OAuth output files are excluded.

- [ ] **Step 2: Run packaging tests and verify RED**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests/test_upstream_manifest.py -q
```

Expected: FAIL until Dockerfile and `.dockerignore` match the complete source port requirements.

- [ ] **Step 3: Complete packaging and documentation**

Ensure Dockerfile copies `aether_worker/upstream`, runs `node --version` during build, preserves non-root execution, and keeps only `/tmp` writable through Compose. Update the third-party notice with the fixed upstream commit and the full vendored file list.

Document that:

- the Worker now executes the supplied full local/protocol source path;
- standalone preflight does not send OTP;
- every recovery job repeats preflight and shares that job Session with OAuth;
- configured proxy failure never falls back direct;
- Graph remains direct;
- the required shared secret remains `AETHER_CODEX_OAUTH_WORKER_SHARED_SECRET`.

- [ ] **Step 4: Run fresh complete verification**

Run:

```bash
cd services/codex-oauth-worker
python3 -m pytest tests -q
cd ../..

cargo test -p aether-gateway codex_recovery --lib
cargo test -p aether-gateway admin_oauth --lib
cargo test -p aether-admin sensitive_admin_system_config --lib

docker compose -f docker-compose.yml config >/dev/null
docker compose -f docker-compose.local.yml config >/dev/null
docker compose -f docker-compose.single-node.yml config >/dev/null
docker compose -f docker-compose.release-local.yml config >/dev/null

docker build -t aether-codex-oauth-worker:test services/codex-oauth-worker
docker run --rm --entrypoint sh aether-codex-oauth-worker:test -c \
  'python -c "from aether_worker.upstream_loader import load_upstream; load_upstream()" && node --version'

git diff --check
git status --short
```

Expected: all tests and Compose parses pass; the image imports the vendored modules and runs Node; Git shows only intended source changes.

- [ ] **Step 5: Perform source-parity self-review**

Check each row in `BEHAVIOR_MATRIX.md` against the final production call path. Verify every required source file is accounted for by the manifest, every patched hash has a ledger entry, and the deleted compressed modules have no remaining imports:

```bash
rg -n 'protocol\.authorize|protocol\.sentinel|build_sentinel_headers' services/codex-oauth-worker
python3 services/codex-oauth-worker/tools/vendor_upstream.py \
  --source /Users/zhang/Downloads/turb-gpt-free-register-main --verify-only
```

Expected: no production references to compressed modules and source verification succeeds.

- [ ] **Step 6: Commit final packaging and docs**

```bash
git add services/codex-oauth-worker README.md .env.example docker-compose*.yml
git commit -m "docs(codex): document complete oauth worker port"
```

- [ ] **Step 7: Request final code review before deployment**

Review specifically for source omissions, Session/proxy divergence, Graph proxy leakage, Sentinel SDK bypass, secret logging, and Gateway API compatibility. Do not upload, deploy, restart, merge, or push until separately authorized by the user.
