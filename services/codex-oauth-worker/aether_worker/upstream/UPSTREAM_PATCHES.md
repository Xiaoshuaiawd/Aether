# Upstream patch ledger

Source commit: `e04d1c67b069e14683500209679ffbd085e2512c`

## Patched upstream files

### `config/__init__.py`

The source package initializer loads `.env` and imports registration, mailbox-pool,
browser-driver, CPA, Sub2, database, and WebUI configuration modules. Aether replaces
it with a minimal compatibility initializer that exposes only the constants and copied
configuration modules consumed by the protocol dependency closure. It does not call
`load_env()` and does not expose an excluded runtime entry point.

## Aether compatibility files

### `core/sms_provider.py`

This file is not copied from upstream and therefore is not a manifest entry. It defines
the upstream exception names needed while importing `core.codex_oauth`, then raises a
clear error if an excluded phone/SMS operation is ever reached.
