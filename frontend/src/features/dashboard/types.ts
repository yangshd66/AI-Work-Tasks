import type { ProjectTask } from '../projects/types'
import type { ChatSessionSummary } from '../chat/types'

/** One row of the dashboard's task board (``pipeline-state`` → ``board_tasks``). */
export interface BoardRow {
  key: string
  name: string
  stage: string
  week: string
  status: string
  closed_reason?: string
  updated?: string
  estimate?: number
  consumed?: number
  remaining?: number
  project?: string
  deadline?: string
  /** Local archive flag comes through ``records``; rows are already filtered but keep the type open. */
  archived?: boolean
  [key: string]: unknown
}

export interface PipelineState {
  rows: BoardRow[]
  /** ISO date → hours (written + saved drafts), across every week on record. */
  hours: Record<string, number>
  counts?: { active: number; review: number }
}

export interface UsageSummary { today: number; week: number; month: number }

export interface SyncStep { ok: boolean; message: string; count?: number }
export interface SyncMeta {
  at?: string
  ok?: boolean
  background?: boolean
  steps?: Record<string, SyncStep>
  counts?: { tasks?: number; bugs?: number }
  [key: string]: unknown
}

/** One Bug assigned to the signed-in account (``bugs-state``). */
export interface BugRow {
  id: string
  title: string
  status: string
  raw_status: string
  resolution?: string
  severity?: string | number
  pri?: string | number
  opened_at?: string
  deadline?: string
  product?: string
  product_id?: string
  project_id?: string
  execution_id?: string
  url?: string
  bound?: { key?: string; task_id?: string; name?: string; step?: string; auto?: boolean }
  owner?: { profile_id?: string; product_id?: string; by?: string }
  [key: string]: unknown
}

export interface BugsState {
  bugs: BugRow[]
  tasks: { key: string; name: string; selectable: boolean; source: string; status?: string }[]
  account?: string
  base?: string
  sync?: SyncMeta
}

export interface DashboardInput {
  personalView?: boolean
  /** Task rows the status bar / task list count (``state.tasks``, same ``scopeOf`` rules). */
  tasks: ProjectTask[]
  pipeline: PipelineState | null
  usage: UsageSummary | null
  chats: { count: number; running: number; recent?: ChatSessionSummary[] } | null
  bugs: BugsState | null
  sync: SyncMeta | null
  role: string
  today: string
  week: string
  zentaoReady: boolean
}

export type MetricLink = { page: 'tasks' | 'bugs' | 'sessions' | 'settings' | 'score'; scope?: string; week?: string }

export interface Metric {
  id: string
  label: string
  value: string
  note: string
  tone: 'tasks' | 'hours' | 'done' | 'wait' | 'bugs' | 'sync' | 'score'
  icon: string
  link: MetricLink | null
}

export interface TodoItem { key: string; name: string; status: string; tone: string; estimate: number; consumed: number; remaining: number; kind: 'task' | 'bug' }

export interface DashboardView {
  weekRows: BoardRow[]
  greeting: string
  dateLabel: string
  roleName: string
  heroTitle: string
  heroText: string
  /** The four top cards: 进行中任务 · 本周工时 · 指派给我的 Bug · 能力评分. */
  metrics: Metric[]
  today: Metric
  week: Metric
  month: Metric
  trend: { days: string[]; values: number[]; total: number; note: string }
  todo: TodoItem[]
  todoCount: number
  recentChats: ChatSessionSummary[]
  sync: { syncing: boolean; error: string; updatedAt: number; summary: string }
  missingSetup: string[]
}
