import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import { DOC_SECTIONS, REQ_STAGES, type HandoffReceipt, type Requirement, type RequirementDoc, type SplitTask, type TestCase, type BugRecord } from './domain'
import { EMPLOYEE_ROLES } from '../roles'

import { decodeSync } from './sync'

type Row = Record<string, unknown>
function object(value: unknown): Row {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('需求记录格式有误。')
  return value as Row
}
function rows(value: unknown) {
  if (!Array.isArray(value)) throw new Error('需求列表格式有误。')
  return value.map(object)
}
const text = (value: unknown) => typeof value === 'string' ? value : ''
function receipt(value: unknown): HandoffReceipt | undefined {
  if (value == null) return undefined
  const row = object(value)
  const role = EMPLOYEE_ROLES.find(r => r === row.role)
  const { status, total, accepted, mine } = row
  if (!role || (status !== 'pending' && status !== 'partial' && status !== 'accepted' && status !== 'unassigned') ||
      (mine !== '' && mine !== 'pending' && mine !== 'accepted') ||
      typeof total !== 'number' || !Number.isSafeInteger(total) || typeof accepted !== 'number' ||
      !Number.isSafeInteger(accepted) || accepted < 0 || accepted > total) {
    throw Error('交接回执格式有误，请同步团队目录。')
  }
  return { role, status, total, accepted, mine, origin: text(row.origin), sender: text(row.sender),
    sentAt: text(row.sent_at), acceptedAt: text(row.accepted_at) }
}

function requirement(value: unknown): Requirement {
  const row = object(value)
  const stage = REQ_STAGES.find(s => s.key === row.stage)?.key
  const id = text(row.id)
  if (!id || !stage || !text(row.updated_at)) throw new Error('需求编号、阶段或更新时间缺失，请检查本机数据。')
  const doc = object(row.doc ?? {})
  const h = row.handoff ? object(row.handoff) : null
  return {
    receipt: text(row.team_revision) ? receipt(row.receipt) : undefined,
    handoff: h ? {
      canWork: h.can_work !== false, devCount: Number(h.dev_count) || 0, devDone: Number(h.dev_done) || 0,
      activeBugs: Number(h.active_bugs) || 0, round: Number(h.test_round) || 0,
      submission: text(h.submission), submittedBy: text(h.submitted_by), submittedAt: text(h.submitted_at),
      design: rows(h.design ?? []).map(d => ({ label: text(d.label), url: text(d.url), version: text(d.version), time: text(d.time) }))
    } : undefined,
    id, stage, title: text(row.title), code: text(row.code), source: text(row.source), owner: text(row.owner),
    teamRevision: text(row.team_revision), storyId: text(row.story_id), storyStatus: text(row.story_status),
    remoteSeed: row.remote_seed === true,
    remoteProductId: text(row.remote_product_id), remoteProjectId: text(row.remote_project_id),
    remoteProductName: text(row.remote_product_name), remoteProjectName: text(row.remote_project_name),
    remoteTasks: rows(row.remote_tasks ?? []).map(t => ({ id: text(t.id), title: text(t.title), status: text(t.status), owner: text(t.owner) })),
    productId: text(row.product_id), projectId: text(row.project_id), due: text(row.due),
    needsUi: row.needs_ui !== false, archived: !!row.archived, rejected: !!row.rejected,
    priority: row.priority === 1 || row.priority === 2 || row.priority === 4 ? row.priority : 3,
    version: Number(row.version) || 1, createdAt: text(row.created_at), updatedAt: text(row.updated_at),
    doc: Object.fromEntries(DOC_SECTIONS.map(({ key }) => [key, text(doc[key])])) as unknown as RequirementDoc,
    logs: rows(row.logs ?? []) as unknown as Requirement['logs'],
    revisions: rows(row.revisions ?? []) as unknown as Requirement['revisions']
  }
}
function children(data: Row) {
  const tasks = rows(data.tasks).map(row => ({
    ...row, waiting: Number(row.waiting) || 0, canWork: row.can_work !== false, remoteId: text(row.remote_id), remoteStatus: text(row.remote_status), publishId: text(row.publish_id),
    reqId: text(row.req_id), dependsOn: Array.isArray(row.depends_on) ? row.depends_on : [],
    deliverables: rows(row.deliverables ?? [])
  })) as unknown as SplitTask[]
  const child = (row: Row) => ({ ...row, reqId: text(row.req_id), taskId: text(row.task_id) })
  const cases = rows(data.cases).map(c => ({
    ...child(c), remoteCaseId: text(c.remote_case_id), remoteCaseVersion: text(c.remote_case_version),
    remoteTestTaskId: text(c.remote_test_task_id), remoteRunId: text(c.remote_run_id),
    results: rows(c.results ?? []).map(r => ({ round: Number(r.round), actual: text(r.actual), status: text(r.status),
      actor: text(r.actor), time: text(r.time) }))
  })) as unknown as TestCase[]
  const bugs = rows(data.bugs).map(b => ({ ...child(b), caseId: text(b.case_id) })) as unknown as BugRecord[]
  if ([...tasks, ...cases, ...bugs].some(item => !item.reqId || !text(item.id))) throw new Error('需求关联记录缺少编号。')
  return { tasks, cases, bugs }
}
type WriteAction = 'save' | 'transition' | 'split' | 'archive' | 'task' | 'case' | 'bug' | 'case-import' | 'receipt'

export function decodeSnapshot(value: unknown) {
  const data = object(value)
  return { requirements: rows(data.requirements).map(requirement), today: text(data.today), ...children(data), sync: decodeSync(data.sync) }
}

export function listRequirements(transport: WorkspaceTransport) {
  return workspaceRequest(transport, 'requirements-list', { archived: true }, decodeSnapshot)
}

export function writeRequirement(transport: WorkspaceTransport, action: WriteAction, current: Requirement | null, body: Row) {
  return workspaceRequest(transport, 'requirements-' + action, {
    ...body, id: current?.id || '', expected_updated_at: current?.updatedAt || ''
  }, value => {
    const data = object(value)
    const saved = requirement(data.requirement)
    const detail = children(data)
    if ((current && current.id !== saved.id) ||
        [...detail.tasks, ...detail.cases, ...detail.bugs].some(item => item.reqId !== saved.id)) {
      throw new Error('返回的记录与当前需求不一致，请刷新后核对。')
    }
    if (action === 'receipt' && (saved.stage !== current?.stage || !saved.receipt ||
        saved.receipt.sentAt !== current.receipt?.sentAt || saved.receipt.mine !== (body.accepted ? 'accepted' : 'pending'))) {
      throw Error('本轮接手状态未核实，请刷新回执后核对。')
    }
    return { saved, ...detail }
  })
}
