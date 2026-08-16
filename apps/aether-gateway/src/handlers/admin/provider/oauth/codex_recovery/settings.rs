use super::credentials::MailboxImportLine;
use crate::handlers::admin::request::AdminAppState;
use crate::GatewayError;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};
use std::time::Duration;
use std::time::{SystemTime, UNIX_EPOCH};

const MAILBOX_CONFIG_LOCK_KEY: &str = "task_runtime:lock:codex_oauth_mail_credentials";
const MAILBOX_CONFIG_LOCK_TTL: Duration = Duration::from_secs(30);

pub(super) const MAILBOX_CONFIG_KEY: &str = "codex_oauth_mail_credentials";
pub(super) const WORKER_PROXY_CONFIG_KEY: &str = "codex_oauth_worker_proxy";
pub(super) const AUTO_RECOVERY_CONFIG_KEY: &str = "codex_oauth_auto_recovery_enabled";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub(super) struct MailboxCredential {
    pub(super) email: String,
    pub(super) password: String,
    pub(super) client_id: String,
    pub(super) refresh_token: String,
    pub(super) updated_at_unix_secs: u64,
}

#[derive(Debug, Clone, Serialize)]
pub(super) struct MailboxCredentialSummary {
    pub(super) email: String,
    pub(super) configured: bool,
    pub(super) matched_key_count: usize,
    pub(super) matched_key_ids: Vec<String>,
    pub(super) updated_at_unix_secs: u64,
}

#[derive(Debug, Clone, Serialize)]
pub(super) struct MailboxImportResult {
    pub(super) line_number: usize,
    pub(super) email: Option<String>,
    pub(super) status: &'static str,
    pub(super) error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub(super) struct WorkerSettings {
    pub(super) proxy_configured: bool,
    pub(super) proxy_masked: Option<String>,
    pub(super) auto_recovery_enabled: bool,
}

fn now_unix_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .map(|duration| duration.as_secs())
        .unwrap_or_default()
}

fn mask_proxy(proxy: &str) -> String {
    let Ok(mut parsed) = url::Url::parse(proxy) else {
        return "已配置".to_string();
    };
    if !parsed.username().is_empty() {
        let _ = parsed.set_username("***");
    }
    if parsed.password().is_some() {
        let _ = parsed.set_password(Some("***"));
    }
    parsed.to_string()
}

fn decrypt_config_string(
    state: &AdminAppState<'_>,
    value: Option<Value>,
) -> Result<Option<String>, GatewayError> {
    let Some(value) = value else {
        return Ok(None);
    };
    let ciphertext = value.as_str().ok_or_else(|| {
        GatewayError::Internal("encrypted Codex OAuth config has invalid format".into())
    })?;
    state
        .decrypt_catalog_secret_with_fallbacks(ciphertext)
        .map(Some)
        .ok_or_else(|| {
            GatewayError::Internal("encrypted Codex OAuth config cannot be decrypted".into())
        })
}

fn require_configured_proxy(value: Option<String>) -> Result<Option<String>, GatewayError> {
    match value {
        None => Ok(None),
        Some(proxy) if !proxy.trim().is_empty() => Ok(Some(proxy)),
        Some(_) => Err(GatewayError::Internal(
            "configured Codex OAuth Worker proxy is empty".into(),
        )),
    }
}

async fn acquire_mailbox_config_lock(
    state: &AdminAppState<'_>,
) -> Result<aether_runtime_state::RuntimeLockLease, GatewayError> {
    let owner = format!("codex-mailbox-config-{}", uuid::Uuid::new_v4());
    for _ in 0..20 {
        match state
            .runtime_state()
            .lock_try_acquire(MAILBOX_CONFIG_LOCK_KEY, &owner, MAILBOX_CONFIG_LOCK_TTL)
            .await
        {
            Ok(Some(lease)) => return Ok(lease),
            Ok(None) => tokio::time::sleep(Duration::from_millis(50)).await,
            Err(error) => {
                return Err(GatewayError::Internal(format!(
                    "mailbox credential update lock unavailable: {error}"
                )))
            }
        }
    }
    Err(GatewayError::Internal(
        "mailbox credential update is busy".into(),
    ))
}

