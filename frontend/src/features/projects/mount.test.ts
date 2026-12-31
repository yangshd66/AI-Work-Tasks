/* @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import ProjectList from './components/ProjectList.vue'
import { useProjectsStore, type ProjectsSnapshot } from './store'

/* Mount the real project list on jsdom. Verifies the two audience modes (dev: only projects with my
 * open tasks, no maintenance buttons; admin: whole tree with maintenance), the compact row markup
 * (no timeline), the de-duplicated counts and the 新增任务 entry points. */

let app: ReturnType<typeof createApp> | null = null
const hosts: HTMLElement[] = []

const profiles = [
  { id: 'p1', project: 'Gridview', product_id: '7', release: 'v2', stack: 'Vue 3', start: '2026-12-01', end: '2026-12-31', sides: ['frontend', 'backend'],
    repositories: [{ name: 'web', side: 'frontend', local_path: '/code/web' }] },
  { id: 'n1', parent_id: 'p1', project: '节点 A', zentao_id: '31' },
  { id: 'n2', parent_id: 'p1', project: '节点 B', zentao_id: '32' },
  { id: 'p2', project: 'SACP', product_id: '9' },
  { id: 'p3', project: 'Old', product_id: '11', status: 'archived' }
] as never[]
const tasks = [
  { key: 'zt-1', profile_id: 'p1', status: 'doing', task_week: '2026-12-28', name: '登录页' },
  { key: 'zt-2', profile_id: 'n1', status: 'wait', task_week: '2026-12-14', name: '接口联调' },
  { key: 'zt-3', profile_id: 'n2', status: 'done', task_week: '2026-12-28', name: '样式修复' },
  { key: 'local-1', project: 'Legacy', project_id: '12', status: 'wait', name: '孤儿' }
] as never[]

function mount(role: 'dev' | 'admin', query = '') {
  const el = document.createElement('div')
  document.body.appendChild(el)
  hosts.push(el)
  app = createApp({ render: () => h(ProjectList, { icons: {} }) })
  app.use(createPinia())
  app.mount(el)
  const snapshot: ProjectsSnapshot = { profiles, tasks, defaults: {}, toolOrder: ['codex'], week: '2026-12-28', role, tools: { codex: 'Codex' } }
  useProjectsStore().replace(snapshot)
  if (query) useProjectsStore().setQuery(query)
  return el
}

afterEach(() => { app?.unmount(); app = null; hosts.forEach(h => h.remove()); hosts.length = 0 })

