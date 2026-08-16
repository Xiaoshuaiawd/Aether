use super::super::state::enrich_admin_provider_oauth_auth_config;
use super::settings::{load_mailbox_credentials, load_worker_proxy};
use super::worker_client::{WorkerClient, WorkerClientError, WorkerCredentials, WorkerJob};
use crate::handlers::admin::provider::oauth::dispatch::persist_completed_key_oauth_with_cas;
use crate::handlers::admin::request::AdminAppState;
use crate::provider_key_auth::provider_key_is_oauth_managed;
use crate::task_runtime::{
    append_event_with_logging, build_task_run_id, task_definition, update_run_status,
    upsert_run_with_logging, TASK_KEY_CODEX_OAUTH_RECOVERY,
};
use crate::{AppState, GatewayError};
use aether_data_contracts::repository::background_tasks::{
    BackgroundTaskKind, BackgroundTaskStatus, UpsertBackgroundTaskRun,
};
use axum::http;
use serde_json::{json, Value};
use std::collections::HashSet;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const RECOVERY_LOCK_TTL: Duration = Duration::from_secs(15 * 60);
const WORKER_POLL_INTERVAL: Duration = Duration::from_secs(2);
const WORKER_POLL_LIMIT: usize = 300;
const BACKGROUND_RECOVERY_INTERVAL: Duration = Duration::from_secs(5 * 60);
const BACKGROUND_RECOVERY_COOLDOWN: Duration = Duration::from_secs(30 * 60);
const BACKGROUND_RECOVERY_BATCH_LIMIT: usize = 8;

#[derive(Debug, Clone)]
pub(super) struct StartRecoveryError {
    pub(super) status: http::StatusCode,
    pub(super) code: &'static str,
    pub(super) message: String,
}

fn now_unix_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .map(|value| value.as_secs())
        .unwrap_or_default()
}

fn mask_email(email: &str) -> String {
    let Some((local, domain)) = email.split_once('@') else {
        return "***".to_string();
    };
    let prefix = local
        .chars()
        .next()
        .map(|value| value.to_string())
        .unwrap_or_default();
    format!("{prefix}***@{domain}")
}

fn progress_for_stage(stage: &str) -> u16 {
    match stage {
        "queued" => 0,
        "network_preflight" => 10,
        "sending_otp" => 30,
        "waiting_mail" => 50,
        "validating_otp" => 70,
        "exchanging_token" => 85,
        "updating_key" => 95,
        "succeeded" | "manual_required" | "failed" => 100,
        _ => 5,
    }
}

fn worker_progress_payload(run_id: &str, stage: &str, message: &str) -> Value {
    json!({
        "task_id": run_id,
        "status": "running",
        "stage": stage,
        "message": message,
        "progress_percent": progress_for_stage(stage),
    })
}

fn oauth_status_needs_auto_recovery(status_snapshot: Option<&Value>) -> bool {
    status_snapshot
        .and_then(|snapshot| snapshot.get("oauth"))
        .and_then(|oauth| oauth.get("code"))
        .and_then(Value::as_str)
        .is_some_and(|code| matches!(code, "invalid" | "reauth_required"))
}

fn worker_error(error: WorkerClientError) -> StartRecoveryError {
    StartRecoveryError {
        status: http::StatusCode::SERVICE_UNAVAILABLE,
        code: "worker_unavailable",
        message: error.to_string(),
    }
}

pub(super) async fn start_recovery(
    state: &AdminAppState<'_>,
    key_id: &str,
) -> Result<Result<String, StartRecoveryError>, GatewayError> {
    start_recovery_with_trigger(state, key_id, "manual").await
}

