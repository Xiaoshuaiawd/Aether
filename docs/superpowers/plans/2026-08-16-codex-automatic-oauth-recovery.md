# Codex Automatic OAuth Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a private Python protocol worker and Aether admin workflow that imports Outlook credentials, preflights the configured OpenAI proxy, and restores an invalid Codex OAuth key in place with precise error reporting.

**Architecture:** The Rust Gateway remains the only public control plane and database owner. It encrypts mailbox credentials and the Worker proxy in `system_configs`, persists recovery progress in the existing background-task store, polls an internal authenticated Worker job, and writes successful tokens through the existing key-level OAuth CAS path. A Python/Node sidecar contains only the source project's protocol, Sentinel, and Microsoft Graph OTP logic; it has no database access and no public port.

**Tech Stack:** Rust/Axum/Tokio, existing Aether data/runtime and Fernet encryption, Vue 3/TypeScript/Vitest, Python 3.12/Flask/curl_cffi/pytest, Node.js Sentinel runner, Docker Compose.

## Global Constraints

- Support both `email----password----client_id----refresh_token` and `email----password----refresh_token----client_id`.
- Normalize email for storage and bind one stored mailbox credential to every matching Codex key.
- Never expose or log mailbox passwords, Outlook refresh tokens, OpenAI tokens, Worker shared secrets, or proxy authentication.
- Run ChatGPT/Auth/Sentinel preflight before sending OTP and use the same OpenAI proxy/session for the complete OAuth flow.
- If a Worker proxy is configured, never fall back to direct access after proxy failure or HTTP 403.
- Keep Microsoft Graph traffic direct; it must not use the OpenAI Worker proxy.
- Only explicit OpenAI account error codes classify an account as banned, deactivated, or deleted; generic 403 responses do not.
- Restore the original `key_id`; never create a replacement key.
- Keep background automatic recovery disabled by default; manual “自动恢复” ships first.
- Do not copy source-project `.env`, `mail.txt`, account files, tokens, result files, or logs.
- Do not install Selenium, Playwright, Cloak, Roxy, or browser binaries.
- Use focused Rust tests and frontend specs; do not run the monolithic gateway test binary without a filter.

---

## File Structure

### New Worker files

- `services/codex-oauth-worker/app.py` — authenticated health, preflight, recovery-start, recovery-status, and result-consumption HTTP API.
- `services/codex-oauth-worker/aether_worker/models.py` — request/result DTOs, stages, stable error codes, and redaction helpers.
- `services/codex-oauth-worker/aether_worker/jobs.py` — bounded in-memory job registry and background execution.
- `services/codex-oauth-worker/aether_worker/preflight.py` — ChatGPT/Auth/Sentinel preflight and stage-specific errors.
- `services/codex-oauth-worker/aether_worker/oauth.py` — protocol-only Codex OAuth facade adapted from the supplied project.
- `services/codex-oauth-worker/aether_worker/outlook.py` — Microsoft Graph token refresh, polling, and OTP extraction.
- `services/codex-oauth-worker/aether_worker/protocol/` — minimal adapted session, Sentinel, PKCE, authorize, callback, and token-exchange modules.
- `services/codex-oauth-worker/sentinel/sdk.js` and `sentinel-runner.js` — supplied Sentinel runtime assets.
- `services/codex-oauth-worker/tests/` — isolated HTTP/protocol tests with mocked upstreams.
- `services/codex-oauth-worker/requirements.txt`, `Dockerfile`, `.dockerignore`, and `THIRD_PARTY_LICENSES.md` — reproducible sidecar packaging and MIT attribution.

### Gateway files

- `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/` — parser, encrypted settings, Worker client, recovery task, route handlers, and response redaction.
- `apps/aether-gateway/src/handlers/admin/provider/oauth/mod.rs` and `dispatch/mod.rs` — register local recovery handlers.
- `apps/aether-gateway/src/handlers/admin/provider/shared/paths/oauth.rs` — parse new admin route paths.
- `apps/aether-gateway/src/control/route/oauth.rs` and focused control tests — classify new routes as admin-only local operations.
- `apps/aether-gateway/src/task_runtime/mod.rs` — register `admin.provider.oauth.codex_recovery`.
- `apps/aether-gateway/src/handlers/admin/provider/oauth/dispatch/complete/key.rs` — extract a reusable CAS token-persistence helper without changing manual OAuth behavior.
- `crates/aether-admin/src/system.rs` — mark Worker proxy and mailbox-credential bundle keys as sensitive.

