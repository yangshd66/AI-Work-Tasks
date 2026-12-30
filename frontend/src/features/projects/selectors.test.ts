import { describe, expect, it } from 'vitest'
import { buildProjectList, inherited, projectCard } from './selectors'
import { inWeekView, scopeOf, type ProjectListInput, type ProjectProfile, type ProjectTask } from './types'

const profiles: ProjectProfile[] = [
  { id: 'p1', project: 'Gridview', release: 'v2', product_id: '7', stack: 'Vue 3', start: '2026-12-01', end: '2026-12-31',
    sides: ['frontend', 'backend'], repositories: [{ name: 'web', side: 'frontend', local_path: '/code/web' }, { name: 'api', side: 'backend', url: 'x' }] },
  { id: 'n1', parent_id: 'p1', project: '节点 A', zentao_id: '31', status: 'done', start: '2026-12-05', end: '2026-12-10' },
  { id: 'n2', parent_id: 'p1', project: '节点 B', zentao_id: '32', auto: true, release: 'v2.1' },
  { id: 'n3', parent_id: 'p1', project: '节点 C', zentao_id: '33' },
  { id: 'p2', project: 'SACP', release: 'v1', status: 'archived' },
  { id: 'p3', project: 'Fabricview', product_id: '9', missing: ['分支', '仓库'] }
]
const tasks: ProjectTask[] = [
  { key: 't1', profile_id: 'p1', status: 'wait', task_week: '2026-12-28' },
  { key: 't2', profile_id: 'n1', status: 'done', task_week: '2026-12-21' },
  { key: 't3', profile_id: 'n2', status: 'doing', task_week: '2026-12-28' },
  { key: 't4', profile_id: 'p1', status: 'cancel', task_week: '2026-12-28' },
  { key: 't5', profile_id: 'p1', archived: true },
  { key: 't8', profile_id: 'n1', status: 'doing', task_week: '2026-12-14' },  // carried over from an earlier week
  { key: 't6', project: 'Legacy', project_id: '12' },
  { key: 't7', project: '禅道孤儿', status: 'done' }
]
const input: ProjectListInput = { profiles, tasks, defaults: { tool: 'codex', stack: '默认栈' }, toolOrder: ['codex', 'cli'], week: '2026-12-28' }

describe('project list selectors (admin: whole tree)', () => {
  it('splits active, archived and unbound', () => {
    const view = buildProjectList(input, '')
    expect(view.active.map(c => c.profile.id)).toEqual(['p1', 'p3'])
    expect(view.archived.map(c => c.profile.id)).toEqual(['p2'])
    expect(view.unbound.map(t => t.key)).toEqual(['t6', 't7'])
  })
  it('counts a main project as its own tasks plus every sub project task, de-duplicated', () => {
    const grid = buildProjectList(input, '').active[0]!
    // own: t1, t4 (t5 archived) · nodes: t2, t3, t8 → 5 unique keys
    expect(grid.taskCount).toBe(5)
    // unfinished: t1 (own), t3 (n2), t8 (n1, carried over) → 3; t2 done, t4 cancelled
    expect(grid.myOpen).toBe(3)
    // in the viewed week: t1, t3 (t8 is from an earlier week but still open → carried over counts too)
    expect(grid.weekOpen).toBe(3)
    expect(grid.allSubCount).toBe(3)
    expect(grid.doneSubCount).toBe(1)
    expect(grid.subProjects.map(s => s.profile.id)).toEqual(['n1', 'n2', 'n3'])
    expect(grid.subProjects.map(s => s.myOpen)).toEqual([1, 1, 0])
  })
  it('searches products and nodes; a hit inside a node keeps the product and filters its rows', () => {
    const byNode = buildProjectList(input, '节点 B')
    expect(byNode.active.map(c => c.profile.id)).toEqual(['p1'])
    expect(byNode.active[0]!.subProjects.map(s => s.profile.id)).toEqual(['n2'])
    expect(byNode.active[0]!.allSubCount).toBe(3)
    const byProduct = buildProjectList(input, 'sacp')
    expect(byProduct.archived.map(c => c.profile.id)).toEqual(['p2'])
    expect(byProduct.active).toEqual([])
    expect(buildProjectList(input, 'v2').active.map(c => c.profile.id)).toEqual(['p1'])
  })
  it('inherits tool and stack through the product chain, falling back to defaults', () => {
    expect(inherited(profiles, input.defaults, input.toolOrder, { id: 'n2', parent_id: 'p1', project: 'x' })).toEqual({ tool: 'codex', stack: 'Vue 3', model: '' })
    expect(inherited(profiles, input.defaults, input.toolOrder, { id: 'x', project: 'x', tool: 'cli' }).tool).toBe('cli')
    expect(inherited(profiles, {}, input.toolOrder, { id: 'x', project: 'x' }).tool).toBe('codex')
  })
  it('derives repo chips, side names and the missing-dot list from the profile', () => {
    const card = projectCard(input, profiles[0]!)
    expect(card.sideNames).toEqual(['前端', '后端'])
    expect(card.repos.map(r => [r.name, r.incomplete])).toEqual([['web', false], ['api', true]])
    expect(card.missing).toEqual([])
    expect(projectCard(input, profiles[5]!).missing).toEqual(['分支', '仓库'])
    expect(projectCard(input, profiles[5]!).repos[0]!.name).toBe('未指定技术栈')
  })
})

