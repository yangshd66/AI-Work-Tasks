import { describe, expect, it } from 'vitest'
import { boardRows, buildDashboard, bugActive, dateLabel, dueItems, greeting, hoursTrend, mondayOf, openRows, shiftDay, todoItems, weekLabel } from './selectors'
import type { BoardRow, BugRow, DashboardInput } from './types'

const row = (patch: Partial<BoardRow>): BoardRow => ({ key: 'zt-1', name: '任务', stage: 'dev', week: '2026-01-05', status: 'doing', estimate: 8, consumed: 3, remaining: 5, ...patch })
const bug = (patch: Partial<BugRow>): BugRow => ({ id: '77', title: '白屏', status: '激活', raw_status: 'active', ...patch })

describe('date helpers', () => {
  it('finds the Monday of a week and shifts days across month boundaries', () => {
    expect(mondayOf('2026-01-11')).toBe('2026-01-05')   // Sunday → previous Monday
    expect(mondayOf('2026-01-05')).toBe('2026-01-05')
    expect(shiftDay('2026-01-31', 1)).toBe('2026-02-01')
    expect(shiftDay('2026-03-01', -1)).toBe('2026-02-28')
  })
  it('labels the week and the day in Chinese', () => {
    expect(weekLabel('2026-01-05')).toBe('1/5 – 1/11')
    expect(dateLabel('2026-01-07')).toBe('1月7日 周三')
    expect(greeting(9)).toBe('上午好')
    expect(greeting(23)).toBe('晚上好')
    expect(greeting(3)).toBe('夜深了')
  })
})

describe('hours trend', () => {
  it('totals Monday–Sunday and compares with the week before', () => {
    const hours = { '2026-01-05': 2, '2026-01-06': 6, '2025-12-29': 8 }
    const t = hoursTrend(hours, '2026-01-05')
    expect(t.values).toEqual([2, 6, 0, 0, 0, 0, 0])
    expect(t.total).toBe(8)
    expect(t.note).toBe('与上周持平')
    expect(hoursTrend({ '2026-01-05': 4, '2025-12-29': 8 }, '2026-01-05').note).toBe('较上周-50%')
    expect(hoursTrend({ '2026-01-05': 4 }, '2026-01-05').note).toBe('上周无记录')
    expect(hoursTrend({}, '2026-01-05').note).toBe('暂无对比')
  })
})

describe('dashboard rules', () => {
  it('uses the task list scope: carried-over open rows count as 进行中, finished history as 已完成', () => {
    const rows = [
      row({ key: 'a', week: '2026-01-05', status: 'doing' }),
      row({ key: 'b', week: '2025-12-22', status: 'doing' }),          // carried over
      row({ key: 'c', week: '2025-12-22', status: 'done' }),           // finished history
      row({ key: 'd', week: '2026-02-02', status: 'wait' }),           // future week → not in view
      row({ key: 'e', week: '2026-01-05', status: 'cancel' }),
    ]
    const shown = boardRows(rows, '2026-01-05')
    expect(shown.map(r => r.key).sort()).toEqual(['a', 'b', 'c', 'e'])
    expect(openRows(shown).map(r => r.key).sort()).toEqual(['a', 'b'])
  })
  it('puts active Bugs before tasks in 待我处理 and keeps the limit', () => {
    const items = todoItems([row({ key: 't1' }), row({ key: 't2', status: 'done' })], [bug({}), bug({ id: '78', raw_status: 'resolved', resolution: 'fixed' })], 5)
    expect(items.map(i => i.kind + ':' + i.key)).toEqual(['bug:77', 'task:t1'])
  })
  it('treats resolved / closed Bugs as not active', () => {
    expect(bugActive(bug({}))).toBe(true)
    expect(bugActive(bug({ raw_status: 'resolved' }))).toBe(false)
    expect(bugActive(bug({ raw_status: 'closed' }))).toBe(false)
    expect(bugActive(bug({ raw_status: 'active', resolution: 'fixed' }))).toBe(false)
  })
  it('lists open rows whose deadline is within the next days or overdue', () => {
    const due = dueItems([row({ key: 'x', deadline: '2026-01-06' }), row({ key: 'y', deadline: '2026-02-01' }), row({ key: 'z', deadline: '2025-12-01', status: 'done' })], '2026-01-05', 3)
    expect(due.map(r => r.key)).toEqual(['x'])
  })
})

