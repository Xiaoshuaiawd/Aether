# Codex Credit Balance Quota Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Codex accounts exhausted only when a regular account quota window is exhausted and no positive credit balance remains, then show the converted USD balance in the account pool list.

**Architecture:** Keep `status_snapshot.quota` as the authoritative quota state. A shared Codex credit-availability helper will drive both the provider-pool legacy metadata fallback and the gateway snapshot builder; the Vue pool page will read the standard snapshot first and fall back to Codex upstream metadata only when no Codex snapshot exists.

**Tech Stack:** Rust, serde_json, Vue 3, TypeScript, Vitest, Tailwind CSS.

## Global Constraints

- Total exhaustion is `regular account cycle exhausted AND credits unavailable`.
- Credits are unavailable when `credits.balance` is missing, `null`, invalid, zero, or negative.
- A positive balance keeps the account available even when a regular cycle window is exhausted.
- A non-exhausted regular cycle keeps the account available even when credits are unavailable.
- `credits.unlimited = true` keeps the account available.
- Convert credits using `USD = credits × 0.04`; `500` credits display as `$20.00`.
- Display the converted balance only in the account pool management list, in both desktop and mobile layouts.
- Do not change the upstream endpoint, authentication headers, database schema, or Provider detail drawer.
- Do not add dependencies or unrelated refactors.

---

## File Structure

- `crates/aether-provider/pool/src/providers/codex.rs`: shared Codex credit-availability predicate and legacy metadata exhaustion fallback.
- `crates/aether-provider/pool/src/lib.rs`: provider-pool regression tests.
- `apps/aether-gateway/src/handlers/shared/catalog.rs`: authoritative Codex quota snapshot builder and tests.
- `frontend/src/features/pool/utils/codexCreditBalance.ts`: credit-to-USD formatter.
- `frontend/src/features/pool/utils/__tests__/codexCreditBalance.spec.ts`: formatter tests.
- `frontend/src/features/pool/components/PoolKeyQuotaPanel.vue`: responsive balance row in the existing quota panel.
- `frontend/src/features/pool/components/__tests__/PoolKeyDisplayPanels.spec.ts`: shared panel tests.
- `frontend/src/views/admin/PoolManagement.vue`: account-pool integration.
- `frontend/src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts`: page integration tests.

### Task 1: Shared Codex Credit Availability and Legacy Scheduling

**Files:**
- Modify: `crates/aether-provider/pool/src/providers/codex.rs:244-261`
- Modify: `crates/aether-provider/pool/src/lib.rs:694-836`

**Interfaces:**
- Produces: `pub fn codex_credits_available(balance: Option<f64>, unlimited: Option<bool>) -> bool`.
- Produces: `quota_exhausted_from_bucket` matching the approved conjunction rule.
- Consumes: existing JSON coercion and window-reset helpers.

- [ ] **Step 1: Write failing legacy metadata scheduling tests**

Add explicit cases to the existing provider-pool tests:

```rust
assert!(!provider_pool_key_account_quota_exhausted(
    &sample_key(Some(json!({ "codex": {
        "primary_used_percent": 50.0,
        "credits_balance": 0.0
    }}))),
    "codex",
));
assert!(!provider_pool_key_account_quota_exhausted(
    &sample_key(Some(json!({ "codex": {
        "primary_used_percent": 100.0,
        "credits_balance": 500.0
    }}))),
    "codex",
));
for metadata in [
    json!({ "primary_used_percent": 100.0 }),
    json!({ "primary_used_percent": 100.0, "credits_balance": null }),
    json!({ "primary_used_percent": 100.0, "credits_balance": 0.0 }),
    json!({ "primary_used_percent": 100.0, "credits_balance": -1.0 }),
] {
    assert!(provider_pool_key_account_quota_exhausted(
        &sample_key(Some(json!({ "codex": metadata }))),
        "codex",
    ));
}
assert!(!provider_pool_key_account_quota_exhausted(
    &sample_key(Some(json!({ "codex": {
        "primary_used_percent": 100.0,
        "credits_unlimited": true
    }}))),
    "codex",
));
```

Update `provider_quota_exhaustion_metadata_expires_after_reset_at` so its active exhausted metadata explicitly has `"credits_balance": 0.0`, and add a positive-balance sibling assertion.

