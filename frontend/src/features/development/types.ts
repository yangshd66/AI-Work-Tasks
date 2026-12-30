/** Development record, delivery links, AI context and summaries (7.0). Mirrors
 *  ``ai_work_tasks.application.development`` / ``summaries`` shapes. */

export type EventKind = 'session' | 'commit' | 'merge_request' | 'verification' | 'zentao' | 'hours' | 'note'

export interface RecordEvent {
  kind: EventKind
  id: string
  source: string
  origin: 'auto' | 'manual'
  at: string
  title: string
  url?: string
  state?: string
  delivery?: string
  source_branch?: string
  target_branch?: string
  commits?: string[]
  repo?: string
  files?: string[]
  changes?: Record<string, number>
  agent?: string
  model?: string
  count?: number
  hours?: number
  status?: string
  result?: string
  role?: string
}

export interface LinkRow {
  kind: string
  value: string
  repo: string
  source: 'auto' | 'manual'
  targets?: { tasks: string[]; bugs: string[]; hashes: string[] }
}

export interface PendingItem {
  kind: 'mr' | 'commit'
  id: string
  title: string
  url?: string
  state?: string
  delivery?: string
  reason: string
}

export interface DevRecord {
  key: string
  task_id: string
  name: string
  bug: string
  repo: string
  version: string
  project: string
  events: RecordEvent[]
  counts: Record<EventKind, number>
  delivered: boolean
  pending_delivery: boolean
  files: string[]
  links: { commits: LinkRow[]; mrs: LinkRow[]; removed: string[] }
  pending: PendingItem[]
  fingerprint: string
  window: { start: string; end: string }
}

export interface SummarySection {
  text: string
  sources: { kind: string; id: string; at: string; title: string; url?: string }[]
  state: 'ok' | 'empty' | 'unverified' | 'warn'
}

export interface WorkSummary {
  sections: Record<string, SummarySection>
  warnings: string[]
  engine: 'rules' | 'model'
}

export interface DevContext {
  text: string
  missing: string[]
  record: DevRecord | null
  sections: string[]
  fingerprint: string
}

export interface HourSuggestion {
  task_id: string
  work: string
  hours: number
  status: 'suggested'
  mode: string
  basis: string
  ai: string | number
}

export interface ReportSection {
  text: string
  sources: { kind: string; id: string; at: string; title: string }[]
  state: 'ok' | 'empty' | 'unverified' | 'warn'
}

export interface Report {
  kind: 'daily' | 'weekly'
  start: string
  end: string
  sections: Record<string, ReportSection>
  hours: { written: number; draft: number }
  counts: { commits: number; merge_requests: number; merged: number; tasks: number }
  warnings: string[]
  markdown?: string
  feishu?: string
}

export interface ReportDraft {
  id: string
  kind: 'daily' | 'weekly'
  start: string
  end: string
  updated: string
  title: string
  sections?: Record<string, string>
  markdown?: string
  [key: string]: unknown
}