describe('project list selectors (dev: only my unfinished work)', () => {
  it('lists only main projects that carry one of my open tasks, carried-over weeks included', () => {
    const view = buildProjectList(input, '', true)
    expect(view.active.map(c => c.profile.id)).toEqual(['p1'])    // p3 has no task at all
    expect(view.archived).toEqual([])                              // maintenance view is admin-only
  })
  it('hides sub projects without my open tasks and keeps the ones that have them', () => {
    const grid = buildProjectList(input, '', true).active[0]!
    expect(grid.subProjects.map(s => s.profile.id)).toEqual(['n1', 'n2'])  // n3 has none
    expect(grid.allSubCount).toBe(3)                                     // the product still knows it has 3 nodes
  })
  it('de-duplicates the main project count across its sub projects', () => {
    const dup: ProjectTask[] = [...tasks, { key: 't3', profile_id: 'p1', status: 'doing', task_week: '2026-12-28' }]
    const grid = buildProjectList({ ...input, tasks: dup }, '', true).active[0]!
    expect(grid.taskCount).toBe(5)
  })
  it('keeps a product whose only open task is a carried-over node task', () => {
    const onlyCarried = tasks.filter(t => ['t2', 't8', 't5'].includes(t.key))
    const view = buildProjectList({ ...input, tasks: onlyCarried }, '', true)
    expect(view.active.map(c => c.profile.id)).toEqual(['p1'])
    expect(view.active[0]!.myOpen).toBe(1)
  })
  it('only offers unbound tasks that are still open', () => {
    const view = buildProjectList(input, '', true)
    expect(view.unbound.map(t => t.key)).toEqual(['t6'])           // t7 is done
  })
  it('still searches within the filtered tree', () => {
    expect(buildProjectList(input, '节点 A', true).active[0]!.subProjects.map(s => s.profile.id)).toEqual(['n1'])
    expect(buildProjectList(input, 'nothing-here', true).active).toEqual([])
  })
})

describe('task scope rules', () => {
  it('agrees with task-scope.js for open / done / cancelled / removed and week view', () => {
    expect(tasks.map(scopeOf)).toEqual(['open', 'done', 'open', 'cancelled', 'removed', 'open', 'open', 'done'])
    expect(inWeekView(tasks[0]!, '2026-12-28')).toBe(true)
    expect(inWeekView(tasks[0]!, '2026-12-21')).toBe(false)
    expect(inWeekView(tasks[4]!, '2026-12-28')).toBe(false)
    expect(inWeekView({ key: 'x', status: 'wait' }, '2026-12-28')).toBe(true)
  })
})