- [ ] **Step 2: Run the focused test and verify RED**

```bash
cargo test -p aether-provider-pool provider_quota_exhaustion_is_adapter_owned --lib -- --nocapture
```

Expected: FAIL because the current fallback marks a 100% window exhausted even with a positive balance and treats credit absence without a window as exhaustion.

- [ ] **Step 3: Implement the shared predicate and conjunction**

```rust
pub fn codex_credits_available(balance: Option<f64>, unlimited: Option<bool>) -> bool {
    unlimited == Some(true) || balance.is_some_and(|value| value.is_finite() && value > 0.0)
}

pub(crate) fn quota_exhausted_from_bucket(bucket: &Map<String, Value>) -> bool {
    let window_exhausted = codex_window_used_percent_exhausted(bucket, "primary")
        || codex_window_used_percent_exhausted(bucket, "secondary");
    let credits_available = codex_credits_available(
        provider_pool_json_f64(bucket.get("credits_balance")),
        provider_pool_json_bool(bucket.get("credits_unlimited")),
    );
    window_exhausted && !credits_available
}
```

- [ ] **Step 4: Run all provider-pool library tests and verify GREEN**

```bash
cargo test -p aether-provider-pool --lib
```

Expected: zero failed tests.

- [ ] **Step 5: Commit Task 1**

```bash
git add crates/aether-provider/pool/src/providers/codex.rs crates/aether-provider/pool/src/lib.rs
git commit -m "fix(codex): combine cycle and credit exhaustion"
```

### Task 2: Authoritative Codex Quota Snapshot Semantics

**Files:**
- Modify: `apps/aether-gateway/src/handlers/shared/catalog.rs:949-1070`
- Modify: `apps/aether-gateway/src/handlers/shared/catalog.rs:2947-3127`

**Interfaces:**
- Consumes: `aether_provider_pool::codex_credits_available(balance, unlimited)`.
- Produces: consistent `quota.exhausted`, `code`, `label`, and `reason`.
- Preserves: raw credit points in `quota.credits.balance`.

- [ ] **Step 1: Write the failing snapshot test**

Add a table-driven test:

```rust
#[test]
fn provider_key_status_snapshot_payload_requires_exhausted_cycle_and_empty_codex_credits() {
    for (used_percent, credits_balance, credits_unlimited, expected_exhausted) in [
        (64.0, None, false, false),
        (100.0, Some(500.0), false, false),
        (100.0, Some(0.0), false, true),
        (100.0, Some(-1.0), false, true),
        (100.0, None, false, true),
        (100.0, None, true, false),
    ] {
        let mut codex = json!({
            "updated_at": 1_775_553_285u64,
            "primary_used_percent": used_percent,
            "primary_reset_at": 1_900_000_000u64,
            "credits_unlimited": credits_unlimited
        });
        if let Some(balance) = credits_balance {
            codex["credits_balance"] = json!(balance);
        }
        let mut key = sample_catalog_key();
        key.upstream_metadata = Some(json!({ "codex": codex }));
        let payload = provider_key_status_snapshot_payload(&key, "codex");
        assert_eq!(
            payload.pointer("/quota/exhausted"),
            Some(&json!(expected_exhausted)),
        );
    }
}
```

Add a separate explicit `credits_balance: null` case and assert it is exhausted at 100%.

- [ ] **Step 2: Run the focused test and verify RED**

```bash
cargo test -p aether-gateway provider_key_status_snapshot_payload_requires_exhausted_cycle_and_empty_codex_credits --lib -- --nocapture
```

Expected: FAIL on the positive-balance 100% case.

- [ ] **Step 3: Implement the snapshot conjunction**

Replace the independent window/credit branches with:

```rust
let exhausted_by_window = usage_ratio.is_some_and(|value| value >= 1.0 - 1e-6);
let credits_available = aether_provider_pool::codex_credits_available(
    credits_balance,
    credits_unlimited,
);
let exhausted = exhausted_by_window && !credits_available;
let reason = exhausted.then_some("额度窗口与积分余额均已耗尽");
```

Keep the existing credit snapshot assembly and remove the obsolete independent `exhausted_by_credits` behavior.

- [ ] **Step 4: Run adjacent gateway snapshot tests and verify GREEN**

```bash
cargo test -p aether-gateway provider_key_status_snapshot_payload_ --lib -- --nocapture
```

