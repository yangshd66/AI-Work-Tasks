import { STATUS_NAMES } from '../tasks/types'
import type { Requirement, SplitTask } from './domain'

type RemoteTask = NonNullable<Requirement['remoteTasks']>[number]

/** A published split and the matching story task are one ZenTao task. Keep the local
 * record alongside it so its delivery actions stay available in the same row. */
export function linkedTasks(remote: RemoteTask[] = [], splits: SplitTask[]) {
  const byId = new Map<string, RemoteTask & { local?: SplitTask }>()
  for (const task of splits) {
    const id = task.remoteId
    if (!id || byId.has(id)) continue
    byId.set(id, { id, title: task.title, owner: task.owner, status: task.remoteStatus || '', local: task })
  }
  for (const task of remote) {
    if (!task.id) continue
    const linked = byId.get(task.id)
    if (!linked) byId.set(task.id, task)
    else if (linked.local && !linked.status) linked.status = task.status
  }
  return [...byId.values()]
}

export interface SyncState {
  directory: string
  enabled: boolean
  online: boolean
  warnings: string[]
  synced_at: string
  stories: { id: string; product_id: string; title: string; status: string }[]
}

type Row = Record<string, unknown>
const row = (v: unknown): v is Row => !!v && typeof v === 'object' && !Array.isArray(v)
const text = (v: unknown) => typeof v === 'string' ? v : ''
const id = (v: unknown) => typeof v === 'number' && Number.isSafeInteger(v) ? String(v) : text(v)

export function decodeSync(value?: unknown): SyncState {
  const state = row(value) ? value : {}
  const stories = Array.isArray(state.stories) ? state.stories.filter(row).map(s => ({
    id: id(s.id), product_id: id(s.product_id), title: text(s.title), status: text(s.status)
  })).filter(s => /^[1-9]\d*$/.test(s.id) && /^[1-9]\d*$/.test(s.product_id)) : []
  return {
    enabled: state.enabled === true, directory: text(state.directory), online: state.online === true,
    synced_at: text(state.synced_at), stories,
    warnings: Array.isArray(state.warnings) ? state.warnings.map(text).filter(Boolean) : []
  }
}

const statusNames: Record<string, string> = { ...STATUS_NAMES, draft: '草稿', active: '激活', changed: '已变更', reviewing: '评审中', planned: '已计划' }
export function statusName(value?: string) {
  if (!value) return '状态待同步'
  return Object.prototype.hasOwnProperty.call(statusNames, value) ? statusNames[value] || value : value
}

/** Only the ticket goes back at confirmation. Never reconstruct or submit a form from the DOM. */
export function decodePreview(value: unknown) {
  const data = row(value) ? value : {}
  const task = row(data.row) ? data.row : {}
  const ticket = text(data.ticket)
  const project = id(data.project)
  const story = id(data.story)
  const name = text(task.name)
  const assignedTo = text(task.assignedTo)
  const estimate = task.estimate
  const pri = task.pri
  if (!ticket || !project || !story || !name || !assignedTo || !text(task.type) ||
      typeof estimate !== 'number' || !Number.isFinite(estimate) || estimate < 0 ||
      typeof pri !== 'number' || ![1, 2, 3, 4].includes(pri)) {
    throw Error('任务预览信息不完整，请同步后重新预览。')
  }
  return {
    ticket, project, story, name, assignedTo, estimate, pri,
    type: text(task.type), start: text(task.estStarted), deadline: text(task.deadline), desc: text(task.desc)
  }
}
