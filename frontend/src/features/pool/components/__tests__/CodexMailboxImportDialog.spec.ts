import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import CodexMailboxImportDialog from '../CodexMailboxImportDialog.vue'

vi.mock('@/api/endpoints/codex_oauth_recovery', () => ({
  importCodexMailboxCredentials: vi.fn(),
}))

const roots: Array<{ app: ReturnType<typeof createApp>, root: HTMLElement }> = []

afterEach(() => {
  for (const { app, root } of roots.splice(0)) { app.unmount(); root.remove() }
})

describe('CodexMailboxImportDialog', () => {
  it('shows both supported mailbox formats without rendering secrets', async () => {
    const root = document.createElement('div')
    document.body.appendChild(root)
    const app = createApp(CodexMailboxImportDialog, { open: true })
    app.mount(root)
    roots.push({ app, root })
    await nextTick()
    expect(document.body.textContent).toContain('邮箱----密码----client_id----refresh_token')
    expect(document.body.textContent).toContain('邮箱----密码----refresh_token----client_id')
    expect(document.body.textContent).toContain('不会在页面回显')
  })
})
