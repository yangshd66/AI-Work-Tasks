import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { JSDOM } from 'jsdom'

/* Regression tests for the legacy shell (``ai_work_tasks/web/workspace.js``) — the parts that stay
 * legacy in 6.0 and are too easy to break from the Vue side: the post-login synchronisation and the
 * Settings → 账号 mount. The real scripts run inside an explicit jsdom window (this file stays in
 * the default Node environment so ``node:fs`` works); ``fetch`` is stubbed so nothing leaves the
 * process and a fake ``AIWFrontend`` records which Vue modules the shell mounts. */

const web = new URL('../../../ai_work_tasks/web/', import.meta.url)
// Loaded in the same order as workspace.html: shared scope rules, projects, then the shell.
const scopeSrc = readFileSync(new URL('task-scope.js', web), 'utf8')
const projectsSrc = readFileSync(new URL('workspace-projects.js', web), 'utf8')
const shellSrc = readFileSync(new URL('workspace.js', web), 'utf8')

type FetchCall = { url: string; body: Record<string, unknown> | undefined }
type Responder = (call: FetchCall) => unknown

/** The entry points the eval'd shell exposes for the test (see ``window.__shell`` below). */
interface ShellEntry {
  autoSyncAfterLogin: () => Promise<void>
  synchronize: (links?: string, opts?: { background?: boolean }) => Promise<void>
  navigate: (page: string, key?: string) => Promise<void>
  shell: () => void
  showSettings: () => void
  /** Test hooks: the route guard / follow-up registered on the fake root app, and the dirty flag. */
  hooks: () => { guard: (t: { page: string; key: string }) => boolean; changed: (t: { page: string; key: string }) => void } | null
  setDirty: (value: boolean) => void
  route: () => string
  confirmCount: () => number
  setConfirm: (value: boolean) => void
}
interface ShellWindow extends Record<string, unknown> { __shell: ShellEntry; eval: (code: string) => unknown; document: Document; location: Location }

const TODAY = '2026-12-30'
const baseSnapshot = (extra: Record<string, unknown> = {}) => ({
  app: 'tasks', role: 'dev', token: 't', today: TODAY, week: '2026-12-28',
  setup: { ready: true }, connections: { zentao_ready: true, gitlab_ready: true, tool_order: [] },
  tasks: [], profiles: [], runs: [], usage: { today: 0, week: 0, month: 0 }, defaults: {},
  directory: '/tmp/aiw', accounts: { accounts: [], active: {} }, agents_brief: { updates: 0 }, app_update: { enabled: false },
  ...extra
})

const doms: JSDOM[] = []
const globals = new Map<string, { value: unknown; descriptor: PropertyDescriptor | undefined }>()
const g = globalThis as unknown as Record<string, unknown>

/** Temporarily point a Node global at the jsdom window's object (``navigator`` is a getter on Node). */
function borrow(key: string, value: unknown) {
  globals.set(key, { value: g[key], descriptor: Object.getOwnPropertyDescriptor(globalThis, key) })
  Object.defineProperty(globalThis, key, { value, configurable: true, writable: true })
}

