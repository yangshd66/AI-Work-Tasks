import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { WorkIndexResponse } from './types'

function decodeWorkIndex(value: unknown): WorkIndexResponse {
  if (!value || typeof value !== 'object') throw new Error('禅道工作数据格式无效。')
  const data = value as Partial<WorkIndexResponse>
  if (!Array.isArray(data.items) || !Array.isArray(data.groups) || !Array.isArray(data.warnings)) {
    throw new Error('禅道工作数据格式无效。')
  }
  if (data.items.some(item => !item || typeof item.key !== 'string' || typeof item.id !== 'string'
      || !['task', 'bug'].includes(item.kind))
      || data.groups.some(group => !group || !Array.isArray(group.projects)
        || group.projects.some(project => !project || !Array.isArray(project.item_keys)))) {
    throw new Error('禅道工作归属数据格式无效。')
  }
  return data as WorkIndexResponse
}
export const fetchWorkIndex = (transport: WorkspaceTransport) =>
  workspaceRequest(transport, 'work-index', {}, decodeWorkIndex)
