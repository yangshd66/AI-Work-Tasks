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
}
interface ShellWindow extends Record<string, unknown> { __shell: ShellEntry; eval: (code: string) => unknown }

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
  const dom = new JSDOM(`<!doctype html><html><body>
    <div id="app"><div class="blank">正在打开工作台…</div></div>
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
  const calls: FetchCall[] = []
  win.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    let body: Record<string, unknown> | undefined
    if (typeof init?.body === 'string') { try { body = JSON.parse(init.body) } catch { body = undefined } }
    const call = { url: String(url), body }
    calls.push(call)
    return { ok: true, json: async () => respond(call) } as unknown as Response
  })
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
  win.eval(scopeSrc + '\n' + projectsSrc + '\n' + shellSrc + '\n;window.__shell = {autoSyncAfterLogin, synchronize, navigate, shell, showSettings};')
  return { calls, win, dom }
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
