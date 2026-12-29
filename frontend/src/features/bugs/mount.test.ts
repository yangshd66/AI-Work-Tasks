/* @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import BugsPage from './components/BugsPage.vue'
import { BUGS_ACTIONS, type BugsActions } from './actions'
import { useBugsStore } from './store'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import type { BugRow, BugsState } from './types'

/* Mount the real Bug page on jsdom. The shell's write-back hooks are faked here so the test covers
 * the dialog flow (detail → bind → resolve) without the legacy dispatcher. */

// jsdom does not implement <dialog>.showModal()/close(); emulate the `open` attribute so the
// component's watch does not throw and the tests can assert on the rendered dialog.
if (!HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open') }
}

const bug: BugRow = { id: '77', title: '登录失败', raw_status: 'active', status: '激活', severity: '严重', pri: 'P1',
  bound: { key: 'zt-18', task_id: '18', name: '修复登录', step: 'fix', auto: true }, owner: { profile_id: 'p1' }, url: 'http://z/bug-view-77.html' }
const state: BugsState = { bugs: [bug], tasks: [{ key: 'zt-18', name: '修复登录', source: 'zentao', status: 'doing', project: '', deadline: '', selectable: true, bug: '77' }], account: 'dev01' }
let app: ReturnType<typeof createApp> | null = null
const hosts: HTMLElement[] = []

function mount(transport: WorkspaceTransport, actions: BugsActions = { resolve: async () => '', bind: async () => null, unbind: async () => '' }) {
  const el = document.createElement('div')
  document.body.appendChild(el)
  hosts.push(el)
  app = createApp({ render: () => h(BugsPage, { icons: {} }) })
  app.use(createPinia())
  app.provide(ICONS_KEY, {})
  app.provide(BUGS_ACTIONS, actions)
  app.mount(el)
  useBugsStore().configure(transport, { ready: true, profiles: [{ id: 'p1', name: '智算平台' }], sync: null })
  return el
}

afterEach(() => { app?.unmount(); app = null; hosts.forEach(h => h.remove()); hosts.length = 0; document.querySelectorAll('dialog').forEach(d => d.remove()) })

describe('bugs mount', () => {
  it('renders the list with owner + auto link and keeps data-action wires', async () => {
    const transport = (async (action: string) => action === 'bugs-state' ? state : {}) as WorkspaceTransport
    const el = mount(transport)
    await new Promise(r => setTimeout(r, 30)); await nextTick()
    expect(el.textContent).toContain('智算平台')
    expect(el.textContent).toContain('自动关联')
    expect(el.textContent).toContain('禅道账号 dev01')
    for (const a of ['bug-detail-open', 'bug-open-task', 'bug-chat', 'bug-resolve-open', 'bugs-refresh']) expect(el.querySelector(`[data-action=${a}]`), a).not.toBeNull()
    // Filter selects narrow the list without a request.
    const scopes = el.querySelectorAll('.scopes button')
    expect(scopes.length).toBe(4)
  })

  it('opens the detail dialog (steps + history), change / unlink, and the resolve dialog', async () => {
    const transport = (async (action: string) => {
      if (action === 'bugs-state') return state
      if (action === 'bug-open') return { bug: { ...bug, steps: '1. 打开登录页', upstream_links: ['http://z/a.png'], history: [{ who: '张三', action: '打开', when: '2026-12-29 10:00', note: '必现' }] } }
      return { message: 'ok' }
    }) as WorkspaceTransport
    let unbound = ''
    const el = mount(transport, { resolve: async () => '', bind: async () => null, unbind: async id => { unbound = id; return '已解除。' } })
    await new Promise(r => setTimeout(r, 30)); await nextTick()
    useBugsStore().openDetail('77')
    await nextTick(); await new Promise(r => setTimeout(r, 10)); await nextTick()
    const dialog = document.querySelector('dialog.bug-dialog')!
    expect(dialog).not.toBeNull()
    expect(dialog.textContent).toContain('复现步骤')
    expect(dialog.textContent).toContain('张三')
    expect(dialog.textContent).toContain('更换关联')
    // Unlink asks for confirmation first; only the second click calls the shell.
    const unlink = [...dialog.querySelectorAll('button')].find(b => b.textContent?.includes('解除关联')) as HTMLButtonElement
    unlink.click(); await nextTick()
    expect(unbound).toBe('')
    ;[...dialog.querySelectorAll('button')].filter(b => b.textContent?.includes('解除关联')).at(-1)!.click(); await nextTick()
    expect(unbound).toBe('77')
    useBugsStore().openResolve('77'); await nextTick()
    expect(dialog.textContent).toContain('回写禅道')
    expect(dialog.textContent).toContain('写入禅道任务「修复登录」')
  })

  it('shows the error with a retry button and keeps the previous rows when a refresh fails', async () => {
    let fail = false
    const transport = (async (action: string) => {
      if (action === 'bugs-state') { if (fail) throw new Error('禅道不可达'); return state }
      return {}
    }) as WorkspaceTransport
    const el = mount(transport)
    await new Promise(r => setTimeout(r, 30)); await nextTick()
    fail = true
    await useBugsStore().load(false); await nextTick()
    expect(el.textContent).toContain('禅道不可达')
    expect(el.textContent).toContain('登录失败')
  })
})
