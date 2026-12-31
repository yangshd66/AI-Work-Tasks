import { REQ_STAGES } from '../requirements/domain'
import { EMPLOYEE_ROLES, ROLE_META, type EmployeeRole } from '../roles'
import { signalLabels, type DeliveryBoard, type Pair, type Requirement, type Signal, type SignalKind } from './api'

export type Filter = 'all' | 'late' | 'soon' | 'returned' | 'open' | 'accept'
const receipts = [
  ['all', '不限'], ['pending', '待接手'], ['accepted', '已接手'], ['unassigned', '未明确负责人']
] as const
type ReceiptFilter = typeof receipts[number][0]
export type FollowUp = { reason: string; role: EmployeeRole | '' }
export type Query = FollowUp & { product: string; project: string; keyword: string; stage: string; filter: Filter; receipt: ReceiptFilter }
export const initial = (): Query => ({ product: '', project: '', keyword: '', stage: '', filter: 'all', receipt: 'all', reason: '', role: '' })
export const pairKey = (p: Pair) => JSON.stringify([p.product, p.project])
export const productLabel = (p: Pick<Requirement, 'productName' | 'product'>) =>
  p.productName || (p.product ? '产品 #' + p.product : '未归属产品')
export const projectLabel = (p: Pick<Requirement, 'projectName' | 'project'>) =>
  p.projectName || (p.project ? '项目 #' + p.project : '未绑定项目')
export const trace = (r: Requirement) => r.story ? '禅道 #' + r.story : r.code || r.id
export const completed = (r: Requirement) => r.tasks.filter(t => t.status === 'done').length
export const openBugs = (r: Requirement) => r.bugs.filter(b => b.status !== 'closed').length
export function catalog(b: DeliveryBoard) {
  const index = new Map<string, DeliveryBoard['projects'][number]>()
  for (const p of [...b.projects, ...b.requirements]) {
    const id = pairKey(p)
    if (!index.has(id)) index.set(id, p)
  }
  return Array.from(index.values())
}

const matches: Record<Filter, (r: Requirement) => boolean> = {
  all: () => true, late: r => r.overdue, returned: r => r.rejected, open: r => openBugs(r) > 0,
  accept: r => r.stage === 'acceptance', soon: r => r.soon
}
export function scope(rows: Requirement[], q: Query) {
  const search = q.keyword.trim().toLowerCase()
  return rows.filter(r => (!q.product || r.product === q.product)
      && (!q.project || pairKey(r) === q.project)
      && (!q.stage || r.stage === q.stage)
      && (!search || [trace(r), r.title, r.code, r.owner, r.productName, r.projectName,
        ...(r.attention?.owners || []), ...(r.attention?.signals.flatMap(s => s.owners) || []),
        r.receipt?.sender || '', ...(r.receipt?.people.map(p => p.actor) || []),
        ...r.tasks.flatMap(t => [t.title, t.owner, t.remote]), ...r.bugs.map(b => b.title)]
        .some(s => s.toLowerCase().includes(search))))
    .sort((a, b) => Number(b.overdue) - Number(a.overdue) || Number(b.rejected) - Number(a.rejected)
      || (a.due || '9999').localeCompare(b.due || '9999') || b.updated.localeCompare(a.updated))
}

function receiptGroup(r: Requirement) {
  return r.receipt?.status === 'partial' ? 'pending' : r.receipt?.status
}
export function receiptCounts(rows: Requirement[]) {
  return receipts.map(([key, label]) => ({
    key, label, count: key === 'all' ? rows.length : rows.filter(r => receiptGroup(r) === key).length
  }))
}
export function byReceipt(rows: Requirement[], filter: ReceiptFilter) {
  if (filter === 'all') return rows
  const items = rows.filter(r => receiptGroup(r) === filter)
  if (filter !== 'accepted') {
    items.sort((a,b) => (a.receipt?.sentAt || '9999').localeCompare(b.receipt?.sentAt || '9999'))
  }
  return items
}

export const cards: [Filter, string][] = [
  ['all', '共享需求'], ['late', '已延期'], ['soon', '三日内到期'], ['returned', '已退回'], ['open', '有未关闭 Bug'], ['accept', '待验收']
]
export const selectRows = (rows: Requirement[], f: Filter) => rows.filter(matches[f])

const priority = Object.keys(signalLabels) as SignalKind[]
export const signalOwner = (s: Signal) => ROLE_META[s.role].name + ' · ' + (s.owners.join('、') || '负责人待定')

