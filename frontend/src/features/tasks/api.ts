import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { TaskDetail } from './types'

const str = (v: unknown): string => (typeof v === 'string' ? v : v == null ? '' : String(v))

export const tasksApi = {
  detail: (transport: WorkspaceTransport, key: string) =>
    workspaceRequest(transport, 'detail', { key }, raw => {
      const r = (raw || {}) as { task?: Record<string, unknown> }
      const t = r.task || {}
      return { ...t, key: str(t.key), revision: str(t.revision) } as TaskDetail
    }),
  /** Today's hours per task (written / draft) for the list badge — same source as the daily page. */
  dayState: async (transport: WorkspaceTransport) => {
    // This one is a plain GET on the legacy page; the shell exposes it as transport('day-state').
    return workspaceRequest(transport, 'day-state', {}, raw => raw as {
      date: string
      draft?: { rows?: { task_id: string; status: string; hours: number; mode?: string; log_id?: string; work?: string; finished_at?: string }[] }
      logs?: { id: string; task_id: string; hours: number; work: string }[]
    })
  }
}
