/* Requirement workflow: pure rules shared by the product-manager pages, the role preview and the
 * server-side mirror (ai_work_tasks.domain.requirements keeps the same stage names).
 *
 * A requirement moves through its own stages independently of its child tasks: finishing one
 * design / dev / test task never completes the requirement. Each transition is recorded with who
 * did it, when, from → to and a note. "Skip UI" is a first-class transition (no design needed);
 * rejection goes back to a named stage (ui / dev / qa) and reopens the matching child tasks. */

export type ReqStage = 'draft' | 'review' | 'handoff' | 'ui' | 'dev' | 'qa' | 'acceptance' | 'release' | 'done'
export type ReqPriority = 1 | 2 | 3 | 4
export type TaskKind = 'ui' | 'frontend' | 'backend' | 'test'
export type TaskStatus = 'pending' | 'doing' | 'done' | 'rejected' | 'reopened'

export const REQ_STAGES: { key: ReqStage; label: string; role: 'product' | 'ui' | 'dev' | 'qa' }[] = [
  { key: 'draft', label: '草稿', role: 'product' },
  { key: 'review', label: '待评审', role: 'product' },
  { key: 'handoff', label: '待交接', role: 'product' },
  { key: 'ui', label: 'UI 设计', role: 'ui' },
  { key: 'dev', label: '研发中', role: 'dev' },
  { key: 'qa', label: '测试中', role: 'qa' },
  { key: 'acceptance', label: '待验收', role: 'product' },
  { key: 'release', label: '待发布', role: 'product' },
  { key: 'done', label: '已发布', role: 'product' }
]
export const STAGE_LABEL: Record<ReqStage, string> = Object.fromEntries(REQ_STAGES.map(s => [s.key, s.label])) as Record<ReqStage, string>
export const STAGE_INDEX: Record<ReqStage, number> = Object.fromEntries(REQ_STAGES.map((s, i) => [s.key, i])) as Record<ReqStage, number>

export const PRIORITY_LABEL: Record<ReqPriority, string> = { 1: 'P1 · 最高', 2: 'P2 · 较高', 3: 'P3 · 普通', 4: 'P4 · 较低' }
export const TASK_KIND_LABEL: Record<TaskKind, string> = { ui: 'UI 设计', frontend: '前端研发', backend: '后端研发', test: '测试' }
export const TASK_STATUS_LABEL: Record<TaskStatus, string> = { pending: '未开始', doing: '进行中', done: '已完成', rejected: '被退回', reopened: '待回归' }

/* Which stages a given role may act on from each current stage. The action is the button label;
 * ``to`` is the resulting stage; ``needsNote`` marks rejections (reason required). */
export interface TransitionOption { action: string; to: ReqStage; needsNote?: boolean; kind?: 'forward' | 'reject' | 'skip' }

