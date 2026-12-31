import type { ProjectTask } from '../projects/types'
import type { SyncMeta } from '../dashboard/types'

/** A task as ``/api/workspace`` (summary=1) carries it. Fields the list renders are typed. */
export interface TaskRow extends ProjectTask {
  id: string
  name: string
  remote_story_id?: string
  has_requirement?: boolean
  stage: string
  labels?: string[]
  bug?: string
  bugfix?: { bug: string; step: string; detail?: { url?: string; title?: string; severity?: string } }
  estimate?: number
  consumed?: number
  remaining?: number
  release?: string
  deadline?: string
  missing?: string[]
  url?: string
  assignee?: string
  sides?: string[]
  side?: string
  repos?: { name?: string }[]
  repo_index?: number
  weeks?: string[]
  /** Today's hours badge (from ``/api/work-tasks``): written / draft hours for the task. */
  today?: { written: number; draft: number }
}

export type { ProjectTask }

export interface TaskDetail extends TaskRow {
  key: string
  revision: string
  description?: string
  story?: string
  story_spec?: string
  story_verify?: string
  upstream_links?: string[]
  project?: string
  history: { role: string; text: string; time: string }[]
  [key: string]: unknown
}

export type TaskScopeFilter = '' | 'open' | 'done' | 'cancelled' | 'removed'
export type TaskSort = 'updated' | 'deadline' | 'name'

export interface TaskFilters {
  query: string
  project: string
  scope: TaskScopeFilter
  week: string
  sort: TaskSort
}

export interface TasksSeed {
  personalView?: boolean
  tasks: TaskRow[]
  profiles: { id: string; name: string; parent_id?: string; product_id?: string; zentao_id?: string }[]
  role: string
  today: string
  week: string
  zentaoReady: boolean
  sync: SyncMeta | null
  tools: Record<string, string>
}

export const LABEL_NAMES: Record<string, string> = { dev: '开发', bug: '修 Bug', optimize: '优化' }
export const STATUS_NAMES: Record<string, string> = { wait: '未开始', doing: '进行中', pause: '已暂停', done: '已完成', closed: '已关闭', cancel: '已取消' }
export const STAGE_NAMES: Record<string, string> = { product: '需求', ui: '设计', dev: '研发', qa: '测试', release: '待发布', done: '已发布' }
export const SIDE_NAMES: Record<string, string> = { frontend: '前端', backend: '后端', fullstack: '全栈' }
