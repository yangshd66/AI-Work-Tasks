import type { DevRecord, EventKind, PendingItem, RecordEvent } from './types'

export const EVENT_NAMES: Record<EventKind, string> = {
  session: 'AI 会话', commit: '提交', merge_request: '合并请求', verification: '验证',
  zentao: '流转', hours: '工时', note: '说明'
}

export const DELIVERY_NAMES: Record<string, string> = {
  delivered: '已合并', pending: '待审阅', rejected: '已关闭未合并', unknown: '状态未知'
}

/** Timeline grouped by day, newest first; inside a day newest first. */
export function groupByDay(events: RecordEvent[]): { day: string; events: RecordEvent[] }[] {
  const days = new Map<string, RecordEvent[]>()
  for (const event of events) {
    const day = String(event.at || '').slice(0, 10) || '未知日期'
    if (!days.has(day)) days.set(day, [])
    days.get(day)!.push(event)
  }
  return [...days.entries()]
    .sort((a, b) => (a[0] < b[0] ? 1 : -1))
    .map(([day, rows]) => ({ day, events: [...rows].sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0)) }))
}

export function filterEvents(events: RecordEvent[], kinds: EventKind[], query = ''): RecordEvent[] {
  const q = query.trim().toLowerCase()
  return events.filter(e => (kinds.length === 0 || kinds.includes(e.kind))
    && (!q || (e.title || '').toLowerCase().includes(q) || e.id.toLowerCase().includes(q)))
}

/** The pending items worth showing first: rejected deliveries (wrong if trusted) before unnamed merged ones. */
export function sortPending(items: PendingItem[]): PendingItem[] {
  const rank = (p: PendingItem) => (p.delivery === 'rejected' ? 0 : p.kind === 'commit' ? 2 : 1)
  return [...items].sort((a, b) => rank(a) - rank(b))
}

export function deliverableSummary(record: DevRecord): string {
  const mrs = record.events.filter(e => e.kind === 'merge_request')
  const merged = mrs.filter(e => e.delivery === 'delivered').length
  if (record.delivered) return `已交付 · ${merged} 个请求已合并`
  if (mrs.length) return `待交付 · ${mrs.length - merged} 个请求未合并`
  return '尚无合并请求'
}

export function shortSha(sha: string): string {
  return sha.length > 10 ? sha.slice(0, 10) : sha
}

export function sectionState(name: string, text: string): 'ok' | 'empty' {
  return text.trim() ? 'ok' : 'empty'
}

export const SUMMARY_HINTS: Record<string, string> = {
  '今日完成工作': '来自当天的提交标题与人工说明',
  '进度说明': '提交数、文件数、合并请求、会话数',
  '变更摘要': '每条提交涉及的文件',
  'Bug 根因与方案': 'Bug 处理步骤里采纳的分析与修复',
  '验证结果': '只有实际执行过的检查才记为已验证',
  '未完成事项及风险': '待确认的合并请求、未合并的交付、待核对的提交',
  '交付说明': '合并请求编号、标题和链接',
  '工时内容': '已提交与草稿工时，以及对应的工作内容'
}
