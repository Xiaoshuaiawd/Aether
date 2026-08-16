<template>
  <CardSection
    title="Codex 自动 OAuth 恢复"
    description="为协议 Worker 单独配置 OpenAI 出口代理；Outlook Graph 收信始终直连"
  >
    <template #actions>
      <Button variant="outline" size="sm" :disabled="loading || preflighting" @click="runPreflight">
        {{ preflighting ? '预检中...' : '网络预检' }}
      </Button>
    </template>

    <div class="space-y-5">
      <div class="flex items-center gap-2 text-sm" aria-live="polite">
        <span
          class="h-2.5 w-2.5 rounded-full"
          :class="health?.ok ? 'bg-green-500' : 'bg-destructive'"
          aria-hidden="true"
        />
        <span>{{ loading ? '正在检查 Worker...' : health?.ok ? 'Worker 运行正常' : 'Worker 不可用' }}</span>
      </div>

      <div class="max-w-2xl">
        <Label for="codex-worker-proxy">Worker 代理地址</Label>
        <Input
          id="codex-worker-proxy"
          v-model="proxy"
          type="password"
          autocomplete="new-password"
          class="mt-1 min-h-11"
          placeholder="socks5h://user:password@host:port"
          :disabled="loading || saving"
        />
        <p class="mt-1 text-xs text-muted-foreground">
          {{ settings?.proxy_configured ? `当前已配置：${settings.proxy_masked || '已隐藏'}` : '当前未配置，将由 Worker 直连 OpenAI。配置后失败或 403 不会回退直连。' }}
        </p>
        <div class="mt-3 flex flex-wrap gap-2">
          <Button class="min-h-11" :disabled="loading || saving || !proxy.trim()" @click="saveProxy">{{ saving ? '保存中...' : '替换代理' }}</Button>
          <Button v-if="settings?.proxy_configured" variant="destructive" class="min-h-11" :disabled="loading || saving" @click="clearProxy">清除代理</Button>
        </div>
      </div>

      <div class="flex items-start justify-between gap-4 rounded-md border border-border p-4">
        <div>
          <Label for="codex-worker-auto-recovery">后台自动恢复</Label>
          <p class="mt-1 text-xs text-muted-foreground">第一阶段建议关闭；管理员仍可在账号列表手动点击“自动恢复”。</p>
        </div>
        <Switch id="codex-worker-auto-recovery" :model-value="settings?.auto_recovery_enabled || false" :disabled="loading || saving" @update:model-value="saveAutomation" />
      </div>

      <div v-if="preflight" class="rounded-md border border-border p-4" aria-live="polite">
        <p class="font-medium" :class="preflight.ok ? 'text-green-600' : 'text-destructive'">
          {{ preflight.ok ? 'ChatGPT / Auth / Sentinel 网络预检通过' : preflightMessage }}
        </p>
        <ul v-if="preflight.checks?.length" class="mt-2 space-y-1 text-xs text-muted-foreground">
          <li v-for="(check, index) in preflight.checks" :key="`${check.name || 'check'}-${index}`">{{ check.name || check.url }}：HTTP {{ check.http_status ?? '未知' }}</li>
        </ul>
      </div>
      <p v-if="errorMessage" role="alert" class="text-sm text-destructive">{{ errorMessage }}</p>
    </div>
  </CardSection>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, Input, Label, Switch } from '@/components/ui'
import { CardSection } from '@/components/layout'
import { getCodexWorkerHealth, getCodexWorkerSettings, preflightCodexWorker, updateCodexWorkerSettings, type CodexPreflightResult, type CodexWorkerHealth, type CodexWorkerSettings } from '@/api/endpoints/codex_oauth_recovery'
import { parseApiError } from '@/utils/errorParser'

const loading = ref(true)
const saving = ref(false)
const preflighting = ref(false)
const settings = ref<CodexWorkerSettings | null>(null)
const health = ref<CodexWorkerHealth | null>(null)
const preflight = ref<CodexPreflightResult | null>(null)
const proxy = ref('')
const errorMessage = ref('')
const preflightMessages: Record<string, string> = {
  network_chatgpt_403: 'ChatGPT 出口 403，已停止且不会发送 OTP',
  network_auth_403: 'Auth 出口 403，已停止且不会发送 OTP',
  network_sentinel_403: 'Sentinel 出口 403，已停止且不会发送 OTP',
  network_proxy_unreachable: 'Worker 代理不可达，未回退直连',
}
const preflightMessage = computed(() => preflightMessages[preflight.value?.error_code || ''] || preflight.value?.message || '网络预检失败')

async function load() {
  loading.value = true
  try { settings.value = await getCodexWorkerSettings() }
  catch (error) { errorMessage.value = parseApiError(error, '加载 Worker 配置失败') }
  try { health.value = await getCodexWorkerHealth() }
  catch { health.value = null }
  finally { loading.value = false }
}
async function saveProxy() {
  saving.value = true; errorMessage.value = ''
  try { settings.value = await updateCodexWorkerSettings({ proxy: proxy.value }); proxy.value = '' }
  catch (error) { errorMessage.value = parseApiError(error, '保存 Worker 代理失败') }
  finally { saving.value = false }
}
async function clearProxy() {
  saving.value = true; errorMessage.value = ''
  try { settings.value = await updateCodexWorkerSettings({ clear_proxy: true }); proxy.value = '' }
  catch (error) { errorMessage.value = parseApiError(error, '清除 Worker 代理失败') }
  finally { saving.value = false }
}
async function saveAutomation(enabled: boolean) {
  saving.value = true; errorMessage.value = ''
  try { settings.value = await updateCodexWorkerSettings({ auto_recovery_enabled: enabled }) }
  catch (error) { errorMessage.value = parseApiError(error, '保存自动恢复设置失败') }
  finally { saving.value = false }
}
async function runPreflight() {
  preflighting.value = true; errorMessage.value = ''; preflight.value = null
  try { preflight.value = await preflightCodexWorker() }
  catch (error) { errorMessage.value = parseApiError(error, 'Worker 网络预检失败') }
  finally { preflighting.value = false }
}
onMounted(load)
</script>