async fn save_encrypted_string(
    state: &AdminAppState<'_>,
    key: &str,
    plaintext: &str,
    description: &str,
) -> Result<(), GatewayError> {
    let ciphertext = state
        .encrypt_catalog_secret_with_fallbacks(plaintext)
        .ok_or_else(|| {
            GatewayError::Internal("codex oauth recovery encryption unavailable".into())
        })?;
    state
        .upsert_system_config_entry(key, &json!(ciphertext), Some(description))
        .await?;
    Ok(())
}

pub(super) async fn load_mailbox_credentials(
    state: &AdminAppState<'_>,
) -> Result<BTreeMap<String, MailboxCredential>, GatewayError> {
    let value = state
        .read_system_config_json_value_strong(MAILBOX_CONFIG_KEY)
        .await?;
    let Some(plaintext) = decrypt_config_string(state, value)? else {
        return Ok(BTreeMap::new());
    };
    serde_json::from_str(&plaintext).map_err(|error| {
        GatewayError::Internal(format!("invalid encrypted mailbox bundle: {error}"))
    })
}

async fn save_mailbox_credentials(
    state: &AdminAppState<'_>,
    credentials: &BTreeMap<String, MailboxCredential>,
) -> Result<(), GatewayError> {
    if credentials.is_empty() {
        let _ = state.delete_system_config_value(MAILBOX_CONFIG_KEY).await?;
        return Ok(());
    }
    let plaintext = serde_json::to_string(credentials)
        .map_err(|error| GatewayError::Internal(error.to_string()))?;
    save_encrypted_string(
        state,
        MAILBOX_CONFIG_KEY,
        &plaintext,
        "Encrypted Codex OAuth mailbox credentials",
    )
    .await
}

pub(super) async fn import_mailbox_credentials(
    state: &AdminAppState<'_>,
    rows: Vec<MailboxImportLine>,
) -> Result<Vec<MailboxImportResult>, GatewayError> {
    let lease = acquire_mailbox_config_lock(state).await?;
    let result = import_mailbox_credentials_locked(state, rows).await;
    let release_result = state.runtime_state().lock_release(&lease).await;
    if let Err(error) = release_result {
        tracing::warn!(error = ?error, "mailbox credential update lock release failed");
    }
    result
}

async fn import_mailbox_credentials_locked(
    state: &AdminAppState<'_>,
    rows: Vec<MailboxImportLine>,
) -> Result<Vec<MailboxImportResult>, GatewayError> {
    let mut credentials = load_mailbox_credentials(state).await?;
    let mut changed = false;
    let now = now_unix_secs();
    let results = rows
        .into_iter()
        .map(|row| {
            if let Some(error) = row.error {
                return MailboxImportResult {
                    line_number: row.line_number,
                    email: row.email,
                    status: "error",
                    error: Some(error),
                };
            }
            let (Some(email), Some(password), Some(client_id), Some(refresh_token)) =
                (row.email, row.password, row.client_id, row.refresh_token)
            else {
                return MailboxImportResult {
                    line_number: row.line_number,
                    email: None,
                    status: "error",
                    error: Some("凭据字段不完整".to_string()),
                };
            };
            credentials.insert(
                email.clone(),
                MailboxCredential {
                    email: email.clone(),
                    password,
                    client_id,
                    refresh_token,
                    updated_at_unix_secs: now,
                },
            );
            changed = true;
            MailboxImportResult {
                line_number: row.line_number,
                email: Some(email),
                status: "success",
                error: None,
            }
        })
        .collect::<Vec<_>>();
    if changed {
        save_mailbox_credentials(state, &credentials).await?;
    }
    Ok(results)
}

pub(super) async fn delete_mailbox_credential(
    state: &AdminAppState<'_>,
    email: &str,
) -> Result<bool, GatewayError> {
    let lease = acquire_mailbox_config_lock(state).await?;
    let result = delete_mailbox_credential_locked(state, email).await;
    let release_result = state.runtime_state().lock_release(&lease).await;
    if let Err(error) = release_result {
        tracing::warn!(error = ?error, "mailbox credential update lock release failed");
    }
    result
}

