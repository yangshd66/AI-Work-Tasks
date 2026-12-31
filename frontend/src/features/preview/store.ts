import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import type { EmployeeRole } from '../roles'
import { ROLE_META } from '../roles'
import { applyTransition, bucketOf, editAfterHandoff, nextCode, suggestSplit, transitionsFor, type BugRecord, type Requirement, type RequirementDoc, type SplitTask, type TestCase, type TransitionOption } from '../requirements/domain'
import { DEMO_PEOPLE, DEMO_PRODUCTS, demoBugs, demoCases, demoRequirements, demoTasks } from './demo'

/** Role preview: the bound role stays what it is; this store holds a *previewed* employee role,
 * a page inside it, and one demo dataset shared by every preview role. Every write goes to the
* demo copies in memory only. `pending` keeps the page / filters / draft the user had before
* entering so exiting restores them untouched. */
export type PreviewPage = 'home' | 'mine' | 'pool' | 'projects' | 'designs' | 'tasks' | 'bugs' | 'tests' | 'sessions' | 'requirement' | 'edit' | 'split'
export type PreviewDetail = { kind: 'requirement'; id: string; tab?: string } | { kind: 'edit'; id: string } | { kind: 'split'; id: string } | { kind: 'design'; id: string } | { kind: 'test'; id: string } | { kind: 'task'; id: string } | { kind: 'bug'; id: string }

export interface PreviewPending { page: string; key: string; scroll: number }

