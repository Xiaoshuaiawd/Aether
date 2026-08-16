use super::settings::MailboxCredential;
use crate::handlers::admin::request::AdminAppState;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::time::Duration;

#[derive(Debug, Clone)]
pub(super) struct WorkerClient {
    client: reqwest::Client,
    base_url: String,
    shared_secret: String,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub(super) struct WorkerJob {
    #[serde(default)]
    pub(super) job_id: String,
    pub(super) status: String,
    pub(super) stage: String,
    #[serde(default)]
    pub(super) message: String,
    pub(super) error_code: Option<String>,
    pub(super) http_status: Option<u16>,
    pub(super) credentials: Option<WorkerCredentials>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub(super) struct WorkerCredentials {
    pub(super) access_token: String,
    pub(super) refresh_token: String,
    pub(super) id_token: String,
    pub(super) expires_in: Option<u64>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub(super) struct WorkerPreflight {
    pub(super) ok: bool,
    #[serde(default)]
    pub(super) status: String,
    pub(super) stage: String,
    pub(super) error_code: Option<String>,
    pub(super) message: Option<String>,
    pub(super) http_status: Option<u16>,
    #[serde(default)]
    pub(super) checks: Vec<serde_json::Value>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub(super) struct WorkerHealth {
    pub(super) ok: bool,
    pub(super) service: String,
}

#[derive(Debug, thiserror::Error)]
pub(super) enum WorkerClientError {
    #[error("Worker 未配置")]
    Unconfigured,
    #[error("Worker 不可用")]
    Unavailable,
    #[error("Worker 返回无效响应")]
    InvalidResponse,
}

impl WorkerClient {
    pub(super) fn from_env() -> Result<Self, WorkerClientError> {
        let base_url = std::env::var("AETHER_CODEX_OAUTH_WORKER_URL")
            .ok()
            .map(|value| value.trim().trim_end_matches('/').to_string())
            .filter(|value| !value.is_empty())
            .ok_or(WorkerClientError::Unconfigured)?;
        let shared_secret = std::env::var("AETHER_CODEX_OAUTH_WORKER_SHARED_SECRET")
            .ok()
            .map(|value| value.trim().to_string())
            .filter(|value| !value.is_empty())
            .ok_or(WorkerClientError::Unconfigured)?;
        let client = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(5))
            .timeout(Duration::from_secs(30))
            .build()
            .map_err(|_| WorkerClientError::Unavailable)?;
        Ok(Self {
            client,
            base_url,
            shared_secret,
        })
    }

    async fn send_json<T: serde::de::DeserializeOwned>(
        &self,
        request: reqwest::RequestBuilder,
    ) -> Result<T, WorkerClientError> {
        let response = request
            .bearer_auth(&self.shared_secret)
            .send()
            .await
            .map_err(|_| WorkerClientError::Unavailable)?;
        if !response.status().is_success()
            && response.status() != reqwest::StatusCode::UNPROCESSABLE_ENTITY
        {
            return Err(WorkerClientError::Unavailable);
        }
        response
            .json::<T>()
            .await
            .map_err(|_| WorkerClientError::InvalidResponse)
    }

    pub(super) async fn preflight(
        &self,
        proxy: Option<&str>,
    ) -> Result<WorkerPreflight, WorkerClientError> {
        self.send_json(
            self.client
                .post(format!("{}/v1/preflight", self.base_url))
                .json(&json!({ "proxy": proxy })),
        )
        .await
    }

    pub(super) async fn health(&self) -> Result<WorkerHealth, WorkerClientError> {
        self.send_json(self.client.get(format!("{}/health", self.base_url)))
            .await
    }

    pub(super) async fn start_recovery(
        &self,
        mailbox: &MailboxCredential,
        proxy: Option<&str>,
    ) -> Result<WorkerJob, WorkerClientError> {
        self.send_json(
            self.client
                .post(format!("{}/v1/recoveries", self.base_url))
                .json(&json!({
                    "email": mailbox.email,
                    "password": mailbox.password,
                    "client_id": mailbox.client_id,
                    "outlook_refresh_token": mailbox.refresh_token,
                    "proxy": proxy,
                })),
        )
        .await
    }

    pub(super) async fn status(&self, job_id: &str) -> Result<WorkerJob, WorkerClientError> {
        self.send_json(
            self.client
                .get(format!("{}/v1/recoveries/{job_id}", self.base_url)),
        )
        .await
    }

    pub(super) async fn consume(&self, job_id: &str) -> Result<WorkerJob, WorkerClientError> {
        self.send_json(
            self.client
                .delete(format!("{}/v1/recoveries/{job_id}", self.base_url)),
        )
        .await
    }
}

pub(super) async fn run_preflight(
    _state: &AdminAppState<'_>,
    proxy: Option<&str>,
) -> Result<WorkerPreflight, WorkerClientError> {
    WorkerClient::from_env()?.preflight(proxy).await
}

pub(super) async fn read_health() -> Result<WorkerHealth, WorkerClientError> {
    WorkerClient::from_env()?.health().await
}
