import { PRI_ORDER, SEVERITY_ORDER, type BugCandidate, type BugDetail, type BugFilters, type BugRow, type BugScope } from './types'

export const BUG_SCOPE_NAMES: Record<BugScope, string> = { active: '待处理', resolved: '已解决', closed: '已关闭' }

const inScope: Record<BugScope, (b: BugRow) => boolean> = {
  active: b => !['closed', 'resolved'].includes(b.raw_status || '') && !b.resolution,
  resolved: b => (b.raw_status || '') === 'resolved' || (!!b.resolution && (b.raw_status || '') !== 'closed'),
  closed: b => (b.raw_status || '') === 'closed'
}

/** Same status label the legacy row used, with a tone class for the status pill. */
export function bugLabel(row: BugRow): { label: string; tone: 'closed' | 'done' | 'doing' } {
  const st = row.raw_status || ''
  if (st === 'closed') return { label: '已关闭', tone: 'closed' }
  if (st === 'resolved' || row.resolution) return { label: '已解决', tone: 'done' }
  return { label: row.status || '未解决', tone: 'doing' }
}

export function isClosed(row: BugRow): boolean { return (row.raw_status || '') === 'closed' }

export function scopeCounts(rows: BugRow[]): Record<BugScope, number> {
  const counts: Record<BugScope, number> = { active: 0, resolved: 0, closed: 0 }
  for (const row of rows) for (const key of Object.keys(inScope) as BugScope[]) if (inScope[key](row)) counts[key]++
  return counts
}

/** Owner display name: the main project (product) or sub project (node) resolved server-side. */
export function ownerName(row: BugRow, profiles: { id: string; name: string }[]): string {
  const id = row.owner && (row.owner as { profile_id?: string }).profile_id
  if (!id) return row.execution_name || row.project || row.product || ''
  return profiles.find(p => p.id === id)?.name || row.product || ''
}

export function defaultFilters(): BugFilters {
  return { query: '', scope: 'active', project: '', severity: '', pri: '', status: '' }
}

export function filterBugs(rows: BugRow[], f: BugFilters, profiles: { id: string; name: string }[]): BugRow[] {
  const needle = f.query.trim().toLowerCase()
  return rows.filter(b => {
    if (f.scope && !inScope[f.scope](b)) return false
    if (f.project && ownerName(b, profiles) !== f.project) return false
    if (f.severity && (b.severity || '') !== f.severity) return false
    if (f.pri && (b.pri || '') !== f.pri) return false
    if (f.status && bugLabel(b).label !== f.status) return false
    if (needle) {
      const haystack = [b.id, b.title, b.severity, b.pri, b.status, b.product, b.module, b.bound?.name || '', ownerName(b, profiles)]
        .join(' ').toLowerCase()
      if (!haystack.includes(needle)) return false
    }
    return true
  })
}

/** Option lists for the filter selects; only values that actually occur are offered. */
export function filterOptions(rows: BugRow[], profiles: { id: string; name: string }[]) {
  const uniq = (values: (string | undefined)[]) => Array.from(new Set(values.filter((v): v is string => !!v)))
  const projects = uniq(rows.map(b => ownerName(b, profiles))).sort((a, b) => a.localeCompare(b, 'zh'))
  const severities = uniq(rows.map(b => b.severity)).sort((a, b) => SEVERITY_ORDER.indexOf(a) - SEVERITY_ORDER.indexOf(b))
  const pris = uniq(rows.map(b => b.pri)).sort((a, b) => PRI_ORDER.indexOf(a) - PRI_ORDER.indexOf(b))
  const statuses = uniq(rows.map(b => bugLabel(b).label))
  return { projects, severities, pris, statuses }
}

export function stepLabel(step?: string): string {
  return step && step !== 'done' ? (step === 'triage' ? '已定位' : step === 'fix' ? '已修复' : step === 'commit' ? '已提交' : step) : ''
}

const CLOSED_STATUS = new Set(['done', 'pause', 'closed', 'cancel'])

/** Candidates ordered open-first; closed ones are listed but disabled. Same rule as the legacy picker. */
export function candidatePicker(tasks: BugCandidate[], boundKey: string): { items: BugCandidate[]; openCount: number; closedCount: number } {
  const isOpen = (t: BugCandidate) => t.selectable !== false && !CLOSED_STATUS.has(t.status)
  const items = [...tasks.filter(isOpen), ...tasks.filter(t => !isOpen(t))]
  return { items, openCount: tasks.filter(isOpen).length, closedCount: tasks.length - tasks.filter(isOpen).length }
}

export function candidateLabel(t: BugCandidate): string {
  const names: Record<string, string> = { wait: '未开始', doing: '进行中', pause: '已暂停', done: '已完成', closed: '已关闭', cancel: '已取消' }
  const st = t.status ? `（${names[t.status] || t.status}）` : ''
  const dead = t.deadline && !t.deadline.startsWith('0000') ? ` · 截止 ${t.deadline.slice(5)}` : ''
  return `${t.source === 'zentao' ? '#' + t.key.slice(3) + ' ' : '本地 · '}${t.name}${st}${dead}`
}

export function candidateHint(c: { items: BugCandidate[]; openCount: number; closedCount: number }, localBugCount: number): string {
  if (!c.items.length) return '还没有可选任务，可以直接新建一个「修 Bug」任务。'
  const remoteOpen = c.items.filter(t => t.source === 'zentao' && t.selectable !== false && !CLOSED_STATUS.has(t.status)).length
  return `共 ${c.items.length} 个任务：可选 ${c.openCount} 个（本地修 Bug 任务 ${localBugCount} 个，远端未完成任务 ${remoteOpen} 个）${c.closedCount ? `，已完成 / 已暂停 ${c.closedCount} 个（不可选）` : ''}。`
}

export function detailFacts(d: BugDetail): [string, string][] {
  return [['严重程度', d.severity], ['优先级', d.pri], ['状态', d.status], ['产品', d.product], ['模块', d.module],
    ['创建人', d.opened_by], ['创建日期', d.opened_at], ['负责人', d.assigned_to]]
    .filter((pair): pair is [string, string] => !!pair[1])
}

export function validateResolve(input: { comment: string }): string {
  return String(input.comment || '').trim() ? '' : '请填写处理记录（根因、改动文件或验证步骤）后再回写禅道。'
}

/** Facts shown on the detail drawer header when the full ``bug-open`` has not returned yet. */
export function shortLink(link: string): string {
  return link.replace(/^https?:\/\//, '').slice(0, 56)
}
