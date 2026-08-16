<template>
  <Dialog :open="open" @update:open="emit('update:open', $event)">
    <DialogContent class="sm:max-w-2xl">
      <DialogHeader>
        <DialogTitle>导入 Codex 邮箱恢复凭据</DialogTitle>
        <DialogDescription>凭据会加密保存；密码和 refresh token 不会在页面回显。</DialogDescription>
      </DialogHeader>

      <div class="space-y-3">
        <Label for="codex-mailbox-credentials">邮箱凭据（每行一组）</Label>
        <Textarea
          id="codex-mailbox-credentials"
          ref="textareaRef"
          v-model="credentials"
          class="min-h-40 font-mono text-xs"
          autocomplete="off"
          spellcheck="false"
          :disabled="submitting"
          aria-describedby="codex-mailbox-formats codex-mailbox-error"
        />
        <div id="codex-mailbox-formats" class="space-y-1 text-xs text-muted-foreground">
          <p>支持格式：邮箱----密码----client_id----refresh_token</p>
          <p>也支持：邮箱----密码----refresh_token----client_id</p>
        </div>
        <p v-if="submitError" id="codex-mailbox-error" role="alert" class="text-sm text-destructive">{{ submitError }}</p>

        <div v-if="result" class="rounded-md border border-border p-3" aria-live="polite">
          <p class="text-sm font-medium">导入完成：成功 {{ result.succeeded }}，失败 {{ result.failed }}</p>
          <ul v-if="result.failed" class="mt-2 space-y-1 text-xs text-destructive">
            <li v-for="item in failedRows" :key="item.line_number">第 {{ item.line_number }} 行：{{ item.error }}</li>
          </ul>
        </div>
      </div>

      <DialogFooter>
        <Button variant="outline" :disabled="submitting" @click="emit('update:open', false)">取消</Button>
        <Button :disabled="submitting || !credentials.trim()" @click="submit">
          {{ submitting ? '导入中...' : '加密导入' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Label, Textarea } from '@/components/ui'
import { importCodexMailboxCredentials, type CodexMailboxImportResponse } from '@/api/endpoints/codex_oauth_recovery'
import { parseApiError } from '@/utils/errorParser'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ 'update:open': [value: boolean], imported: [] }>()
const credentials = ref('')
const submitting = ref(false)
const submitError = ref('')
const result = ref<CodexMailboxImportResponse | null>(null)
const textareaRef = ref<HTMLTextAreaElement | null>(null)
const failedRows = computed(() => result.value?.results.filter(item => item.status === 'error') ?? [])

watch(() => props.open, async (open) => {
  if (!open) return
  submitError.value = ''
  result.value = null
  await nextTick()
  textareaRef.value?.focus()
})

async function submit() {
  if (submitting.value || !credentials.value.trim()) return
  submitting.value = true
  submitError.value = ''
  try {
    result.value = await importCodexMailboxCredentials(credentials.value)
    if (result.value.succeeded > 0) {
      credentials.value = ''
      emit('imported')
    }
  } catch (error) {
    submitError.value = parseApiError(error, '邮箱凭据导入失败')
  } finally {
    submitting.value = false
  }
}
</script>
