import type { Completion, WorkIndexResponse, WorkItem, WorkScope } from './types'

const STATUS_NAMES: Record<string, string> = {
  wait: '未开始', doing: '进行中', pause: '已暂停', done: '已完成', closed: '已关闭', cancel: '已取消'
}
export function completionOf(item: WorkItem): Completion {
  return item.completion || (item.closed ? 'done' : 'open')
}
export function statusLabel(item: WorkItem): string {
  if (completionOf(item) === 'cancelled') return '已取消'
  return (item.kind === 'task' ? STATUS_NAMES[item.status] || item.status_label : item.status_label) || '未知状态'
}
export const SCOPES = [
  { id: 'open', label: '未完成' }, { id: 'done', label: '已完成' },
  { id: 'cancelled', label: '已取消' }, { id: 'all', label: '全部' }
] as const

/** Keep one logical work item even when it appears under several products.
 *  The row references still exist in every explicit business affiliation. */
export function buildWorkIndexView(result: WorkIndexResponse | null, scope: WorkScope) {
  const byKey = new Map((result?.items || []).map(item => [item.key, item]))
  const counts: Record<WorkScope, number> = { open: 0, done: 0, cancelled: 0, all: byKey.size }
  for (const item of byKey.values()) counts[completionOf(item)] += 1
  const visible = (item: WorkItem | undefined): item is WorkItem =>
    !!item && (scope === 'all' || completionOf(item) === scope)
  const items = [...byKey.values()].filter(visible)
  const groups = (result?.groups || []).map(group => {
    const projects = group.projects.map(project => ({
      ...project, rows: project.item_keys.map(key => byKey.get(key)).filter(visible)
    })).filter(project => project.rows.length > 0)
    return {
      ...group, projects,
      count: new Set(projects.flatMap(project => project.rows.map(row => row.key))).size
    }
  }).filter(group => group.projects.length > 0)
  return {
    counts, groups,
    taskCount: items.filter(item => item.kind === 'task').length,
    bugCount: items.filter(item => item.kind === 'bug').length
  }
}
