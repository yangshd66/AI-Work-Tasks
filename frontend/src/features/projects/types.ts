/** Project tree as the shell's /api/workspace payload carries it. Only the fields the list
 *  renders are typed; everything else stays open so the legacy edit dialogs keep working. */
export interface Repository {
  name?: string
  side?: 'frontend' | 'backend' | string
  path?: string
  local_path?: string
  url?: string
  branch?: string
}

export interface ProjectProfile {
  id: string
  parent_id?: string | null
  project: string
  release?: string
  status?: string
  start?: string
  end?: string
  stack?: string
  branch?: string
  sides?: string[]
  repositories?: Repository[]
  product_id?: string | number | null
  zentao_id?: string | number | null
  zentao_url?: string
  auto?: boolean
  missing?: string[]
  revision?: string
  tool?: string
  model?: string
  [key: string]: unknown
}

export interface ProjectTask {
  key: string
  profile_id?: string
  archived?: boolean
  status?: string
  closed_reason?: string
  task_week?: string
  week?: string
  updated?: string
  project?: string
  project_id?: string | number
  [key: string]: unknown
}

export interface ProjectDefaults {
  tool?: string
  stack?: string
  model?: string
  [key: string]: unknown
}

export type TaskScope = 'open' | 'done' | 'cancelled' | 'removed'

/** Scope rules shared with task-scope.js: a task counts as「进行中」for the viewed week when it is
 *  unfinished and its week is not in the future. */
export const scopeOf = (t: ProjectTask): TaskScope => {
  if (t.archived) return 'removed'
  const cancelled = ['cancel', 'cancelled', 'canceled'].includes(t.status || '')
    || (t.status === 'closed' && ['cancel', 'cancelled', 'canceled'].includes(String(t.closed_reason || '').toLowerCase()))
  if (cancelled) return 'cancelled'
  return ['done', 'closed'].includes(t.status || '') ? 'done' : 'open'
}
export const inWeekView = (t: ProjectTask, week: string) => {
  if (scopeOf(t) === 'removed') return false
  const day = t.task_week || t.week || (t.updated || '').slice(0, 10)
  if (!day) return true
  const dow = (new Date(day + 'T00:00:00').getDay() + 6) % 7
  const d = new Date(day + 'T00:00:00')
  d.setDate(d.getDate() - dow)
  const monday = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  return monday <= week
}

export interface SubProjectView {
  profile: ProjectProfile
  taskCount: number
  done: boolean
  /** Timeline bar position in % of the product's overall [min, max] span; null when no dates. */
  left: number | null
  width: number | null
}

export interface ProjectCardView {
  profile: ProjectProfile
  archived: boolean
  taskCount: number
  weekOpen: number
  /** Inherited configuration (product → node → defaults). */
  config: { tool: string; stack: string; model: string }
  missing: string[]
  period: string
  sideNames: string[]
  repos: { name: string; side: string; incomplete: boolean; tip: string }[]
  subProjects: SubProjectView[]
  allSubCount: number
  doneSubCount: number
  /** Timeline axis labels: first / last day across the product and its nodes. */
  axis: [string, string]
}

export interface UnboundTaskView {
  key: string
  project: string
  projectId: string
}

export interface ProjectListView {
  active: ProjectCardView[]
  archived: ProjectCardView[]
  unbound: UnboundTaskView[]
}

export interface ProjectListInput {
  profiles: ProjectProfile[]
  tasks: ProjectTask[]
  defaults: ProjectDefaults
  toolOrder: string[]
  week: string
}