export const usePreviewStore = defineStore('preview', () => {
  const active = ref(false)
  const role = ref<EmployeeRole>('product')
  const page = ref<PreviewPage>('home')
  const detail = ref<PreviewDetail | null>(null)
  const pending = ref<PreviewPending | null>(null)
  const requirements = ref<Requirement[]>([])
  const tasks = ref<SplitTask[]>([])
  const cases = ref<TestCase[]>([])
  const bugs = ref<BugRecord[]>([])
  const filters = ref<Record<string, string>>({})
  const drafts = ref<Record<string, Partial<Requirement> & { doc?: RequirementDoc }>>({})
  const ai = ref<{ running: boolean; kind: string; text: string; error: string }>({ running: false, kind: '', text: '', error: '' })
  const notice = ref<{ text: string; error?: boolean } | null>(null)

  function seed() {
    requirements.value = demoRequirements()
    tasks.value = demoTasks()
    cases.value = demoCases()
    bugs.value = demoBugs()
  }
  function enter(next: EmployeeRole, keep?: PreviewPending) {
    if (!active.value) { seed(); pending.value = keep || null; filters.value = {}; drafts.value = {} }
    active.value = true
    role.value = next
    page.value = 'home'
    detail.value = null
  }
  function switchTo(next: EmployeeRole) {
    if (!active.value) return enter(next)
    role.value = next
    page.value = 'home'
    detail.value = null
    notice.value = null
  }
  function exit(): PreviewPending | null {
    const back = pending.value
    active.value = false
    detail.value = null
    filters.value = {}
    drafts.value = {}
    ai.value = { running: false, kind: '', text: '', error: '' }
    notice.value = null
    return back
  }
  function reset() { seed(); drafts.value = {}; filters.value = {}; detail.value = null; notice.value = { text: '演示数据已重置。' } }
  function open(next: PreviewPage | string, d: PreviewDetail | null = null) { page.value = next as PreviewPage; detail.value = d; notice.value = null }
  function goBack() { detail.value = null; page.value = pageFromRole(role.value) }
  function pageFromRole(r: EmployeeRole): PreviewPage { return r === 'product' ? 'mine' : r === 'ui' ? 'designs' : r === 'qa' ? 'tests' : 'tasks' }

  const meta = computed(() => ROLE_META[role.value])
  const today = '2026-12-30'
  const requirement = computed(() => requirements.value.find(r => r.id === (detail.value as { id?: string } | null)?.id) || null)
  const products = computed(() => DEMO_PRODUCTS)
  const productName = (id: string) => DEMO_PRODUCTS.find(p => p.id === id)?.name || '—'
  const projectName = (pid: string) => { for (const p of DEMO_PRODUCTS) { const e = p.executions.find(x => x.id === pid); if (e) return e.name } return '—' }

  const mine = computed(() => requirements.value.filter(r => !r.archived))
  const pool = computed(() => requirements.value.filter(r => !r.archived))
  const buckets = computed(() => {
    const out: Record<string, Requirement[]> = { incomplete: [], review: [], handoff: [], rejected: [], acceptance: [], due: [] }
    for (const r of requirements.value) { const b = bucketOf(r, today); if (b) (out[b] || []).push(r) }
    return out
  })
  const recentLogs = computed(() => requirements.value.flatMap(r => r.logs.map(l => ({ ...l, reqId: r.id, reqTitle: r.title }))).sort((a, b) => b.time.localeCompare(a.time)).slice(0, 8))
  const designTasks = computed(() => tasks.value.filter(t => t.kind === 'ui'))
  const testTasks = computed(() => tasks.value.filter(t => t.kind === 'test'))
  const devTasks = computed(() => tasks.value.filter(t => t.kind === 'frontend' || t.kind === 'backend'))
  const tasksOf = (reqId: string) => tasks.value.filter(t => t.reqId === reqId)
  const casesOf = (reqId: string) => cases.value.filter(c => c.reqId === reqId)
  const bugsOf = (reqId: string) => bugs.value.filter(b => b.reqId === reqId)

  function optionsFor(req: Requirement, r: EmployeeRole) { return transitionsFor(req.stage, r, { needsUi: req.needsUi }) }

  function act(opt: TransitionOption, note = '', deliverable = '') {
    const req = requirement.value
    if (!req) return false
    if (opt.needsNote && !note.trim()) { notice.value = { text: '请填写退回原因或待补充内容。', error: true }; return false }
    const actor = DEMO_PEOPLE[role.value]
    const { req: next, tasks: ts } = applyTransition(req, tasks.value, opt, { role: role.value, actor, time: new Date().toISOString().slice(0, 19), note, deliverable })
    requirements.value = requirements.value.map(x => x.id === next.id ? next : x)
    tasks.value = ts
    notice.value = { text: `已${opt.action}。` }
    return true
  }

  function saveDraft(req: Requirement) {
    const idx = requirements.value.findIndex(r => r.id === req.id)
    if (idx >= 0) requirements.value = requirements.value.map(r => r.id === req.id ? req : r)
    else requirements.value = [req, ...requirements.value]
  }
  function create(): Requirement {
    const req: Requirement = {
      id: 'r' + Math.random().toString(36).slice(2, 8), code: nextCode(requirements.value), title: '', productId: 'gridview', projectId: 'v16', source: '客户反馈',
      priority: 3, owner: DEMO_PEOPLE.product, due: '', needsUi: true, stage: 'draft', version: 1, createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(),
      doc: { background: '', goal: '', scenarios: '', features: '', pages: '', rules: '', exceptions: '', acceptance: '', attachments: '' },
      logs: [{ time: new Date().toISOString().slice(0, 19), role: 'product', actor: DEMO_PEOPLE.product, from: 'draft', to: 'draft', note: '创建需求草稿' }], revisions: []
    }
    requirements.value = [req, ...requirements.value]
    return req
  }
  function duplicate(req: Requirement) {
    const now = new Date().toISOString().slice(0, 19)
    const copy: Requirement = { ...req, id: 'r' + Math.random().toString(36).slice(2, 8), code: nextCode(requirements.value), title: req.title + '（副本）',
      stage: 'draft', rejected: false, archived: false, version: 1, revisions: [], createdAt: now, updatedAt: now, doc: { ...req.doc },
      logs: [{ time: now, role: 'product', actor: DEMO_PEOPLE.product, from: 'draft', to: 'draft', note: '复制自 ' + req.code }] }
    requirements.value = [copy, ...requirements.value]
    notice.value = { text: `已复制为 ${copy.code}。` }
  }
  function archive(req: Requirement, value: boolean) {
    requirements.value = requirements.value.map(r => r.id === req.id ? { ...r, archived: value, logs: [{ time: new Date().toISOString().slice(0, 19), role: 'product', actor: DEMO_PEOPLE.product, from: r.stage, to: r.stage, note: value ? '归档' : '恢复' }, ...r.logs] } : r)
  }
  /** Save the edited document. After handoff the previous version is kept and the version bumped. */
  function save(req: Requirement, doc: RequirementDoc, basics: Partial<Requirement>) {
    const merged: Requirement = { ...req, ...basics, doc }
    const after = req.version >= 1 && ['ui', 'dev', 'qa', 'acceptance', 'release', 'done'].includes(req.stage) && (Object.keys(doc) as (keyof RequirementDoc)[]).some(k => doc[k] !== req.doc[k])
    const next = after ? editAfterHandoff({ ...merged, doc: req.doc }, doc, DEMO_PEOPLE.product, new Date().toISOString().slice(0, 19)) : { ...merged, updatedAt: new Date().toISOString().slice(0, 19) }
    saveDraft(next)
    delete drafts.value[req.id]
    notice.value = { text: after ? `已保存为 v${next.version}，下游需要重新确认。` : '已保存。' }
  }
  function setSplit(reqId: string, rows: SplitTask[]) { tasks.value = [...tasks.value.filter(t => t.reqId !== reqId), ...rows] }
  function applySplit(req: Requirement, rows: SplitTask[]) {
    const kept = rows.filter(r => r.kind !== 'ui' || req.needsUi)
    setSplit(req.id, kept.map(t => ({ ...t, status: 'pending' })))
    requirements.value = requirements.value.map(r => r.id === req.id ? { ...r, logs: [{ time: new Date().toISOString().slice(0, 19), role: 'product', actor: DEMO_PEOPLE.product, from: r.stage, to: r.stage, note: `拆分为 ${kept.length} 个任务` }, ...r.logs] } : r)
  }
  function setTaskStatus(task: SplitTask, status: SplitTask['status'], deliverable?: string) {
    tasks.value = tasks.value.map(t => t.id === task.id ? { ...t, status, deliverables: deliverable ? [...t.deliverables, { label: deliverable.startsWith('http') ? '交付链接' : '交付说明', url: deliverable.startsWith('http') ? deliverable : '', version: '' }] : t.deliverables } : t)
    const req = requirements.value.find(r => r.id === task.reqId)
    if (req) requirements.value = requirements.value.map(r => r.id === req.id ? { ...r, logs: [{ time: new Date().toISOString().slice(0, 19), role: role.value, actor: DEMO_PEOPLE[role.value], from: r.stage, to: r.stage, note: `${task.title} → ${status === 'done' ? '完成' : status === 'rejected' ? '退回' : '开始'}` }, ...r.logs] } : r)
  }
  function addBug(reqId: string, taskId: string, title: string, severity: 1 | 2 | 3 | 4) {
    bugs.value = [{ id: 'B-' + (500 + bugs.value.length + 1), reqId, taskId, title, severity, status: 'active', steps: '', regression: 'pending' }, ...bugs.value]
  }
  /** Developer marks a Bug fixed. The reopened dev tasks of that requirement count as done for this
   * round (the fix *is* the work), so the developer only has to press 完成并提测 to send it back
   * to QA. The Bug itself stays "resolved" until QA confirms it by regression. */
  function resolveBug(bug: BugRecord) {
    bugs.value = bugs.value.map(b => b.id === bug.id ? { ...b, status: 'resolved', regression: 'pending' } : b)
    const fixed = tasks.value.filter(t => t.reqId === bug.reqId && (t.kind === 'frontend' || t.kind === 'backend') && t.status === 'reopened')
    if (fixed.length) fixed.forEach(t => setTaskStatus(t, 'done', `修复 ${bug.id}`))
    const req = requirements.value.find(r => r.id === bug.reqId)
    if (req) requirements.value = requirements.value.map(r => r.id === req.id ? { ...r, logs: [{ time: new Date().toISOString().slice(0, 19), role: 'dev', actor: DEMO_PEOPLE.dev, from: r.stage, to: r.stage, note: `修复 ${bug.id} ${bug.title}` }, ...r.logs] } : r)
  }
  function regressBug(bug: BugRecord, pass: boolean) { bugs.value = bugs.value.map(b => b.id === bug.id ? { ...b, status: pass ? 'closed' : 'active', regression: pass ? 'pass' : 'fail' } : b) }
  function setCase(c: TestCase, patch: Partial<TestCase>) { cases.value = cases.value.map(x => x.id === c.id ? { ...x, ...patch } : x) }
  function addCase(reqId: string, taskId: string) { cases.value = [{ id: 'c' + (cases.value.length + 1), reqId, taskId, title: '', precondition: '', steps: '', expected: '', status: 'pending', actual: '' }, ...cases.value] }

  /** Simulated AI: produces a structured draft from the requirement context without calling any
   * agent or spending quota. Deterministic so the demo is reproducible. */
  function runAi(kind: string, req: Requirement) {
    ai.value = { running: true, kind, text: '', error: '' }
    const title = req.title || '（未命名需求）'
    const texts: Record<string, string> = {
      organize: `## 需求背景\n${req.doc.background || `当前「${title}」相关操作分散，用户需要多次跳转才能完成，效率低且容易遗漏。`}\n\n## 业务目标\n${req.doc.goal || `让用户在一次操作内完成「${title}」，关键路径耗时降低 50%。`}\n\n## 用户场景\n${req.doc.scenarios || `1. 用户进入相关页面，使用「${title}」完成目标。\n2. 结果可在列表 / 详情中查看。`}\n\n## 功能说明\n${req.doc.features || `- 提供「${title}」所需的基础能力。\n- 与现有筛选 / 权限保持一致。`}\n\n## 页面及交互说明\n${req.doc.pages || `- 在现有页面增加入口，不新增独立页面。\n- 处理中有 loading，完成后给出提示。`}\n\n## 业务规则\n${req.doc.rules || `- 沿用现有权限校验。\n- 参数非法时回退为默认值。`}\n\n## 异常场景\n${req.doc.exceptions || `- 接口失败：展示失败原因并提供重试。\n- 无数据：展示空态。`}`,
      scenarios: `1. 新用户第一次使用「${title}」：需要引导提示。\n2. 运维在高峰期使用：需要更快的响应与并发保护。\n3. 管理员配置后生效：需要生效时间说明。\n4. 数据量级较大（10 万条）时：需要分页或虚拟滚动。\n5. 权限不足的用户：需要明确的拒绝提示。`,
      missing: `检查「${title}」后发现以下可能遗漏：\n\n1. **权限**：未说明哪些角色可以使用。\n2. **数据范围**：未说明跨产品 / 跨项目时的可见性。\n3. **兼容性**：未说明对旧数据的影响。\n4. **埋点**：未定义成功率的统计口径。\n5. **回滚方案**：未说明上线失败时如何回退。`,
      acceptance: (req.doc.features || req.doc.pages || `实现「${title}」`).split('\n').filter(Boolean).slice(0, 4).map((l, i) => `${i + 1}. ${l.replace(/^[-*\d.\s]+/, '')}：按说明实现并通过功能验证`).join('\n') + `\n5. 异常场景（接口失败 / 无数据）有明确提示\n6. 权限不足时被正确拒绝\n7. 不影响现有功能的回归测试通过`,
      prompt: `请为「${title}」设计界面。\n\n**背景**：${req.doc.background || '提升操作效率'}\n**用户**：内部运维 / 业务人员\n**页面**：${req.doc.pages || '在现有列表页增加筛选项 / 入口'}\n\n**要求**：\n- 沿用现有设计系统的颜色、字号与间距\n- 状态覆盖：默认 / 悬停 / 加载 / 空数据 / 错误\n- 给出桌面端（1440px）与窄屏（1024px）两套布局\n- 输出 Figma 链接与组件清单`,
      split: `建议拆分为 ${req.needsUi ? 4 : 3} 个任务：\n\n| 类型 | 任务 | 预估 |\n|---|---|---|\n${req.needsUi ? `| UI 设计 | ${title} · 界面与交互稿 | 16h |\n` : ''}| 前端 | ${title} · 页面与交互 | 16h |\n| 后端 | ${title} · 接口与数据 | 12h |\n| 测试 | ${title} · 用例与回归 | 8h |\n\n纯后端需求已跳过 UI 设计；前端与后端可并行，测试依赖两者完成。`,
      cases: `1. 正常路径：按「功能说明」操作，结果符合预期。\n2. 边界：数据为空 / 只有 1 条 / 超过 1000 条。\n3. 异常：接口超时、返回错误码、网络断开。\n4. 权限：无权限用户被拒绝。\n5. 兼容：Chrome 100 / Safari 15。\n6. 回归：相邻功能不受影响。`,
      progress: `「${title}」当前处于「${req.stage}」阶段，共 ${tasksOf(req.id).length} 个任务，已完成 ${tasksOf(req.id).filter(t => t.status === 'done').length} 个；有 ${bugsOf(req.id).filter(b => b.status === 'active').length} 个未解决 Bug。${req.version > 1 ? `需求在交接后更新到 v${req.version}，请下游确认。` : ''}`
    }
    const text = texts[kind] || ''
    setTimeout(() => { ai.value = { running: false, kind, text, error: '' } }, 450)
  }
  function discardAi() { ai.value = { running: false, kind: '', text: '', error: '' } }

  return {
    live: false as const, busy: false, actor: computed(() => DEMO_PEOPLE[role.value]),
    active, role, page, detail, pending, requirements, tasks, cases, bugs, filters, drafts, ai, notice,
    meta, today, requirement, products, productName, projectName, mine, pool, buckets, recentLogs, designTasks, testTasks, devTasks,
    enter, switchTo, exit, reset, open, goBack, pageFromRole, tasksOf, casesOf, bugsOf, optionsFor, act,
    saveDraft, create, duplicate, archive, save, setSplit, applySplit, setTaskStatus, addBug, resolveBug, regressBug, setCase, addCase,
    runAi, discardAi
  }
})

export type PreviewStore = ReturnType<typeof usePreviewStore>
