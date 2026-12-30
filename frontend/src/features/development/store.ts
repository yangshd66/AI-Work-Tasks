import { computed, reactive, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { developmentApi } from './api'
import { groupByDay, sortPending } from './selectors'
import type { DevRecord, EventKind, HourSuggestion, PendingItem, Report, ReportDraft, WorkSummary } from './types'

export type { DevRecord, HourSuggestion, PendingItem, Report, ReportDraft, WorkSummary } from './types'

/** Development records, delivery links, AI summaries, hour suggestions and reports (7.0).
 *  One store per mount; the transport is injected by the shell so nothing here fetches directly. */
export const useDevelopmentStore = defineStore('development', () => {
  const transport = shallowRef<WorkspaceTransport | null>(null)
  const record = shallowRef<DevRecord | null>(null)
  const loading = ref(false)
  const error = ref('')
  const notice = ref('')
  const summary = shallowRef<WorkSummary | null>(null)
  const summaryLoading = ref(false)
  const summaryCached = ref(false)
  const suggestions = shallowRef<HourSuggestion[]>([])
  const suggestLoading = ref('')
  const pending = shallowRef<PendingItem[]>([])
  const report = shallowRef<Report | null>(null)
  const reportLoading = ref(false)
  const reportError = ref('')
  const drafts = shallowRef<ReportDraft[]>([])
  /** Timeline filters: kinds to show + free text. */
  const filters = reactive<{ kinds: EventKind[]; query: string }>({ kinds: [], query: '' })
  /** Collapsed secondary sections (the page keeps secondary information folded by default). */
  const folded = reactive<Record<string, boolean>>({ pending: false, links: false, summary: true, suggest: true })

  function configure(t: WorkspaceTransport) { transport.value = t }

  async function loadRecord(key: string, start = '', end = '') {
    if (!transport.value) return
    loading.value = true
    error.value = ''
    try {
      record.value = await developmentApi.record(transport.value, key, start, end)
    } catch (e) {
      error.value = (e as Error).message || '读取研发记录失败。'
    } finally {
      loading.value = false
    }
  }

  async function loadPending() {
    if (!transport.value) return
    try { pending.value = sortPending(((await developmentApi.pending(transport.value)).pending || []) as PendingItem[]) }
    catch { pending.value = [] }
  }

  async function link(kind: 'mr' | 'commit', value: string, remove = false) {
    if (!transport.value || !record.value) return
    error.value = ''
    const label = kind === 'mr' ? '合并请求' : '提交'
    try {
      const result = remove
        ? await developmentApi.unlink(transport.value, record.value.key, kind, value, record.value.repo)
        : await developmentApi.link(transport.value, record.value.key, kind, value, record.value.repo)
      record.value = result.record
      notice.value = remove ? `已解除${label} ${value} 的关联。` : `已关联${label} ${value}。`
      await loadPending()
    } catch (e) {
      error.value = (e as Error).message || '关联失败。'
    }
  }

  async function addNote(text: string) {
    if (!transport.value || !record.value || !text.trim()) return
    error.value = ''
    try {
      record.value = (await developmentApi.note(transport.value, record.value.key, text.trim())).record
      notice.value = '已添加说明。'
    } catch (e) {
      error.value = (e as Error).message || '添加说明失败。'
    }
  }

  async function summarize(force = false, engine = '') {
    if (!transport.value || !record.value) return
    summaryLoading.value = true
    error.value = ''
    try {
      const result = await developmentApi.summarize(transport.value, record.value.key, '', force, engine)
      summary.value = result.summary
      summaryCached.value = result.cached
      if (result.cached) notice.value = '研发记录没有变化，沿用上次的整理结果。'
    } catch (e) {
      error.value = (e as Error).message || 'AI 整理失败。'
    } finally {
      summaryLoading.value = false
    }
  }

  async function suggest(date: string, hours?: Record<string, number>) {
    if (!transport.value) return
    suggestLoading.value = date
    error.value = ''
    try {
      const result = await developmentApi.suggest(transport.value, date, hours)
      suggestions.value = result.suggestions || []
      if (!suggestions.value.length) notice.value = '当天没有可整理的研发记录，未生成工时建议。'
    } catch (e) {
      error.value = (e as Error).message || '生成工时建议失败。'
    } finally {
      suggestLoading.value = ''
    }
  }

  async function accept(date: string, taskId: string, work?: string, hours?: number) {
    if (!transport.value) return
    error.value = ''
    try {
      await developmentApi.accept(transport.value, date, taskId, suggestions.value, work, hours)
      suggestions.value = suggestions.value.filter(s => s.task_id !== taskId)
      notice.value = '已加入今日工时草稿，确认后才会写入禅道。'
    } catch (e) {
      error.value = (e as Error).message || '加入草稿失败。'
    }
  }

  async function loadReport(kind: 'daily' | 'weekly', start: string, end: string) {
    if (!transport.value) return
    reportLoading.value = true
    reportError.value = ''
    try {
      report.value = await developmentApi.report(transport.value, kind, start, end)
    } catch (e) {
      reportError.value = (e as Error).message || '生成报告失败。'
    } finally {
      reportLoading.value = false
    }
  }

  async function loadDrafts() {
    if (!transport.value) return
    try { drafts.value = await developmentApi.reportList(transport.value) } catch { drafts.value = [] }
  }

  async function saveDraft(draft: Partial<ReportDraft>) {
    if (!transport.value) return
    error.value = ''
    try {
      await developmentApi.reportSave(transport.value, draft as ReportDraft)
      await loadDrafts()
      notice.value = '报告草稿已保存。'
    } catch (e) {
      error.value = (e as Error).message || '保存草稿失败。'
    }
  }

  async function deleteDraft(id: string) {
    if (!transport.value) return
    try {
      await developmentApi.reportDelete(transport.value, id)
      await loadDrafts()
      notice.value = '已删除报告草稿。'
    } catch (e) {
      error.value = (e as Error).message || '删除失败。'
    }
  }

  function toggleFolded(key: string) { folded[key] = !folded[key] }

  const timeline = computed(() => {
    const events = (record.value?.events || []).filter(e =>
      (!filters.kinds.length || filters.kinds.includes(e.kind)) &&
      (!filters.query || (e.title || '').toLowerCase().includes(filters.query.toLowerCase()) || e.id.toLowerCase().includes(filters.query.toLowerCase())))
    return groupByDay(events)
  })
  const mrs = computed(() => (record.value?.events || []).filter(e => e.kind === 'merge_request'))
  const commits = computed(() => (record.value?.events || []).filter(e => e.kind === 'commit'))

  return {
    transport, record, loading, error, notice, summary, summaryLoading, summaryCached, suggestions, suggestLoading,
    pending, report, reportLoading, reportError, drafts, filters, folded, timeline, mrs, commits,
    configure, loadRecord, loadPending, link, addNote, summarize, suggest, accept, loadReport, loadDrafts, saveDraft, deleteDraft, toggleFolded
  }
})
