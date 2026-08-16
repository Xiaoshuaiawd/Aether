# Upstream patch ledger

Source commit: `e04d1c67b069e14683500209679ffbd085e2512c`

## Patched upstream files

### `config/__init__.py`

The source package initializer loads `.env` and imports registration, mailbox-pool,
browser-driver, CPA, Sub2, database, and WebUI configuration modules. Aether replaces
it with a minimal compatibility initializer that exposes only the constants and copied
configuration modules consumed by the protocol dependency closure. It does not call
`load_env()` and does not expose an excluded runtime entry point.

### `core/openai_auth.py`

`network_preflight()` retains the complete source request/retry behavior and now returns
the successful node names and HTTP statuses. Aether uses that metadata for its existing
private preflight API without creating another Session or replaying the requests.

### `core/session.py`

Adds a `close()` ownership boundary that delegates to the source object's underlying
curl Session. It does not alter Session construction, identity, cookies, headers,
fingerprinting, proxy behavior, or circuit breaking.

### `core/sentinel_runner.py`

Removes the debug log containing the full Node command because its arguments include
the Cookie and fingerprint context. The subprocess arguments, SDK path, VM execution,
timeout, result validation, and temporary-file cleanup remain unchanged.

### `core/codex_oauth.py`

The source local/protocol path accepts two optional Aether callbacks. The preflight hook
runs after each complete `BrowserSession` is created and before authorize bootstrap; a
failed retry creates a new Session with the exact same proxy policy and repeats both.
The stage hook reports only stable stage names. Explicit direct mode uses `proxy=""` so
the source proxy pool can never be selected accidentally. No source protocol step is
removed by these hooks. The Aether boundary also adds structured `error_code`,
`error_stage`, and `http_status` propagation and removes authorization URLs, proxy
credentials, device IDs, OTPs, authorization-code prefixes, token prefixes, token
payloads, and upstream response bodies from logs.

### `sentinel/sentinel-runner.js`

When the source challenge requires session observation, invoke the real SDK's
`sessionObserverToken()` after `token()` and attach its returned `so` value to the same
SDK-produced token JSON. This keeps Turnstile/SO handling inside the vendored SDK/VM
rather than rejecting the challenge or synthesizing a value in Python.

## Aether compatibility files

### `core/sms_provider.py`

This file is not copied from upstream and therefore is not a manifest entry. It defines
the upstream exception names needed while importing `core.codex_oauth`, then raises a
clear error if an excluded phone/SMS operation is ever reached.