export function transitionsFor(stage: ReqStage, role: 'product' | 'ui' | 'dev' | 'qa', opts: { needsUi: boolean }): TransitionOption[] {
  const skip = !opts.needsUi
  switch (stage) {
    case 'draft': return role === 'product' ? [{ action: '提交评审', to: 'review', kind: 'forward' }] : []
    case 'review': return role === 'product' ? [{ action: '评审通过，进入交接', to: 'handoff', kind: 'forward' }] : []
    case 'handoff':
      if (role !== 'product') return []
      return skip ? [{ action: '无需设计，直接进入研发', to: 'dev', kind: 'skip' }] : [{ action: '交接 UI 设计', to: 'ui', kind: 'forward' }]
    case 'ui':
      if (role === 'ui') return [
        { action: '提交设计', to: 'dev', kind: 'forward' },
        { action: '退回产品补充', to: 'handoff', needsNote: true, kind: 'reject' }
      ]
      if (role === 'product') return [{ action: '退回需求补充', to: 'handoff', needsNote: true, kind: 'reject' }]
      return []
    case 'dev':
      if (role === 'dev') return [
        { action: '提交测试', to: 'qa', kind: 'forward' },
        { action: skip ? '退回产品补充' : '退回设计补充', to: skip ? 'handoff' : 'ui', needsNote: true, kind: 'reject' }
      ]
      if (role === 'product') return [{ action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' }]
      return []
    case 'qa':
      if (role === 'qa') return [
        { action: '测试通过', to: 'acceptance', kind: 'forward' },
        { action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' }
      ]
      return []
    case 'acceptance':
      if (role !== 'product') return []
      return [
        { action: '验收通过', to: 'release', kind: 'forward' },
        ...(skip ? [] : [{ action: '退回 UI', to: 'ui', needsNote: true, kind: 'reject' } as const]),
        { action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' },
        { action: '退回测试', to: 'qa', needsNote: true, kind: 'reject' }
      ]
    case 'release': return role === 'product' ? [{ action: '确认已发布', to: 'done', kind: 'forward' }] : []
    default: return []
  }
}

/** The dashboard buckets a requirement falls into for the product manager. */
export type Bucket = 'incomplete' | 'review' | 'handoff' | 'rejected' | 'acceptance' | 'due'

export function bucketOf(req: { stage: ReqStage; rejected?: boolean; due?: string; archived?: boolean }, today: string): Bucket | '' {
  if (req.archived) return ''
  if (req.rejected) return 'rejected'
  if (req.stage === 'draft') return 'incomplete'
  if (req.stage === 'review') return 'review'
  if (req.stage === 'handoff') return 'handoff'
  if (req.stage === 'acceptance') return 'acceptance'
  if (req.due && req.due <= today && req.stage !== 'done') return 'due'
  return ''
}

export const BUCKET_LABEL: Record<Bucket, string> = {
  incomplete: '待完善需求', review: '待评审需求', handoff: '待交接需求', rejected: '被退回需求', acceptance: '待验收需求', due: '临近截止'
}

/** Fields the submit-for-review and the handoff checks insist on. */
export interface RequirementDoc {
  background: string; goal: string; scenarios: string; features: string; pages: string; rules: string; exceptions: string; acceptance: string; attachments: string
}
export const DOC_SECTIONS: { key: keyof RequirementDoc; label: string; hint: string }[] = [
  { key: 'background', label: '需求背景', hint: '为什么现在要做，解决什么问题' },
  { key: 'goal', label: '业务目标', hint: '可衡量的目标与成功标准' },
  { key: 'scenarios', label: '用户场景', hint: '谁在什么情况下使用' },
  { key: 'features', label: '功能说明', hint: '功能点与范围' },
  { key: 'pages', label: '页面及交互说明', hint: '涉及页面、关键交互与状态' },
  { key: 'rules', label: '业务规则', hint: '校验、权限、数据规则' },
  { key: 'exceptions', label: '异常场景', hint: '空数据、失败、超时等' },
  { key: 'acceptance', label: '验收条件', hint: '逐条可验证' },
  { key: 'attachments', label: '附件及关联文档', hint: 'Figma / 文档链接，每行一个' }
]

/** Missing basics that block submitting for review (basics) or handing off (basics + doc). */
export function missingForSubmit(req: Requirement, level: 'review' | 'handoff'): string[] {
  const missing: string[] = []
  if (!req.title.trim()) missing.push('需求名称')
  if (!req.productId) missing.push('所属产品')
  if (!req.owner.trim()) missing.push('负责人')
  if (level === 'handoff') {
    for (const s of DOC_SECTIONS) {
      if (s.key !== 'features' && s.key !== 'acceptance') continue
      if (!req.doc[s.key].trim()) missing.push(s.label)
    }
  }
  return missing
}

export interface Handoff {
  design: { label: string; url: string; version: string; time: string }[]
  canWork: boolean
  devCount: number
  devDone: number
  activeBugs: number
  round: number
  submission: string
  submittedBy: string
  submittedAt: string
}

export interface HandoffReceipt {
  status: 'pending' | 'partial' | 'accepted' | 'unassigned'
  role: FlowLog['role']
  origin: string
  sender: string
  sentAt: string
  total: number
  accepted: number
  mine: '' | 'pending' | 'accepted'
  acceptedAt: string
}

export const RECEIPT_LABEL: Record<HandoffReceipt['status'], string> = {
  pending: '待接手', partial: '部分接手', accepted: '全部接手', unassigned: '未指定接手人'
}

export interface Requirement {
  handoff?: Handoff
  receipt?: HandoffReceipt
  id: string
  code: string
  title: string
  productId: string
  projectId: string
  source: string
  priority: ReqPriority
  owner: string
  due: string
  needsUi: boolean
  doc: RequirementDoc
  stage: ReqStage
  rejected?: boolean
  archived?: boolean
  storyId?: string
  storyStatus?: string
  teamRevision?: string
  remoteProductId?: string
  remoteSeed?: boolean
  remoteProjectId?: string
  remoteProductName?: string
  remoteProjectName?: string
  remoteTasks?: { id: string; title: string; status: string; owner: string }[]
  followed?: boolean
  /** Set on handoff; bumped when key content changes afterwards so downstream re-confirms. */
  version: number
  /** History of the document after handoff (version snapshots). */
  revisions: { version: number; time: string; by: string; summary: string; doc: RequirementDoc }[]
  logs: FlowLog[]
  createdAt: string
  updatedAt: string
}

export interface FlowLog { time: string; role: 'product' | 'ui' | 'dev' | 'qa'; actor: string; from: ReqStage; to: ReqStage; note: string; deliverable?: string; brief?: string }

export interface SplitTask {
  waiting?: number
  canWork?: boolean
  id: string
  reqId: string
  kind: TaskKind
  title: string
  note: string
  owner: string
  estimate: number
  start: string
  end: string
  dependsOn: string[]
  acceptance: string
  status: TaskStatus
  remoteId?: string
  remoteStatus?: string
  publishId?: string
  deliverables: { label: string; url: string; version?: string }[]
}

export interface TestCase {
  remoteCaseId?: string
  remoteCaseVersion?: string
  remoteTestTaskId?: string
  remoteRunId?: string
  round?: number
  results?: { round: number; actual: string; status: string; actor: string; time: string }[]
  id: string; reqId: string; taskId: string; title: string; precondition: string; steps: string; expected: string; status: 'pending' | 'pass' | 'fail'; actual: string }
export interface BugRecord { caseId?: string; id: string; reqId: string; taskId: string; title: string; severity: 1 | 2 | 3 | 4; status: 'active' | 'resolved' | 'closed'; steps: string; regression?: 'pending' | 'pass' | 'fail' }

/** Advance a requirement through a transition and reflect it on its child tasks. Pure: returns
 * new arrays / objects, never mutates. */
export function applyTransition(
  req: Requirement, tasks: SplitTask[], opt: TransitionOption, entry: { role: FlowLog['role']; actor: string; time: string; note: string; deliverable?: string }
): { req: Requirement; tasks: SplitTask[] } {
  const log: FlowLog = { time: entry.time, role: entry.role, actor: entry.actor, from: req.stage, to: opt.to, note: entry.note, deliverable: entry.deliverable }
  const logs = [log, ...req.logs]
  let nextTasks = tasks.map(t => ({ ...t }))
  const reopen = (kinds: TaskKind[]) => nextTasks.forEach(t => { if (kinds.includes(t.kind) && t.status === 'done') t.status = 'reopened' })
  if (opt.kind === 'reject' && (opt.to === 'ui' || opt.to === 'handoff')) {
    reopen(['ui', 'frontend', 'backend', 'test'])
    nextTasks.forEach(t => { if (t.kind === 'test' && t.status !== 'pending') t.status = 'reopened' })
  }
  if (opt.to === 'dev') {
    // Forward from UI: dev tasks start. Rejection from QA / acceptance: dev tasks reopen, and a
    // failed test task reopens too so regression covers the fix.
    if (opt.kind === 'reject') { reopen(['frontend', 'backend']); nextTasks.forEach(t => { if (t.kind === 'test' && t.status !== 'pending') t.status = 'reopened' }) }
  }
  if (opt.to === 'qa') reopen(['test'])
  if (opt.to === 'acceptance') nextTasks.forEach(t => { if (t.kind === 'test') t.status = 'done' })
  // Publishing closes the requirement as a whole; every split task it still carries is closed with it.
  if (opt.to === 'done') nextTasks.forEach(t => { t.status = 'done' })
  const rejected = opt.kind === 'reject'
  return { req: { ...req, stage: opt.to, rejected, logs, updatedAt: entry.time }, tasks: nextTasks }
}

export function tasksReady(tasks: SplitTask[], stage: ReqStage): { ok: boolean; missing: string } {
  const kindsOf: Record<ReqStage, TaskKind[]> = { ui: ['ui'], dev: ['frontend', 'backend'], qa: ['test'] } as Record<ReqStage, TaskKind[]>
  const kinds = kindsOf[stage] || []
  const mandatory = tasks.filter(t => kinds.includes(t.kind))
  const open = mandatory.filter(t => t.status !== 'done')
  if (!mandatory.length) return { ok: true, missing: '' }
  // Report in the fixed kind order so the message does not depend on the task list order.
  const names = kinds.filter(k => open.some(t => t.kind === k)).map(k => TASK_KIND_LABEL[k])
  return open.length ? { ok: false, missing: names.join('、') + '任务尚未完成' } : { ok: true, missing: '' }
}

/** Editable after handoff: bump version and keep the previous document so downstream re-confirms. */
export function editAfterHandoff(req: Requirement, doc: RequirementDoc, by: string, time: string): Requirement {
  const changed = (Object.keys(doc) as (keyof RequirementDoc)[]).some(k => doc[k] !== req.doc[k])
  if (!changed) return req
  const version = (req.version || 1) + 1
  const previous = req.version || 1
  return { ...req, doc, version, updatedAt: time,
    revisions: [{ version: previous, time: req.updatedAt, by, summary: `交接后修改（v${previous} → v${version}）`, doc: req.doc }, ...req.revisions],
    logs: [{ time, role: 'product', actor: by, from: req.stage, to: req.stage, note: `需求内容更新为 v${version}，请下游重新确认` }, ...req.logs] }
}

/** Split suggestions from a requirement document (rule-based; the AI assistant refines it). */
export function suggestSplit(req: Requirement): SplitTask[] {
  const base = { reqId: req.id, owner: '', estimate: 8, start: '', end: req.due, dependsOn: [] as string[], acceptance: req.doc.acceptance.split('\n')[0] || '', status: 'pending' as TaskStatus, deliverables: [] as { label: string; url: string; version?: string }[] }
  const rows: SplitTask[] = []
  if (req.needsUi) rows.push({ ...base, id: 'ui', kind: 'ui', title: `${req.title} · UI 设计`, note: req.doc.pages, estimate: 16 })
  rows.push({ ...base, id: 'fe', kind: 'frontend', title: `${req.title} · 前端`, note: `按「页面及交互说明」实现：${req.doc.pages.slice(0, 200)}`, estimate: 16, dependsOn: req.needsUi ? ['ui'] : [] })
  rows.push({ ...base, id: 'be', kind: 'backend', title: `${req.title} · 后端`, note: `按「业务规则」实现接口与数据：${req.doc.rules.slice(0, 200)}`, estimate: 12 })
  rows.push({ ...base, id: 'qa', kind: 'test', title: `${req.title} · 测试`, note: `按验收条件设计用例并回归：${req.doc.acceptance.slice(0, 200)}`, estimate: 8, dependsOn: ['fe', 'be'] })
  return rows
}

export function nextCode(existing: { code: string }[], prefix = 'REQ'): string {
  const n = existing.reduce((m, r) => Math.max(m, parseInt(r.code.replace(/^\D+/, ''), 10) || 0), 0) + 1
  return `${prefix}-${String(n).padStart(3, '0')}`
}