async fn delete_mailbox_credential_locked(
    state: &AdminAppState<'_>,
    email: &str,
) -> Result<bool, GatewayError> {
    let mut credentials = load_mailbox_credentials(state).await?;
    let deleted = credentials
        .remove(&email.trim().to_ascii_lowercase())
        .is_some();
    if deleted {
        save_mailbox_credentials(state, &credentials).await?;
    }
    Ok(deleted)
}

pub(super) async fn mailbox_summaries(
    state: &AdminAppState<'_>,
) -> Result<Vec<MailboxCredentialSummary>, GatewayError> {
    let credentials = load_mailbox_credentials(state).await?;
    let providers = state.list_provider_catalog_providers(false).await?;
    let provider_ids = providers
        .into_iter()
        .filter(|provider| provider.provider_type.eq_ignore_ascii_case("codex"))
        .map(|provider| provider.id)
        .collect::<Vec<_>>();
    let keys = state
        .list_provider_catalog_keys_by_provider_ids(&provider_ids)
        .await?;
    let mut matched_keys = HashMap::<String, Vec<String>>::new();
    for key in keys {
        let Some(auth_config) = state.parse_catalog_auth_config_json(&key) else {
            continue;
        };
        let Some(email) = auth_config
            .get("email")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|email| !email.is_empty())
        else {
            continue;
        };
        matched_keys
            .entry(email.to_ascii_lowercase())
            .or_default()
            .push(key.id);
    }
    Ok(credentials
        .into_values()
        .map(|credential| {
            let matched_key_ids = matched_keys.remove(&credential.email).unwrap_or_default();
            MailboxCredentialSummary {
                matched_key_count: matched_key_ids.len(),
                matched_key_ids,
                email: credential.email,
                configured: true,
                updated_at_unix_secs: credential.updated_at_unix_secs,
            }
        })
        .collect())
}

pub(super) async fn load_worker_proxy(
    state: &AdminAppState<'_>,
) -> Result<Option<String>, GatewayError> {
    let value = state
        .read_system_config_json_value_strong(WORKER_PROXY_CONFIG_KEY)
        .await?;
    require_configured_proxy(decrypt_config_string(state, value)?)
}

pub(super) async fn load_worker_settings(
    state: &AdminAppState<'_>,
) -> Result<WorkerSettings, GatewayError> {
    let proxy = load_worker_proxy(state).await?;
    let auto_recovery_enabled = state
        .read_system_config_json_value_strong(AUTO_RECOVERY_CONFIG_KEY)
        .await?
        .and_then(|value| value.as_bool())
        .unwrap_or(false);
    Ok(WorkerSettings {
        proxy_configured: proxy.is_some(),
        proxy_masked: proxy.as_deref().map(mask_proxy),
        auto_recovery_enabled,
    })
}

pub(super) async fn save_worker_settings(
    state: &AdminAppState<'_>,
    proxy: Option<Option<&str>>,
    auto_recovery_enabled: Option<bool>,
) -> Result<WorkerSettings, GatewayError> {
    if let Some(proxy) = proxy {
        match proxy.map(str::trim).filter(|value| !value.is_empty()) {
            Some(value) => {
                save_encrypted_string(
                    state,
                    WORKER_PROXY_CONFIG_KEY,
                    value,
                    "Encrypted Codex OAuth Worker proxy",
                )
                .await?;
            }
            None => {
                let _ = state
                    .delete_system_config_value(WORKER_PROXY_CONFIG_KEY)
                    .await?;
            }
        }
    }
    if let Some(enabled) = auto_recovery_enabled {
        state
            .upsert_system_config_entry(
                AUTO_RECOVERY_CONFIG_KEY,
                &json!(enabled),
                Some("Enable background Codex OAuth recovery"),
            )
            .await?;
    }
    load_worker_settings(state).await
}

#[cfg(test)]
mod tests {
    use super::{mask_proxy, require_configured_proxy};

    #[test]
    fn proxy_mask_never_exposes_credentials() {
        let masked = mask_proxy("socks5h://alice:proxy-password@proxy.example:1080");
        assert!(!masked.contains("alice"));
        assert!(!masked.contains("proxy-password"));
        assert!(masked.contains("***"));
    }

    #[test]
    fn configured_empty_proxy_fails_closed() {
        assert!(require_configured_proxy(Some("  ".to_string())).is_err());
        assert_eq!(require_configured_proxy(None).unwrap(), None);
    }
}
