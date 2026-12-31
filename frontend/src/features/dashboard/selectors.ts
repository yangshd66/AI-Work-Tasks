/* Pure views over the dashboard's inputs. Every number here follows the same rule as the list it
 * links to: tasks use ``scopeOf`` / ``inWeekView`` (task-scope.js), hours use ``usage_summary``'s
 * totals for today / week / month and ``pipeline.hours`` for the chart, Bugs use the ``bugs-state``
 * rows. Deterministic; unit-tested. */

import { inWeekView, scopeOf, type ProjectTask } from '../projects/types'
import { isPersonal, personalGroups, taskNumber } from '../projects/personal'
import type { BoardRow, BugRow, DashboardInput, DashboardView, Metric, SyncMeta, TodoItem } from './types'

export const ROLE_NAMES: Record<string, string> = { product: '产品', ui: 'UI', dev: '研发', qa: '测试', admin: '管理员' }
export const STATUS_NAMES: Record<string, string> = { wait: '未开始', doing: '进行中', pause: '已暂停', done: '已完成', closed: '已关闭', cancel: '已取消' }
export const WEEKDAY = '日一二三四五六'

export const pad2 = (n: number) => String(n).padStart(2, '0')
export const localDay = (d: Date) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`

/** Monday of the week ``day`` (ISO date) belongs to. */
export function mondayOf(day: string): string {
  const d = new Date(day + 'T00:00:00')
  const dow = (d.getDay() + 6) % 7
  d.setDate(d.getDate() - dow)
  return localDay(d)
}

export function shiftDay(day: string, offset: number): string {
  const d = new Date(day + 'T00:00:00')
  d.setDate(d.getDate() + offset)
  return localDay(d)
}

export function weekLabel(monday: string): string {
  const start = new Date(monday + 'T00:00:00')
  const end = new Date(monday + 'T00:00:00')
  end.setDate(end.getDate() + 6)
  return `${start.getMonth() + 1}/${start.getDate()} – ${end.getMonth() + 1}/${end.getDate()}`
}

export function dateLabel(day: string): string {
  const d = new Date(day + 'T00:00:00')
  return `${d.getMonth() + 1}月${d.getDate()}日 周${WEEKDAY[d.getDay()]}`
}

export function greeting(hour = new Date().getHours()): string {
  return hour < 6 ? '夜深了' : hour < 12 ? '上午好' : hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好'
}

export const isFinished = (row: { status?: string; closed_reason?: string; archived?: boolean }) => scopeOf(row as ProjectTask) !== 'open'
/** The Monday a board row belongs to: its ``week`` (pipeline rows carry it) or its ``updated`` day. */
export const rowWeek = (row: { week?: string; updated?: string }, fallback: string) => {
  const day = row.week || String(row.updated || '').slice(0, 10)
  return day ? mondayOf(day) : fallback
}

/** Rows the dashboard shows for ``week``: the week's tasks + carried-over unfinished ones + finished
 * history up to that week — exactly the task page's「全部」for the same week. */
export const boardRows = (rows: BoardRow[], week: string) => rows.filter(r => inWeekView(r as unknown as ProjectTask, week))
/** Open rows (unfinished, including carried over) — the「进行中」count on both pages. */
export const openRows = (rows: BoardRow[]) => rows.filter(r => scopeOf(r as unknown as ProjectTask) === 'open')

const sum = (hours: Record<string, number>, days: string[]) => Math.round(days.reduce((total, d) => total + (hours[d] || 0), 0) * 10) / 10

export interface HoursTrend { days: string[]; values: number[]; total: number; note: string }

/** Monday–Sunday hours for the viewed week + the comparison note against the week before. */
export function hoursTrend(hours: Record<string, number>, week: string): HoursTrend {
  const days = Array.from({ length: 7 }, (_, i) => shiftDay(week, i))
  const values = days.map(d => Math.round((hours[d] || 0) * 10) / 10)
  const total = sum(hours, days)
  const last = sum(hours, days.map(d => shiftDay(d, -7)))
  const note = !last ? (total ? '上周无记录' : '暂无对比')
    : Math.abs(total - last) < 0.05 ? '与上周持平'
    : `较上周${total > last ? '+' : '-'}${Math.round(Math.abs(total - last) / last * 100)}%`
  return { days, values, total, note }
}

export function bugActive(bug: BugRow): boolean {
  return !['closed', 'resolved'].includes(bug.raw_status || '') && !bug.resolution
}
export const bugResolved = (bug: BugRow) => (bug.raw_status || '') === 'resolved' || (!!bug.resolution && bug.raw_status !== 'closed')
export const bugClosed = (bug: BugRow) => (bug.raw_status || '') === 'closed'

export function todoItems(rows: BoardRow[], bugs: BugRow[] | undefined, limit = 6): TodoItem[] {
  const tasks: TodoItem[] = openRows(rows).map(r => ({
    key: r.key, name: r.name, status: r.status || 'wait', tone: r.status || 'wait',
    estimate: Number(r.estimate ?? r.consumed ?? 0) || 0, consumed: Number(r.consumed) || 0, remaining: Number(r.remaining) || 0, kind: 'task'
  }))
  const items: TodoItem[] = [...(bugs || []).filter(bugActive).map(b => ({
    key: b.id, name: b.title || `Bug #${b.id}`, status: 'bug', tone: 'bug', estimate: 0, consumed: 0, remaining: 0, kind: 'bug' as const
  })), ...tasks]
  return items.slice(0, limit)
}