async fn start_recovery_with_trigger(
    state: &AdminAppState<'_>,
    key_id: &str,
    trigger: &'static str,
) -> Result<Result<String, StartRecoveryError>, GatewayError> {
    let Some(key) = state
        .read_provider_catalog_keys_by_ids(&[key_id.to_string()])
        .await?
        .into_iter()
        .next()
    else {
        return Ok(Err(StartRecoveryError {
            status: http::StatusCode::NOT_FOUND,
            code: "key_not_found",
            message: "Key 不存在".to_string(),
        }));
    };
    let Some(provider) = state
        .read_provider_catalog_providers_by_ids(std::slice::from_ref(&key.provider_id))
        .await?
        .into_iter()
        .next()
    else {
        return Ok(Err(StartRecoveryError {
            status: http::StatusCode::NOT_FOUND,
            code: "provider_not_found",
            message: "Provider 不存在".to_string(),
        }));
    };
    if !provider.provider_type.eq_ignore_ascii_case("codex")
        || !provider_key_is_oauth_managed(&key, "codex")
    {
        return Ok(Err(StartRecoveryError {
            status: http::StatusCode::BAD_REQUEST,
            code: "unsupported_key",
            message: "该 Key 不是 Codex OAuth 账号".to_string(),
        }));
    }
    let email = state
        .parse_catalog_auth_config_json(&key)
        .and_then(|config| {
            config
                .get("email")
                .and_then(Value::as_str)
                .map(str::trim)
                .map(str::to_ascii_lowercase)
        })
        .filter(|email| !email.is_empty());
    let Some(email) = email else {
        return Ok(Err(StartRecoveryError {
            status: http::StatusCode::UNPROCESSABLE_ENTITY,
            code: "mail_credential_missing",
            message: "该 Key 缺少可匹配的邮箱".to_string(),
        }));
    };
    let mailbox = load_mailbox_credentials(state).await?.remove(&email);
    let Some(mailbox) = mailbox else {
        return Ok(Err(StartRecoveryError {
            status: http::StatusCode::UNPROCESSABLE_ENTITY,
            code: "mail_credential_missing",
            message: "未导入该邮箱的恢复凭据".to_string(),
        }));
    };
    let client = match WorkerClient::from_env() {
        Ok(client) => client,
        Err(error) => return Ok(Err(worker_error(error))),
    };
    let proxy = load_worker_proxy(state).await?;
    let run_id = build_task_run_id();
    let lock_key = format!("task_runtime:lock:{TASK_KEY_CODEX_OAUTH_RECOVERY}:{key_id}");
    let lease = state
        .runtime_state()
        .lock_try_acquire(&lock_key, &run_id, RECOVERY_LOCK_TTL)
        .await
        .map_err(|error| GatewayError::Internal(error.to_string()))?;
    let Some(lease) = lease else {
        return Ok(Err(StartRecoveryError {
            status: http::StatusCode::CONFLICT,
            code: "recovery_already_running",
            message: "该账号已有自动恢复任务正在运行".to_string(),
        }));
    };
    let created_at = now_unix_secs();
    if state.has_background_task_data_writer() {
        let max_attempts = task_definition(TASK_KEY_CODEX_OAUTH_RECOVERY)
            .map(|definition| definition.retry_policy.max_attempts)
            .unwrap_or(1);
        let _ = upsert_run_with_logging(
            state.app(),
            UpsertBackgroundTaskRun {
                id: run_id.clone(),
                task_key: TASK_KEY_CODEX_OAUTH_RECOVERY.to_string(),
                kind: BackgroundTaskKind::OnDemand,
                trigger: trigger.to_string(),
                status: BackgroundTaskStatus::Queued,
                attempt: 1,
                max_attempts,
                owner_instance: Some(state.app().tunnel.local_instance_id().to_string()),
                progress_percent: 0,
                progress_message: Some("等待 Worker 执行".to_string()),
                payload_json: Some(
                    json!({ "key_id": key_id, "email": mask_email(&email), "trigger": trigger }),
                ),
                result_json: None,
                error_message: None,
                cancel_requested: false,
                created_by: Some(if trigger == "background" {
                    "system".to_string()
                } else {
                    "admin".to_string()
                }),
                created_at_unix_secs: created_at,
                started_at_unix_secs: None,
                finished_at_unix_secs: None,
                updated_at_unix_secs: created_at,
            },
        )
        .await;
    }
    let app = state.cloned_app();
    let key_id = key.id.clone();
    let expected_encrypted_auth_config = key.encrypted_auth_config.clone();
    let spawned_run_id = run_id.clone();
    tokio::spawn(async move {
        run_recovery_task(
            app,
            spawned_run_id,
            key_id,
            expected_encrypted_auth_config,
            email,
            mailbox,
            proxy,
            client,
            lease,
        )
        .await;
    });
    Ok(Ok(run_id))
}

