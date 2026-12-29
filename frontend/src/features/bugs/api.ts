import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { BugDetail, BugResolveInput, BugsState } from './types'

function decodeState(raw: unknown): BugsState {
  const r = raw as Partial<BugsState>
  return { ...r, bugs: Array.isArray(r.bugs) ? r.bugs : [], tasks: Array.isArray(r.tasks) ? r.tasks : [] } as BugsState
}

export const bugsApi = {
  state(t: WorkspaceTransport, background = false): Promise<BugsState> {
    return workspaceRequest(t, 'bugs-state', { background }, decodeState)
  },
  detail(t: WorkspaceTransport, id: string): Promise<BugDetail> {
    return workspaceRequest(t, 'bug-open', { id }, raw => (raw as { bug: BugDetail }).bug)
  },
  bind(t: WorkspaceTransport, id: string, key?: string): Promise<{ key?: string; message?: string }> {
    return workspaceRequest(t, 'bug-bind-task', key ? { id, key } : { id }, raw => raw as { key?: string; message?: string })
  },
  unbind(t: WorkspaceTransport, id: string): Promise<{ message?: string }> {
    return workspaceRequest(t, 'bug-unbind', { id }, raw => raw as { message?: string })
  },
  resolve(t: WorkspaceTransport, id: string, input: BugResolveInput): Promise<{ message?: string }> {
    return workspaceRequest(t, 'bug-resolve-quick', { id, ...input, log_task: input.log_task ? '1' : '0' }, raw => raw as { message?: string })
  }
}