### Frontend files

- `frontend/src/api/endpoints/codex_oauth_recovery.ts` — typed recovery API client.
- `frontend/src/features/pool/components/CodexMailboxImportDialog.vue` — two-format batch import and per-line feedback.
- `frontend/src/views/admin/system-settings/CodexOAuthWorkerSection.vue` — health, proxy, preflight, and disabled-by-default automation setting.
- `frontend/src/views/admin/PoolManagement.vue`, `PoolManagementHeader.vue`, and `SystemSettings.vue` — wire the new flows into existing pages.
- Focused Vitest specs beside the affected views/components.

### Deployment files

- `docker-compose.yml`, `docker-compose.single-node.yml`, `docker-compose.local.yml`, and `docker-compose.release-local.yml` — add the private Worker service and Gateway connection environment.
- `.env.example` — document Worker URL/shared secret and safe defaults.

---

### Task 1: Build the Worker contract, authentication, and job registry

**Files:**
- Create: `services/codex-oauth-worker/app.py`
- Create: `services/codex-oauth-worker/aether_worker/__init__.py`
- Create: `services/codex-oauth-worker/aether_worker/models.py`
- Create: `services/codex-oauth-worker/aether_worker/jobs.py`
- Create: `services/codex-oauth-worker/tests/test_api.py`
- Create: `services/codex-oauth-worker/requirements.txt`

**Interfaces:**
- Consumes: `AETHER_OAUTH_WORKER_SHARED_SECRET` environment variable.
- Produces: `GET /health`, `POST /v1/preflight`, `POST /v1/recoveries`, `GET /v1/recoveries/<job_id>`, and `DELETE /v1/recoveries/<job_id>`.
- Produces: terminal result shape `{status, stage, error_code, message, http_status, credentials}` where `credentials` is present only for success.

- [ ] **Step 1: Write failing API/authentication and registry tests**

```python
def test_private_routes_require_bearer_secret(client):
    response = client.post("/v1/preflight", json={})
    assert response.status_code == 401

def test_recovery_job_exposes_stage_but_not_input_secrets(client, auth_headers, fake_runner):
    response = client.post("/v1/recoveries", headers=auth_headers, json=VALID_REQUEST)
    job_id = response.get_json()["job_id"]
    payload = client.get(f"/v1/recoveries/{job_id}", headers=auth_headers).get_json()
    assert payload["stage"] in {"queued", "network_preflight"}
    assert "mail-password" not in str(payload)
    assert "outlook-refresh" not in str(payload)
```

- [ ] **Step 2: Run the focused tests and verify failure**

Run: `cd services/codex-oauth-worker && python3 -m pytest tests/test_api.py -q`

Expected: FAIL because the Worker app and DTOs do not exist.

- [ ] **Step 3: Implement stable models, redaction, constant-time auth, and a bounded in-memory registry**

```python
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

class WorkerFailure(Exception):
    def __init__(self, code: str, message: str, *, stage: str, http_status: int | None = None): ...
```

The registry must cap retained jobs, expire terminal jobs, never serialize request inputs, and delete successful token results after Gateway consumption.

- [ ] **Step 4: Run Worker API tests**

Run: `cd services/codex-oauth-worker && python3 -m pytest tests/test_api.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/codex-oauth-worker
git commit -m "feat(codex): scaffold private oauth worker"
```

### Task 2: Port protocol preflight, Outlook OTP, Sentinel, and Codex OAuth

**Files:**
- Create: `services/codex-oauth-worker/aether_worker/preflight.py`
- Create: `services/codex-oauth-worker/aether_worker/outlook.py`
- Create: `services/codex-oauth-worker/aether_worker/oauth.py`
- Create: `services/codex-oauth-worker/aether_worker/protocol/session.py`
- Create: `services/codex-oauth-worker/aether_worker/protocol/sentinel.py`
- Create: `services/codex-oauth-worker/aether_worker/protocol/authorize.py`
- Create: `services/codex-oauth-worker/sentinel/sdk.js`
- Create: `services/codex-oauth-worker/sentinel/sentinel-runner.js`
- Create: `services/codex-oauth-worker/tests/test_preflight.py`
- Create: `services/codex-oauth-worker/tests/test_outlook.py`
- Create: `services/codex-oauth-worker/tests/test_oauth.py`
- Create: `services/codex-oauth-worker/THIRD_PARTY_LICENSES.md`

