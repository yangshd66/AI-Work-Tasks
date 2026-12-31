/* @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { mountTasks } from './mount'
import { resetAppPinia } from '../../app/pinia'
import { useTasksStore } from './store'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import type { TaskDetail, TaskRow } from './types'

/* Mount the real 我的任务 page on jsdom through the same ``mountTasks`` the legacy shell calls.
 * The shell owns the detail request and the legacy form, so the test plays the shell: ``resume`` →
 * read the detail → ``showDetail`` → fill ``#task-legacy-slot``. Verifies the contract the shell
 * relies on: the slot is rendered before ``showDetail`` resolves and is never patched afterwards,
 * buttons keep ``data-action`` for the legacy dispatcher, filters do not issue requests. */

const today = '2026-12-29'
const rows: TaskRow[] = [
  { key: 'zt-18', id: '18', name: '修复登录', stage: 'dev', status: 'doing', project: '智算平台', week: '2026-12-28', estimate: 8, consumed: 3, remaining: 5, profile_id: 'p1' },
  { key: 'local-7', id: '7', name: '整理文档', stage: 'dev', status: 'wait', project: '', deadline: '2026-12-31' }
]
const detail: TaskDetail = { ...rows[0]!, key: 'zt-18', revision: 'r1', project: '智算平台', history: [{ role: 'dev', text: '开始处理', time: '2026-12-29 09:00' }] }
const seed = { tasks: rows, profiles: [{ id: 'p1', name: '智算平台' }], role: 'dev', today, week: '2026-12-28', zentaoReady: true, sync: null, tools: {} }
const hosts: HTMLElement[] = []
const mounts: ReturnType<typeof mountTasks>[] = []

function mount(transport: WorkspaceTransport) {
  setActivePinia(createPinia())
  const el = document.createElement('div')
  document.body.appendChild(el)
  hosts.push(el)
  const m = mountTasks(el, {}, transport, seed)
  mounts.push(m)
  return { el, m }
}

afterEach(() => {
  mounts.forEach(m => m.unmount()); mounts.length = 0
  hosts.forEach(h => h.remove()); hosts.length = 0
  // Every feature mount shares one Pinia (appPinia); a fresh one per test keeps cases independent.
  resetAppPinia()
  document.dispatchEvent(new Event('aiw:test-done'))
})

