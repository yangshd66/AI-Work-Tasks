import { afterEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { JSDOM } from 'jsdom'

/* 8.0 角色预览 · 端到端：真实的 legacy shell（workspace.js）+ 真实构建的 Vue bundle（aiw-frontend.js）
 * 一起在 jsdom 里运行。fetch 被替换为固定的后端应答（不离开进程）。验证任务书里的完整演示链：
 * 研发绑定 → 预览产品经理 → 新建需求 → 保存 → 拆分 → 产品 / UI / 研发 / 测试各角色流转 → 退出恢复原页面。 */

const web = new URL('../../../ai_work_tasks/web/', import.meta.url)
const workspaceHtml = readFileSync(new URL('workspace.html', web), 'utf8')
const scopeSrc = readFileSync(new URL('task-scope.js', web), 'utf8')
const projectsSrc = readFileSync(new URL('workspace-projects.js', web), 'utf8')
const shellSrc = readFileSync(new URL('workspace.js', web), 'utf8')
const bundleSrc = readFileSync(new URL('aiw-frontend.js', web), 'utf8')

const TODAY = '2026-12-30'
const snapshot = (extra: Record<string, unknown> = {}) => ({
  app: 'tasks', role: 'dev', token: 't', today: TODAY, week: '2026-12-28', setup: { ready: true },
  connections: { zentao_ready: true, gitlab_ready: true, tool_order: [] }, tasks: [], profiles: {}, runs: [],
  usage: { today: 0, week: 0, month: 0 }, defaults: {}, directory: '/tmp/aiw', accounts: { accounts: [], active: {} },
  agents_brief: { updates: 0 }, app_update: { enabled: false }, ...extra
})

type Win = Window & { AIWFrontend?: Record<string, unknown>; __t: { confirms: number; answer: boolean }; Event: typeof Event; eval: (code: string) => unknown }
const doms: JSDOM[] = []
const saved = new Map<string, PropertyDescriptor | undefined>()
afterEach(() => {
  for (const [k, d] of saved) { if (d) Object.defineProperty(globalThis, k, d); else delete (globalThis as Record<string, unknown>)[k] }
  saved.clear()
  doms.forEach(d => d.window.close()); doms.length = 0
})
function borrow(key: string, value: unknown) {
  saved.set(key, Object.getOwnPropertyDescriptor(globalThis, key))
  Object.defineProperty(globalThis, key, { value, configurable: true, writable: true })
}
const settle = (ms = 40) => new Promise(r => setTimeout(r, ms))
const $ = (doc: Document, sel: string) => doc.querySelector(sel) as HTMLElement | null
const $$ = (doc: Document, sel: string) => [...doc.querySelectorAll(sel)] as HTMLElement[]
const click = (el: Element | null | undefined) => { if (!el) throw new Error('missing element'); el.dispatchEvent(new window.Event('click', { bubbles: true })) }
const byText = (doc: Document, sel: string, text: string) => $$(doc, sel).find(e => (e.textContent || '').trim() === text)
const hasText = (doc: Document, sel: string, text: string) => $$(doc, sel).find(e => (e.textContent || '').includes(text))

function mount(respond: (url: string, body: Record<string, unknown> | undefined) => unknown, hash = '') {
  const dom = new JSDOM(workspaceHtml,
    { url: 'http://127.0.0.1:0/workspace' + hash, runScripts: 'outside-only', pretendToBeVisual: true })
  doms.push(dom)
  const win = dom.window as unknown as Win
  const proto = (dom.window as unknown as { HTMLDialogElement: { prototype: HTMLDialogElement } }).HTMLDialogElement.prototype
  proto.showModal = function (this: HTMLDialogElement) { this.open = true }
  proto.close = function (this: HTMLDialogElement) { this.open = false }
  ;(dom.window as unknown as { Element: { prototype: Element } }).Element.prototype.scrollIntoView = function () {}
  win.__t = { confirms: 0, answer: true }
  win.confirm = () => { win.__t.confirms++; return win.__t.answer }
  win.fetch = (async (url: string, init?: RequestInit) => {
    let body: Record<string, unknown> | undefined
    if (typeof init?.body === 'string') { try { body = JSON.parse(init.body) } catch { body = undefined } }
    return { ok: true, json: async () => respond(String(url), body) } as unknown as Response
  }) as typeof fetch
  for (const key of ['document', 'navigator', 'location', 'localStorage', 'URLSearchParams', 'CustomEvent', 'Event', 'MutationObserver', 'requestAnimationFrame', 'getComputedStyle', 'HTMLInputElement', 'HTMLSelectElement', 'HTMLTextAreaElement', 'HTMLElement', 'Node', 'Element', 'FileReader', 'Blob', 'File', 'DOMParser', 'KeyboardEvent', 'MouseEvent', 'FocusEvent', 'CustomEvent']) {
    if (key in win) borrow(key, (win as unknown as Record<string, unknown>)[key])
  }
  borrow('window', win)
  // The real bundle first (declares ``var AIWFrontend`` on this window), then the legacy scripts.
  win.eval(bundleSrc)
  win.eval(scopeSrc + '\n' + projectsSrc + '\n' + shellSrc)
  return { win, doc: dom.window.document }
}

describe('开发抽屉 · legacy shell + Vue 会话', () => {
  const task = {
    id: '101', key: 'zt-101', name: '优化列表：A/B?agent=codex&thread=旧值 #50% + 多选',
    stage: 'dev', status: 'doing', local_path: '/tmp/demo-old', week: '2026-12-28',
    resources: [], routes: [], attachments: [], cases: [], history: [], skills: {}
  }
  const agents = [{ id: 'codex', name: 'Codex' }, { id: 'cursor', name: 'Cursor' }]
  const empty = { agents, agent: '', workspace: task.local_path, thread: null, pending: false, pending_marker: '' }
  const waiting = { ...empty, mode: 'url', agent: 'codex', pending: true, pending_marker: 'zt-demo' }

  async function openDrawer(respond: (url: string, body: Record<string, unknown>) => unknown, sessions: Record<string, unknown>[] = []) {
    const mounted = mount((url, body) => {
      if (url.startsWith('/api/workspace?')) return snapshot({ tasks: [task], profiles: [] })
      if (url.endsWith('/detail')) return { task }
      if (url.includes('/zentao-scores')) return { error: '测试环境不读取评分' }
      if (url.includes('/pipeline-state')) return { rows: [], counts: { active: 0, review: 0 } }
      if (url.includes('/bugs')) return { rows: [] }
      if (url.includes('/sync-all')) return { ok: true, steps: {}, warnings: [], sync: { at: TODAY + 'T09:00:00', ok: true, steps: {} } }
      if (url.endsWith('/chat-state')) return {
        sessions, projects: [], brief: { count: sessions.length, running: 0 },
        providers: agents.map(a => ({ ...a, usable: true, state: 'ready', models: [] }))
      }
      if (url.includes('/dev-') || url.endsWith('/chat-open')) return respond(url, body || {})
      return { ok: true }
    }, '#/tasks/' + task.key)
    const { doc } = mounted
    await vi.waitFor(() => expect($(doc, '[data-action="develop"]')).toBeTruthy())
    click($(doc, '[data-action="develop"]'))
    await vi.waitFor(() => expect($(doc, '#dev-drawer[open] #dev-agent option[value="cursor"]')).toBeTruthy())
    return mounted
  }

  it('Cursor 新建聊天沿用选定目录、智能体和完整任务名，地址栏不泄露目录', async () => {
    const cwd = '/tmp/private-checkout/用户 + 50% & 图#1'
    let request: Record<string, unknown> | undefined
    const { doc, win } = await openDrawer((url, body) => {
      if (url.endsWith('/dev-new-chat')) {
        request = body
        return { mode: 'session', agent: body.agent, workspace: body.workspace, fresh: true }
      }
      return empty
    })
    const agent = $(doc, '#dev-agent') as HTMLSelectElement
    agent.value = 'cursor'
    agent.dispatchEvent(new win.Event('change', { bubbles: true }))
    const input = $(doc, '#dev-workspace') as HTMLInputElement
    input.value = cwd
    click($(doc, '#dev-new'))
    await vi.waitFor(() => expect($(doc, '.agent-chip')?.getAttribute('aria-label')).toBe('智能体：Cursor'))
    expect(request).toMatchObject({ key: task.key, agent: 'cursor', workspace: cwd })
    expect(win.location.hash.startsWith('#/sessions')).toBe(true)
    expect(win.location.hash).not.toContain('private-checkout')
    expect($(doc, '#dev-drawer[open]')).toBeNull()
    click($(doc, '.composer-chip[title^="工作区"]'))
    await vi.waitFor(() => expect($(doc, '#chat-cwd')).toBeTruthy())
    expect(($(doc, '#chat-cwd') as HTMLInputElement).value).toBe(cwd)
    expect($(doc, '#dialog-body strong')?.textContent).toBe(task.name)
  })

  it('Cursor 继续开发按绑定恢复本地历史，即使有另一个更近的会话', async () => {
    const session = {
      id: 'app-1', title: '列表多选优化', agent: 'cursor', thread: 'cursor-native', cwd: '/tmp/proj',
      task_key: task.key, task_name: task.name, model: 'auto', status: 'idle', updated: TODAY + 'T09:00:00'
    }
    const newer = { ...session, id: 'app-2', title: '另一个会话', thread: 'other', updated: TODAY + 'T10:00:00' }
    const messages = [
      { id: 'q1', role: 'user', text: '上次讨论了什么？' },
      { id: 'a1', role: 'assistant', agent: 'cursor', text: '跨页保留选中项。' }
    ]
    const opened: unknown[] = []
    let launch: Record<string, unknown> | undefined
    const { doc } = await openDrawer((url, body) => {
      if (url.endsWith('/dev-launch')) {
        launch = body
        return { mode: 'session', agent: session.agent, thread: session.thread, session_id: session.id, workspace: session.cwd }
      }
      if (url.endsWith('/chat-open')) {
        opened.push(body.id)
        return { session: body.id === session.id ? { ...session, messages } : { ...newer, messages: [] } }
      }
      return { ...empty, agent: session.agent, workspace: session.cwd, thread: { agent: session.agent, id: session.thread, title: session.title } }
    }, [newer, session])
    expect($(doc, '#dev-launch')?.hidden).toBe(false)
    click($(doc, '#dev-launch'))
    await vi.waitFor(() => expect($(doc, '.chat-msg.user .chat-text')?.textContent).toBe('上次讨论了什么？'))
    expect($(doc, '.chat-msg.agent')?.textContent).toContain('跨页保留选中项。')
    expect(launch).toMatchObject({ key: task.key, agent: session.agent, expected: session.thread })
    expect(opened).toEqual([session.id])
    expect($(doc, '.chat-meta-item.clip')?.title).toBe(session.cwd)
    expect($(doc, '.agent-chip')?.getAttribute('aria-label')).toBe('智能体：Cursor')
  })

  it('Codex 新建聊天后可刷新绑定、解除并重新绑定', async () => {
    const first = '10000000-0000-4000-8000-000000000001'
    const second = '10000000-0000-4000-8000-000000000002'
    let pending = false
    let unbind: Record<string, unknown> | undefined
    const { doc } = await openDrawer((url, body) => {
      if (url.endsWith('/dev-new-chat')) {
        pending = true
        return waiting
      }
      if (url.endsWith('/dev-bind-state') && pending) {
        pending = false
        return { ...empty, agent: 'codex', thread: { id: first, title: '已识别聊天', agent: 'codex' } }
      }
      if (url.endsWith('/dev-unbind-chat')) unbind = body
      if (url.endsWith('/dev-bind')) return { ...empty, agent: body.agent, thread: { id: body.thread, title: '二次绑定', agent: body.agent } }
      return empty
    })
    click($(doc, '#dev-new'))
    await vi.waitFor(() => expect($(doc, '#dev-refresh:not([hidden])')?.textContent).toBe('刷新绑定'))
    expect($(doc, '#dev-unbind:not([hidden])')?.textContent).toContain('取消等待')
    click($(doc, '#dev-refresh'))
    await vi.waitFor(() => expect($(doc, '#dev-bound-meta')?.textContent).toContain(first))
    expect($(doc, '#dev-launch:not([hidden])')).toBeTruthy()
    click($(doc, '#dev-unbind'))
    await vi.waitFor(() => expect($(doc, '#dev-bind:not([hidden])')).toBeTruthy())
    expect(unbind).toMatchObject({ key: task.key, expected: first })
    const input = $(doc, '#dev-thread') as HTMLInputElement
    input.value = second
    click($(doc, '#dev-bind'))
    await vi.waitFor(() => expect($(doc, '#dev-bound-meta')?.textContent).toContain(second))
    expect($(doc, '#dev-drawer[open]')).toBeTruthy()
  })

  it('取消 Codex 等待时带回当前标记，恢复新建入口', async () => {
    let cancel: Record<string, unknown> | undefined
    const { doc } = await openDrawer((url, body) => {
      if (url.endsWith('/dev-new-chat')) return waiting
      if (url.endsWith('/dev-unbind-chat')) cancel = body
      return empty
    })
    click($(doc, '#dev-new'))
    await vi.waitFor(() => expect($(doc, '#dev-unbind:not([hidden])')?.textContent).toBe('取消等待'))
    expect($(doc, '#dev-new')?.hidden).toBe(true)
    click($(doc, '#dev-unbind'))
    await vi.waitFor(() => expect($(doc, '#dev-new')?.hidden).toBe(false))
    expect(cancel).toMatchObject({ key: task.key, pending_marker: waiting.pending_marker })
    expect($(doc, '#dev-refresh')?.hidden).toBe(true)
  })
})

describe('8.0 role preview · end-to-end with the real bundle', () => {
  it('runs the full demo: dev-bound workbench → product preview → new requirement → split → cross-role flow → exit restores', async () => {
    const calls: string[] = []
    const { win, doc } = mount((url, body) => {
      calls.push(url)
      if (url.startsWith('/api/workspace?')) return snapshot()
      if (url.includes('/zentao-scores')) return { error: '测试环境不读取评分' }
      if (url.includes('/pipeline-state')) return { rows: [], counts: { active: 0, review: 0 } }
      if (url.includes('/bugs')) return { rows: [] }
      if (url.includes('/sync-all')) return { message: 'ok', ok: true, steps: {}, warnings: [], sync: { at: TODAY + 'T09:00:00', ok: true, steps: {} } }
      if (url.includes('/requirements-')) return { requirement: {}, requirements: [], tasks: [], cases: [], bugs: [], today: TODAY }
      return { ok: true }
    })
    await settle(120)
    expect(win.AIWFrontend).toBeTruthy()
    expect(typeof (win.AIWFrontend as Record<string, unknown>)['mountPreview']).toBe('function')
    // The bound role is 研发; the bottom-left chip says so.
    const who = $(doc, 'button.who')!
    expect(who.textContent).toContain('研发')
    expect(who.textContent).toContain('点击预览')
    // The full "locked" explanation lives in the tooltip so the rail chip stays one line.
    expect(who.title).toContain('已在本机锁定')
    expect(byText(doc, 'aside nav .nav span', '我的任务')).toBeTruthy()
    // Leave the dashboard for 我的任务 first, so "exit restores the original page" has something to restore.
    click(byText(doc, 'aside nav .nav span', '我的任务')); await settle(120)
    expect(win.location.hash.startsWith('#/tasks')).toBe(true)

    // 1. Open the role menu and preview the product manager.
    click(who); await settle()
    const item = $$(doc, '.role-menu button[role=menuitem]').find(b => b.textContent?.includes('产品经理'))!
    click(item); await settle(80)
    expect($(doc, '.preview-strip')?.textContent).toContain('角色预览 · 示例数据')
    expect(byText(doc, 'aside nav .nav span', '我的需求')).toBeTruthy()
    expect(byText(doc, 'aside nav .nav span', '需求池')).toBeTruthy()
    expect($(doc, 'button.who')?.textContent).toContain('预览：产品经理')
    // The shell still reports the bound role (dev) through its snapshot; nothing was re-bound.
    expect(win.__t.confirms).toBe(0)
    expect(calls.some(c => c.includes('/workspace/role'))).toBe(false)

    // 2. Dashboard buckets → filtered 我的需求.
    expect(hasText(doc, 'button.bucket', '待评审需求')).toBeTruthy()
    click(hasText(doc, 'button.bucket', '待评审需求')); await settle()
    expect($$(doc, 'tbody tr').length).toBe(1)
    expect(doc.body.textContent).toContain('告警列表支持按级别筛选')

    // 3. New requirement → edit page → save → detail page.
    click(byText(doc, 'button', '新建需求')); await settle()
    expect(doc.body.textContent).toContain('基础信息')
    expect(doc.body.textContent).toContain('需求正文')
    const title = $(doc, 'input[placeholder^="例：告警列表"]') as HTMLInputElement
    title.value = '拓扑图支持全屏展示'; title.dispatchEvent(new win.Event('input', { bubbles: true })); await settle()
    click(byText(doc, 'button', '保存草稿')); await settle(600)
    expect(doc.body.textContent).toContain('拓扑图支持全屏展示')
    expect($$(doc, 'nav.tabs button').length).toBe(5)
    expect(doc.body.textContent).toContain('提交评审')

    // 4. Split into 4 tasks (UI + frontend + backend + test) with a preview step.
    click(byText(doc, 'button', '拆分任务')); await settle()
    expect($(doc, '.split-dialog')).toBeTruthy()
    expect($$(doc, '.split-dialog .split-edit .task-card').length).toBe(4)
    expect($$(doc, '.split-edit select[aria-label="示例负责人"]').length).toBe(4)
    click(byText(doc, 'button', '预览并提交')); await settle()
    expect(doc.body.textContent).toContain('提交前预览')
    expect($$(doc, '.split-dialog .split-preview .task-card').length).toBe(4)
    expect(byText(doc, 'button', '确认拆分（4 个任务）')).toBeTruthy()
    click(hasText(doc, 'button', '确认拆分')); await settle(60)
    expect($(doc, '.split-dialog')).toBeNull()

    // 5. Product manager: submit → review → handoff to UI.
    click(byText(doc, '.transition-box button', '提交评审')); await settle()
    click(byText(doc, '.transition-box button', '评审通过，进入交接')); await settle()
    click(byText(doc, '.transition-box button', '交接 UI 设计')); await settle()
    expect(doc.body.textContent).toContain('UI 设计')

    // 6. Switch to UI: submit the design (link required).
    const select = $(doc, '.preview-strip select') as HTMLSelectElement
    select.value = 'ui'; select.dispatchEvent(new win.Event('change', { bubbles: true })); await settle(60)
    expect(byText(doc, 'aside nav .nav span', '我的设计任务')).toBeTruthy()
    click(hasText(doc, '.pm-row', '拓扑图')); await settle()
    expect(doc.body.textContent).toContain('设计稿版本')
    click(byText(doc, '.tabs button', 'UI 设计')); await settle()
    click(byText(doc, 'button', '提交设计')); await settle()
    expect(doc.body.textContent).toContain('请填写设计稿链接')
    const link = $(doc, '.ui-actions input') as HTMLInputElement
    link.value = 'https://www.figma.com/design/demo/topo'; link.dispatchEvent(new win.Event('input', { bubbles: true })); await settle()
    click(byText(doc, 'button', '提交设计')); await settle()
    expect(doc.body.textContent).toContain('研发中')

    // 7. Switch to dev: finish both dev tasks → 提测.
    select.value = 'dev'; select.dispatchEvent(new win.Event('change', { bubbles: true })); await settle(60)
    click(hasText(doc, '.pm-row', '拓扑图')); await settle()
    expect(byText(doc, '.tabs button', '研发任务')).toBeTruthy()
    click(byText(doc, '.tabs button', '研发任务')); await settle()
    const submitDisabled = () => (byText(doc, 'button', '完成并提测') as HTMLButtonElement).disabled
    expect(submitDisabled()).toBe(true)
    click(byText(doc, '.task-card button', '标记完成')); await settle()
    click(byText(doc, '.task-card button', '标记完成')); await settle()
    expect(submitDisabled()).toBe(false)
    click(byText(doc, 'button', '完成并提测')); await settle()
    expect(doc.body.textContent).toContain('测试中')

    // 8. Switch to QA: add a Bug → 测试通过 disabled → 退回研发 (note required) → dev fixes → regression → pass.
    select.value = 'qa'; select.dispatchEvent(new win.Event('change', { bubbles: true })); await settle(60)
    click(hasText(doc, '.pm-row', '拓扑图')); await settle()
    click(hasText(doc, '.tabs button', '测试验收')); await settle()
    click(byText(doc, 'button', '登记 Bug')); await settle()
    const bug = $(doc, '.bug-form input') as HTMLInputElement
    bug.value = '全屏后工具栏被遮挡'; bug.dispatchEvent(new win.Event('input', { bubbles: true })); await settle()
    const bugForm = $(doc, '.bug-form') as HTMLFormElement
    // jsdom does not submit a form from a synthetic click on its submit button; ask the form itself.
    bugForm.dispatchEvent(new win.Event('submit', { bubbles: true, cancelable: true })); await settle()
    expect(hasText(doc, '.bug-list li', '全屏后工具栏被遮挡')).toBeTruthy()
    const tp = byText(doc, 'button', '测试通过') as HTMLButtonElement
    if (!tp.disabled) throw new Error('QA pass still enabled; bug html: ' + $(doc, '.bug-list')?.outerHTML.slice(0, 300) + ' | qa-actions: ' + $(doc, '.qa-actions')?.outerHTML.slice(0, 400))
    expect(tp.disabled).toBe(true)
    click(byText(doc, 'button', '退回研发')); await settle()
    expect((byText(doc, '.dialog button', '确认退回') as HTMLButtonElement).disabled).toBe(true)
    const note = $(doc, '.dialog textarea') as HTMLTextAreaElement
    note.value = '全屏后工具栏被遮挡，请修复'; note.dispatchEvent(new win.Event('input', { bubbles: true })); await settle()
    click(byText(doc, '.dialog button', '确认退回')); await settle()
    expect(doc.body.textContent).toContain('研发中')
    select.value = 'dev'; select.dispatchEvent(new win.Event('change', { bubbles: true })); await settle(60)
    // The rejected requirement is back on the developer's plate (stage 研发中, dev tasks reopened).
    click(hasText(doc, '.pm-row', '拓扑图')); await settle()
    expect(doc.body.textContent).toContain('被退回，需修复后重新完成')
    click(hasText(doc, '.tabs button', '测试验收')); await settle()
    click(byText(doc, 'button', '标记已修复')); await settle()
    // Fixing the Bug completes the reopened dev tasks; the developer sends it back to QA.
    click(hasText(doc, '.tabs button', '研发任务')); await settle()
    expect((byText(doc, 'button', '完成并提测') as HTMLButtonElement).disabled).toBe(false)
    click(byText(doc, 'button', '完成并提测')); await settle()
    expect(doc.body.textContent).toContain('测试中')
    select.value = 'qa'; select.dispatchEvent(new win.Event('change', { bubbles: true })); await settle(60)
    click(hasText(doc, '.pm-row', '拓扑图')); await settle(); click(hasText(doc, '.tabs button', '测试验收')); await settle()
    click(byText(doc, 'button', '回归通过')); await settle()
    expect((byText(doc, 'button', '测试通过') as HTMLButtonElement).disabled).toBe(false)
    click(byText(doc, 'button', '测试通过')); await settle()
    expect(doc.body.textContent).toContain('待验收')

    // 9. Product manager: acceptance → release → published; flow log has every step.
    select.value = 'product'; select.dispatchEvent(new win.Event('change', { bubbles: true })); await settle(60)
    click(hasText(doc, '.pm-row', '拓扑图')); await settle()
    click(byText(doc, 'button', '验收通过')); await settle()
    click(byText(doc, 'button', '确认已发布')); await settle()
    click(hasText(doc, '.tabs button', '流转记录')); await settle()
    const log = $(doc, '.flow-log')!.textContent || ''
    for (const step of ['草稿 → 待评审', '待评审 → 待交接', '待交接 → UI 设计', 'UI 设计 → 研发中', '研发中 → 测试中', '测试中 → 研发中', '测试中 → 待验收', '待验收 → 待发布', '待发布 → 已发布']) expect(log).toContain(step)
    expect(log).toContain('陈默'); expect(log).toContain('周琪'); expect(log).toContain('全屏后工具栏被遮挡，请修复')

    // 10. Exit: the workbench returns to the page the user was on before the preview (我的任务).
    click(byText(doc, '.preview-strip button', '退出预览')); await settle(120)
    expect($(doc, '.preview-strip')).toBeNull()
    expect($(doc, '#preview-vue')).toBeNull()
    expect($(doc, 'button.who')?.textContent).toContain('研发')
    expect(byText(doc, 'aside nav .nav span', '我的任务')).toBeTruthy()
    expect(win.location.hash.startsWith('#/tasks')).toBe(true)
    expect(win.__t.confirms).toBe(0)
  }, 60_000)
})

describe('正式角色工作台 · 实际路由、本机数据和协作', () => {
  const empty = { tasks: [], cases: [], bugs: [], today: TODAY }
  it('8.3 正式列表自动同步，详情共享需确认，角色预览不再拉取或展示团队数据', async () => {
    const actions: string[] = []
    const record = { id: 'r55', code: 'ZT-55', title: '权限变更演练', owner: 'alice', stage: 'draft',
      updated_at: 'v1', remote_seed: true, story_id: '55', story_status: 'active', product_id: 'p' }
    const sync = { enabled: true, online: true, directory: '/demo/share', warnings: [] }
    const { doc, win } = mount((url, body) => {
      if (url.startsWith('/api/workspace?')) return snapshot({ role: 'product',
        profiles: [{ id: 'p', name: '测试产品', product_id: '59' }], connections: { zentao_account: 'alice' } })
      if (url.includes('/requirements-')) actions.push(url.split('/').pop()!)
      if (url.endsWith('/requirements-list')) return { ...empty, requirements: [], sync }
      if (url.endsWith('/requirements-sync')) return { ...empty, requirements: [record], sync }
      if (url.endsWith('/requirements-team-share') && body?.confirm && body.role === 'product' &&
        body.id === 'r55' && body.expected_updated_at === 'v1') {
        return { ...empty, requirements: [{ ...record, team_revision: 'shared', updated_at: 'v2' }], sync }
      }
      return { ok: true }
    }, '#/mine')
    await vi.waitFor(() => expect(hasText(doc, '.req-table tbody tr', record.title)).toBeTruthy())
    click($(doc, '.req-table tbody tr')); await settle()
    click(byText(doc, 'button', '协作与禅道')); await settle()
    win.__t.answer = false
    click(byText(doc, 'button', '共享这条需求')); await settle()
    expect(actions).toEqual(['requirements-list', 'requirements-sync'])
    win.__t.answer = true
    click(byText(doc, 'button', '共享这条需求')); await settle()
    expect($(doc, '.req-sync')?.textContent).toContain('已共享')
    click($(doc, 'button.who')); await settle()
    click(hasText(doc, '.role-menu button', '产品经理')); await settle()
    doc.dispatchEvent(new win.Event('visibilitychange')); await settle()
    expect($(doc, '.preview-strip')).toBeTruthy()
    expect($(doc, '.req-sync')).toBeNull()
    expect($(doc, '#content')!.textContent).not.toContain(record.title)
    expect(actions).toEqual(['requirements-list', 'requirements-sync', 'requirements-team-share'])
  })

  it('未配置需求时也可新建，项目跟随产品，保存后查看详情，预览不带入真实数据', async () => {
    const writes: Record<string, unknown>[] = []
    const records: Record<string, unknown>[] = []
    const profiles = [
      { id: 'p1', name: '演练产品' }, { id: 'v1', name: '演练迭代', parent_id: 'p1' },
      { id: 'v2', name: '另一迭代', parent_id: 'p2' }
    ]
    const { win, doc } = mount((url, body) => {
      if (url.startsWith('/api/workspace?')) return snapshot({ role: 'product', profiles })
      if (url.endsWith('/requirements-list') || url.endsWith('/requirements-sync')) return { ...empty, requirements: records }
      if (url.endsWith('/requirements-save') && body) {
        writes.push(body)
        const requirement = { ...body, id: 'req123', code: 'R001', stage: 'draft', updated_at: '2026-12-30T09:00:00.123456' }
        records.push(requirement)
        return { ...empty, requirement }
      }
      return { ok: true }
    }, '#/mine')
    await vi.waitFor(() => expect(byText(doc, 'button', '新建需求')).toBeTruthy())
    expect($(doc, '.preview-strip')).toBeNull()
    click(byText(doc, 'button', '新建需求')); await settle()
    const title = $(doc, '.req-edit input[placeholder^="例：告警列表"]') as HTMLInputElement
    title.value = '本机开发演练'; title.dispatchEvent(new win.Event('input', { bubbles: true }))
    const [product, project] = $$(doc, '.req-edit .form-grid select') as HTMLSelectElement[]
    product!.value = 'p1'; product!.dispatchEvent(new win.Event('change', { bubbles: true })); await settle()
    expect(project!.textContent).toContain('演练迭代')
    expect(project!.textContent).not.toContain('另一迭代')
    project!.value = 'v1'; project!.dispatchEvent(new win.Event('change', { bubbles: true }))
    click(byText(doc, 'button', '保存草稿')); await settle()
    expect(writes).toMatchObject([{ role: 'product', title: '本机开发演练', product_id: 'p1', project_id: 'v1' }])
    expect(win.location.hash).toBe('#/mine/req123')
    expect($$(doc, 'nav.tabs button')).toHaveLength(5)
    click($(doc, 'button.who')); await settle()
    click(hasText(doc, '.role-menu button', '产品经理')); await settle()
    expect($(doc, '.preview-strip')).toBeTruthy()
    expect($(doc, '#content')!.textContent).not.toContain('本机开发演练')
    click(byText(doc, '.preview-strip button', '退出预览')); await settle()
    expect($(doc, '#requirements-vue')!.textContent).toContain('本机开发演练')
    expect(writes).toHaveLength(1)
    click($(doc, '[data-action=nav][data-id=pool]')); await settle()
    expect($(doc, '#content')!.textContent).toContain('本机开发演练')
  })

  it.each([['dev', 'collaboration'], ['ui', 'designs'], ['qa', 'tests']])('%s 只能通过本角色入口访问本机工作台', async (role, id) => {
    let fetched = false
    const { doc, win } = mount((url, body) => {
      if (url.startsWith('/api/workspace?')) return snapshot({ role })
      if (url.includes('/zentao-scores')) return { error: '测试环境不读取评分' }
      if (url.includes('/pipeline-state')) return { rows: [], counts: { active: 0, review: 0 } }
      if (url.includes('/bugs')) return { rows: [] }
      if (url.endsWith('/requirements-list') || url.endsWith('/requirements-sync')) {
        fetched = body?.role === role
        return { ...empty, requirements: [] }
      }
      return { ok: true }
    }, '#/mine/edit:new')
    await vi.waitFor(() => expect($(doc, '[data-action=nav][data-id=' + id + ']'), doc.body.textContent?.trim().slice(0,125)).toBeTruthy())
    expect($(doc, '.req-edit')).toBeNull()
    expect($(doc, '[data-action=nav][data-id=mine]')).toBeNull()
    click($(doc, '[data-action=nav][data-id=' + id + ']')); await settle()
    expect(fetched).toBe(true)
    expect(win.location.hash).toBe('#/' + id)
    expect($(doc, '#requirements-vue')).toBeTruthy()
    expect($(doc, '.req-edit')).toBeNull()
    click(byText(doc, 'button', '预览示例流程')); await settle()
    expect($(doc, '.preview-strip')).toBeTruthy()
    expect($(doc, '#requirements-vue')).toBeNull()
    click(byText(doc, '.preview-strip button', '退出预览')); await settle()
    expect(win.location.hash).toBe('#/' + id)
    expect($(doc, '#requirements-vue')).toBeTruthy()
  })
})