**Interfaces:**
- Consumes: `run_recovery(request, report_stage)` from Task 1.
- Produces: `run_preflight(proxy: str | None) -> PreflightResult`.
- Produces: `recover_codex(request: RecoveryRequest, report_stage: Callable) -> OAuthCredentials`.
- Origin: adapt only required logic from `/Users/zhang/Downloads/turb-gpt-free-register-main`; retain MIT notice and exclude runtime account data.

- [ ] **Step 1: Write mocked upstream tests**

```python
def test_auth_preflight_403_stops_before_otp(fake_http, send_otp):
    fake_http.queue(200, 403)
    with pytest.raises(WorkerFailure) as error:
        recover_codex(REQUEST, report_stage=lambda _: None)
    assert error.value.code == "network_auth_403"
    send_otp.assert_not_called()

def test_configured_proxy_never_falls_back(fake_session_factory):
    fake_session_factory.fail_proxy("socks5h://user:pass@proxy:1080")
    with pytest.raises(WorkerFailure) as error:
        run_preflight("socks5h://user:pass@proxy:1080")
    assert error.value.code == "network_proxy_unreachable"
    assert fake_session_factory.created_proxies == ["socks5h://user:pass@proxy:1080"]

@pytest.mark.parametrize("status,code", [(401, "mail_auth_401"), (403, "mail_forbidden_403")])
def test_graph_auth_errors_are_classified(status, code, graph):
    graph.respond(status)
    with pytest.raises(WorkerFailure) as error:
        fetch_otp(OUTLOOK_CREDENTIALS, after_timestamp=100)
    assert error.value.code == code
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `cd services/codex-oauth-worker && python3 -m pytest tests/test_preflight.py tests/test_outlook.py tests/test_oauth.py -q`

Expected: FAIL because protocol modules are absent.

- [ ] **Step 3: Port the minimum protocol implementation**

Implement one `curl_cffi` session with an explicit proxy argument. Run these preflight checks before calling the email submit/send endpoints:

```python
PREFLIGHT_TARGETS = (
    ("chatgpt", "https://chatgpt.com/login", "network_chatgpt_403"),
    ("auth", "https://auth.openai.com/log-in", "network_auth_403"),
    ("sentinel", SENTINEL_FRAME_URL, "network_sentinel_403"),
)
```

Port PKCE/state generation, authorize bootstrap, Sentinel challenge/Node runner, email submission, OTP sending/validation, workspace/consent callback resolution, and `/oauth/token` exchange. Graph requests use a separate direct session with `proxies={}`.

- [ ] **Step 4: Map protocol failures without generic-403 account assumptions**

```python
ACCOUNT_ERROR_CODES = {
    "account_banned": "account_banned",
    "account_deactivated": "account_deactivated",
    "account_deleted": "account_deleted",
}

def classify_openai_failure(stage, status, payload):
    account_code = extract_structured_error_code(payload)
    if account_code in ACCOUNT_ERROR_CODES:
        return ACCOUNT_ERROR_CODES[account_code]
    if requires_phone(payload):
        return "phone_verification_required"
    if status == 403:
        return "risk_controlled"
    return stage_default_error(stage)
```

- [ ] **Step 5: Run all Worker tests**

Run: `cd services/codex-oauth-worker && python3 -m pytest -q`

Expected: PASS, including proof that a preflight 403 never sends OTP and Graph never receives the OpenAI proxy.

- [ ] **Step 6: Commit**

```bash
git add services/codex-oauth-worker
git commit -m "feat(codex): port protocol oauth recovery worker"
```

### Task 3: Add encrypted mailbox and Worker settings to Gateway

**Files:**
- Create: `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/mod.rs`
- Create: `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/credentials.rs`
- Create: `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/settings.rs`
- Modify: `apps/aether-gateway/src/handlers/admin/provider/oauth/mod.rs`
- Modify: `crates/aether-admin/src/system.rs`

**Interfaces:**
- Produces: `parse_mailbox_import(text: &str) -> Vec<MailboxImportLine>`.
- Produces: `load_mailbox_credentials(state)`, `import_mailbox_credentials(state, text)`, `delete_mailbox_credential(state, email)`.
- Produces: `load_worker_settings(state)` and `save_worker_settings(state, update)`.
- Stores encrypted bundles under `codex_oauth_mail_credentials` and `codex_oauth_worker_proxy`; stores `codex_oauth_auto_recovery_enabled` as a normal boolean.

- [ ] **Step 1: Write parser and secret-masking tests**

```rust
#[test]
fn parses_both_mailbox_orders() {
    let client_id = "9188040d-6c67-4c5b-b112-36a304b66dad";
    for line in [
        format!("a@example.com----pw----{client_id}----refresh-value"),
        format!("a@example.com----pw----refresh-value----{client_id}"),
    ] {
        let item = parse_mailbox_import(&line).remove(0);
        assert_eq!(item.client_id.as_deref(), Some(client_id));
        assert_eq!(item.refresh_token.as_deref(), Some("refresh-value"));
    }
}