function mountShell(respond: Responder) {
  const dom = new JSDOM(`<!doctype html><html><body>    <div id="app"><div class="blank">正在打开工作台…</div></div>
    <dialog id="modal" aria-labelledby="dialog-title"></dialog>
    <dialog id="task-drawer" class="task-drawer" aria-labelledby="drawer-title"><header class="drawer-header"><div><h2 id="drawer-title"></h2><p id="drawer-subtitle"></p></div>
      <button id="drawer-close" class="drawer-close" type="button" data-action="drawer-close">×</button></header><div id="drawer-body" class="drawer-body"></div>
      <p class="warning drawer-warning" role="alert"></p><footer class="drawer-footer"><small id="drawer-state"></small><div class="actions"><button type="button" class="quiet" data-action="drawer-close">关闭</button><button type="button" class="primary" data-action="drawer-save">保存配置</button></div></footer></dialog>
    <div id="notice" role="status" aria-live="polite" hidden></div></body></html>`, { url: 'http://127.0.0.1:0/workspace', runScripts: 'outside-only', pretendToBeVisual: true })
  doms.push(dom)
  const win = dom.window as unknown as ShellWindow
  // jsdom has no <dialog>.showModal(); the shell calls it when a dialog opens.
  const proto = (dom.window as unknown as { HTMLDialogElement: { prototype: HTMLDialogElement } }).HTMLDialogElement.prototype
  proto.showModal = function (this: HTMLDialogElement) { this.open = true }
  proto.close = function (this: HTMLDialogElement) { this.open = false }
  // jsdom has no layout: the legacy list scrolls the selected row into view after opening it.
  ;(dom.window as unknown as { Element: { prototype: Element } }).Element.prototype.scrollIntoView = function () {}
  const calls: FetchCall[] = []
  win.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    let body: Record<string, unknown> | undefined
    if (typeof init?.body === 'string') { try { body = JSON.parse(init.body) } catch { body = undefined } }
    const call = { url: String(url), body }
    calls.push(call)
    return { ok: true, json: async () => respond(call) } as unknown as Response
  })
  // ``confirm`` is what ``leave()`` asks; count the prompts so a cancelled Back must not re-prompt.
  // The same object is exposed to the eval'd shell as ``window.__t`` (one shared reference).
  const counters = { confirms: 0, answer: false, hooks: null as null | { guard: ((t: { page: string; key: string }) => boolean) | null; changed: ((t: { page: string; key: string }) => void) | null } }
  ;(win as unknown as { __t: typeof counters }).__t = counters
  win.confirm = () => { counters.confirms++; return counters.answer }
  // Fake Vue root app: mirrors the real ``mountApp`` contract for routing only (main.ts). The shell
  // registers ``guard`` (asked before a user-driven change) and ``changed`` (after a confirmed one);
  // ``silentPush`` / ``silentReplace`` are the shell's own writes and skip the guard, exactly like
  // the real router's ``shellNavigating`` flag.
  const appHooks = { guard: null as null | ((t: { page: string; key: string }) => boolean), changed: null as null | ((t: { page: string; key: string }) => void) }
  const app = {
    update() {}, setPage() {}, setSettingsSection() {}, setFolded() {}, folded: () => false, returnTo: () => ({ page: 'home' }),
    accounts() {}, setSyncing() {}, rendered: async () => {
      // The real layout paints the page header / content slots; the shell fills them right after.
      win.document.getElementById('app')!.innerHTML = '<header class="page-head"><div class="page-title"><h1></h1><p id="week-caption"></p></div><div class="actions" id="page-actions"></div></header><div id="content"></div>'
    },
    setRouteHooks: (guard: typeof appHooks.guard, changed: typeof appHooks.changed) => { appHooks.guard = guard; appHooks.changed = changed },
    silentPush: async (location: { name: string; params?: Record<string, string> }) => { win.location.hash = hashOf(location) },
    silentReplace: async (location: { name: string; params?: Record<string, string> }) => { win.location.hash = hashOf(location) },
    router: { push: async () => {}, replace: async () => {} },
    unmount() {}
  }
  const hashOf = (location: { name: string; params?: Record<string, string> }) => {
    const key = location.params?.key ?? location.params?.id ?? location.params?.section ?? ''
    const base: Record<string, string> = { home: '/', tasks: '/tasks', bugs: '/bugs', profiles: '/profiles', sessions: '/sessions', settings: '/settings', reports: '/reports',
      task: '/tasks', profile: '/profiles', session: '/sessions', 'settings-section': '/settings' }
    return '#' + (base[location.name] || '/') + (key ? '/' + key : '')
  }
  counters.hooks = appHooks
  win.AIWFrontend = {
    mountApp: () => app,
    locationFor: (page: string, key = '') => {
      if (page === 'tasks' && key) return { name: 'task', params: { key } }
      if (page === 'profiles' && key) return { name: 'profile', params: { id: key } }
      if (page === 'sessions' && key) return { name: 'session', params: { id: key } }
      if (page === 'settings') return key ? { name: 'settings-section', params: { section: key } } : { name: 'settings' }
      return { name: page }
    },
    mountSyncStatus: (el: Element) => { el.innerHTML = '<span>sync</span>'; return { update() {}, unmount() {} } },
    mountUsageStrip: (el: Element) => { el.innerHTML = '<span>usage</span>'; return { update() {}, unmount() {} } }
  }
  // The shell resolves these through the global identifiers, not ``window.x``: point them at the window.
  for (const key of ['document', 'navigator', 'location', 'localStorage', 'URLSearchParams', 'CustomEvent', 'Event', 'MutationObserver', 'requestAnimationFrame', 'getComputedStyle']) {
    if (!(key in win)) continue
    borrow(key, win[key])
  }
  borrow('window', dom.window)
  // Two <script> tags share one global lexical scope in the browser; one eval reproduces that
  // (``const TaskScope`` in the first script is visible to the second).
  // The scripts are strict-mode: function declarations stay inside the eval scope. Append an
  // explicit export of the entry points under test so the test can drive them like the UI does.
  win.eval(scopeSrc + '\n' + projectsSrc + '\n' + shellSrc + '\n;window.__shell = {autoSyncAfterLogin, synchronize, navigate, shell, showSettings, hooks: () => window.__t.hooks, setDirty: v => markDirty(v), route: () => location.hash, confirmCount: () => window.__t.confirms, setConfirm: v => { window.__t.answer = v }};')
  return { calls, win, dom, appHooks, counters, hashOf }
}