async fn recently_attempted_key_ids(
    app: &AppState,
    now: u64,
) -> Result<HashSet<String>, GatewayError> {
    use aether_data_contracts::repository::background_tasks::BackgroundTaskListQuery;

    let page = app
        .list_background_task_runs(&BackgroundTaskListQuery {
            task_key_substring: Some(TASK_KEY_CODEX_OAUTH_RECOVERY.to_string()),
            offset: 0,
            limit: 256,
            ..BackgroundTaskListQuery::default()
        })
        .await?;
    let cutoff = now.saturating_sub(BACKGROUND_RECOVERY_COOLDOWN.as_secs());
    Ok(page
        .items
        .into_iter()
        .filter(|run| run.created_at_unix_secs >= cutoff)
        .filter_map(|run| {
            run.payload_json
                .as_ref()
                .and_then(|payload| payload.get("key_id"))
                .and_then(Value::as_str)
                .map(ToOwned::to_owned)
        })
        .collect())
}

async fn perform_background_recovery_once(app: &AppState) -> Result<(), GatewayError> {
    let state = AdminAppState::new(app);
    if !super::settings::load_worker_settings(&state)
        .await?
        .auto_recovery_enabled
    {
        return Ok(());
    }
    let mailboxes = load_mailbox_credentials(&state).await?;
    if mailboxes.is_empty() {
        return Ok(());
    }
    let provider_ids = state
        .list_provider_catalog_providers(true)
        .await?
        .into_iter()
        .filter(|provider| provider.provider_type.eq_ignore_ascii_case("codex"))
        .map(|provider| provider.id)
        .collect::<Vec<_>>();
    if provider_ids.is_empty() {
        return Ok(());
    }
    let recent = recently_attempted_key_ids(app, now_unix_secs()).await?;
    let mut started = 0usize;
    for key in state
        .list_provider_catalog_keys_by_provider_ids(&provider_ids)
        .await?
    {
        if started >= BACKGROUND_RECOVERY_BATCH_LIMIT
            || !key.is_active
            || recent.contains(&key.id)
            || !provider_key_is_oauth_managed(&key, "codex")
            || !oauth_status_needs_auto_recovery(key.status_snapshot.as_ref())
        {
            continue;
        }
        let has_mailbox = state
            .parse_catalog_auth_config_json(&key)
            .and_then(|config| {
                config
                    .get("email")
                    .and_then(Value::as_str)
                    .map(str::trim)
                    .map(str::to_ascii_lowercase)
            })
            .is_some_and(|email| mailboxes.contains_key(&email));
        if !has_mailbox {
            continue;
        }
        if start_recovery_with_trigger(&state, &key.id, "background")
            .await?
            .is_ok()
        {
            started += 1;
        }
    }
    Ok(())
}

pub(crate) fn spawn_background_recovery_worker(
    app: AppState,
) -> Option<tokio::task::JoinHandle<()>> {
    if !app.has_provider_catalog_data_reader()
        || !app.has_provider_catalog_data_writer()
        || !app.has_background_task_data_writer()
        || !app.data.has_system_config_store()
    {
        return None;
    }
    Some(crate::task_runtime::spawn_singleton_worker(
        app,
        crate::task_runtime::TASK_KEY_CODEX_OAUTH_RECOVERY_WORKER,
        |app| async move {
            let mut interval = tokio::time::interval(BACKGROUND_RECOVERY_INTERVAL);
            interval.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
            loop {
                interval.tick().await;
                if let Err(error) = perform_background_recovery_once(&app).await {
                    tracing::warn!(error = ?error, "codex oauth background recovery tick failed");
                }
            }
        },
    ))
}