describe('tasks mount', () => {
  it('refreshes saved hours on the active list without counting a receipt twice', async () => {
    const draft = { task_id: '18', hours: 3, status: 'draft' }
    const written = { task_id: '18', hours: 2, status: 'written', log_id: 'l1' }
    const { el, m } = mount(async () => ({ date: today, draft: { rows: [draft, written] },
      logs: [{ id: 'l1', task_id: '18', hours: 2, work: '联调' }] }))
    await nextTick()
    await m.refreshHours()
    await m.rendered()
    expect(el.querySelector('.day-hours')?.textContent).toBe('2h+3h')
    draft.hours = 1
    await m.refreshHours()
    await m.rendered()
    expect(el.querySelector('.day-hours')?.textContent).toBe('2h+1h')
  })
  it('groups personal tasks by key, including local and storyless tasks, and follows deep links', async () => {
    const { el, m } = mount((async () => ({})) as WorkspaceTransport)
    const active: TaskRow = { ...rows[0]!, personal_scope: 'active', week: '', project_id: '12' }
    const history: TaskRow = { ...active, id: '30', key: 'zt-30', personal_scope: 'history', status: 'closed', week: '2026-10-12' }
    const personal = { ...seed, personalView: true, tasks: [
      active, active, history,
      { ...rows[1]!, personal_scope: 'active' as const },
      { ...active, id: '19', key: 'zt-19', profile_id: 'p2', project_id: '13' },
      { ...active, id: '20', key: 'zt-20', personal_scope: 'paused' as const, status: 'pause' },
      { ...active, id: '21', key: 'zt-21', personal_scope: 'pending' as const },
      { ...active, id: '22', key: 'zt-22', archived: true },
      { ...rows[0]!, key: 'zt-23' }
    ] }
    m.update(personal)
    await m.rendered()
    const store = useTasksStore()
    const tabs = el.querySelectorAll<HTMLButtonElement>('.scopes button')
    expect([...tabs].map(b => b.textContent)).toEqual(['进行中 3', '已暂停 1', '历史 1', '待确认 1'])
    expect(el.querySelectorAll('button.row')).toHaveLength(3)
    expect(el.querySelector('[data-id="zt-18"]')?.textContent).toContain('#18')
    expect(el.querySelector('[data-id="zt-19"]')?.textContent).toContain('#19')
    expect(el.querySelector('[data-id="local-7"]')?.textContent).toContain('本机')
    expect(store.projects.map(([value]) => value)).toEqual(['', 'profile-p1', 'unbound', 'profile-p2'])
    store.setFilter('project', 'profile-p2')
    expect(store.filtered.map(t => t.key)).toEqual(['zt-19'])
    store.setFilter('query', '#19')
    store.setWeek(seed.week)
    expect(store.groups.history).toHaveLength(0)
    expect(m.resume(history.key)).toBe(history.key)
    await m.showDetail(history.key, { ...detail, ...history })
    expect(store.scope).toBe('history')
    expect(store.filters.week).toBe('')
    expect(el.querySelector('button.row.selected')?.textContent).toContain('已关闭')
    expect(el.querySelector('[data-action="task-chat"]')?.getAttribute('data-id')).toBe('zt-30')
    expect(el.querySelector('[data-action="goto-project"]')?.getAttribute('data-scope')).toBe('history')
    expect(el.querySelector('[data-action="task-requirement"]')).toBeNull()
    await m.showDetail(history.key, { ...detail, ...history, remote_story_id: '74' })
    expect(el.querySelector('button[data-action="task-requirement"]')?.getAttribute('data-id')).toBe('zt-30')
    expect(el.querySelector('button[data-action="task-requirement"]')?.textContent).toBe('查看需求')
    tabs[1]!.click()
    await m.rendered()
    expect(store.filtered.map(t => t.key)).toEqual(['zt-20'])
    expect(el.querySelector<HTMLElement>('.task-hero')?.style.display).toBe('none')
    m.setDirty(true)
    await m.rendered()
    expect(el.querySelector<HTMLElement>('.task-hero')?.style.display).not.toBe('none')
    m.setDirty(false)
    tabs[3]!.click()
    await m.rendered()
    expect(store.filtered.map(t => t.key)).toEqual(['zt-21'])
    m.applyFilters({ scope: 'active' })
    expect(store.filtered).toHaveLength(3)
    m.update({ ...personal, tasks: [] })
    await m.rendered()
    expect(el.querySelector('.row')).toBeNull()
    expect(el.querySelector('.task-hero')).toBeNull()
    expect(el.querySelector('.scopes')?.textContent).toContain('进行中 0')
  })
  it('lists rows with data-action, selects the first row on resume and emits aiw:task-open', async () => {
    const calls: string[] = []
    const transport = (async (action: string) => { calls.push(action); return { date: today, draft: { rows: [] }, logs: [] } }) as WorkspaceTransport
    const opened: string[] = []
    document.addEventListener('aiw:task-open', e => opened.push((e as CustomEvent<{ key: string }>).detail.key))
    const { el, m } = mount(transport)
    await nextTick(); await new Promise(r => setTimeout(r, 10))
    const buttons = [...el.querySelectorAll<HTMLButtonElement>('button.row')]
    expect(buttons.map(b => b.textContent)).toEqual(expect.arrayContaining([expect.stringContaining('修复登录'), expect.stringContaining('整理文档')]))
    expect(buttons[0]!.dataset.action).toBe('detail')
    // The shell opens the first row after mounting (no request from Vue, no event either).
    expect(m.resume()).toBe('zt-18')
    await nextTick()
    expect(el.querySelector('button.row.selected')?.textContent).toContain('修复登录')
    expect(opened).toEqual([])
    expect(calls.filter(c => c === 'day-state')).toHaveLength(1)
  })

  it('renders hero + legacy slot on showDetail and never patches the slot content afterwards', async () => {
    const transport = (async () => ({})) as WorkspaceTransport
    const { el, m } = mount(transport)
    await nextTick()
    expect(m.resume('')).toBe('zt-18')
    await nextTick()
    expect(el.textContent).toContain('正在读取任务')
    await m.showDetail('zt-18', detail)
    const slot = el.querySelector<HTMLElement>('#task-legacy-slot')
    expect(slot).not.toBeNull()
    expect(el.querySelector('.task-hero h2')?.textContent).toContain('修复登录')
    for (const a of ['finish', 'develop', 'task-chat', 'config', 'archive', 'task-delete', 'goto-project']) expect(el.querySelector(`#detail [data-action=${a}]`), a).not.toBeNull()
    // 6.0: the footer (save state + save / cancel / restore) is Vue and follows the shell's dirty flag.
    const footer = el.querySelector('#detail footer')!
    expect(footer).not.toBeNull()
    expect(footer.querySelector('#save-state')?.textContent).toBe('已保存在本机')
    expect(footer.querySelector('[data-action="save"]')?.textContent).toContain('保存')
    expect(footer.querySelector('[data-action="cancel-new"]')).toBeNull()
    m.setDirty(true)
    await nextTick()
    expect(footer.querySelector('#save-state')?.textContent).toBe('有未保存的修改')
    m.setDirty(false)
    await nextTick()
    // An archived task offers restore only.
    await m.showDetail('zt-18', { ...detail, archived: true })
    expect(el.querySelector('#detail footer [data-action="restore"]')).not.toBeNull()
    expect(el.querySelector('#detail footer [data-action="save"]')).toBeNull()
    await m.showDetail('zt-18', detail)
    expect(el.querySelector('#detail footer [data-action="save"]')).not.toBeNull()
    // The shell fills the slot with the legacy form; a later Vue update (sync seed, day hours) must keep it.
    const form = document.createElement('form'); form.id = 'legacy-form'; form.innerHTML = '<input name="name" value="未保存的输入">'
    slot!.appendChild(form)
    m.update({ ...seed, sync: { at: '2026-12-29T10:00:00', ok: true } as never })
    await m.rendered()
    expect(el.querySelector<HTMLInputElement>('#legacy-form input')?.value).toBe('未保存的输入')
    // Re-opening the same task (refresh) keeps the detail, so the slot is not torn down either.
    await m.showDetail('zt-18', { ...detail, name: '修复登录（改）' })
    expect(el.querySelector('.task-hero h2')?.textContent).toContain('修复登录（改）')
    expect(el.querySelector('#legacy-form')).not.toBeNull()
  })

  it('shows the error instead of the form when the detail read fails', async () => {
    const transport = (async () => ({})) as WorkspaceTransport
    const { el, m } = mount(transport)
    await nextTick()
    expect(m.resume('')).toBe('zt-18')
    await nextTick()
    expect(el.textContent).toContain('正在读取任务')
    await m.showDetail('zt-18', null, '任务读取失败。')
    expect(el.textContent).toContain('任务读取失败。')
    expect(el.querySelector('#task-legacy-slot')).toBeNull()
    // Resume keeps the failed selection (the shell decides whether to retry); selecting again reloads.
    expect(m.resume()).toBe('')
    m.select('zt-18')
    await nextTick()
    expect(el.textContent).toContain('正在读取任务')
  })

  it('opens the legacy new-task form via select("") and leaves it on resume', async () => {
    const transport = (async () => ({})) as WorkspaceTransport
    const { el, m } = mount(transport)
    await nextTick()
    m.select('')
    await nextTick()
    expect(el.querySelector('.task-hero h2')?.textContent).toBe('新建任务')
    expect(el.querySelector('#task-legacy-slot')).not.toBeNull()
    expect(el.querySelector('#legacy-form')).toBeNull()
    // New-task footer: cancel + create (primary), never save / restore.
    const footer = el.querySelector('#detail footer')!
    expect(footer.querySelector('#save-state')?.textContent).toBe('尚未创建')
    expect(footer.querySelector('[data-action="cancel-new"]')).not.toBeNull()
    expect(footer.querySelector('[data-action="save"]')?.textContent).toContain('创建任务')
    expect(footer.querySelector('[data-action="restore"]')).toBeNull()
    expect(m.resume()).toBe('zt-18')
    await nextTick()
    expect(el.textContent).toContain('正在读取任务')
  })

  it('filters and searches locally without any request', async () => {
    const calls: string[] = []
    const transport = (async (action: string) => { calls.push(action); return {} }) as WorkspaceTransport
    const { el } = mount(transport)
    await nextTick(); await new Promise(r => setTimeout(r, 10))
    calls.length = 0
    const store = useTasksStore()
    store.setFilter('query', '文档')
    await nextTick()
    expect(el.querySelectorAll('button.row')).toHaveLength(1)
    expect(el.textContent).toContain('整理文档')
    store.reset(); store.applyFilters({ scope: 'done' })
    await nextTick()
    expect(el.textContent).toContain('没有符合条件的任务')
    store.reset()
    store.setFilter('project', '智算平台')
    await nextTick()
    expect(el.querySelectorAll('button.row')).toHaveLength(1)
    expect(calls).toEqual([])
  })
})