Expected: all matching tests PASS.

- [ ] **Step 5: Commit Task 2**

```bash
git add apps/aether-gateway/src/handlers/shared/catalog.rs
git commit -m "fix(codex): account for credits in quota snapshots"
```

### Task 3: Codex Credit-to-USD Formatting Utility

**Files:**
- Create: `frontend/src/features/pool/utils/codexCreditBalance.ts`
- Create: `frontend/src/features/pool/utils/__tests__/codexCreditBalance.spec.ts`

**Interfaces:**
- Produces: `getCodexCreditBalanceUsdText(key, providerType): string | null`.
- Reads standard snapshot first; reads legacy metadata only when no matching Codex snapshot exists.

- [ ] **Step 1: Write the failing utility tests**

```ts
expect(getCodexCreditBalanceUsdText({
  status_snapshot: { quota: { provider_type: 'codex', credits: { balance: 500 } } },
}, 'codex')).toBe('$20.00')

expect(getCodexCreditBalanceUsdText({
  status_snapshot: { quota: { provider_type: 'codex', credits: { balance: 125 } } },
}, 'codex')).toBe('$5.00')

for (const balance of [null, 0, -1, Number.NaN]) {
  expect(getCodexCreditBalanceUsdText({
    status_snapshot: { quota: { provider_type: 'codex', credits: { balance } } },
  }, 'codex')).toBe('$0.00')
}

expect(getCodexCreditBalanceUsdText({
  upstream_metadata: { codex: { credits_balance: 250 } },
}, 'codex')).toBe('$10.00')

expect(getCodexCreditBalanceUsdText({}, 'kiro')).toBeNull()
```

Use a minimal local structural input type.

- [ ] **Step 2: Run the utility test and verify RED**

```bash
cd frontend && npm run test:run -- src/features/pool/utils/__tests__/codexCreditBalance.spec.ts
```

Expected: FAIL because the utility does not exist.

- [ ] **Step 3: Implement the formatter**

```ts
const CODEX_CREDIT_USD_RATE = 20 / 500

export function getCodexCreditBalanceUsdText(
  key: CodexCreditBalanceKeyInput,
  providerType: string | null | undefined,
): string | null {
  if (String(providerType || '').trim().toLowerCase() !== 'codex') return null

  const quota = key.status_snapshot?.quota
  const matchingSnapshot = String(quota?.provider_type || '').trim().toLowerCase() === 'codex'
  const rawBalance = matchingSnapshot
    ? quota?.credits?.balance
    : key.upstream_metadata?.codex?.credits_balance
  const balance = Number(rawBalance)
  const availableCredits = Number.isFinite(balance) && balance > 0 ? balance : 0
  return `$${(availableCredits * CODEX_CREDIT_USD_RATE).toFixed(2)}`
}
```

Do not fall back to metadata when a matching snapshot exists but its balance is absent or null.

- [ ] **Step 4: Run the utility test and verify GREEN**

```bash
cd frontend && npm run test:run -- src/features/pool/utils/__tests__/codexCreditBalance.spec.ts
```

Expected: all tests PASS.

- [ ] **Step 5: Commit Task 3**

```bash
git add frontend/src/features/pool/utils/codexCreditBalance.ts frontend/src/features/pool/utils/__tests__/codexCreditBalance.spec.ts
git commit -m "feat(pool): format Codex credits as USD"
```

### Task 4: Responsive Account-Pool Balance Row

**Files:**
- Modify: `frontend/src/features/pool/components/PoolKeyQuotaPanel.vue:1-88`
- Modify: `frontend/src/features/pool/components/__tests__/PoolKeyDisplayPanels.spec.ts`
- Modify: both `PoolKeyQuotaPanel` calls in `frontend/src/views/admin/PoolManagement.vue`
- Modify: `frontend/src/views/admin/PoolManagement.vue:1998-2055`
- Modify: `frontend/src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts`

**Interfaces:**
- Consumes: `getCodexCreditBalanceUsdText`.
- Adds prop: `creditBalanceText?: string | null`.
- Adds UI state: `creditBalanceText: string | null`.
- Produces: `data-testid="pool-codex-credit-balance"`.

- [ ] **Step 1: Write failing component and page tests**

