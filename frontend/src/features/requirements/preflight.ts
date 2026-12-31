import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { FlowLog, ReqStage } from './domain'

export type PreflightInput = {
  id: string
  role: FlowLog['role']
  expected_updated_at: string
  to: ReqStage
  task_id: string
  note: string
  deliverable: string
  brief: string
}

export const LEVELS = { block: '需处理', warn: '请核对', unknown: '待确认', pass: '通过' } as const
export type Check = { key: string; label: string; level: keyof typeof LEVELS; detail: string }

function invalid(): never {
  throw Error('检查结果与当前交接不符，请重新检查。')
}
function record(raw: unknown): Record<string, unknown> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return invalid()
  return raw as Record<string, unknown>
}
function checks(raw: unknown): Check[] {
  if (!Array.isArray(raw) || !raw.length) return invalid()
  const keys = new Set<string>()
  return raw.map(value => {
    const { key, label, level, detail } = record(value)
    if (typeof key !== 'string' || !key || keys.has(key) || typeof label !== 'string' || !label ||
        (level !== 'pass' && level !== 'warn' && level !== 'block' && level !== 'unknown') ||
        typeof detail !== 'string') return invalid()
    keys.add(key)
    return { key, label, level, detail }
  })
}
export function preflight(transport: WorkspaceTransport, body: PreflightInput, stage: ReqStage) {
  return workspaceRequest(transport, 'requirements-preflight', body, raw => {
    const r = record(raw)
    if (r.id !== body.id || r.stage !== stage || r.to !== body.to || r.updated_at !== body.expected_updated_at ||
        typeof r.token !== 'string' || !r.token || typeof r.model !== 'string' || typeof r.preview !== 'string') return invalid()
    return { token: r.token, model: r.model, preview: r.preview, checks: checks(r.checks), quality: r.quality_available === true }
  })
}
export function checkQuality(transport: WorkspaceTransport, body: PreflightInput, token: string) {
  return workspaceRequest(transport, 'requirements-preflight-quality', { ...body, token }, raw => {
    const r = record(raw)
    return r.token === token ? checks(r.checks) : invalid()
  })
}
export function review(transport: WorkspaceTransport, body: PreflightInput, token: string, context: string) {
  return workspaceRequest(transport, 'requirements-preflight-ai', { ...body, token, context, confirm: true }, raw => {
    const r = record(raw)
    return r.token === token && typeof r.text === 'string' && r.text.trim() ? r.text : invalid()
  })
}
