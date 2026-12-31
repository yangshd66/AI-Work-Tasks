import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import { RECEIPT_LABEL, STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL } from '../requirements/domain'
import { EMPLOYEE_ROLES } from '../roles'

export interface DeliveryRuntime {
  transport: WorkspaceTransport
  pickDirectory: () => Promise<string>
  summarize: (text: string, token?: string) => Promise<string>
}

type Row = Record<string, unknown>
const invalid = (): never => { throw new Error('交付看板数据不完整，请刷新后重试。') }
const row = (v: unknown): Row => v && typeof v === 'object' && !Array.isArray(v) ? v as Row : invalid()
const list = <T>(v: unknown, read: (item: Row) => T): T[] =>
  Array.isArray(v) ? v.map(x => read(row(x))) : invalid()
const text = (v: unknown) => typeof v === 'string' ? v : ''
const number = (v: unknown) => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0 ? v : invalid()
function key<T extends string>(labels: Record<T, string>, v: unknown) {
  return typeof v === 'string' && Object.prototype.hasOwnProperty.call(labels, v) ? v as T : invalid()
}
export const bugLabels = { active: '待修复', resolved: '待回归', closed: '已关闭' }
export const signalLabels = {
  overdue: '已延期', quality: '质量风险', returned: '已退回', dependency: '前置阻塞',
  unassigned: '未明确负责人', pending: '待接手', soon: '三日内到期', acceptance: '待验收'
}
export type SignalKind = keyof typeof signalLabels

function assignees(r: Row) {
  const role = EMPLOYEE_ROLES.find(role => role === r.role) || invalid()
  if (!Array.isArray(r.owners)) return invalid()
  return { role, owners: [...new Set(r.owners.map(x => text(x).trim()).filter(Boolean))] }
}

function attention(value: unknown) {
  if (value == null) return null
  const r = row(value)
  return {
    ...assignees(r),
    signals: list(r.signals, s => ({
      ...assignees(s), kind: key(signalLabels, s.kind),
      detail: text(s.detail) || invalid(), action: text(s.action) || invalid()
    }))
  }
}
export type Signal = NonNullable<ReturnType<typeof attention>>['signals'][number]

const pair = (r: Row) => ({ product: text(r.product), project: text(r.project) })
export type Pair = ReturnType<typeof pair>

function receipt(value: unknown) {
  if (value == null) return null
  const r = row(value)
  const people = list(r.people, p => ({ actor: text(p.actor) || invalid(), acceptedAt: text(p.accepted_at) }))
  // The team service returns one entry per recipient, even when they own several tasks.
  people.sort((a, b) => Number(!!a.acceptedAt) - Number(!!b.acceptedAt))
  return {
    status: key(RECEIPT_LABEL, r.status), role: EMPLOYEE_ROLES.find(role => role === r.role) || invalid(),
    origin: text(r.origin), sender: text(r.sender), sentAt: text(r.sent_at), people,
    accepted: people.filter(p => p.acceptedAt).length
  }
}

function requirement(r: Row) {
  const cases = row(r.cases)
  return {
    ...pair(r), id: text(r.id) || invalid(), code: text(r.code), title: text(r.title),
    productName: text(r.product_name), projectName: text(r.project_name), story: text(r.story_id),
    owner: text(r.owner), stage: key(STAGE_LABEL, r.stage), due: text(r.due), overdue: r.overdue === true,
    rejected: r.rejected === true, soon: r.due_soon === true, round: number(r.test_round), updated: text(r.updated_at),
    receipt: receipt(r.receipt), attention: attention(r.attention),
    tasks: list(r.tasks, t => ({
      id: text(t.id), title: text(t.title), kind: key(TASK_KIND_LABEL, t.kind),
      owner: text(t.owner), status: key(TASK_STATUS_LABEL, t.status), end: text(t.end),
      remote: text(t.remote_id), overdue: t.overdue === true
    })),
    bugs: list(r.bugs, b => ({
      id: text(b.id), title: text(b.title), status: key(bugLabels, b.status),
      severity: number(b.severity), task: text(b.task_id)
    })),
    cases: { total: number(cases.total), passed: number(cases.passed), failed: number(cases.failed) }
  }
}

function remote(r: Row) {
  const t = r.tasks === null ? null : row(r.tasks)
  const b = r.bugs === null ? null : row(r.bugs)
  return {
    ...pair(r),
    tasks: t && { total: number(t.total), done: number(t.done), overdue: number(t.overdue) },
    bugs: b && { total: number(b.total), active: number(b.active), resolved: number(b.resolved),
      closed: number(b.closed), unlinked: number(b.unlinked) }
  }
}

export function decodeBoard(value: unknown) {
  const r = row(value)
  const team = row(r.team)
  return {
    today: text(r.today), updated: text(r.updated_at),
    team: { enabled: team.enabled === true, online: team.online === true, directory: text(team.directory) },
    warnings: Array.isArray(r.warnings) ? r.warnings.map(text).filter(Boolean) : [],
    projects: list(r.projects, p => ({ ...pair(p), productName: text(p.product_name), projectName: text(p.name) })),
    requirements: list(r.requirements, requirement), remote: r.remote == null ? null : remote(row(r.remote))
  }
}
export type DeliveryBoard = ReturnType<typeof decodeBoard>
export type Requirement = ReturnType<typeof requirement>

export function loadBoard(transport: WorkspaceTransport, selected?: Pair) {
  return workspaceRequest(transport, 'delivery-board',
    { role: 'admin', ...(selected && { product: selected.product, project: selected.project }) }, decodeBoard)
}

export function connectTeam(transport: WorkspaceTransport, directory: string) {
  return workspaceRequest(transport, 'delivery-connect', { role: 'admin', directory, confirm: true }, decodeBoard)
}