#[test]
fn ambiguous_client_id_positions_are_rejected_with_line_number() { ... }

#[test]
fn worker_proxy_and_mailbox_bundle_are_sensitive_system_configs() {
    assert!(is_sensitive_admin_system_config_key("codex_oauth_worker_proxy"));
    assert!(is_sensitive_admin_system_config_key("codex_oauth_mail_credentials"));
}
```

- [ ] **Step 2: Run focused Rust tests and verify failure**

Run: `cargo test -p aether-gateway codex_recovery --lib`

Expected: FAIL because the recovery module does not exist.

- [ ] **Step 3: Implement strict two-order parsing and encrypted bundle helpers**

```rust
const MAILBOX_CONFIG_KEY: &str = "codex_oauth_mail_credentials";
const WORKER_PROXY_CONFIG_KEY: &str = "codex_oauth_worker_proxy";
const AUTO_RECOVERY_CONFIG_KEY: &str = "codex_oauth_auto_recovery_enabled";

fn classify_client_id(value: &str) -> bool {
    uuid::Uuid::parse_str(value.trim()).is_ok()
}
```

Encrypt the complete mailbox bundle before `upsert_system_config_entry`; decrypt only inside recovery execution. API summaries contain email, configured state, timestamps, and validation state, never secret fields.

- [ ] **Step 4: Implement normalized-email association summary**

Read provider catalog keys, derive their Codex email from decrypted auth config only in Gateway memory, and return `matched_key_ids` count for each imported row. Never copy mailbox secrets into provider metadata.

- [ ] **Step 5: Run focused tests**

Run: `cargo test -p aether-gateway codex_recovery --lib && cargo test -p aether-admin sensitive_admin_system_config --lib`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery crates/aether-admin/src/system.rs apps/aether-gateway/src/handlers/admin/provider/oauth/mod.rs
git commit -m "feat(codex): store automatic recovery settings securely"
```

### Task 4: Implement Worker client, recovery task, status persistence, and CAS writeback

**Files:**
- Create: `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/worker_client.rs`
- Create: `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/task.rs`
- Modify: `apps/aether-gateway/src/handlers/admin/provider/oauth/dispatch/complete/key.rs`
- Modify: `apps/aether-gateway/src/task_runtime/mod.rs`

**Interfaces:**
- Consumes: Worker contract from Tasks 1–2 and encrypted settings from Task 3.
- Produces: `start_codex_recovery(app, key_id, trigger) -> task_id`.
- Produces: `read_codex_recovery_task(state, task_id) -> public task payload`.
- Produces: reusable `persist_completed_key_oauth_with_cas(...)` shared by manual complete and automatic recovery.

- [ ] **Step 1: Write task mapping, lock, redaction, and CAS tests**

```rust
#[test]
fn worker_errors_keep_their_precise_public_code() {
    let mapped = map_worker_failure("network_sentinel_403", Some(403));
    assert_eq!(mapped.public_code, "network_sentinel_403");
    assert!(!mapped.account_invalid);
}

#[test]
fn account_banned_is_not_inferred_from_plain_403() { ... }

#[tokio::test]
async fn second_running_task_for_same_key_returns_conflict() { ... }

#[tokio::test]
async fn changed_key_auth_config_causes_key_conflict_without_write() { ... }
```

- [ ] **Step 2: Run focused tests and verify failure**

Run: `cargo test -p aether-gateway codex_recovery --lib`

