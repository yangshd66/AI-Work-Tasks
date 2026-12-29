import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { BugsState, PipelineState, SyncMeta } from './types'

const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0)
const str = (v: unknown): string => (typeof v === 'string' ? v : v == null ? '' : String(v))

function decodePipeline(raw: unknown): PipelineState {
  const r = (raw || {}) as Record<string, unknown>
  const rows = Array.isArray(r.rows) ? r.rows : []
  const hours: Record<string, number> = {}
  if (r.hours && typeof r.hours === 'object') for (const [k, v] of Object.entries(r.hours as Record<string, unknown>)) hours[k] = num(v)
  return { rows: rows.map(row => ({ ...(row as Record<string, unknown>), key: str((row as Record<string, unknown>).key) })) as PipelineState['rows'], hours }
}

function decodeBugs(raw: unknown): BugsState {
  const r = (raw || {}) as Record<string, unknown>
  return {
    bugs: Array.isArray(r.bugs) ? (r.bugs as BugsState['bugs']) : [],
    tasks: Array.isArray(r.tasks) ? (r.tasks as BugsState['tasks']) : [],
    account: str(r.account), base: str(r.base), sync: (r.sync as SyncMeta) || undefined
  }
}

export const dashboardApi = {
  pipeline: (transport: WorkspaceTransport) => workspaceRequest(transport, 'pipeline-state', {}, decodePipeline),
  bugs: (transport: WorkspaceTransport, background = true) =>
    workspaceRequest(transport, 'bugs-state', { background }, raw => decodeBugs(raw)),
  /** One synchronisation for every page (tasks → projects → Bugs); returns the persisted summary. */
  syncAll: (transport: WorkspaceTransport, background = false) =>
    workspaceRequest(transport, 'sync-all', { background }, raw => {
      const r = (raw || {}) as Record<string, unknown>
      return { message: str(r.message), ok: r.ok !== false, sync: (r.sync as SyncMeta) || null, warnings: Array.isArray(r.warnings) ? (r.warnings as string[]) : [] }
    })
}