function metric(id: string, label: string, value: string, note: string, tone: Metric['tone'], icon: string, link: Metric['link']): Metric {
  return { id, label, value, note, tone, icon, link }
}

/** A cached pipeline can still contain former assignments or lack a fresh local task.
 * Its rows supply supplemental hours only. Membership comes from the workspace. */
function personalBoard(input: DashboardInput): BoardRow[] {
  const pipeline = new Map(input.pipeline?.rows.map(r => [r.key, r]))
  return personalGroups(input.tasks).active.map(t => {
    const row = pipeline.get(t.key)
    return {
      ...row, ...t, name: taskNumber(t) + ' · ' + String(t.name || row?.name || '未命名任务'),
      stage: String(t.stage || row?.stage || ''), week: t.task_week || t.week || row?.week || '',
      status: t.status || 'wait'
    }
  })
}

export function buildDashboard(input: DashboardInput, now = new Date()): DashboardView {
  const week = input.week || mondayOf(input.today)
  const personal = isPersonal(input)
  const rows = personal ? personalBoard(input) : boardRows(input.pipeline?.rows || [], week)
  const mine = openRows(rows)
  const trend = hoursTrend(input.pipeline?.hours || {}, week)
  const usage = input.usage || { today: 0, week: 0, month: 0 }
  //「本周工时」follows the status bar's ``usage.week`` so both say the same number; the chart keeps
  // the per-day split. ``today`` is ``usage.today`` for the same reason.
  const weekHours = usage.week ?? trend.total
  const todayHours = usage.today ?? trend.values[6] ?? 0
  const bugs = input.bugs?.bugs || []
  const activeBugs = bugs.filter(bugActive).length
  const todo = todoItems(rows, bugs)
  const roleName = ROLE_NAMES[input.role] || ''

  // The dashboard keeps four cards: the score card is a placeholder the shell fills (it can take
  // ~90s); the legacy「已完成」tile and the duplicated today / week / month hour tiles are gone —
  // hours stay on the「本周工时」card, the trend chart and the status bar.
  const metrics: Metric[] = [
    metric('tasks', '进行中任务', String(mine.length), personal ? '我的未完成任务 · 不含暂停' : `${weekLabel(week).split(' – ')[0]} · 含上周遗留`,
      'tasks', 'tasks', personal ? { page: 'tasks', scope: 'active' } : { page: 'tasks', scope: 'open', week }),
    metric('hours', '本周工时', `${weekHours}h`, `今天 ${todayHours}h · ${trend.note}`, 'hours', 'clock', { page: 'tasks', scope: 'open', week }),
    metric('bugs', '指派给我的 Bug', String(activeBugs), bugs.length ? `共 ${bugs.length} 个，${bugs.length - activeBugs} 个已解决或关闭` : '禅道里没有指派给你的 Bug', 'bugs', 'bug', { page: 'bugs', scope: 'active' }),
    metric('score', '能力评分', '—', '正在读取…', 'score', 'chart', { page: 'score' })
  ]
  const hourMetric = (id: 'today' | 'week' | 'month', label: string, value: number, link: Metric['link']) =>
    metric(id, label, `${Math.round(value * 10) / 10}h`, label === '今日工时' ? (value ? '含已保存草稿' : '还没有记录') : label === '本月工时' ? `本周 ${weekHours}h` : trend.note,
      'hours', label === '今日工时' ? 'clock' : label === '本周工时' ? 'tasks' : 'calendar', link)
  const today = hourMetric('today', '今日工时', todayHours, { page: 'tasks', scope: 'open', week })
  const weekMetric = hourMetric('week', '本周工时', weekHours, { page: 'tasks', scope: 'open', week })
  const month = hourMetric('month', '本月工时', usage.month ?? 0, { page: 'tasks', scope: 'open', week })

  const sync = syncView(input.sync)
  const missingSetup = [...(!input.zentaoReady ? ['禅道连接'] : [])]
  // The daily plan above also contains handoffs, Bugs and worklogs. This count is task-only.
  const taskSummary = personal
    ? mine.length ? `「我的任务」中有 ${mine.length} 项待推进` : '「我的任务」中暂无进行中的任务'
    : rows.length ? `今天有 ${mine.length} 项任务等你推进` : '本周还没有任务'
  const heroTitle = `${greeting(now.getHours())}，${taskSummary}`
  const heroText = missingSetup.length
    ? `还有 ${missingSetup.length} 项核心配置未完成：${missingSetup.join('、')}。完成后可以同步禅道、归集 Git 工时。`
    : activeBugs ? `禅道里有 ${activeBugs} 个 Bug 指派给你，${sync.updatedAt ? '数据已是最新' : '登录后会在后台自动同步'}。` : '核心配置已齐全。可以同步禅道任务，或直接开始 AI 开发。'

  return {
    weekRows: personal ? boardRows(rows, week) : rows.filter(r => rowWeek(r, week) === week || !isFinished(r)),
    greeting: greeting(now.getHours()),
    dateLabel: dateLabel(input.today),
    roleName,
    heroTitle,
    heroText,
    metrics,
    today, week: weekMetric, month,
    trend,
    todo,
    todoCount: todo.length,
    recentChats: input.chats?.recent || [],
    sync,
    missingSetup
  }
}

export function syncView(meta: SyncMeta | null | undefined): DashboardView['sync'] {
  const updatedAt = meta?.at ? new Date(meta.at).getTime() : 0
  const steps = Object.values(meta?.steps || {})
  const failed = steps.filter(s => !s.ok)
  const error = failed.length ? failed.map(s => s.message).join('；') : ''
  const summary = steps.length ? steps.map(s => s.message).join(' · ') : ''
  return { syncing: false, error, updatedAt: Number.isFinite(updatedAt) ? updatedAt : 0, summary }
}

/** Items due soon or overdue among open rows: deadline within ``daysAhead`` (or already past). */
export function dueItems(rows: BoardRow[], today: string, daysAhead = 3) {
  const until = shiftDay(today, daysAhead)
  return openRows(rows).filter(r => r.deadline && r.deadline <= until).sort((a, b) => String(a.deadline).localeCompare(String(b.deadline)))
}