Expected: FAIL for missing Worker client/task implementation.

- [ ] **Step 3: Implement the private Worker client**

Read `AETHER_CODEX_OAUTH_WORKER_URL` and `AETHER_CODEX_OAUTH_WORKER_SHARED_SECRET`. Set connect/request timeouts and `Authorization: Bearer ...`; never log request bodies. Start a Worker job, poll stage at a bounded interval, consume terminal results, then issue `DELETE`.

- [ ] **Step 4: Implement persistent progress and per-key lock**

```rust
pub(crate) const TASK_KEY_CODEX_OAUTH_RECOVERY: &str = "admin.provider.oauth.codex_recovery";
let lock_key = format!("task_runtime:lock:{TASK_KEY_CODEX_OAUTH_RECOVERY}:{key_id}");
```

Store only key ID, masked email, trigger, stage, progress, stable error code, safe message, HTTP status, timestamps, and duration in `background_task_runs`. Store no Worker request or token result.

- [ ] **Step 5: Extract and reuse the existing key-level CAS persistence path**

The helper accepts the key snapshot captured before Worker execution and the returned token set. It must retain duplicate-account locks, auth-config encryption, Codex metadata generation increment, quota clearing, and post-update status refresh already used by manual complete.

- [ ] **Step 6: Run focused task tests**

Run: `cargo test -p aether-gateway codex_recovery --lib && cargo test -p aether-gateway codex_oauth_complete --lib`

Expected: PASS and existing manual reauthorization tests remain green.

- [ ] **Step 7: Commit**

```bash
git add apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery apps/aether-gateway/src/handlers/admin/provider/oauth/dispatch/complete/key.rs apps/aether-gateway/src/task_runtime/mod.rs
git commit -m "feat(codex): orchestrate automatic oauth recovery"
```

### Task 5: Expose admin-only Gateway routes

**Files:**
- Create: `apps/aether-gateway/src/handlers/admin/provider/oauth/codex_recovery/routes.rs`
- Modify: `apps/aether-gateway/src/handlers/admin/provider/oauth/dispatch/mod.rs`
- Modify: `apps/aether-gateway/src/handlers/admin/provider/shared/paths/oauth.rs`
- Modify: `apps/aether-gateway/src/control/route/oauth.rs`
- Modify: `apps/aether-gateway/src/control/tests/admin_oauth.rs`

**Interfaces:**
- Produces:
  - `POST /api/admin/provider-oauth/codex/mail-credentials/import`
  - `GET /api/admin/provider-oauth/codex/mail-credentials`
  - `DELETE /api/admin/provider-oauth/codex/mail-credentials/:email`
  - `GET|PUT /api/admin/provider-oauth/codex/worker-settings`
  - `POST /api/admin/provider-oauth/codex/worker-preflight`
  - `POST /api/admin/provider-oauth/keys/:keyId/auto-recover`
  - `GET /api/admin/provider-oauth/codex/recovery-tasks/:taskId`

- [ ] **Step 1: Write route classification and handler contract tests**

```rust
#[test]
fn classifies_codex_auto_recover_as_admin_provider_oauth_route() {
    let decision = classify(Method::POST, "/api/admin/provider-oauth/keys/key-1/auto-recover");
    assert_eq!(decision.route_kind.as_deref(), Some("codex_auto_recover"));
}
```

Add response assertions proving imported credentials and settings never echo secrets.

- [ ] **Step 2: Run tests and verify failure**

Run: `cargo test -p aether-gateway admin_oauth --lib`

Expected: FAIL because the routes are not classified or dispatched.

- [ ] **Step 3: Implement path parsing, route classification, handlers, and audit taxonomy**

Validate admin principal through the existing control path. Return `409` for an already-running key task, `422` for per-line import validation failures while retaining successful lines in the batch response, and `503` when Worker configuration/health is unavailable.

- [ ] **Step 4: Run focused route tests**