async fn run_recovery_task(
    app: AppState,
    run_id: String,
    key_id: String,
    expected_encrypted_auth_config: Option<String>,
    email: String,
    mailbox: super::settings::MailboxCredential,
    proxy: Option<String>,
    client: WorkerClient,
    lease: aether_runtime_state::RuntimeLockLease,
) {
    let started_at = now_unix_secs();
    let _ = update_run_status(
        &app,
        &run_id,
        BackgroundTaskStatus::Running,
        Some(1),
        Some("自动恢复已开始".to_string()),
        None,
        None,
        Some(started_at),
        None,
    )
    .await;
    append_event_with_logging(
        &app,
        &run_id,
        "running",
        "codex oauth recovery started",
        None,
    )
    .await;
    let result = execute_recovery(
        &app,
        &run_id,
        &key_id,
        expected_encrypted_auth_config,
        &email,
        &mailbox,
        proxy.as_deref(),
        &client,
    )
    .await;
    let finished_at = now_unix_secs();
    match result {
        Ok(job) => {
            let terminal_status = if job.status == "succeeded" {
                BackgroundTaskStatus::Succeeded
            } else {
                BackgroundTaskStatus::Failed
            };
            let _ = update_run_status(&app, &run_id, terminal_status, Some(100), Some(job.message.clone()), Some(json!({
                "key_id": key_id, "status": job.status, "stage": job.stage, "error_code": job.error_code,
                "message": job.message, "http_status": job.http_status, "finished_at": finished_at,
            })), job.error_code.clone(), None, Some(finished_at)).await;
        }
        Err(error) => {
            let _ = update_run_status(&app, &run_id, BackgroundTaskStatus::Failed, Some(100), Some(error.message.clone()), Some(json!({
                "key_id": key_id, "status": "failed", "stage": "failed", "error_code": error.code,
                "message": error.message.clone(), "finished_at": finished_at,
            })), Some(error.message), None, Some(finished_at)).await;
        }
    }
    let _ = app.runtime_state.lock_release(&lease).await;
}

async fn execute_recovery(
    app: &AppState,
    run_id: &str,
    key_id: &str,
    expected_encrypted_auth_config: Option<String>,
    email: &str,
    mailbox: &super::settings::MailboxCredential,
    proxy: Option<&str>,
    client: &WorkerClient,
) -> Result<WorkerJob, StartRecoveryError> {
    let started = client
        .start_recovery(mailbox, proxy)
        .await
        .map_err(worker_error)?;
    let worker_job_id = started.job_id;
    if worker_job_id.is_empty() {
        return Err(worker_error(WorkerClientError::InvalidResponse));
    }
    let mut terminal = None;
    for _ in 0..WORKER_POLL_LIMIT {
        tokio::time::sleep(WORKER_POLL_INTERVAL).await;
        let status = client.status(&worker_job_id).await.map_err(worker_error)?;
        let _ = update_run_status(
            app,
            run_id,
            BackgroundTaskStatus::Running,
            Some(progress_for_stage(&status.stage)),
            Some(status.message.clone()),
            Some(worker_progress_payload(
                run_id,
                &status.stage,
                &status.message,
            )),
            None,
            None,
            None,
        )
        .await;
        if matches!(
            status.status.as_str(),
            "succeeded" | "manual_required" | "failed"
        ) {
            terminal = Some(status);
            break;
        }
    }
    let status = terminal.ok_or_else(|| StartRecoveryError {
        status: http::StatusCode::GATEWAY_TIMEOUT,
        code: "worker_unavailable",
        message: "Worker 恢复任务超时".to_string(),
    })?;
    let consumed = client.consume(&worker_job_id).await.map_err(worker_error)?;
    if consumed.status != "succeeded" {
        return Ok(consumed);
    }
    let credentials = consumed
        .credentials
        .clone()
        .ok_or_else(|| worker_error(WorkerClientError::InvalidResponse))?;
    let _ = update_run_status(
        app,
        run_id,
        BackgroundTaskStatus::Running,
        Some(95),
        Some("正在更新原账号".to_string()),
        Some(worker_progress_payload(
            run_id,
            "updating_key",
            "正在更新原账号",
        )),
        None,
        None,
        None,
    )
    .await;
    persist_worker_credentials(
        app,
        key_id,
        expected_encrypted_auth_config,
        email,
        credentials,
    )
    .await?;
    Ok(consumed)
}

