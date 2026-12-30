import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { DevContext, DevRecord, HourSuggestion, Report, ReportDraft, WorkSummary } from './types'

const record = (raw: unknown) => (raw as { record: DevRecord }).record

export const developmentApi = {
  record: (t: WorkspaceTransport, key: string, start = '', end = '') =>
    workspaceRequest(t, 'dev-record', { key, start, end }, record),
  recordForBug: (t: WorkspaceTransport, bug: string) =>
    workspaceRequest(t, 'dev-record', { bug }, record),
  context: (t: WorkspaceTransport, key: string, full = true) =>
    workspaceRequest(t, 'dev-context', { key, full }, raw => raw as DevContext),
  link: (t: WorkspaceTransport, key: string, kind: 'mr' | 'commit', value: string, repo = '') =>
    workspaceRequest(t, 'dev-link', { key, kind, value, repo }, raw => raw as { links: DevRecord['links']; record: DevRecord }),
  unlink: (t: WorkspaceTransport, key: string, kind: 'mr' | 'commit', value: string, repo = '') =>
    workspaceRequest(t, 'dev-unlink', { key, kind, value, repo }, raw => raw as { links: DevRecord['links']; record: DevRecord }),
  note: (t: WorkspaceTransport, key: string, text: string) =>
    workspaceRequest(t, 'dev-note', { key, text }, raw => raw as { record: DevRecord }),
  pending: (t: WorkspaceTransport) =>
    workspaceRequest(t, 'dev-pending', {}, raw => raw as { pending: { kind: string; id: string; title: string; url: string; task: string; delivery: string; reason: string }[]; today: string }),
  suggest: (t: WorkspaceTransport, date: string, hours?: Record<string, number>, ceiling?: number) =>
    workspaceRequest(t, 'dev-suggest', { date, hours, ceiling }, raw => raw as { suggestions: HourSuggestion[]; suggested: number } & Record<string, unknown>),
  accept: (t: WorkspaceTransport, date: string, taskId: string, rows: HourSuggestion[], work?: string, hours?: number) =>
    workspaceRequest(t, 'dev-accept', { date, task_id: taskId, rows, work, hours }, raw => raw as Record<string, unknown>),
  summarize: (t: WorkspaceTransport, key: string, day = '', force = false, engine = '') =>
    workspaceRequest(t, 'dev-summarize', { key, day, force, engine }, raw => raw as { summary: WorkSummary; cached: boolean; fingerprint: string }),
  summaryState: (t: WorkspaceTransport, key: string) =>
    workspaceRequest(t, 'dev-summary-state', { key }, raw => raw as { summary: WorkSummary | null; cached: boolean }),
  report: (t: WorkspaceTransport, kind: 'daily' | 'weekly', start: string, end: string) =>
    workspaceRequest(t, 'dev-report', { kind, start, end }, raw => raw as Report),
  reportList: (t: WorkspaceTransport) =>
    workspaceRequest(t, 'dev-report-list', {}, raw => (raw as { reports: ReportDraft[] }).reports),
  reportSave: (t: WorkspaceTransport, draft: ReportDraft) =>
    workspaceRequest(t, 'dev-report-save', draft, raw => (raw as { report: ReportDraft }).report),
  reportDelete: (t: WorkspaceTransport, id: string) =>
    workspaceRequest(t, 'dev-report-delete', { id }, raw => raw as { removed: string })
}