Run: `cargo test -p aether-gateway admin_oauth --lib && cargo test -p aether-gateway codex_recovery --lib`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/aether-gateway/src/handlers/admin/provider/oauth apps/aether-gateway/src/handlers/admin/provider/shared/paths/oauth.rs apps/aether-gateway/src/control
git commit -m "feat(codex): expose automatic recovery admin api"
```

### Task 6: Add frontend API, batch mailbox import, and account recovery action

**Files:**
- Create: `frontend/src/api/endpoints/codex_oauth_recovery.ts`
- Create: `frontend/src/features/pool/components/CodexMailboxImportDialog.vue`
- Create: `frontend/src/features/pool/components/__tests__/CodexMailboxImportDialog.spec.ts`
- Modify: `frontend/src/features/pool/components/PoolManagementHeader.vue`
- Modify: `frontend/src/views/admin/PoolManagement.vue`
- Modify: `frontend/src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts`
- Modify: `frontend/src/i18n/messages.ts`

**Interfaces:**
- Consumes: Task 5 admin APIs.
- Produces: mailbox import dialog, per-key `自动恢复`, task polling, stage labels, and manual-OAuth fallback.

- [ ] **Step 1: Write failing component and page tests**

```ts
it('shows both supported mailbox formats and line failures', async () => {
  const wrapper = mountDialog()
  expect(wrapper.text()).toContain('邮箱----密码----client_id----refresh_token')
  expect(wrapper.text()).toContain('邮箱----密码----refresh_token----client_id')
})

it('keeps manual OAuth visible after manual_required', async () => {
  recoveryApi.task.mockResolvedValue({ status: 'manual_required', error_code: 'phone_verification_required' })
  const wrapper = mountPoolWithInvalidCodexKey()
  await wrapper.get('[data-testid="codex-auto-recover"]').trigger('click')
  expect(wrapper.get('[data-testid="provider-key-reauthorize"]').exists()).toBe(true)
})
```

- [ ] **Step 2: Run focused frontend tests and verify failure**

Run: `cd frontend && npm run test:unit -- CodexMailboxImportDialog PoolManagement.codex-cycle-stats`

Expected: FAIL because UI/API modules are absent.

- [ ] **Step 3: Implement typed API calls and accessible import dialog**

The dialog uses a visible label, persistent format helper, line-numbered errors, disabled/loading submit state, and summary counts. It does not retain the textarea after successful import and never renders secret fields from request data into result rows.

- [ ] **Step 4: Add header entry and per-key recovery interaction**

Only show the import entry for a Codex provider. Only enable automatic recovery when a credential is associated. Poll the task while nonterminal, render the current stage using `aria-live="polite"`, refresh the key after success, and show classified failure copy plus manual reauthorization after failure.

- [ ] **Step 5: Run focused frontend tests and typecheck**

Run: `cd frontend && npm run test:unit -- CodexMailboxImportDialog PoolManagement.codex-cycle-stats && npm run type-check`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/api/endpoints/codex_oauth_recovery.ts frontend/src/features/pool frontend/src/views/admin/PoolManagement.vue frontend/src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts frontend/src/i18n/messages.ts
git commit -m "feat(codex): add automatic recovery controls"
```

### Task 7: Add OAuth Worker settings and preflight UI

**Files:**
- Create: `frontend/src/views/admin/system-settings/CodexOAuthWorkerSection.vue`
- Create: `frontend/src/views/admin/system-settings/__tests__/CodexOAuthWorkerSection.spec.ts`
- Modify: `frontend/src/views/admin/SystemSettings.vue`
- Modify: `frontend/src/i18n/messages.ts`

**Interfaces:**
- Consumes: Worker settings and preflight APIs from Task 5.
- Produces: masked proxy edit/clear, Worker health, three-node preflight result, and background-auto-recovery toggle defaulted off.

- [ ] **Step 1: Write failing settings tests**

```ts
it('never renders proxy credentials and reports the failed preflight node', async () => {
  api.getSettings.mockResolvedValue({ proxy_configured: true, proxy_masked: 'socks5h://***@proxy:1080' })
  api.preflight.mockResolvedValue({ ok: false, error_code: 'network_sentinel_403', http_status: 403 })
  const wrapper = mountSection()
  expect(wrapper.text()).not.toContain('proxy-password')
  expect(wrapper.text()).toContain('Sentinel 出口 403')
})
```

- [ ] **Step 2: Run the spec and verify failure**

Run: `cd frontend && npm run test:unit -- CodexOAuthWorkerSection`

Expected: FAIL because the component does not exist.

- [ ] **Step 3: Implement settings section and wire it into the existing TOC**

