import { describe, expect, it } from 'vitest'
import { bugLabel, candidateHint, candidateLabel, candidatePicker, defaultFilters, detailFacts, filterBugs, filterOptions, isClosed, ownerName, scopeCounts, stepLabel, validateResolve } from './selectors'
import type { BugCandidate, BugRow } from './types'

function bug(over: Partial<BugRow> = {}): BugRow {
  return { id: '77', title: '登录失败', raw_status: 'active', severity: '严重', pri: 'P1', status: '激活', ...over }
}
const profiles = [{ id: 'p1', name: '智算平台' }, { id: 'n1', name: '智算一体化 2.3' }]

describe('bugs selectors', () => {
  it('derives one status label / tone per Bug, resolution wins over raw status', () => {
    expect(bugLabel(bug())).toEqual({ label: '激活', tone: 'doing' })
    expect(bugLabel(bug({ raw_status: 'resolved' }))).toEqual({ label: '已解决', tone: 'done' })
    expect(bugLabel(bug({ resolution: 'fixed' }))).toEqual({ label: '已解决', tone: 'done' })
    expect(bugLabel(bug({ raw_status: 'closed' }))).toEqual({ label: '已关闭', tone: 'closed' })
    expect(isClosed(bug({ raw_status: 'closed' }))).toBe(true)
  })

  it('splits Bugs into active / resolved / closed the same way the legacy scopes did', () => {
    const rows = [bug(), bug({ id: '1', raw_status: 'resolved' }), bug({ id: '2', raw_status: 'closed' }), bug({ id: '3', resolution: 'fixed' })]
    expect(scopeCounts(rows)).toEqual({ active: 1, resolved: 2, closed: 1 })
    expect(filterBugs(rows, { ...defaultFilters(), scope: 'resolved' }, profiles).map(b => b.id)).toEqual(['1', '3'])
    expect(filterBugs(rows, { ...defaultFilters(), scope: '' }, profiles)).toHaveLength(4)
  })

  it('filters by project / severity / priority / status and searches id, title and bound task', () => {
    const rows = [
      bug({ owner: { profile_id: 'p1' }, bound: { key: 'zt-18', task_id: '18', name: '修复登录', step: 'fix' } }),
      bug({ id: '78', title: '导出空文件', severity: '一般', pri: 'P3', owner: { profile_id: 'n1' } })
    ]
    const f = defaultFilters()
    expect(filterBugs(rows, { ...f, scope: '' }, profiles)).toHaveLength(2)
    expect(filterBugs(rows, { ...f, scope: '', project: '智算一体化 2.3' }, profiles).map(b => b.id)).toEqual(['78'])
    expect(filterBugs(rows, { ...f, scope: '', severity: '严重' }, profiles).map(b => b.id)).toEqual(['77'])
    expect(filterBugs(rows, { ...f, scope: '', pri: 'P3' }, profiles).map(b => b.id)).toEqual(['78'])
    expect(filterBugs(rows, { ...f, scope: '', status: '激活' }, profiles)).toHaveLength(2)
    expect(filterBugs(rows, { ...f, scope: '', query: '修复登录' }, profiles).map(b => b.id)).toEqual(['77'])
    expect(filterBugs(rows, { ...f, scope: '', query: '78' }, profiles).map(b => b.id)).toEqual(['78'])
    expect(ownerName(rows[0]!, profiles)).toBe('智算平台')
    expect(ownerName(bug({ product: '旧产品' }), profiles)).toBe('旧产品')
  })

  it('offers only the project / severity / priority / status values that occur', () => {
    const o = filterOptions([bug(), bug({ id: '78', severity: '致命', pri: 'P4' }), bug({ id: '79', raw_status: 'closed' })], profiles)
    expect(o.severities).toEqual(['致命', '严重'])
    expect(o.pris).toEqual(['P1', 'P4'])
    expect(o.statuses).toEqual(['激活', '已关闭'])
    expect(o.projects).toEqual([])
  })

  it('orders bind candidates open-first and marks closed ones unselectable', () => {
    const tasks: BugCandidate[] = [
      { key: 'zt-1', name: '已完成', source: 'zentao', status: 'done', project: '', deadline: '', selectable: false, bug: '' },
      { key: 'local-a', name: '修 Bug', source: 'local', status: '', project: '', deadline: '', selectable: true, bug: '' }
    ]
    const picker = candidatePicker(tasks, '')
    expect(picker.items.map(t => t.key)).toEqual(['local-a', 'zt-1'])
    expect(picker.openCount).toBe(1)
    expect(picker.closedCount).toBe(1)
    expect(candidateLabel(tasks[1]!)).toBe('本地 · 修 Bug')
    expect(candidateLabel({ ...tasks[0]!, deadline: '2026-02-01' })).toContain('#1 已完成（已完成） · 截止 02-01')
    expect(candidateHint(picker, 1)).toContain('可选 1 个')
    expect(candidateHint({ items: [], openCount: 0, closedCount: 0 }, 0)).toContain('还没有可选任务')
  })

  it('renders detail facts, step names and validates the resolve form', () => {
    expect(detailFacts({ ...bug(), module: '登录', opened_by: '张三', opened_at: '2026-01-02', assigned_to: '李四' }).map(f => f[0]))
      .toEqual(['严重程度', '优先级', '状态', '模块', '创建人', '创建日期', '负责人'])
    expect(stepLabel('fix')).toBe('已修复')
    expect(stepLabel('done')).toBe('')
    expect(validateResolve({ comment: '  ' })).toContain('请填写处理记录')
    expect(validateResolve({ comment: '根因：空指针' })).toBe('')
  })
})
