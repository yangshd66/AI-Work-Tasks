export type WorkScope = 'open' | 'done' | 'cancelled' | 'all'
export type Completion = Exclude<WorkScope, 'all'>
export type WorkKind = 'task' | 'bug'

export interface WorkItem {
  key: string
  id: string
  kind: WorkKind
  title?: string | null
  status: string
  status_label?: string
  completion?: Completion
  closed?: boolean
  relationship?: string
  url?: string
}
export interface WorkProject {
  id: string
  execution_id: string
  name: string
  item_keys: string[]
}
export interface WorkGroup {
  id: string
  name: string
  projects: WorkProject[]
}
export interface WorkIndexResponse {
  items: WorkItem[]
  groups: WorkGroup[]
  warnings: string[]
  fetched_at?: string
}
export interface WorkIndexSnapshot {
  result: WorkIndexResponse | null
  loading: boolean
  error: string
  scope: WorkScope
  role: string
}
