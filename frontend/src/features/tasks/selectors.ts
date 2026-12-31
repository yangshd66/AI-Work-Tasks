/* Pure list rules for 我的任务. Scope / week membership reuse the task page's ``scopeOf`` /
 * ``inWeekView`` (task-scope.js) so the sidebar badge, the list and the dashboard count the same
 * rows. Deterministic; unit-tested. */

import { inWeekView, scopeOf, type TaskScope } from '../projects/types'
import { taskNumber } from '../projects/personal'
import type { TaskFilters, TaskRow, TaskScopeFilter, TaskSort } from './types'

export const pad2 = (n: number) => String(n).padStart(2, '0')
export const localDay = (d: Date) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`

export function mondayOf(day: string): string {
  const d = new Date(day + 'T00:00:00')
  if (Number.isNaN(d.getTime())) return ''
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return localDay(d)
}
export function shiftDay(day: string, offset: number): string {
  const d = new Date(day + 'T00:00:00')
  if (Number.isNaN(d.getTime())) return ''
  d.setDate(d.getDate() + offset)
  return localDay(d)
}
export function weekLabel(monday: string): string {
  const s = new Date(monday + 'T00:00:00')
  if (Number.isNaN(s.getTime())) return ''
  const e = new Date(monday + 'T00:00:00')
  e.setDate(e.getDate() + 6)
  return `${s.getMonth() + 1}/${s.getDate()} – ${e.getMonth() + 1}/${e.getDate()}`
}
/** The week a task belongs to: explicit ``task_week``/``week``, else the first 10 chars of ``updated``. */
export const taskWeekOf = (t: TaskRow, fallback: string) => {
  const day = t.task_week || t.week || String(t.updated || '').slice(0, 10)
  return day ? mondayOf(day) : fallback
}

export const isFinished = (t: TaskRow) => scopeOf(t) !== 'open' || t.personal_scope === 'history'

/** Sidebar badge: open tasks visible in the current week (carried-over included). */
export const openCount = (tasks: TaskRow[], week: string) => tasks.filter(t => inWeekView(t, week) && scopeOf(t) === 'open').length

/** Every week from the earliest task up to next week, newest first (empty weeks stay reachable).
 * An empty / invalid ``current`` (first frame before the shell configures the store, a payload without
 * ``week``) falls back to today; the loop is bounded so a malformed date can never hang the page. */
export function weekOptions(tasks: TaskRow[], current: string): string[] {
  const base = shiftDay(current, 0) ? current : localDay(new Date())
  const present = [...new Set(tasks.filter(t => !t.archived).map(t => taskWeekOf(t, base)).filter(Boolean))].sort()
  const latest = shiftDay(base, 7)
  let cursor = present[0] || base
  const all: string[] = []
  // 520 weeks ≈ 10 years of history; enough for any real list, finite for any input.
  for (let i = 0; cursor <= latest && i < 520; i++) { all.push(cursor); cursor = shiftDay(cursor, 7) }
  if (!all.includes(base)) all.push(base)
  return all.sort().reverse()
}

export const defaultFilters = (week: string): TaskFilters => ({ query: '', project: '', scope: 'open', week, sort: 'updated' })

export function projectOptions(tasks: TaskRow[], archived: boolean): [string, string][] {
  const names = [...new Set(tasks.filter(t => t.project && !!t.archived === archived).map(t => String(t.project)))]
  return [['', '全部项目'], ...names.map(n => [n, n] as [string, string])]
}

const projectKey = (t: TaskRow) => t.profile_id ? 'profile-' + t.profile_id
  : t.project_id ? 'zt-' + t.project_id : 'unbound'

export function personalProjects(tasks: TaskRow[]): [string, string][] {
  const options = new Map<string, string>()
  for (const t of tasks) {
    if (!t.personal_scope || t.archived) continue
    const key = projectKey(t)
    const name = t.project || '未命名项目'
    options.set(key, key === 'unbound' ? '未关联项目' : name + (t.project_id ? ' #' + t.project_id : ''))
  }
  return [['', '全部项目'], ...options.entries()]
}

/** By default all weeks are reachable. A specific week still carries unfinished work
 * forward, while the history tab only includes work from the selected week. */
export const inPersonalWeek = (t: TaskRow, week: string) =>
  !week || (t.personal_scope === 'history' ? weekOf(t) === week : inView(t, week))

export function filterPersonalTasks(tasks: TaskRow[], f: TaskFilters) {
  const needle = f.query.trim().toLowerCase()
  return tasks.filter(t => {
    if (f.project && projectKey(t) !== f.project) return false
    return !needle || [t.name, taskNumber(t), t.project, t.release, t.key, ...(t.labels || [])].join(' ').toLowerCase().includes(needle)
  })
}

/** Tasks in view for a week: the week's tasks + carried-over unfinished ones + finished history up to
 * that week (what 已完成 shows there). Archived tasks never show here. */
export const inView = (t: TaskRow, week: string) => inWeekView(t, week)

export function filterTasks(tasks: TaskRow[], f: TaskFilters): TaskRow[] {
  const needle = f.query.trim().toLowerCase()
  return tasks.filter(t => {
    const s = scopeOf(t)
    if (f.scope === 'removed') { if (s !== 'removed') return false }
    else {
      if (s === 'removed') return false
      if (f.scope && s !== f.scope) return false
      if (!inView(t, f.week)) return false
      // Finished / cancelled tabs show only the selected week's own work (same rule as the counters).
      if (f.scope && f.scope !== 'open' && weekOf(t) !== f.week) return false
      if (!f.scope && s !== 'open' && weekOf(t) !== f.week) return false
    }
    if (f.project && t.project !== f.project) return false
    if (needle && ![t.name, t.project, t.release, t.week ? '#' + t.id : '本机', ...(t.labels || [])].join(' ').toLowerCase().includes(needle)) return false
    return true
  })
}

const rank: Record<TaskSort, (t: TaskRow) => string | number> = {
  updated: t => String(t.updated || '').slice(0, 10) || t.week || '',
  deadline: t => String(t.deadline || '').startsWith('0000') ? '9999' : String(t.deadline || '9999'),
  name: t => String(t.name || '')
}
export function sortTasks(tasks: TaskRow[], sort: TaskSort): TaskRow[] {
  if (sort === 'updated') {
    // Open first, then by last update (newest first), then id — same as the legacy list.
    return [...tasks].sort((a, b) => Number(isFinished(a)) - Number(isFinished(b))
      || String(b.updated || '').localeCompare(String(a.updated || '')) || String(b.id).padStart(10, '0').localeCompare(String(a.id).padStart(10, '0')))
  }
  return [...tasks].sort((a, b) => Number(isFinished(a)) - Number(isFinished(b)) || String(rank[sort](a)).localeCompare(String(rank[sort](b))))
}

/** Tab counters for the selected week. 「未完成」keeps the carried-over open tasks (they are still on
 * the plate), but「已完成 / 已取消 / 全部」count only that week's own tasks — finished work from
 * earlier weeks is history, not this week's statistics. */
export function scopeCounts(tasks: TaskRow[], week: string): Record<Exclude<TaskScopeFilter, '' | 'removed'> | 'all', number> {
  const inweek = tasks.filter(t => inView(t, week) && !t.archived)
  const ownWeek = (t: TaskRow) => weekOf(t) === week
  const count = (s: TaskScope) => inweek.filter(t => s === 'open' ? scopeOf(t) === s : scopeOf(t) === s && ownWeek(t)).length
  return { open: count('open'), done: count('done'), cancelled: count('cancelled'), all: inweek.filter(t => scopeOf(t) === 'open' || ownWeek(t)).length }
}
/** Monday of the week a task belongs to (its own week, not the view week). */
export function weekOf(t: TaskRow): string {
  const day = t.task_week || t.week || (t.updated || '').slice(0, 10)
  if (!day) return ''
  const d = new Date(day + 'T00:00:00')
  if (Number.isNaN(d.getTime())) return ''
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function emptyText(f: TaskFilters, tasks: TaskRow[], currentWeek: string): string {
  if (f.query.trim() || f.project) return '没有符合条件的任务，试试清空搜索或项目筛选。'
  if (f.scope === 'removed') return '还没有归档任务。归档只收起本机任务，随时可以在「设置 → 已归档任务」恢复。'
  if (!tasks.some(t => !t.archived && inView(t, f.week))) return f.week === currentWeek ? '本周还没有任务。可以同步禅道、导入任务或新建本机任务。' : '这一周没有任务记录。'
  if (f.scope === 'open') return '当前没有未完成的任务。'
  if (f.scope === 'done') return '这一周还没有已完成的任务。'
  if (f.scope === 'cancelled') return '这一周没有已取消的任务。'
  return '没有符合条件的任务。'
}

export function hoursOf(t: TaskRow) {
  const estimate = Number(t.estimate ?? t.consumed ?? 0) || 0
  const consumed = Number(t.consumed) || 0
  return { estimate, consumed, remaining: Math.max(0, estimate - consumed), percent: estimate ? Math.min(100, Math.round((consumed / estimate) * 100)) : 0 }
}

/** ``true`` when the deadline is past and the task is still open (shown red in the list). */
export const isLate = (t: TaskRow, today: string) => !!t.deadline && !String(t.deadline).startsWith('0000') && t.deadline < today && !isFinished(t)

export interface TaskListItem { task: TaskRow; finished: boolean; late: boolean; hours: ReturnType<typeof hoursOf> }

export function toListItem(t: TaskRow, today: string): TaskListItem {
  return { task: t, finished: isFinished(t), late: isLate(t, today), hours: hoursOf(t) }
}

export function statusLabel(t: TaskRow): string {
  if (t.personal_scope === 'paused') return '已暂停'
  if (t.personal_scope === 'history' && scopeOf(t) === 'open') return '已完成'
  return scopeOf(t) === 'cancelled' ? '已取消' : STATUS_NAMES[t.status || ''] || '未开始'
}
export const STATUS_NAMES: Record<string, string> = { wait: '未开始', doing: '进行中', pause: '已暂停', done: '已完成', closed: '已关闭', cancel: '已取消' }
