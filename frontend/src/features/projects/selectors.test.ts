import { describe, expect, it } from 'vitest'
import { buildProjectList, inherited, projectCard } from './selectors'
import { inWeekView, scopeOf, type ProjectListInput, type ProjectProfile, type ProjectTask } from './types'

const profiles: ProjectProfile[] = [
  { id: 'p1', project: 'Gridview', release: 'v2', product_id: '7', stack: 'Vue 3', start: '2026-12-01', end: '2026-12-31',
    sides: ['frontend', 'backend'], repositories: [{ name: 'web', side: 'frontend', local_path: '/code/web' }, { name: 'api', side: 'backend', url: 'x' }] },
  { id: 'n1', parent_id: 'p1', project: '节点 A', zentao_id: '31', status: 'done', start: '2026-12-05', end: '2026-12-10' },
  { id: 'n2', parent_id: 'p1', project: '节点 B', zentao_id: '32', auto: true, release: 'v2.1' },
  { id: 'p2', project: 'SACP', release: 'v1', status: 'archived' },
  { id: 'p3', project: 'Fabricview', product_id: '9', missing: ['分支', '仓库'] }
]
const tasks: ProjectTask[] = [
  { key: 't1', profile_id: 'p1', status: 'wait', task_week: '2026-12-28' },
  { key: 't2', profile_id: 'n1', status: 'done', task_week: '2026-12-21' },
  { key: 't3', profile_id: 'n2', status: 'doing', task_week: '2026-12-28' },
  { key: 't4', profile_id: 'p1', status: 'cancel', task_week: '2026-12-28' },
  { key: 't5', profile_id: 'p1', archived: true },
  { key: 't6', project: 'Legacy', project_id: '12' },
  { key: 't7', project: '禅道孤儿' }
]
const input: ProjectListInput = { profiles, tasks, defaults: { tool: 'codex', stack: '默认栈' }, toolOrder: ['codex', 'cli'], week: '2026-12-28' }

describe('project list selectors', () => {
  it('splits active, archived and unbound, and counts open tasks for the week', () => {
    const view = buildProjectList(input, '')
    expect(view.active.map(c => c.profile.id)).toEqual(['p1', 'p3'])
    expect(view.archived.map(c => c.profile.id)).toEqual(['p2'])
    expect(view.unbound.map(t => t.key)).toEqual(['t6', 't7'])
    const grid = view.active[0]!
    expect(grid.taskCount).toBe(2)             // t1 + t4 (archived t5 excluded; node tasks are the node's)
    expect(grid.weekOpen).toBe(1)               // t1 only: t4 cancelled, t2 done
    expect(grid.allSubCount).toBe(2)
    expect(grid.doneSubCount).toBe(1)
    expect(grid.subProjects.map(s => s.profile.id)).toEqual(['n1', 'n2'])
  })
  it('searches products and nodes; a hit inside a node keeps the product and filters its rows', () => {
    const byNode = buildProjectList(input, '节点 B')
    expect(byNode.active.map(c => c.profile.id)).toEqual(['p1'])
    expect(byNode.active[0]!.subProjects.map(s => s.profile.id)).toEqual(['n2'])
    expect(byNode.active[0]!.allSubCount).toBe(2)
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
    expect(projectCard(input, profiles[4]!).missing).toEqual(['分支', '仓库'])
    expect(projectCard(input, profiles[4]!).repos[0]!.name).toBe('未指定技术栈')
  })
  it('lays node bars on the product timeline and labels the axis with its span', () => {
    const card = projectCard(input, profiles[0]!)
    expect(card.axis).toEqual(['2026-12-01', '2026-12-31'])
    const [a, b] = card.subProjects
    // n1: 12-05..12-10 on a 12-01..12-31 axis → starts at 4/30, spans 5/30.
    expect(a!.left).toBeCloseTo((4 / 30) * 100, 5)
    expect(a!.width).toBeCloseTo((5 / 30) * 100, 5)
    expect(b!.left).toBe(0)
    expect(b!.width).toBe(100)                   // undated node → full track
  })
})

describe('task scope rules', () => {
  it('agrees with task-scope.js for open / done / cancelled / removed and week view', () => {
    expect(tasks.map(scopeOf)).toEqual(['open', 'done', 'open', 'cancelled', 'removed', 'open', 'open'])
    expect(inWeekView(tasks[0]!, '2026-12-28')).toBe(true)
    expect(inWeekView(tasks[0]!, '2026-12-21')).toBe(false)
    expect(inWeekView(tasks[4]!, '2026-12-28')).toBe(false)
    expect(inWeekView({ key: 'x', status: 'wait' }, '2026-12-28')).toBe(true)
  })
})
