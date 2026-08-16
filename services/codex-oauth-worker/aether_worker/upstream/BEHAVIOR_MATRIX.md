# Local/protocol OAuth behavior matrix

Source: `core/codex_oauth.py` at commit
`e04d1c67b069e14683500209679ffbd085e2512c`.

| Source step | Vendored source location | Aether production requirement |
| --- | --- | --- |
| PKCE and state generation | `_generate_pkce`, `_generate_state`, `_build_authorize_url` | Retain local PKCE and state generation. |
| Session creation | `_bootstrap_session_with_retry` | Use the complete `BrowserSession` with the configured proxy. |
| Network preflight | Aether hook before `_bootstrap_authorize` | Run on the same Session as the OAuth attempt. |
| Authorize bootstrap | `_bootstrap_authorize` | Retain redirect and OAI context behavior. |
| Sentinel challenge | `request_sentinel_token`, `build_sentinel_header` | Execute the real vendored SDK Runner. |
| Email submit | `_submit_email` | Retain source request and transition checks. |
| OTP send | `_send_passwordless_otp` | Record the mailbox cutoff before sending. |
| Mailbox cutoff | `run_codex_oauth` / injected OTP provider | Ignore messages older than the send event. |
| OTP validation | `_submit_email_otp` | Retain Sentinel and account-state classification. |
| Authorization-link extraction | `_extract_authorization_link` | Retain nested response handling. |
| Workspace and consent | `_resolve_authorization_callback`, `_select_workspace_and_get_callback` | Retain source redirect handling without phone fallback. |
| Callback and state | `_extract_code`, `_follow_until_callback` | Require a matching state before accepting the code. |
| Token exchange | `exchange_codex_token` | Return tokens only to the Aether adapter. |
| Credential normalization | `_export_oauth_credentials`, Aether adapter | Expose access, refresh, ID token, and expiry only. |
| Session close | `_close_browser_session`, `run_codex_oauth` | Close every success and failure path. |
