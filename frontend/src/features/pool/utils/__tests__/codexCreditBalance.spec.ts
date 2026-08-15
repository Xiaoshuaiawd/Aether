import { describe, expect, it } from 'vitest'

import { getCodexCreditBalanceUsdText } from '@/features/pool/utils/codexCreditBalance'

describe('getCodexCreditBalanceUsdText', () => {
  it('converts Codex snapshot credits to US dollars', () => {
    expect(getCodexCreditBalanceUsdText({
      status_snapshot: { quota: { provider_type: 'codex', credits: { balance: 500 } } },
    }, 'codex')).toBe('$20.00')

    expect(getCodexCreditBalanceUsdText({
      status_snapshot: { quota: { provider_type: 'codex', credits: { balance: 125 } } },
    }, 'codex')).toBe('$5.00')
  })

  it.each([null, 0, -1, Number.NaN, undefined])(
    'shows zero dollars for an unavailable snapshot balance (%s)',
    (balance) => {
      expect(getCodexCreditBalanceUsdText({
        status_snapshot: { quota: { provider_type: 'codex', credits: { balance } } },
      }, 'codex')).toBe('$0.00')
    },
  )

  it('uses legacy metadata only when there is no matching Codex snapshot', () => {
    expect(getCodexCreditBalanceUsdText({
      upstream_metadata: { codex: { credits_balance: 250 } },
    }, 'codex')).toBe('$10.00')

    expect(getCodexCreditBalanceUsdText({
      status_snapshot: { quota: { provider_type: 'codex', credits: null } },
      upstream_metadata: { codex: { credits_balance: 250 } },
    }, 'codex')).toBe('$0.00')
  })

  it('does not show a balance for other providers', () => {
    expect(getCodexCreditBalanceUsdText({}, 'kiro')).toBeNull()
  })
})