describe('buildDashboard', () => {
  const base: DashboardInput = {
    tasks: [], pipeline: { rows: [row({ key: 'a' }), row({ key: 'b', week: '2025-12-22', status: 'doing' }), row({ key: 'c', week: '2025-12-22', status: 'done' })], hours: { '2026-01-05': 2, '2026-01-07': 6 } },
    usage: { today: 6, week: 8, month: 40 }, chats: { count: 2, running: 0, recent: [] },
    bugs: { bugs: [bug({}), bug({ id: '78', raw_status: 'closed' })], tasks: [] }, sync: { at: '2026-01-07T09:00:00', ok: true, steps: { tasks: { ok: true, message: '已更新 1 项' } } },
    role: 'qa', today: '2026-01-07', week: '2026-01-05', zentaoReady: true
  }
  it('keeps only active personal tasks even when the cached board differs, without losing recorded hours', () => {
    const active = { ...row({ key: 'zt-90' }), personal_scope: 'active' as const }
    const input: DashboardInput = { ...base, role: 'dev', personalView: true, tasks: [
      active, active, { ...active, key: 'local-3' },
      { ...active, key: 'zt-91', personal_scope: 'paused' },
      { ...active, key: 'zt-92', personal_scope: 'pending' },
      { ...active, key: 'zt-93', personal_scope: 'history' },
      { ...active, key: 'zt-94', archived: true }
    ] }
    const view = buildDashboard(input)
    expect(view.heroTitle).toContain('「我的任务」中有 2 项待推进')
    expect(view.metrics[0]).toMatchObject({ value: '2', link: { page: 'tasks', scope: 'active' } })
    expect(view.weekRows.map(t => t.key)).toEqual(['zt-90', 'local-3'])
    expect(view.todo.map(t => t.key)).toEqual(['77', 'zt-90', 'local-3'])
    expect(view.todo[1]?.name).toContain('#90')
    expect(view.week.value).toBe('8h')
    expect(view.trend.total).toBe(8)
    expect(buildDashboard({ ...input, tasks: [] }).weekRows).toEqual([])
    expect(buildDashboard({ ...input, role: 'admin' }).weekRows.map(t => t.key)).toEqual(['a', 'b'])
  })
  it('counts tasks, Bugs and hours with the same numbers as the lists and the status bar', () => {
    const v = buildDashboard(base, new Date('2026-01-07T10:00:00'))
    expect(v.roleName).toBe('测试')
    expect(v.heroTitle).toBe('上午好，今天有 2 项任务等你推进')
    expect(v.metrics.map(m => m.id)).toEqual(['tasks', 'hours', 'bugs', 'score'])
    expect(v.metrics.find(m => m.id === 'tasks')?.value).toBe('2')
    expect(v.metrics.find(m => m.id === 'hours')?.value).toBe('8h')
    expect(v.metrics.find(m => m.id === 'bugs')?.value).toBe('1')
    expect(v.metrics.find(m => m.id === 'bugs')?.note).toBe('共 2 个，1 个已解决或关闭')
    expect(v.week.value).toBe('8h')
    expect(v.today.value).toBe('6h')
    expect(v.month.value).toBe('40h')
    expect(v.trend.total).toBe(8)
    expect(v.sync.updatedAt).toBe(new Date('2026-01-07T09:00:00').getTime())
    expect(v.sync.error).toBe('')
  })
  it('every metric card links to the list it counts, with the scope preselected', () => {
    const v = buildDashboard(base)
    const links = Object.fromEntries(v.metrics.map(m => [m.id, m.link]))
    expect(links.tasks).toEqual({ page: 'tasks', scope: 'open', week: '2026-01-05' })
    expect(links.hours).toEqual({ page: 'tasks', scope: 'open', week: '2026-01-05' })
    expect(links.bugs).toEqual({ page: 'bugs', scope: 'active' })
    // The score card is a real route (#score) so the card click, a refresh and Back all resolve.
    expect(links.score).toEqual({ page: 'score' })
  })
  it('reports a partially failed sync as an error while keeping the last update time', () => {
    const v = buildDashboard({ ...base, sync: { at: '2026-01-07T09:00:00', ok: false, steps: { bugs: { ok: false, message: '数据库繁忙' } } } })
    expect(v.sync.error).toBe('数据库繁忙')
    expect(v.sync.updatedAt).toBe(new Date('2026-01-07T09:00:00').getTime())
  })
  it('tells the user what is missing before the first sync and never names a dev-only perspective', () => {
    const v = buildDashboard({ ...base, zentaoReady: false, sync: null, role: 'product' })
    expect(v.missingSetup).toEqual(['禅道连接'])
    expect(v.roleName).toBe('产品')
    expect(v.sync.updatedAt).toBe(0)
  })
})