Use a password-style proxy field with explicit replace/clear actions, a 44px minimum action target, visible focus states, loading feedback, and node-by-node preflight output. The automation switch displays an explanatory warning and initially reads `false` from the backend default.

- [ ] **Step 4: Run settings tests and typecheck**

Run: `cd frontend && npm run test:unit -- CodexOAuthWorkerSection useSystemConfig && npm run type-check`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/views/admin/SystemSettings.vue frontend/src/views/admin/system-settings frontend/src/i18n/messages.ts
git commit -m "feat(codex): add oauth worker settings"
```

### Task 8: Package the Worker and verify the integrated feature

**Files:**
- Create: `services/codex-oauth-worker/Dockerfile`
- Create: `services/codex-oauth-worker/.dockerignore`
- Modify: `docker-compose.yml`
- Modify: `docker-compose.single-node.yml`
- Modify: `docker-compose.local.yml`
- Modify: `docker-compose.release-local.yml`
- Modify: `.env.example`
- Modify: `README.md`

**Interfaces:**
- Gateway environment: `AETHER_CODEX_OAUTH_WORKER_URL=http://codex-oauth-worker:8090` and `AETHER_CODEX_OAUTH_WORKER_SHARED_SECRET`.
- Worker environment: matching `AETHER_OAUTH_WORKER_SHARED_SECRET`.
- Worker has no `ports` entry; only an internal `expose: ["8090"]` and health check.

- [ ] **Step 1: Add a packaging test and Compose config assertions**

Run: `docker compose config`

Expected before implementation: Worker service is absent.

- [ ] **Step 2: Build a minimal Python/Node Worker image**

Use a Python 3.12 slim runtime with Node.js only for `sentinel-runner.js`. Install pinned protocol dependencies, run as a non-root user, keep the root filesystem read-only in Compose, and mount only a tmpfs for temporary Sentinel challenge files.

- [ ] **Step 3: Add Worker services and safe environment documentation**

```yaml
codex-oauth-worker:
  build: ./services/codex-oauth-worker
  environment:
    AETHER_OAUTH_WORKER_SHARED_SECRET: ${AETHER_CODEX_OAUTH_WORKER_SHARED_SECRET}
  expose: ["8090"]
  read_only: true
  tmpfs: ["/tmp:size=32m,mode=1777"]
```

Do not publish port `8090`. Add `depends_on` health wiring without embedding a real secret.

- [ ] **Step 4: Run complete focused verification**

Run:

```bash
cd services/codex-oauth-worker && python3 -m pytest -q
cargo test -p aether-admin sensitive_admin_system_config --lib
cargo test -p aether-gateway codex_recovery --lib
cargo test -p aether-gateway admin_oauth --lib
cd frontend && npm run test:unit -- CodexMailboxImportDialog CodexOAuthWorkerSection PoolManagement.codex-cycle-stats
cd frontend && npm run type-check
docker compose config
git diff --check
```

Expected: every command passes; Compose shows an internal-only Worker and no published Worker port.

- [ ] **Step 5: Perform a secret-leak scan**

Run:

```bash
rg -n "mail-password|outlook-refresh|proxy-password" services apps frontend docs --glob '!**/tests/**'
git diff -- . ':!docs/superpowers/**' | rg -n "Authorization: Bearer|refresh_token.*(print|debug|info)|password.*(print|debug|info)"
```

Expected: no hard-coded test secrets outside tests and no credential logging.

- [ ] **Step 6: Commit**

```bash
git add services/codex-oauth-worker docker-compose.yml docker-compose.single-node.yml docker-compose.local.yml docker-compose.release-local.yml .env.example README.md
git commit -m "build(codex): package automatic oauth worker"
```

## Final Acceptance

- Importing either four-part format produces the same normalized stored credential.
- A shared mailbox record reports every matching Codex key without duplicating secrets.
- A proxy/Auth/Sentinel 403 fails in preflight before OTP and displays the exact node.
- Microsoft Graph 401 displays “邮箱授权失效”; explicit account ban/deactivation displays the account condition; generic 403 never displays “账号封禁”.
- Automatic recovery updates the original key and a concurrent manual OAuth update wins through CAS.
- Worker and Gateway logs contain no credentials or complete upstream bodies.
- The Worker has no public host port and no browser dependencies.
- Background automatic recovery is visibly default-off.
- No production server upload, build, or restart occurs until local verification passes and the user requests deployment.
