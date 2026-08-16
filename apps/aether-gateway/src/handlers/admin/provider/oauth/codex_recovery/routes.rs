use super::credentials::parse_mailbox_import;
use super::settings::{
    delete_mailbox_credential, import_mailbox_credentials, load_worker_proxy, load_worker_settings,
    mailbox_summaries, save_worker_settings,
};
use super::task::{public_task_payload, start_recovery};
use super::worker_client::{read_health, run_preflight};
use crate::handlers::admin::provider::shared::paths::{
    admin_codex_oauth_auto_recover_key_id, admin_codex_oauth_mail_credential_email,
    admin_codex_oauth_recovery_task_id,
};
use crate::handlers::admin::request::{AdminAppState, AdminRequestContext};
use crate::GatewayError;
use axum::{
    body::{Body, Bytes},
    http,
    response::{IntoResponse, Response},
    Json,
};
use serde::Deserialize;
use serde_json::json;

#[derive(Debug, Deserialize)]
struct ImportPayload {
    credentials: String,
}

#[derive(Debug, Deserialize)]
struct SettingsPayload {
    #[serde(default)]
    proxy: Option<String>,
    #[serde(default)]
    clear_proxy: bool,
    #[serde(default)]
    auto_recovery_enabled: Option<bool>,
}

fn error_response(
    status: http::StatusCode,
    code: &str,
    message: impl Into<String>,
) -> Response<Body> {
    (
        status,
        Json(json!({ "error_code": code, "detail": message.into() })),
    )
        .into_response()
}

fn parse_json<T: serde::de::DeserializeOwned>(body: Option<&Bytes>) -> Result<T, Response<Body>> {
    serde_json::from_slice(body.unwrap_or(&Bytes::new())).map_err(|_| {
        error_response(
            http::StatusCode::BAD_REQUEST,
            "invalid_request",
            "请求体格式无效",
        )
    })
}

pub(crate) async fn handle_codex_recovery_route(
    state: &AdminAppState<'_>,
    request_context: &AdminRequestContext<'_>,
    request_body: Option<&Bytes>,
) -> Result<Option<Response<Body>>, GatewayError> {
    let route_kind = request_context
        .decision()
        .and_then(|decision| decision.route_kind.as_deref());
    let method = request_context.method();
    let response = match (route_kind, method) {
        (Some("codex_mail_credentials_import"), &http::Method::POST) => {
            let payload = match parse_json::<ImportPayload>(request_body) {
                Ok(value) => value,
                Err(response) => return Ok(Some(response)),
            };
            let results =
                import_mailbox_credentials(state, parse_mailbox_import(&payload.credentials))
                    .await?;
            let succeeded = results
                .iter()
                .filter(|result| result.status == "success")
                .count();
            let failed = results.len().saturating_sub(succeeded);
            Json(json!({ "total": results.len(), "succeeded": succeeded, "failed": failed, "results": results })).into_response()
        }
        (Some("codex_mail_credentials_list"), &http::Method::GET) => {
            Json(json!({ "items": mailbox_summaries(state).await? })).into_response()
        }
        (Some("codex_mail_credentials_delete"), &http::Method::DELETE) => {
            let Some(email) = admin_codex_oauth_mail_credential_email(request_context.path())
            else {
                return Ok(Some(error_response(
                    http::StatusCode::NOT_FOUND,
                    "not_found",
                    "邮箱凭据不存在",
                )));
            };
            if delete_mailbox_credential(state, &email).await? {
                Json(json!({ "deleted": true, "email": email })).into_response()
            } else {
                error_response(http::StatusCode::NOT_FOUND, "not_found", "邮箱凭据不存在")
            }
        }
        (Some("codex_worker_settings"), &http::Method::GET) => {
            Json(load_worker_settings(state).await?).into_response()
        }
        (Some("codex_worker_settings"), &http::Method::PUT) => {
            let payload = match parse_json::<SettingsPayload>(request_body) {
                Ok(value) => value,
                Err(response) => return Ok(Some(response)),
            };
            let proxy_update = if payload.clear_proxy {
                Some(None)
            } else {
                payload.proxy.as_deref().map(Some)
            };
            Json(save_worker_settings(state, proxy_update, payload.auto_recovery_enabled).await?)
                .into_response()
        }
        (Some("codex_worker_health"), &http::Method::GET) => match read_health().await {
            Ok(health) => Json(health).into_response(),
            Err(error) => error_response(
                http::StatusCode::SERVICE_UNAVAILABLE,
                "worker_unavailable",
                error.to_string(),
            ),
        },
        (Some("codex_worker_preflight"), &http::Method::POST) => {
            let proxy = load_worker_proxy(state).await?;
            match run_preflight(state, proxy.as_deref()).await {
                Ok(result) => Json(result).into_response(),
                Err(error) => error_response(
                    http::StatusCode::SERVICE_UNAVAILABLE,
                    "worker_unavailable",
                    error.to_string(),
                ),
            }
        }
        (Some("codex_auto_recover"), &http::Method::POST) => {
            let Some(key_id) = admin_codex_oauth_auto_recover_key_id(request_context.path()) else {
                return Ok(Some(error_response(
                    http::StatusCode::NOT_FOUND,
                    "key_not_found",
                    "Key 不存在",
                )));
            };
            match start_recovery(state, &key_id).await? {
                Ok(task_id) => (
                    http::StatusCode::ACCEPTED,
                    Json(json!({ "task_id": task_id, "status": "queued", "stage": "queued" })),
                )
                    .into_response(),
                Err(error) => error_response(error.status, error.code, error.message),
            }
        }
        (Some("codex_recovery_task"), &http::Method::GET) => {
            let Some(task_id) = admin_codex_oauth_recovery_task_id(request_context.path()) else {
                return Ok(Some(error_response(
                    http::StatusCode::NOT_FOUND,
                    "task_not_found",
                    "任务不存在",
                )));
            };
            let Some(run) = state.find_background_task_run(&task_id).await? else {
                return Ok(Some(error_response(
                    http::StatusCode::NOT_FOUND,
                    "task_not_found",
                    "任务不存在",
                )));
            };
            if run.task_key != crate::task_runtime::TASK_KEY_CODEX_OAUTH_RECOVERY {
                error_response(http::StatusCode::NOT_FOUND, "task_not_found", "任务不存在")
            } else {
                Json(public_task_payload(&run)).into_response()
            }
        }
        _ => return Ok(None),
    };
    Ok(Some(response))
}
