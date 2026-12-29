/** Bug page data shapes. ``BugsState`` is the raw ``bugs-state`` payload (annotated server-side). */

export type BugScope = 'active' | 'resolved' | 'closed'

export interface BugBound {
  key: string
  task_id: string
  name: string
  week?: string
  step?: string
  /** Manual binding via the task form wins over the automatic ``linkedBug`` match. */
  auto?: boolean
}

export interface BugOwner {
  profile_id: string
  product_id?: string
  /** How the owner was determined: ``execution`` / ``project`` / ``product``. */
  by?: string
}

export interface BugRow {
  id: string
  url?: string
  title: string
  steps?: string
  severity?: string
  pri?: string
  status?: string
  raw_status: string
  resolution?: string
  opened_by?: string
  assigned_to?: string
  opened_at?: string
  deadline?: string
  product?: string
  product_id?: string
  project_id?: string
  project?: string
  execution_id?: string
  execution_name?: string
  module?: string
  os?: string
  browser?: string
  bound?: BugBound | null
  owner?: BugOwner | Record<string, never>
}

export interface BugHistoryEntry {
  who: string
  action: string
  when: string
  note?: string
}

export interface BugDetail extends BugRow {
  upstream_links?: string[]
  history?: BugHistoryEntry[]
}

export interface BugCandidate {
  key: string
  name: string
  source: 'zentao' | 'local'
  remote?: boolean
  status: string
  project: string
  deadline: string
  selectable: boolean
  bug: string
}

export interface BugsState {
  bugs: BugRow[]
  tasks: BugCandidate[]
  account?: string
  base?: string
  sync?: Record<string, unknown> | null
}

export interface BugsSeed {
  ready: boolean
  account?: string
  profiles: { id: string; name: string; parent_id?: string; product_id?: string; zentao_id?: string }[]
  sync?: Record<string, unknown> | null
}

export interface BugFilters {
  query: string
  scope: BugScope | ''
  project: string
  severity: string
  pri: string
  status: string
}

export interface BugResolveInput {
  comment: string
  resolvedBuild: string
  resolution: string
  log_task: boolean
}

export const RESOLUTIONS: [string, string][] = [
  ['fixed', '已解决'], ['notrepro', '无法重现'], ['duplicate', '重复 Bug'], ['external', '外部原因']
]

export const BUG_STEP_NAMES: Record<string, string> = { triage: '已定位', fix: '已修复', commit: '已提交' }
export const SEVERITY_ORDER = ['致命', '严重', '一般', '轻微']
export const PRI_ORDER = ['P1', 'P2', 'P3', 'P4']
