import { computed, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import type { EmployeeRole } from '../roles'
import type { PreviewDetail } from '../preview/store'
import { bucketOf, transitionsFor, type BugRecord, type Requirement, type RequirementDoc, type SplitTask, type TestCase, type TransitionOption } from './domain'
import { decodeSnapshot, listRequirements, writeRequirement } from './api'
import { decodeSync } from './sync'
import type { AssistSession } from './assist'

export interface RequirementSeed {
  role: EmployeeRole
  actor: string
  site?: string
  profiles: { id: string; name: string; parent_id: string; product_id?: string; zentao_id?: string }[]
}
export interface RequirementRuntime {
  focusAssistant?: boolean
  transport: WorkspaceTransport
  pickDirectory?: (initial: string) => Promise<string>
  openWork?: (requirementId: string, remoteId: string, chat: boolean) => Promise<void>
  select: (page: string, key: string) => void
  navigate: (page: string) => void
}

const listPage = { product: 'mine', dev: 'collaboration', ui: 'designs', qa: 'tests' }
const blank = () => ({ requirements: [] as Requirement[], tasks: [] as SplitTask[], cases: [] as TestCase[], bugs: [] as BugRecord[], today: '', sync: decodeSync() })

/** Bound role only. The preview never receives this store, a real snapshot or a request transport. */
export const useRequirementStore = defineStore('local-requirements', () => {
  const role = ref<EmployeeRole>('product')
  const actor = ref('')
  const profiles = shallowRef<RequirementSeed['profiles']>([])
  const snapshot = shallowRef(blank())
  const page = ref('home')
  const detail = ref<PreviewDetail | null>(null)
  const filters = ref<Record<string, string>>({})
  const drafts = ref<Record<string, Partial<Requirement>>>({})
  const assistDrafts = ref(new Map<string, AssistSession>())
  const loading = ref(false)
  const busy = ref(false)
  const failure = ref('')
  const notice = ref<{ text: string; error?: boolean } | null>(null)
  let runtime: RequirementRuntime | null = null
  let generation = 0
  let site = ''
  let pulling = false
  let nextRemoteRead = 0
  const sync = computed(() => snapshot.value.sync)
  let section = 'home'
  let assistantKey = ''
  function consumeAssistant(id: string) {
    if (!id || id !== assistantKey) return false
    assistantKey = ''
    return true
  }

  const requirements = computed(() => snapshot.value.requirements)
  const today = computed(() => snapshot.value.today)
  const requirement = computed(() => requirements.value.find(r => r.id === detail.value?.id) || null)
  const pool = computed(() => requirements.value.filter(r => !r.archived))
  const isMine = (r: Requirement) => !r.remoteSeed || (!!actor.value &&
    (r.owner === actor.value || !!r.remoteTasks?.some(t => t.owner === actor.value)))
  const mine = computed(() => pool.value.filter(isMine))
  const products = computed(() => profiles.value.filter(p => !p.parent_id &&
    (role.value !== 'dev' || pool.value.some(r => r.productId === p.id))).map(p => ({
    id: p.id, name: p.name, product_id: p.product_id, executions: profiles.value.filter(e => e.parent_id === p.id)
  })))
  const productName = (id: string) => products.value.find(p => p.id === id)?.name || '—'
  const projectName = (id: string) => profiles.value.find(p => p.id === id && p.parent_id)?.name || '—'
  const buckets = computed(() => {
    const out: Record<string, Requirement[]> = {}
    for (const r of mine.value) {
      const bucket = bucketOf(r, today.value)
      if (bucket) (out[bucket] ??= []).push(r)
    }
    return out
  })
  const recentLogs = computed(() => mine.value.flatMap(r => r.logs.map(l => ({ ...l, reqId: r.id, reqTitle: r.title })))
    .sort((a, b) => b.time.localeCompare(a.time)).slice(0, 8))
  const tasksOf = (id: string) => snapshot.value.tasks.filter(t => t.reqId === id)
  const casesOf = (id: string) => snapshot.value.cases.filter(c => c.reqId === id)
  const bugsOf = (id: string) => snapshot.value.bugs.filter(b => b.reqId === id)
  const optionsFor = (r: Requirement, employee: EmployeeRole) => r.archived ? [] : transitionsFor(r.stage, employee, { needsUi: r.needsUi })

  function open(next: string, target: PreviewDetail | null = null) {
    if (busy.value) return
    if (next === 'projects') { runtime?.navigate('profiles'); return }
    if (target && (target.kind === 'edit' || target.kind === 'split') && role.value !== 'product') return
    if (!target) section = next === 'tasks' ? 'collaboration' : next
    else if (section === 'home') section = listPage[role.value]
    page.value = target ? target.kind : section === 'collaboration' ? 'tasks' : section
    detail.value = target
    notice.value = null
    const key = !target ? '' : target.kind === 'requirement' ? target.id : target.kind + ':' + target.id
    runtime?.select(section, key)
  }
  function goBack() { open(section) }

  async function refresh() {
    if (!runtime || busy.value) return
    const request = ++generation
    loading.value = true
    failure.value = ''
    try {
      const result = await listRequirements(runtime.transport)
      if (generation === request) snapshot.value = result
    } catch (error) {
      if (generation === request) failure.value = (error as Error).message || '读取本机需求失败。'
    } finally {
      if (generation === request) loading.value = false
    }
  }
  function updateProfiles(rows: RequirementSeed['profiles']) { profiles.value = rows }
  function connect(seed: RequirementSeed, rt: RequirementRuntime, route: string, key: string) {
    if (runtime) disconnect()
    if (role.value !== seed.role || actor.value !== seed.actor || site !== (seed.site || '')) {
      site = seed.site || ''
      nextRemoteRead = 0
      snapshot.value = blank()
      drafts.value = {}
      assistDrafts.value.clear()
      filters.value = {}
    }
    runtime = rt
    assistantKey = rt.focusAssistant ? key : ''
    role.value = seed.role
    actor.value = seed.actor
    profiles.value = seed.profiles
    section = route
    page.value = section === 'collaboration' ? 'tasks' : section
    detail.value = null
    notice.value = null
    if (key) {
      const mode = key.startsWith('edit:') ? 'edit' : key.startsWith('split:') ? 'split' : 'requirement'
      if (mode === 'requirement' || role.value === 'product') {
        detail.value = { kind: mode, id: mode === 'requirement' ? key : key.slice(mode.length + 1) }
        page.value = mode
      }
    }
    return refresh()
  }
  function disconnect() { generation++; runtime = null; pulling = false; busy.value = loading.value = false }

  const pickDirectory = async () => {
    if (!runtime?.pickDirectory) throw Error('请手动填写已挂载目录的绝对路径。')
    return runtime.pickDirectory(sync.value.directory)
  }

  const qualityTransport: WorkspaceTransport = async (action, body) => {
    if (!runtime || role.value === 'ui' || !action.startsWith('requirements-quality')) throw Error('无法读取禅道测试数据。')
    return runtime.transport(action, body)
  }
  const assistTransport: WorkspaceTransport = async (action, body) => {
    if (!runtime || !['requirements-assist-plan', 'requirements-assist-run', 'requirements-workflow-save',
        'requirements-preflight', 'requirements-preflight-ai', 'requirements-preflight-quality',
        'requirements-experience-list', 'requirements-experience-save', 'requirements-experience-archive'].includes(action) ||
        !requirement.value || body?.id !== requirement.value.id) throw Error('需求已切换，请刷新。')
    return runtime.transport(action, body)
  }

  async function openWork(requirementId: string, remoteId: string, chat: boolean) {
    if (!runtime?.openWork || role.value !== 'dev' || requirement.value?.id !== requirementId) {
      throw Error('暂时无法打开关联任务，请刷新工作台后重试。')
    }
    await runtime.openWork(requirementId, remoteId, chat)
  }

  // Poll only a visible list. A late response must not swap out a form, a preview or a newer write.
  async function backgroundSync(force = false) {
    if (!runtime || loading.value || busy.value || pulling || detail.value || failure.value) return
    const remote = force || Date.now() >= nextRemoteRead
    if (!remote && !sync.value.enabled) return
    const request = generation
    const active = runtime
    pulling = true
    try {
      const result = decodeSnapshot(await active.transport(remote ? 'requirements-sync' : 'requirements-team-refresh', { background: true }))
      if (request === generation && !detail.value) {
        snapshot.value = result
        if (remote) nextRemoteRead = Date.now() + 180000
      }
    } catch (error) {
      if (request === generation && !detail.value) notice.value = { error: true, text: (error as Error).message || '同步失败，已保留原数据。' }
    } finally {
      if (active === runtime) pulling = false
    }
  }

  async function syncAction(action: string, body: Record<string, unknown> = {}) {
    if (!runtime || busy.value || loading.value) throw Error('操作进行中，请稍后重试。')
    const request = ++generation
    const active = runtime
    const req = requirement.value
    busy.value = true
    notice.value = null
    try {
      const result = await active.transport('requirements-' + action,
        { ...body, id: req?.id || '', expected_updated_at: req?.updatedAt || '' })
      if (request !== generation) return
      if (action !== 'publish-preview') {
        snapshot.value = decodeSnapshot(result)
        if (action === 'sync') nextRemoteRead = Date.now() + 180000
      }
      return result
    } catch (error) {
      // A timeout can happen after the server has reserved a task. Recover the actual state without another POST to ZenTao.
      if (action === 'publish-confirm' && request === generation) {
        try {
          const state = await listRequirements(active.transport)
          if (request === generation) snapshot.value = state
        } catch { /* keep the confirmed preview error */ }
      }
      throw error
    } finally {
      if (request === generation) busy.value = false
    }
  }

  async function write(action: Parameters<typeof writeRequirement>[1], req: Requirement | null, body: Record<string, unknown>) {
    if (!runtime || busy.value || loading.value) return null
    const request = ++generation
    busy.value = true
    notice.value = null
    try {
      const result = await writeRequirement(runtime.transport, action, req, body)
      if (generation !== request) return null
      const { saved } = result
      const other = (item: { reqId: string }) => item.reqId !== saved.id
      const old = snapshot.value
      snapshot.value = {
        ...old, requirements: [saved, ...old.requirements.filter(r => r.id !== saved.id)],
        tasks: [...old.tasks.filter(other), ...result.tasks], cases: [...old.cases.filter(other), ...result.cases],
        bugs: [...old.bugs.filter(other), ...result.bugs]
      }
      return saved
    } catch (error) {
      if (generation === request) notice.value = { error: true, text: (error as Error).message || '保存失败，请重试。' }
      return null
    } finally {
      if (generation === request) busy.value = false
    }
  }
  function form(r: Partial<Requirement>, doc: RequirementDoc) {
    return { title: r.title, owner: r.owner, source: r.source, priority: r.priority, due: r.due,
      product_id: r.productId, project_id: r.projectId, needs_ui: r.needsUi, doc }
  }
  async function save(current: Requirement | null, doc: RequirementDoc, basics: Partial<Requirement>) {
    const saved = await write('save', current, form(basics, doc))
    if (saved) {
      delete drafts.value[current?.id || 'new']
      detail.value = { kind: 'edit', id: saved.id }
    }
    return saved
  }
  async function duplicate(req: Requirement) {
    const saved = await write('save', null, form({ ...req, title: req.title + '（副本）' }, req.doc))
    if (saved) notice.value = { text: '已复制为 ' + saved.code }
    return !!saved
  }
  async function archive(req: Requirement, archived: boolean) {
    if (archived && !confirm('归档「' + (req.title || req.code) + '」？可在我的需求中勾选「含已归档」恢复。')) return false
    const saved = await write('archive', req, { archived })
    if (saved) notice.value = { text: archived ? '需求已归档。' : '需求已恢复。' }
    return !!saved
  }
  async function setReceipt(accepted: boolean) {
    const req = requirement.value
    if (!runtime || busy.value || loading.value || !sync.value.enabled || !sync.value.online ||
        detail.value?.kind !== 'requirement' || !req?.teamRevision || req.archived ||
        req.receipt?.role !== role.value || req.receipt.mine !== (accepted ? 'pending' : 'accepted')) return false
    const action = accepted ? '确认接手' : '撤销接手'
    if (!window.confirm(action + '「' + (req.title || req.code) + '」的本轮交接？\n仅更新团队目录中的回执，不推进需求，也不写入禅道。')) return false
    const saved = await write('receipt', req, { role: role.value, accepted, confirm: true })
    if (!saved) return false
    // A receipt does not change the assistant's inputs. Keep an up-to-date draft usable.
    const session = assistDrafts.value.get(req.id)
    if (session?.revision === req.updatedAt) session.revision = saved.updatedAt
    notice.value = { text: '已' + action + '。' }
    return true
  }
  async function act(opt: TransitionOption, note = '', deliverable = '', brief = '') {
    if (!requirement.value) return false
    const saved = await write('transition', requirement.value, { to: opt.to, note, deliverable,
      ...(brief ? { brief, confirm_brief: true } : {}) })
    if (saved) assistDrafts.value.delete(saved.id)
    if (saved) notice.value = { text: '已' + opt.action + '。' }
    return !!saved
  }
  async function applySplit(req: Requirement, tasks: SplitTask[]) {
    return !!await write('split', req, { tasks: tasks.map(({ dependsOn, ...t }) => ({ ...t, depends_on: dependsOn })) })
  }
  async function child(id: string, action: 'task' | 'case' | 'bug', body: Record<string, unknown>) {
    const req = requirements.value.find(r => r.id === id)
    return !!req && !!await write(action, req, body)
  }
  const setTaskStatus = (task: SplitTask, status: SplitTask['status'], deliverable = '', version = '') =>
    child(task.reqId, 'task', { task_id: task.id, status, deliverable, version })
  const commitCase = (c: TestCase) => child(c.reqId, 'case', {
    title: c.title, steps: c.steps, precondition: c.precondition, expected: c.expected, actual: c.actual,
    status: c.status, case_id: c.id, task_id: c.taskId
  })
  async function importCase(body: Record<string, unknown>) {
    if (!requirement.value || role.value !== 'qa' || requirement.value.stage !== 'qa') return false
    const saved = await write('case-import', requirement.value, body)
    if (saved) notice.value = { text: '已加入「测试验收」，请在本轮重新执行。' }
    return !!saved
  }
  const addBug = (reqId: string, taskId: string, title: string, severity: BugRecord['severity'], steps = '', caseId = '') =>
    child(reqId, 'bug', { op: 'add', task_id: taskId, title, severity, steps, case_id: caseId })
  const resolveBug = (b: BugRecord) => child(b.reqId, 'bug', { op: 'resolve', bug_id: b.id })
  const regressBug = (b: BugRecord, pass: boolean) => child(b.reqId, 'bug', { op: pass ? 'pass' : 'fail', bug_id: b.id })
  return {
    live: true as const, sync, syncAction, pickDirectory, backgroundSync, role, actor, page, detail, filters, drafts, loading, busy, failure, notice,
    today, requirements, requirement, mine, pool, isMine, buckets, recentLogs, products, productName, projectName,
    tasks: computed(() => snapshot.value.tasks), bugs: computed(() => snapshot.value.bugs),
    tasksOf, casesOf, bugsOf, optionsFor, updateProfiles, connect, disconnect, refresh, open, goBack, save, duplicate,
    archive, setReceipt, act, applySplit, setTaskStatus, commitCase, importCase, addBug, resolveBug, regressBug, qualityTransport, openWork,
    assistTransport, assistDrafts, consumeAssistant
  }
})