afterEach(() => {
  for (const [key, saved] of globals) {
    if (saved.descriptor) Object.defineProperty(globalThis, key, saved.descriptor)
    else delete g[key]
  }
  globals.clear()
  for (const dom of doms) dom.window.close()
  doms.length = 0
})

const settle = () => new Promise(r => setTimeout(r, 30))

describe('legacy shell · post-login sync', () => {
  it('runs exactly one sync-all after sign-in and never the legacy sync action', async () => {
    const syncAll = { message: '任务：0；项目：0；Bug：0', ok: true, steps: {}, warnings: [], sync: { at: '2026-12-30T09:00:00', ok: true, steps: {} } }
    const { calls, win } = mountShell(call => {
      if (call.url.startsWith('/api/workspace?')) return baseSnapshot()
      if (call.url.endsWith('/sync-all')) return syncAll
      return { ok: true }
    })
    await settle()
    // initialize() already ran autoSyncAfterLogin() once in the background: that run must have used
    // sync-all only (never the legacy ``sync`` action, which would duplicate the task import).
    expect(calls.filter(c => /\/workspace\/(sync|sync-all)$/.test(c.url)).map(c => c.url.split('/').pop())).toEqual(['sync-all'])
    expect(calls.some(c => c.url.endsWith('/workspace/sync'))).toBe(false)
    calls.length = 0
    // An explicit run (role chosen / connections saved) is one more sync-all and nothing else.
    await (win.__shell.autoSyncAfterLogin)()
    await settle()
    expect(calls.filter(c => /\/workspace\/(sync|sync-all)$/.test(c.url)).map(c => c.url.split('/').pop())).toEqual(['sync-all'])
    expect(calls.some(c => c.url.endsWith('/workspace/sync'))).toBe(false)
    // The background job is not re-entrant: a second call while one runs is ignored.
    calls.length = 0
    const first = (win.__shell.autoSyncAfterLogin)()
    const second = (win.__shell.autoSyncAfterLogin)()
    await Promise.all([first, second])
    await settle()
    expect(calls.filter(c => c.url.endsWith('/sync-all'))).toHaveLength(1)
  })

  it('keeps the manual 「同步禅道」on the legacy sync action (it needs the imported keys)', async () => {
    const { calls, win } = mountShell(call => {
      if (call.url.startsWith('/api/workspace?')) return baseSnapshot()
      if (call.url.endsWith('/sync')) return { keys: ['zt-1'], warnings: [], message: 'ok' }
      return { ok: true }
    })
    await settle()
    await (win.__shell.synchronize)(undefined, { background: true })
    expect(calls.some(c => c.url.endsWith('/workspace/sync'))).toBe(true)
  })
})