describe('project list mount', () => {
  it('derives products from distinct personal tasks and keeps unresolved work accessible by task key', async () => {
    const el = mount('dev')
    const store = useProjectsStore()
    const active = { key: 'zt-81', profile_id: 'n1', name: '联调', personal_scope: 'active' as const }
    store.replace({ ...store.snapshot, personalView: true, tasks: [
      active, active,
      { ...active, key: 'zt-82', profile_id: 'n2', personal_scope: 'paused' },
      { ...active, key: 'zt-83', profile_id: 'p2', personal_scope: 'history', status: 'done' },
      { ...active, key: 'zt-84', profile_id: 'p2', personal_scope: 'pending' },
      { ...active, key: 'zt-85', profile_id: 'p2', personal_scope: 'pending' },
      { ...active, key: 'local-86', profile_id: '' },
      { ...active, key: 'zt-87', profile_id: 'missing' },
      { ...active, key: 'zt-88', profile_id: 'p2', archived: true },
      { key: 'zt-89', profile_id: 'p2' }
    ] })
    await nextTick()
    const tabs = el.querySelectorAll<HTMLButtonElement>('.scopes button')
    expect([...tabs].map(b => b.textContent)).toEqual(['进行中 3', '已暂停 1', '历史 1', '待确认 2'])
    expect(el.querySelectorAll('.project-group')).toHaveLength(1)
    expect(el.querySelector('.project-count')?.textContent).toContain('1 项进行中任务')
    expect(el.querySelector('.repo-chip')?.textContent).toBe('web')
    expect(el.querySelectorAll('.sub-project')).toHaveLength(1)
    expect(el.querySelector('.sub-project')?.textContent).toContain('节点 A')
    expect(el.querySelector('.sub-project')?.textContent).toContain('1 项进行中任务')
    expect(el.querySelector('[data-action="project-bind"]')).toBeNull()
    expect(el.querySelectorAll('[data-action="project-detail"]')).toHaveLength(2)
    store.setQuery('节点 B')
    await nextTick()
    expect(el.querySelector('.project-group')).toBeNull()
    store.setQuery('')
    tabs[1]!.click()
    await nextTick()
    expect(el.querySelector('.sub-project[data-scope="paused"]')?.textContent).toContain('节点 B')
    tabs[2]!.click()
    await nextTick()
    expect(el.querySelector('[data-action="project-open"][data-scope="history"]')?.getAttribute('data-id')).toBe('p2')
    tabs[3]!.click()
    await nextTick()
    expect(el.querySelector('.project-group')).toBeNull()
    expect(el.textContent).toContain('#84')
    expect(el.textContent).toContain('#85')
    expect(el.querySelector('[data-action="project-detail"][data-id="zt-84"]')).not.toBeNull()
    store.replace({ ...store.snapshot, role: 'admin' })
    await nextTick()
    expect(el.querySelector('.scopes')).toBeNull()
    expect(el.querySelector('[data-action="profile"]')).not.toBeNull()
  })
  it('dev: lists only products with my open tasks, nests the sub projects that have them, no maintenance', async () => {
    const el = mount('dev')
    await nextTick()
    const rows = [...el.querySelectorAll('.project-row')].map(r => r.getAttribute('data-project'))
    expect(rows).toEqual(['p1'])                                  // p2 has no task, p3 archived
    const subs = [...el.querySelectorAll('.sub-project')].map(r => r.getAttribute('data-id'))
    expect(subs).toEqual(['n1'])                                   // n2 only has a done task
    // Main project count = own + sub tasks, de-duplicated; 未完成 shows my open count.
    expect(el.querySelector('.project-row[data-project=p1] .project-count')!.textContent).toContain('2')
    // Maintenance actions are admin-only.
    expect(el.querySelector('[data-action=profile-archive]')).toBeNull()
    expect(el.querySelector('[data-action=profile-sub]')).toBeNull()
    expect(el.querySelector('[data-action=profile]')).toBeNull()
    expect(el.querySelector('[data-action=profile-reopen]')).toBeNull()
    // 新增任务 entries exist (page header + per row), and the timeline is gone.
    expect(el.querySelector('[data-action=task-new]')).not.toBeNull()
    expect(el.querySelector('.project-row[data-project=p1] [data-action=task-new-in]')).not.toBeNull()
    expect(el.querySelector('.tl-track, .tl-axis')).toBeNull()
    expect(el.querySelector('.sub-project [data-action=task-new-in][data-id=n1]')).not.toBeNull()
    // Unbound list offers only open tasks.
    expect(el.querySelector('[data-action=project-bind][data-id=local-1]')).not.toBeNull()
  })

  it('dev: the 新增任务 button inside a sub project row reaches the legacy document-level dispatcher', async () => {
    const el = mount('dev')
    await nextTick()
    // The legacy shell listens on ``document`` and resolves the nearest ``[data-action]`` ancestor. A
    // ``@click.stop`` anywhere on the way (the regression) would make this listener never fire.
    const seen: { action: string | null; id: string | null }[] = []
    const listener = (e: Event) => {
      const hit = (e.target as Element | null)?.closest('[data-action]')
      if (hit) seen.push({ action: hit.getAttribute('data-action'), id: hit.getAttribute('data-id') })
    }
    document.addEventListener('click', listener)
    try {
      el.querySelector<HTMLElement>('.sub-project[data-id=n1] [data-action=task-new-in]')!.click()
      await nextTick()
      // The button itself is dispatched (not its row): the action is task-new-in on the sub project.
      expect(seen).toEqual([{ action: 'task-new-in', id: 'n1' }])
      // Clicking the row body still opens the sub project.
      el.querySelector<HTMLElement>('.sub-project[data-id=n1] .sub-body')!.click()
      expect(seen[1]).toEqual({ action: 'project-open', id: 'n1' })
      // Dev role: no maintenance control is rendered inside the row, so none can be dispatched.
      expect(el.querySelector('.sub-project [data-action=profile]')).toBeNull()
      expect(el.querySelector('.sub-project [data-action=profile-finish]')).toBeNull()
    } finally {
      document.removeEventListener('click', listener)
    }
  })

  it('admin: sees the whole tree with maintenance actions and the archived section', async () => {
    const el = mount('admin')
    await nextTick()
    const rows = [...el.querySelectorAll('#project-list > .project-list .project-row')].map(r => r.getAttribute('data-project'))
    expect(rows).toEqual(['p1', 'p2'])
    expect(el.querySelector('.archived-projects .project-row[data-project=p3]')).not.toBeNull()
    expect(el.querySelectorAll('.sub-project').length).toBe(2)     // both nodes listed for admins
    expect(el.querySelector('[data-action=profile-archive][data-id=p1]')).not.toBeNull()
    expect(el.querySelector('[data-action=profile-sub][data-id=p1]')).not.toBeNull()
    expect(el.querySelector('[data-action=profile-finish][data-id=n1]')).not.toBeNull()
    expect(el.querySelector('.archived-projects')).not.toBeNull()
  })

  it('search narrows the list and the empty state explains the dev filter', async () => {
    const el = mount('dev', 'gridview')
    await nextTick()
    expect(el.querySelectorAll('.project-row').length).toBe(1)
    useProjectsStore().setQuery('nope')
    await nextTick()
    expect(el.querySelector('.blank')!.textContent).toContain('没有匹配的产品')
    expect(el.querySelector('.blank')!.textContent).toContain('只显示您有未完成任务的产品')
    expect(el.querySelector('.blank [data-action=task-new]')).not.toBeNull()
    useProjectsStore().setQuery('')
    useProjectsStore().replace({ profiles: [], tasks: [], defaults: {}, toolOrder: [], week: '2026-12-28', role: 'dev', tools: {} })
    await nextTick()
    expect(el.querySelector('.blank')!.textContent).toContain('还没有与您相关的项目')
  })
})
