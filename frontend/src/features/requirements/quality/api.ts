import { workspaceRequest, type WorkspaceTransport } from '../../../api/workspaceClient'

type Row = Record<string, unknown>
type Project = { product: string; project: string }

function object(value: unknown): Row {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw Error('禅道记录格式异常')
  return value as Row
}
function records(value: unknown) {
  if (!Array.isArray(value)) throw Error('禅道列表格式异常')
  return value.map(object)
}
const text = (value: unknown) => typeof value === 'string' ? value.trim() : ''
const optionalId = (value: unknown) => /^[1-9]\d*$/.test(text(value)) ? text(value) : ''
function id(value: unknown) {
  const result = optionalId(value)
  if (!result) throw Error('缺少禅道编号')
  return result
}
function projectIds(row: Row): Project {
  return { product: id(row.product), project: id(row.project) }
}

export function readOptions(transport: WorkspaceTransport) {
  return workspaceRequest(transport, 'requirements-quality-options', {}, value =>
    records(object(value).projects).map(row => ({
      ...projectIds(row), name: text(row.name), product_name: text(row.product_name)
    })))
}

function decodeQuality(value: unknown) {
  const row = object(value)
  return {
    ...projectIds(row),
    test_tasks: records(row.test_tasks).map(t => ({
      id: id(t.id), name: text(t.name), status: text(t.status), owner: text(t.owner),
      begin: text(t.begin), end: text(t.end)
    })),
    runs: records(row.runs).map(r => ({
      id: id(r.id), case_id: id(r.case_id), test_task_id: id(r.test_task_id), version: optionalId(r.version),
      story_id: optionalId(r.story_id), title: text(r.title), result: text(r.result), last_run: text(r.last_run)
    })),
    bugs: records(row.bugs).map(b => ({
      id: id(b.id), title: text(b.title), status: text(b.status), owner: text(b.owner), severity: text(b.severity),
      story_id: optionalId(b.story_id), task_id: optionalId(b.task_id), case_id: optionalId(b.case_id),
      test_task_id: optionalId(b.test_task_id)
    })),
    warnings: Array.isArray(row.warnings) ? row.warnings.map(text).filter(Boolean) : []
  }
}
export type Quality = ReturnType<typeof decodeQuality>
export type Run = Quality['runs'][number]

export function readQuality(transport: WorkspaceTransport, scope: Project | { id: string }) {
  return workspaceRequest(transport, 'requirements-quality', scope, value => {
    const data = decodeQuality(value)
    if ('project' in scope && (scope.project !== data.project || scope.product !== data.product)) {
      throw Error('项目已变化')
    }
    return data
  })
}

export function readCase(transport: WorkspaceTransport, scope: Project, requirementId: string, run: Run) {
  return workspaceRequest(transport, 'requirements-quality-case', {
    product: scope.product, project: scope.project, id: requirementId, test_task_id: run.test_task_id,
    case_id: run.case_id, version: run.version, run_id: run.id
  }, value => {
    const row = object(value)
    if (id(row.id) !== run.case_id || id(row.version) !== run.version || id(row.run_id) !== run.id) {
      throw Error('测试执行或用例版本已变化')
    }
    return { title: text(row.title), precondition: text(row.precondition), result: text(row.result),
      steps: records(row.steps).map(s => ({ desc: text(s.desc), expect: text(s.expect) })) }
  })
}