describe('legacy shell · settings → 账号', () => {
  it('mounts the Vue accounts page on first visit, on re-entry and after a shell rebuild', async () => {
    const accountsPayload = { accounts: [], groups: [], standalone: [], autoSwitch: false }
    const { win } = mountShell(call => {
      if (call.url.startsWith('/api/workspace?')) return baseSnapshot()
      if (call.url.endsWith('/accounts-state')) return accountsPayload
      if (call.url.endsWith('/account-usage-refresh')) return accountsPayload
      if (call.url.endsWith('/sync-all')) return { message: 'ok', ok: true, steps: {}, warnings: [], sync: { at: '2026-12-30T09:00:00', ok: true } }
      return { ok: true }
    })
    const mounted: Element[] = []
    win.AIWFrontend = {
      mountAccounts: (el: Element) => { mounted.push(el); el.innerHTML = '<div data-vue-accounts>账号</div>'; return { update() {}, unmount() {} } },
      mountUsageStrip: (el: Element) => { el.innerHTML = '<span>usage</span>'; return { update() {}, unmount() {} } },
      mountSyncStatus: (el: Element) => { el.innerHTML = '<span>sync</span>'; return { update() {}, unmount() {} } },
      mountDashboard: (el: Element) => { el.innerHTML = '<div>dashboard</div>'; return { update() {}, refresh: async () => {}, sync: async () => null, unmount() {} } },
      mountTasks: (el: Element) => { el.innerHTML = '<div>tasks</div>'; return { update() {}, refresh: async () => {}, select() {}, showDetail: async () => {}, rendered: async () => {}, applyFilters() {}, resume: () => '', unmount() {} } },
      mountBugs: (el: Element) => { el.innerHTML = '<div>bugs</div>'; return { update() {}, refresh: async () => {}, openDetail() {}, openBind() {}, openResolve() {}, unmount() {} } }
    }
    await settle()
    const doc = win.document as Document
    const navigate = win.__shell.navigate
    // Every mount records the element it was given; at most one of them may still be in the DOM
    // (the first-visit usage refresh re-renders the body, which unmounts before mounting again).
    const live = () => mounted.filter(el => doc.contains(el)).length
    // First visit: accountsState is empty → loadAccounts() → renderSettingsBody() → mount.
    await navigate('settings', 'accounts')
    await settle()
    expect(doc.querySelector('[data-vue-accounts]')).not.toBeNull()
    expect(live()).toBe(1)
    // Re-enter the page from another section while accountsState is cached: the mount must happen again.
    await navigate('settings', 'appearance')
    expect(doc.querySelector('[data-vue-accounts]')).toBeNull()
    await navigate('settings', 'accounts')
    await settle()
    expect(doc.querySelector('[data-vue-accounts]')).not.toBeNull()
    expect(live()).toBe(1)
    // And once more via the shell rebuild path (what every account action does: shell(); showSettings()).
    ;win.__shell.shell()
    ;win.__shell.showSettings()
    await settle()
    expect(doc.querySelector('[data-vue-accounts]')).not.toBeNull()
    expect(live()).toBe(1)
  })
})

