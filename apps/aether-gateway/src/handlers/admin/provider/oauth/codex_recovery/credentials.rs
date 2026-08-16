#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct MailboxImportLine {
    pub(super) line_number: usize,
    pub(super) email: Option<String>,
    pub(super) password: Option<String>,
    pub(super) client_id: Option<String>,
    pub(super) refresh_token: Option<String>,
    pub(super) error: Option<String>,
}

fn invalid_line(line_number: usize, error: impl Into<String>) -> MailboxImportLine {
    MailboxImportLine {
        line_number,
        email: None,
        password: None,
        client_id: None,
        refresh_token: None,
        error: Some(error.into()),
    }
}

fn looks_like_email(value: &str) -> bool {
    let mut parts = value.split('@');
    matches!((parts.next(), parts.next(), parts.next()), (Some(local), Some(domain), None)
        if !local.is_empty() && domain.contains('.') && !domain.starts_with('.') && !domain.ends_with('.'))
}

fn is_client_id(value: &str) -> bool {
    uuid::Uuid::parse_str(value.trim()).is_ok()
}

pub(super) fn parse_mailbox_import(input: &str) -> Vec<MailboxImportLine> {
    input
        .lines()
        .enumerate()
        .filter_map(|(index, raw)| {
            let line_number = index + 1;
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                return None;
            }
            let parts = line.split("----").map(str::trim).collect::<Vec<_>>();
            if parts.len() != 4 || parts.iter().any(|part| part.is_empty()) {
                return Some(invalid_line(line_number, "每行必须包含四个非空字段"));
            }
            let email = parts[0].to_ascii_lowercase();
            if !looks_like_email(&email) {
                return Some(invalid_line(line_number, "邮箱格式无效"));
            }
            let third_is_client = is_client_id(parts[2]);
            let fourth_is_client = is_client_id(parts[3]);
            let (client_id, refresh_token) = match (third_is_client, fourth_is_client) {
                (true, false) => (parts[2], parts[3]),
                (false, true) => (parts[3], parts[2]),
                _ => {
                    return Some(invalid_line(
                        line_number,
                        "无法唯一识别 client_id 与 refresh_token",
                    ));
                }
            };
            Some(MailboxImportLine {
                line_number,
                email: Some(email),
                password: Some(parts[1].to_string()),
                client_id: Some(client_id.to_string()),
                refresh_token: Some(refresh_token.to_string()),
                error: None,
            })
        })
        .collect()
}
