import client from '../client'

export interface CodexMailboxSummary {
  email: string
  configured: boolean
  matched_key_count: number
  matched_key_ids: string[]
  updated_at_unix_secs: number
}

export interface CodexMailboxImportResult {
  line_number: number
  email?: string | null
  status: 'success' | 'error'
  error?: string | null
}

export interface CodexMailboxImportResponse {
  total: number
  succeeded: number
  failed: number
  results: CodexMailboxImportResult[]
}

export interface CodexWorkerSettings {
  proxy_configured: boolean
  proxy_masked?: string | null
  auto_recovery_enabled: boolean
}

export interface CodexWorkerHealth {
  ok: boolean
  service: string
}

export interface CodexRecoveryTask {
  task_id?: string
  status: string
  stage: string
  progress_percent?: number
  error_code?: string | null
  message?: string | null
  http_status?: number | null
}

export interface CodexPreflightResult {
  ok: boolean
  status: string
  stage: string
  error_code?: string | null
  message?: string | null
  http_status?: number | null
  checks?: Array<{ name?: string, url?: string, http_status?: number | null }>
}

export async function importCodexMailboxCredentials(credentials: string): Promise<CodexMailboxImportResponse> {
  const { data } = await client.post<CodexMailboxImportResponse>('/api/admin/provider-oauth/codex/mail-credentials/import', { credentials })
  return data
}

export async function listCodexMailboxCredentials(): Promise<CodexMailboxSummary[]> {
  const { data } = await client.get<{ items: CodexMailboxSummary[] }>('/api/admin/provider-oauth/codex/mail-credentials')
  return data.items
}

export async function deleteCodexMailboxCredential(email: string): Promise<void> {
  await client.delete(`/api/admin/provider-oauth/codex/mail-credentials/${encodeURIComponent(email)}`)
}

export async function getCodexWorkerSettings(): Promise<CodexWorkerSettings> {
  const { data } = await client.get<CodexWorkerSettings>('/api/admin/provider-oauth/codex/worker-settings')
  return data
}

export async function getCodexWorkerHealth(): Promise<CodexWorkerHealth> {
  const { data } = await client.get<CodexWorkerHealth>('/api/admin/provider-oauth/codex/worker-health')
  return data
}

export async function updateCodexWorkerSettings(payload: { proxy?: string, clear_proxy?: boolean, auto_recovery_enabled?: boolean }): Promise<CodexWorkerSettings> {
  const { data } = await client.put<CodexWorkerSettings>('/api/admin/provider-oauth/codex/worker-settings', payload)
  return data
}

export async function preflightCodexWorker(): Promise<CodexPreflightResult> {
  const { data } = await client.post<CodexPreflightResult>('/api/admin/provider-oauth/codex/worker-preflight')
  return data
}

export async function startCodexOAuthRecovery(keyId: string): Promise<CodexRecoveryTask> {
  const { data } = await client.post<CodexRecoveryTask>(`/api/admin/provider-oauth/keys/${encodeURIComponent(keyId)}/auto-recover`)
  return data
}

export async function getCodexOAuthRecoveryTask(taskId: string): Promise<CodexRecoveryTask> {
  const { data } = await client.get<CodexRecoveryTask>(`/api/admin/provider-oauth/codex/recovery-tasks/${encodeURIComponent(taskId)}`)
  return data
}
