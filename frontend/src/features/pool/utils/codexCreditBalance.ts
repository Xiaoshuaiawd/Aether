const CODEX_CREDIT_USD_RATE = 20 / 500

interface CodexCreditBalanceKeyInput {
  status_snapshot?: {
    quota?: {
      provider_type?: string | null
      credits?: {
        balance?: number | null
      } | null
    } | null
  } | null
  upstream_metadata?: {
    codex?: {
      credits_balance?: number | null
    } | null
  } | null
}

export function getCodexCreditBalanceUsdText(
  key: CodexCreditBalanceKeyInput,
  providerType: string | null | undefined,
): string | null {
  if (String(providerType || '').trim().toLowerCase() !== 'codex') return null

  const quota = key.status_snapshot?.quota
  const hasCodexSnapshot = String(quota?.provider_type || '').trim().toLowerCase() === 'codex'
  const rawBalance = hasCodexSnapshot
    ? quota?.credits?.balance
    : key.upstream_metadata?.codex?.credits_balance
  const balance = Number(rawBalance)
  const availableCredits = Number.isFinite(balance) && balance > 0 ? balance : 0

  return `$${(availableCredits * CODEX_CREDIT_USD_RATE).toFixed(2)}`
}