async fn persist_worker_credentials(
    app: &AppState,
    key_id: &str,
    expected_encrypted_auth_config: Option<String>,
    email: &str,
    credentials: WorkerCredentials,
) -> Result<(), StartRecoveryError> {
    let state = AdminAppState::new(app);
    let key = state
        .read_provider_catalog_keys_by_ids(&[key_id.to_string()])
        .await
        .map_err(|_| worker_error(WorkerClientError::Unavailable))?
        .into_iter()
        .next()
        .ok_or_else(|| StartRecoveryError {
            status: http::StatusCode::NOT_FOUND,
            code: "key_conflict",
            message: "Key 已不存在".to_string(),
        })?;
    if key.encrypted_auth_config != expected_encrypted_auth_config {
        return Err(StartRecoveryError {
            status: http::StatusCode::CONFLICT,
            code: "key_conflict",
            message: "恢复期间 Key 认证信息已变更".to_string(),
        });
    }
    let provider = state
        .read_provider_catalog_providers_by_ids(std::slice::from_ref(&key.provider_id))
        .await
        .map_err(|_| worker_error(WorkerClientError::Unavailable))?
        .into_iter()
        .next()
        .ok_or_else(|| StartRecoveryError {
            status: http::StatusCode::NOT_FOUND,
            code: "key_conflict",
            message: "Provider 已不存在".to_string(),
        })?;
    let now = now_unix_secs();
    let expires_at = credentials
        .expires_in
        .and_then(|seconds| now.checked_add(seconds));
    let mut token_payload = json!({
        "access_token": credentials.access_token,
        "refresh_token": credentials.refresh_token,
        "id_token": credentials.id_token,
        "token_type": "Bearer",
        "email": email,
    });
    if let Some(expires_in) = credentials.expires_in {
        token_payload["expires_in"] = json!(expires_in);
    }
    let mut auth_config = serde_json::Map::new();
    auth_config.insert("provider_type".to_string(), json!("codex"));
    auth_config.insert("updated_at".to_string(), json!(now));
    auth_config.insert(
        "refresh_token".to_string(),
        token_payload["refresh_token"].clone(),
    );
    auth_config.insert("token_type".to_string(), json!("Bearer"));
    auth_config.insert("email".to_string(), json!(email));
    if let Some(expires_at) = expires_at {
        auth_config.insert("expires_at".to_string(), json!(expires_at));
    }
    enrich_admin_provider_oauth_auth_config("codex", &mut auth_config, &token_payload);
    match persist_completed_key_oauth_with_cas(
        &state,
        &key,
        &provider,
        "codex",
        token_payload["access_token"].as_str().unwrap_or_default(),
        &auth_config,
        expires_at,
        expected_encrypted_auth_config,
        None,
    )
    .await
    .map_err(|_| worker_error(WorkerClientError::Unavailable))?
    {
        Ok(()) => Ok(()),
        Err(error) => Err(StartRecoveryError {
            status: error.status_code(),
            code: "key_conflict",
            message: error.detail().to_string(),
        }),
    }
}

pub(super) fn public_task_payload(
    run: &aether_data_contracts::repository::background_tasks::StoredBackgroundTaskRun,
) -> Value {
    run.result_json.clone().unwrap_or_else(|| {
        json!({
            "task_id": run.id, "status": run.status.as_database(),
            "stage": if run.status == BackgroundTaskStatus::Queued { "queued" } else { "running" },
            "message": run.progress_message, "progress_percent": run.progress_percent,
        })
    })
}

#[cfg(test)]
mod tests {
    use super::{
        mask_email, oauth_status_needs_auto_recovery, progress_for_stage, worker_progress_payload,
    };
    #[test]
    fn task_status_is_redacted_and_has_stable_progress() {
        assert_eq!(mask_email("alice@example.com"), "a***@example.com");
        assert_eq!(progress_for_stage("network_preflight"), 10);
        assert_eq!(progress_for_stage("exchanging_token"), 85);
        let progress = worker_progress_payload("task-1", "waiting_mail", "等待验证码");
        assert_eq!(progress["status"], "running");
        assert_eq!(progress["stage"], "waiting_mail");
    }

    #[test]
    fn background_recovery_selects_only_explicit_reauth_states() {
        for code in ["invalid", "reauth_required"] {
            assert!(oauth_status_needs_auto_recovery(Some(&serde_json::json!({
                "oauth": { "code": code, "requires_reauth": true }
            }))));
        }
        assert!(!oauth_status_needs_auto_recovery(Some(
            &serde_json::json!({
                "oauth": { "code": "expired", "requires_reauth": false }
            })
        )));
        assert!(!oauth_status_needs_auto_recovery(None));
    }
}