// A role and a reason must match the same finding. An overdue dev task does not make QA overdue.
export function signalsFor(r: Requirement, q?: FollowUp) {
  if (!r.attention || r.stage === 'done') return []
  if (!q?.role && (!q?.reason || q.reason === 'any')) return r.attention.signals
  return r.attention.signals.filter(s => (!q?.role || s.role === q.role)
    && (!q?.reason || q.reason === 'any' || s.kind === q.reason))
}
export function byFollowUp(rows: Requirement[], q: FollowUp) {
  return q.role || q.reason ? rows.filter(r => signalsFor(r, q).length) : rows
}
export function priorityRows(rows: Requirement[], q?: FollowUp) {
  return rows.flatMap(row => {
    const top = signalsFor(row, q)[0]
    return top ? [{ row, rank: priority.indexOf(top.kind) }] : []
  }).sort((a, b) => a.rank - b.rank).map(item => item.row)
}

export function projectProgress(rows: Requirement[], q?: FollowUp) {
  const groups = new Map<string, Requirement[]>()
  for (const row of rows) {
    const key = pairKey(row)
    const group = groups.get(key)
    if (group) group.push(row)
    else groups.set(key, [row])
  }
  return [...groups].map(([key, items]) => {
    const first = items[0]!
    const follow = priorityRows(items, q)
    const target = follow[0]
    const signal = target && signalsFor(target, q)[0]
    const issues = follow.map(r => new Set(signalsFor(r, q).map(s => s.kind)))
    const breakdown = priority.flatMap(kind => {
      const count = issues.filter(kinds => kinds.has(kind)).length
      return count ? [signalLabels[kind] + ' ' + count] : []
    })
    const stages = EMPLOYEE_ROLES.map(role => ({
      label: ROLE_META[role].short, count: items.filter(r => r.stage !== 'done' && r.attention?.role === role).length
    })).filter(x => x.count).map(x => x.label + ' ' + x.count)
    return {
      key, label: productLabel(first) + ' / ' + projectLabel(first), counts: metrics(items),
      released: items.filter(r => r.stage === 'done').length, stages,
      incomplete: items.some(r => r.stage !== 'done' && !r.attention),
      follow: follow.length, breakdown, target, signal, rank: signal ? priority.indexOf(signal.kind) : priority.length
    }
  }).sort((a, b) => a.rank - b.rank || b.follow - a.follow || b.counts.延期需求 - a.counts.延期需求
    || b.counts.三日内到期需求 - a.counts.三日内到期需求 || a.label.localeCompare(b.label))
}

/** Only numeric totals with application-defined keys cross the model boundary. */
export function metrics(rows: Requirement[]) {
  const bugs = rows.flatMap(r => r.bugs)
  const tasks = rows.flatMap(r => r.tasks)
  const stages = Object.fromEntries(REQ_STAGES.map(s => [s.label.replaceAll(' ', '') + '需求', rows.filter(r => r.stage === s.key).length]))
  return {
    需求总数: rows.length, ...stages, 延期需求: selectRows(rows, 'late').length, 三日内到期需求: selectRows(rows, 'soon').length,
    退回需求: selectRows(rows, 'returned').length, 待验收需求: selectRows(rows, 'accept').length,
    任务总数: tasks.length, 任务完成: tasks.filter(t => t.status === 'done').length, 任务延期: tasks.filter(t => t.overdue).length,
    待修复缺陷: bugs.filter(b => b.status === 'active').length, 待回归缺陷: bugs.filter(b => b.status === 'resolved').length,
    已关闭缺陷: bugs.filter(b => b.status === 'closed').length, 用例总数: rows.reduce((n, r) => n + r.cases.total, 0),
    通过用例: rows.reduce((n, r) => n + r.cases.passed, 0), 失败用例: rows.reduce((n, r) => n + r.cases.failed, 0)
  }
}

export function briefProgress(rows: Requirement[], today: string, n = metrics(rows)) {
  const stages = REQ_STAGES.map(s => ({ label: s.label, count: rows.filter(r => r.stage === s.key).length }))
  return [
    today + ' · AI Work 团队交付简报（当前筛选）',
    '共享需求 ' + rows.length + ' 项，' + stages.filter(s => s.count).map(s => s.label + ' ' + s.count).join('，') + '。',
    '已完成任务 ' + n.任务完成 + '/' + n.任务总数 + '，延期需求 ' + n.延期需求 + ' 项，三日内到期 ' + n.三日内到期需求 + ' 项，退回需求 ' + n.退回需求 + ' 项。',
    '协作 Bug 待修复 ' + n.待修复缺陷 + ' 个，待回归 ' + n.待回归缺陷 + ' 个，已关闭 ' + n.已关闭缺陷 + ' 个。',
    '当前轮次用例通过 ' + n.通过用例 + '/' + n.用例总数 + '，失败 ' + n.失败用例 + ' 项。'
  ]
}
