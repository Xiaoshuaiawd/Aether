mod credentials;
mod routes;
mod settings;
mod task;
mod worker_client;

pub(crate) use routes::handle_codex_recovery_route;
pub(crate) use task::spawn_background_recovery_worker;

#[cfg(test)]
mod tests {
    use super::credentials::parse_mailbox_import;

    const CLIENT_ID: &str = "9188040d-6c67-4c5b-b112-36a304b66dad";

    #[test]
    fn parses_both_mailbox_orders() {
        for line in [
            format!("A@Example.com----pw----{CLIENT_ID}----refresh-value"),
            format!("A@Example.com----pw----refresh-value----{CLIENT_ID}"),
        ] {
            let item = parse_mailbox_import(&line).remove(0);
            assert_eq!(item.email.as_deref(), Some("a@example.com"));
            assert_eq!(item.client_id.as_deref(), Some(CLIENT_ID));
            assert_eq!(item.refresh_token.as_deref(), Some("refresh-value"));
            assert!(item.error.is_none());
        }
    }

    #[test]
    fn ambiguous_client_id_positions_are_rejected_with_line_number() {
        let rows = parse_mailbox_import(&format!(
            "a@example.com----pw----{CLIENT_ID}----550e8400-e29b-41d4-a716-446655440000"
        ));
        assert_eq!(rows[0].line_number, 1);
        assert!(rows[0]
            .error
            .as_deref()
            .is_some_and(|error| error.contains("无法唯一识别")));
    }

    #[test]
    fn invalid_email_and_part_count_are_reported_per_line() {
        let rows = parse_mailbox_import("invalid----pw----x----y\na@example.com----pw");
        assert_eq!(rows.len(), 2);
        assert!(rows.iter().all(|row| row.error.is_some()));
        assert_eq!(rows[1].line_number, 2);
    }
}