describe('legacy shell · router guard (6.0 regression)', () => {
  const snapshot = (extra: Record<string, unknown> = {}) => baseSnapshot({
    tasks: [{ key: 'zt-18', id: '18', name: '任务 A', status: 'doing', stage: 'dev', week: '2026-12-28', project_id: 'p1' }],
    profiles: [{ id: 'p1', project: '产品 A', parent_id: '', product_id: '59', zentao_id: '', stories: [] }],
    ...extra
  })
  const detail = { task: { key: 'zt-18', id: '18', name: '任务 A', revision: 'r1', stage: 'dev', labels: [], resources: [], routes: [], skills: {}, cases: [], history: [], attachments: [], profile_id: 'p1' } }

  async function ready(dev: { panels?: string[]; reports?: Element[]; tasks?: boolean } = {}) {
    const mounted = mountShell(call => {
      if (call.url.startsWith('/api/workspace?')) return snapshot()
      if (call.url.endsWith('/detail')) return detail
      if (call.url.endsWith('/sync-all')) return { message: 'ok', ok: true, steps: {}, warnings: [], sync: { at: '2026-12-30T09:00:00', ok: true } }
      return { ok: true }
    })
    await settle()
    // 7.0：任务详情末尾的研发块与「日报周报」页由壳层挂载；fake 记录挂载 / 卸载的顺序。
    // ``mountTasks`` mirrors the real TasksPage contract: the detail pane exposes ``#task-legacy-slot``
    // for the shell to fill (the legacy form / week / dev panel render into it).
    if (dev.tasks) {
      const frontend = mounted.win.AIWFrontend as Record<string, unknown>
      frontend.mountTasks = (el: Element) => {
        el.innerHTML = '<div id="tasks-list">tasks</div><section id="detail" class="detail"><div id="task-legacy-slot"></div></section>'
        return {
          update() {}, refresh: async () => {}, applyFilters() {}, resume: (key: string) => key, select() {}, rendered: async () => {}, setDirty() {},
          showDetail: async (key: string) => { const slot = el.querySelector<HTMLElement>('#task-legacy-slot'); if (slot) slot.dataset.key = key },
          unmount() { el.innerHTML = '' }
        }
      }
    }
    const frontend = mounted.win.AIWFrontend as Record<string, unknown>
    frontend.mountDevPanel = (el: Element, _icons: unknown, _transport: unknown, key: string) => {
      dev.panels?.push(key); el.innerHTML = `<div data-vue-dev="${key}">dev</div>`
      return { unmount() { el.innerHTML = '' } }
    }
    frontend.mountReports = (el: Element) => {
      dev.reports?.push(el); el.innerHTML = '<div data-vue-reports>reports</div>'
      return { unmount() { el.innerHTML = '' } }
    }
    return mounted
  }

  it('cancelling Back / Forward keeps page, URL and form, and prompts exactly once', async () => {
    const { win, appHooks, counters } = await ready()
    const shell = win.__shell
    await shell.navigate('tasks', 'zt-18')
    await settle()
    expect(shell.route()).toBe('#/tasks/zt-18')
    // The user edits the form, then presses Back (→ #/). The router asks the guard once.
    shell.setDirty(true)
    shell.setConfirm(false)
    const guard = appHooks.guard
    expect(guard).not.toBeNull()
    expect(guard!({ page: 'home', key: '' })).toBe(false)
    expect(counters.confirms).toBe(1)
    // Nothing moved: the URL still names the task and no follow-up navigation ran.
    expect(shell.route()).toBe('#/tasks/zt-18')
    expect(appHooks.changed).not.toBeNull()
    // Asking again for the same cancelled target is one more prompt (not a loop), still no change.
    expect(guard!({ page: 'home', key: '' })).toBe(false)
    expect(counters.confirms).toBe(2)
    expect(shell.route()).toBe('#/tasks/zt-18')
    shell.setDirty(false)
  })

  it('confirming the leave runs the follow-up navigation exactly once', async () => {
    const { win, appHooks, counters } = await ready()
    const shell = win.__shell
    await shell.navigate('tasks', 'zt-18')
    await settle()
    shell.setDirty(true)
    shell.setConfirm(true)
    expect(appHooks.guard!({ page: 'home', key: '' })).toBe(true)
    expect(counters.confirms).toBe(1)
    await appHooks.changed!({ page: 'home', key: '' })
    await settle()
    expect(shell.route()).toBe('#/')
    shell.setDirty(false)
  })

  it('a no-op target (same page, same key) passes without a prompt', async () => {
    const { win, appHooks, counters } = await ready()
    const shell = win.__shell
    await shell.navigate('tasks', 'zt-18')
    await settle()
    shell.setDirty(true)
    expect(appHooks.guard!({ page: 'tasks', key: 'zt-18' })).toBe(true)
    expect(counters.confirms).toBe(0)
    shell.setDirty(false)
  })

  it('writes the selected object into the URL for tasks, sessions, profiles and settings', async () => {
    const { win } = await ready()
    const shell = win.__shell
    await shell.navigate('tasks', 'zt-18'); await settle()
    expect(shell.route()).toBe('#/tasks/zt-18')
    await shell.navigate('sessions', 's-42'); await settle()
    expect(shell.route()).toBe('#/sessions/s-42')
    await shell.navigate('profiles', 'p1'); await settle()
    expect(shell.route()).toBe('#/profiles/p1')
    await shell.navigate('settings', 'accounts'); await settle()
    expect(shell.route()).toBe('#/settings/accounts')
    await shell.navigate('bugs'); await settle()
    expect(shell.route()).toBe('#/bugs')
  })

  it('7.0: mounts the dev panel inside the task detail, tears it down on leave, and mounts reports on #/reports', async () => {
    const panels: string[] = []
    const reports: Element[] = []
    const { win } = await ready({ panels, reports, tasks: true })
    const shell = win.__shell
    const doc = win.document as Document
    await shell.navigate('tasks', 'zt-18'); await settle()
    // The panel is mounted once for the opened task inside the legacy slot of the detail.
    expect(panels).toEqual(['zt-18'])
    expect(doc.querySelector('[data-vue-dev="zt-18"]')).not.toBeNull()
    // Leaving the page unmounts it (no stale Vue app left behind on a detached node).
    await shell.navigate('home'); await settle()
    expect(doc.querySelector('[data-vue-dev="zt-18"]')).toBeNull()
    // #/reports renders the reports page through the shell's own branch (not a task list).
    await shell.navigate('reports'); await settle()
    expect(shell.route()).toBe('#/reports')
    expect(reports).toHaveLength(1)
    expect(doc.querySelector('[data-vue-reports]')).not.toBeNull()
  })
})
