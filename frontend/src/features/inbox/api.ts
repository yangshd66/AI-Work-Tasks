import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import { EMPLOYEE_ROLES, type EmployeeRole } from '../roles'

const kinds = ['todo', 'confirm', 'message', 'risk', 'resume'] as const
const targets = ['requirement', 'task', 'bug', 'chat', 'hours', 'sync'] as const
export type InboxKind = typeof kinds[number]
export interface InboxItem {
  id: string
  kind: InboxKind
  title: string
  detail: string
  reason: string
  action: string
  target: typeof targets[number]
  key: string
  priority: number
  due: string
  time: string
  unread: boolean
  assistant: boolean
}

export interface InboxRuntime {
  transport: WorkspaceTransport
  open: (item: InboxItem) => Promise<void>
  sync: () => Promise<void>
  unread: (count: number) => void
}

const sources = { team:'团队目录', assigned:'指派任务', bugs:'指派 Bug', stories:'禅道需求' }
const labels = { ok:'读取成功', error:'读取失败', partial:'部分读取' }
interface SourceStatus {
  source: string
  label: string
  status: keyof typeof labels
  count: number
  at: string
  lastSuccess: string
}
function health(value: unknown): SourceStatus[] {
  const out: SourceStatus[] = []
  if (row(value)) for (const [key, source] of Object.entries(sources)) {
    const v = value[key]
    if (row(v) && (v.status === 'ok' || v.status === 'error' || v.status === 'partial')
        && typeof v.count === 'number' && typeof v.at === 'string' && typeof v.last_success === 'string') {
      out.push({ source, label: labels[v.status], status:v.status, count:v.count, at:v.at, lastSuccess:v.last_success })
    }
  }
  return out
}

export interface Inbox {
  items: InboxItem[]
  plan?: { role: EmployeeRole; rows: PlanRow[] }
  token: string
  online: boolean
  team_enabled: boolean
  synced_at: string
  today: string
  warnings: string[]
  health: SourceStatus[]
}

export const planFilters = [
  ['all', '全部'], ['urgent', '优先处理'], ['today', '今天到期'], ['handoff', '待我接手'], ['waiting', '等待协作']
] as const
export type PlanFilter = typeof planFilters[number][0]
type Flag = Exclude<PlanFilter, 'all'>
interface PlanRow {
  item: InboxItem
  due: string
  flags: Flag[]
  why: string
}

export function planRows(plan: NonNullable<Inbox['plan']>, filter: PlanFilter) {
  return filter === 'all' ? plan.rows : plan.rows.filter(r => r.flags.includes(filter))
}

function row(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function item(value: unknown): value is InboxItem {
  return row(value) && kinds.some(k => value.kind === k) && targets.some(t => value.target === t)
    && typeof value.id === 'string' && !!value.id
    && typeof value.key === 'string' && (value.target === 'sync' || !!value.key)
    && typeof value.priority === 'number' && Number.isInteger(value.priority)
    && typeof value.assistant === 'boolean' && typeof value.unread === 'boolean'
    && ['title','detail','reason','action','due','time'].every(k => typeof value[k] === 'string')
}

function flag(value: unknown): value is Flag {
  return value !== 'all' && planFilters.some(([key]) => key === value)
}

function decodePlan(value: unknown, role: unknown, items: InboxItem[]): Inbox['plan'] {
  if (value === undefined) return undefined
  const actor = EMPLOYEE_ROLES.find(r => r === role)
  if (!actor || !Array.isArray(value)) throw Error('今日安排数据不完整，请重新读取。')
  const candidates = new Map(items.filter(i => i.target !== 'sync' && i.target !== 'chat' && ['todo','confirm','risk'].includes(i.kind))
    .map(i => [i.id, i]))
  const rows = value.map((r: unknown) => {
    if (!row(r) || typeof r.id !== 'string') throw Error('今日安排数据不完整，请重新读取。')
    const source = candidates.get(r.id)
    if (!source || !Array.isArray(r.flags) || !r.flags.every(flag)
        || typeof r.due !== 'string' || (r.due && !/^\d{4}-\d{2}-\d{2}$/.test(r.due))
        || typeof r.why !== 'string' || !r.why.trim()) throw Error('今日安排数据不完整，请重新读取。')
    candidates.delete(source.id)
    // Navigation can only use a known item from this same inbox snapshot.
    return { item: source, flags: r.flags, due: r.due, why: r.why }
  })
  return { role: actor, rows }
}

export function decodeInbox(value: unknown): Inbox {
  if (!row(value) || !Array.isArray(value.items) || !value.items.every(item)
      || new Set(value.items.map(i => i.id)).size !== value.items.length
      || typeof value.token !== 'string' || !value.token
      || typeof value.online !== 'boolean' || typeof value.team_enabled !== 'boolean'
      || typeof value.synced_at !== 'string' || typeof value.today !== 'string'
      || !Array.isArray(value.warnings) || !value.warnings.every(w => typeof w === 'string')) {
    throw Error('工作台动态数据不完整，请重新读取。')
  }
  return { items: value.items, plan: decodePlan(value.plan, value.role, value.items),
    token: value.token, online: value.online, team_enabled: value.team_enabled,
    synced_at: value.synced_at, today: value.today, warnings: value.warnings, health: health(value.source_health) }
}

export function readInbox(transport: WorkspaceTransport) {
  return workspaceRequest(transport, 'requirements-inbox', {}, decodeInbox)
}

export function markRead(transport: WorkspaceTransport, snapshot: Inbox, ids: string[]) {
  return workspaceRequest(transport, 'requirements-inbox-read', { token: snapshot.token, ids }, decodeInbox)
}
