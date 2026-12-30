/* @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import DashboardPage from './components/DashboardPage.vue'
import { useDashboardStore } from './store'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import type { WorkspaceTransport } from '../../api/workspaceClient'

/* Mount the real dashboard on jsdom with a fake transport that answers the same payloads the Python
 * server does. Verifies: data loads once ``configure`` runs (it may run right after mount), the metric
 * cards / todo rows carry ``data-action`` for the legacy dispatcher, and the 能力评分 slot exists. */

const task = { key: 'zt-18', id: '18', name: '修复登录', stage: 'dev', status: 'doing', project: '智算平台', week: '2026-12-28', estimate: 8, consumed: 3, remaining: 5 } as never
const bug = { id: '77', title: '登录失败', raw_status: 'active', status: '激活', severity: '严重', pri: 'P1' }
let app: ReturnType<typeof createApp> | null = null
const hosts: HTMLElement[] = []

function mount(transport: WorkspaceTransport) {
  const el = document.createElement('div')
  document.body.appendChild(el)
  hosts.push(el)
  app = createApp({ render: () => h(DashboardPage, { icons: {} }) })
  app.use(createPinia())
  app.provide(ICONS_KEY, {})
  app.mount(el)
  // Same order as the legacy shell: mount first, configure right after.
  useDashboardStore().configure(transport, {
    tasks: [task], usage: { today: 3, week: 3, month: 3 }, chats: { recent: [], running: 0, count: 0 }, sync: null,
    role: 'dev', today: '2026-12-29', week: '2026-12-28', zentaoReady: true
  })
  return el
}

afterEach(() => { app?.unmount(); app = null; hosts.forEach(h => h.remove()); hosts.length = 0 })

describe('dashboard mount', () => {
  it('loads pipeline + Bugs after configure and renders metric cards with data-action', async () => {
    const calls: string[] = []
    const transport = (async (action: string) => {
      calls.push(action)
      if (action === 'pipeline-state') return { rows: [task], hours: { '2026-12-29': 3 } }
      if (action === 'bugs-state') return { bugs: [bug], tasks: [] }
      return {}
    }) as WorkspaceTransport
    const el = mount(transport)
    await new Promise(r => setTimeout(r, 30))
    await nextTick()
    expect(calls).toEqual(expect.arrayContaining(['pipeline-state', 'bugs-state']))
    expect(el.textContent).toContain('修复登录')
    expect(el.textContent).toContain('登录失败')
    expect(el.querySelectorAll('[data-action=dashboard-metric]').length).toBeGreaterThanOrEqual(4)
    expect(el.querySelector('[data-action=dashboard-bug][data-id="77"]')).not.toBeNull()
    expect(el.querySelector('[data-action=dashboard-task][data-id="zt-18"]')).not.toBeNull()
    // The score card is one clickable button (#score-card → #score) that hosts the shell's #score-slot.
    const scoreCard = el.querySelector<HTMLButtonElement>('#score-card[data-action=dashboard-metric][data-page=score]')
    expect(scoreCard).not.toBeNull()
    expect(scoreCard!.querySelector('#score-slot')).not.toBeNull()
    // The duplicated hour tiles and the 已完成 card are gone.
    expect(el.querySelector('.hours-metrics')).toBeNull()
    expect(el.querySelector('[data-page=tasks][data-scope=done]')).toBeNull()
  })

  it('keeps the page usable when the pipeline read fails (error shown, nothing crashes)', async () => {
    const transport = (async (action: string) => {
      if (action === 'pipeline-state') throw new Error('面板读取失败')
      return { bugs: [], tasks: [] }
    }) as WorkspaceTransport
    const el = mount(transport)
    await new Promise(r => setTimeout(r, 30))
    await nextTick()
    expect(el.textContent).toContain('面板读取失败')
    expect(el.querySelector('#score-slot')).not.toBeNull()
  })
})
