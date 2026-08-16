import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import CodexOAuthWorkerSection from '../CodexOAuthWorkerSection.vue'
import { getCodexWorkerHealth, getCodexWorkerSettings, preflightCodexWorker } from '@/api/endpoints/codex_oauth_recovery'

vi.mock('@/api/endpoints/codex_oauth_recovery', () => ({
  getCodexWorkerHealth: vi.fn().mockResolvedValue({ ok: true, service: 'aether-codex-oauth-worker' }),
  getCodexWorkerSettings: vi.fn().mockResolvedValue({ proxy_configured: true, proxy_masked: 'socks5h://***:***@proxy:1080', auto_recovery_enabled: false }),
  preflightCodexWorker: vi.fn(),
  updateCodexWorkerSettings: vi.fn(),
}))

const roots: Array<{ app: ReturnType<typeof createApp>, root: HTMLElement }> = []
afterEach(() => { for (const { app, root } of roots.splice(0)) { app.unmount(); root.remove() } })

beforeEach(() => {
  vi.mocked(getCodexWorkerSettings).mockResolvedValue({ proxy_configured: true, proxy_masked: 'socks5h://***:***@proxy:1080', auto_recovery_enabled: false })
  vi.mocked(getCodexWorkerHealth).mockResolvedValue({ ok: true, service: 'aether-codex-oauth-worker' })
  vi.mocked(preflightCodexWorker).mockReset()
})

async function mountSection() {
  const root = document.createElement('div')
  document.body.appendChild(root)
  const app = createApp(CodexOAuthWorkerSection)
  app.mount(root)
  roots.push({ app, root })
  for (let index = 0; index < 6; index += 1) {
    await Promise.resolve()
    await nextTick()
  }
  return root
}

describe('CodexOAuthWorkerSection', () => {
  it('renders a masked proxy and keeps background recovery disabled', async () => {
    const root = await mountSection()
    expect(root.textContent).toContain('Worker 运行正常')
    expect(root.textContent).toContain('socks5h://***:***@proxy:1080')
    expect(root.textContent).not.toContain('proxy-password')
    expect(root.querySelector('[role="switch"]')?.getAttribute('aria-checked')).toBe('false')
  })

  it('keeps settings usable when the Worker health check fails', async () => {
    vi.mocked(getCodexWorkerHealth).mockRejectedValue(new Error('offline'))

    const root = await mountSection()

    expect(root.textContent).toContain('Worker 不可用')
    expect(root.textContent).toContain('socks5h://***:***@proxy:1080')
    expect(root.textContent).not.toContain('加载 Worker 配置失败')
  })

  it('renders the upstream status returned for every preflight node', async () => {
    vi.mocked(preflightCodexWorker).mockResolvedValue({
      ok: true,
      status: 'succeeded',
      stage: 'network_preflight',
      checks: [{ name: 'sentinel', http_status: 200 }],
    })
    const root = await mountSection()

    Array.from(root.querySelectorAll('button')).find(button => button.textContent?.includes('网络预检'))?.click()
    for (let index = 0; index < 4; index += 1) {
      await Promise.resolve()
      await nextTick()
    }

    expect(root.textContent).toContain('sentinel：HTTP 200')
    expect(root.textContent).not.toContain('HTTP undefined')
  })
})