In `PoolKeyDisplayPanels.spec.ts`, mount desktop and mobile panels with `creditBalanceText="$20.00"` and assert:

```ts
expect(root.querySelector('[data-testid="pool-codex-credit-balance"]')?.textContent).toBe('$20.00')
expect(root.textContent).toContain('积分余额')
```

In `PoolManagement.codex-cycle-stats.spec.ts`, use a Codex snapshot with `credits.balance = 125` and assert two `$5.00` nodes (desktop and mobile). Add a non-Codex case and assert no balance node.

- [ ] **Step 2: Run focused frontend tests and verify RED**

```bash
cd frontend && npm run test:run --   src/features/pool/components/__tests__/PoolKeyDisplayPanels.spec.ts   src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts
```

Expected: FAIL because the prop and page state do not exist.

- [ ] **Step 3: Add the responsive balance row**

Add `creditBalanceText?: string | null` with a null default. Render after quota content in both variants:

```vue
<div
  v-if="creditBalanceText"
  class="flex items-center justify-between gap-2 border-t border-border/40 pt-1 text-[10px] leading-none text-muted-foreground"
>
  <span>{{ legacyT('积分余额') }}</span>
  <span
    data-testid="pool-codex-credit-balance"
    class="font-medium tabular-nums text-foreground/90"
  >{{ creditBalanceText }}</span>
</div>
```

Treat balance text as quota-panel content so an account with no renderable window shows `$0.00` rather than a generic dash.

- [ ] **Step 4: Wire the formatter into the account-pool page**

Import `getCodexCreditBalanceUsdText`, add `creditBalanceText` to `PoolKeyUiState`, compute it using `selectedProviderType.value`, and pass to both panels:

```vue
:credit-balance-text="keyUiStateMap[key.key_id]?.creditBalanceText"
```

Do not touch `ProviderDetailDrawer.vue`.

- [ ] **Step 5: Run focused frontend tests and verify GREEN**

```bash
cd frontend && npm run test:run --   src/features/pool/utils/__tests__/codexCreditBalance.spec.ts   src/features/pool/components/__tests__/PoolKeyDisplayPanels.spec.ts   src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts
```

Expected: all focused files PASS.

- [ ] **Step 6: Run frontend type checking**

```bash
cd frontend && npm run type-check
```

Expected: exit code 0.

- [ ] **Step 7: Commit Task 4**

```bash
git add frontend/src/features/pool/components/PoolKeyQuotaPanel.vue   frontend/src/features/pool/components/__tests__/PoolKeyDisplayPanels.spec.ts   frontend/src/views/admin/PoolManagement.vue   frontend/src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts
git commit -m "feat(pool): show Codex credit balance in USD"
```

### Task 5: Final Cross-Layer Verification

**Files:**
- Verify only; no planned production edits.

**Interfaces:**
- Validates all Task 1–4 outputs against the approved design.

- [ ] **Step 1: Run Rust formatting check**

```bash
cargo fmt --all -- --check
```

Expected: exit code 0.

- [ ] **Step 2: Run affected Rust suites**

```bash
cargo test -p aether-provider-pool --lib
cargo test -p aether-gateway provider_key_status_snapshot_payload_ --lib
```

Expected: zero failed tests.

- [ ] **Step 3: Run focused frontend tests and type checking**

```bash
cd frontend && npm run test:run --   src/features/pool/utils/__tests__/codexCreditBalance.spec.ts   src/features/pool/components/__tests__/PoolKeyDisplayPanels.spec.ts   src/views/admin/__tests__/PoolManagement.codex-cycle-stats.spec.ts
cd frontend && npm run type-check
```

Expected: all Vitest tests pass and type checking exits 0.

- [ ] **Step 4: Inspect final scope**

```bash
git status --short
git diff --check
git diff --stat HEAD~3
```

Expected: no whitespace errors, unrelated files, Provider detail drawer changes, dependency changes, or schema changes.

- [ ] **Step 5: Review requirements**

Confirm with test output and diff:

- positive credit balance overrides an exhausted regular cycle;
- empty balance does not exhaust a non-exhausted regular cycle;
- exhausted regular cycle plus missing/null/invalid/non-positive balance is exhausted;
- unlimited credits remain available;
- 500 credits render `$20.00` and 125 render `$5.00`;
- balance appears only in desktop and mobile account-pool layouts.
