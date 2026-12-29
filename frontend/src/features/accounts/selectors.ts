import type { AccountsState, AccountRow, LiveUsage, StripSegment, UsageStatus, UsageWindow } from './types'

/* Pure derivation shared by the accounts page and the status bar (Antumi-style): one source of
 * truth (``accounts-state``), windows sorted shortest period first, windows whose reset time has
 * passed are dropped, and the four vendor states (未登录 / 未获取 / 不支持 / 过期) stay distinct
 * instead of collapsing into a fake「本月 N%」. */

export const WINDOW_LABEL: Record<string, string> = { session: '5 小时', daily: '每天', weekly: '本周', monthly: '本月' }
const WINDOW_ORDER: Record<string, number> = { session: 0, daily: 1, weekly: 2, monthly: 3 }
/** Same threshold as ``workspace_usage.STALE`` (10 min). */
export const STALE_SECONDS = 600

export const round = (n: number) => Math.max(0, Math.min(100, Math.round(Number(n) || 0)))
export const meterTone = (pct: number) => (pct >= 85 ? 'danger' : pct >= 60 ? 'warn' : '')

/** Live windows in display order; a window whose reset time already passed belongs to the previous
 *  period and is not shown (the vendor's next read will bring the new one). */
export function visibleWindows(live: LiveUsage | null | undefined, now = Date.now()): UsageWindow[] {
  return (live?.windows || [])
    .filter(w => Number.isFinite(Number(w.used_percent)) && !resetPassed(w.reset_at, now))
    .map(w => ({ ...w, used_percent: round(w.used_percent) }))
    .sort((a, b) => (WINDOW_ORDER[a.kind] ?? 9) - (WINDOW_ORDER[b.kind] ?? 9))
}
export function resetPassed(reset?: string, now = Date.now()): boolean {
  if (!reset) return false
  const at = new Date(String(reset).replace(' ', 'T')).getTime()
  return Number.isFinite(at) && at <= now
}

export function isStale(live: LiveUsage | null | undefined, now = Date.now()): boolean {
  if (!live) return false
  if (live.stale) return true
  if (live.status === 'error') return true
  const fetched = Number(live.fetched_at) || 0
  if (fetched && now / 1000 - fetched > STALE_SECONDS) return true
  return (live.windows || []).length > 0 && (live.windows || []).every(w => resetPassed(w.reset_at, now))
}

export const statusOf = (live: LiveUsage | null | undefined): UsageStatus => live?.status || 'never'
export function statusLabel(status: UsageStatus, live?: LiveUsage | null): string {
  if (live?.status_label) return live.status_label
  const labels: Record<UsageStatus, string> = {
    ok: '', 'signed-out': '未登录', never: '尚未获取额度', unsupported: '该工具不提供可读取的额度',
    'no-quota': 'API Key 登录没有额度窗口', error: '读取失败', unknown: '无法确认登录状态'
  }
  return labels[status] || ''
}

/** ``N 分钟前更新`` like the legacy agoText(); '' when never fetched. */
export function agoText(epoch?: number, now = Date.now()): string {
  const secs = Number(epoch) || 0
  if (!secs) return ''
  const mins = Math.max(0, Math.round((now / 1000 - secs) / 60))
  if (mins < 1) return '刚刚更新'
  if (mins < 60) return `${mins} 分钟前更新`
  return `${Math.round(mins / 60)} 小时前更新`
}

const pad = (n: number) => String(n).padStart(2, '0')
export function weekdayName(at: Date): string {
  return ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][at.getDay()] + ' ' + `${at.getMonth() + 1}月${at.getDate()}日`
}
/** 「43 分钟后重置（今天 14:05）」/「3 天后重置（周一 1月5日 00:00）」. */
export function relativeReset(text?: string, now = Date.now()): string {
  if (!text) return ''
  const at = new Date(text.replace(' ', 'T'))
  if (isNaN(at.getTime())) return `重置于 ${text}`
  const clock = text.slice(11, 16)
  const mins = Math.max(0, Math.round((at.getTime() - now) / 60000))
  if (mins < 60) return `${mins} 分钟后重置（今天 ${clock}）`
  const hours = Math.round(mins / 60)
  if (hours < 48) return `${hours} 小时后重置（${weekdayName(at)} ${clock}）`
  return `${Math.round(hours / 24)} 天后重置（${weekdayName(at)} ${clock}）`
}

const title = (a: AccountRow) => `${a.agent_name || a.agent} · ${a.label || a.email || ''}`.replace(/ · $/, '')

/** Hover-card lines for a row: live windows with reset times, else the manual number or the reason. */
export function rowTip(a: AccountRow, now = Date.now()): string[] {
  const lines = [title(a)]
  const windows = visibleWindows(a.live, now)
  for (const w of windows) lines.push(`${WINDOW_LABEL[w.kind] || w.kind}：已用 ${round(w.used_percent)}%${w.reset_at ? `，${relativeReset(w.reset_at, now)}` : ''}`)
  if (windows.length && a.live?.fetched_at) lines.push(agoText(a.live.fetched_at, now))
  if (!windows.length) {
    if (a.usage?.percent !== null && a.usage?.percent !== undefined) lines.push(`本月已用 ${a.usage.percent}%`)
    else lines.push(a.live?.reason || a.live?.status_label || '本月 未统计')
  }
  if (a.plan) lines.push(`套餐 / 说明：${a.plan}`)
  if (a.email && a.email !== a.label) lines.push(`登录标识：${a.email}`)
  if (!windows.length && a.usage?.reset_at) lines.push(`额度重置：${a.usage.reset_at}`)
  if (!windows.length) lines.push(a.usage?.updated_at ? `更新于 ${String(a.usage.updated_at).slice(0, 16).replace('T', ' ')}` : '还没有记录用量')
  return lines
}

/** The rows the status bar treats as「current」: bound rows the block points at, else the tool's own
 *  login (virtual card) when that tool has no bound row in use. One per agent at most. */
export function currentAccounts(state: AccountsState | null | undefined): AccountRow[] {
  const accounts = state?.accounts || []
  const activeMap = state?.active || {}
  const bound = accounts.filter(a => a.id && activeMap[a.agent] === a.id)
  const used = new Set(bound.map(a => a.agent))
  const virtual = accounts.filter(a => a.virtual && !used.has(a.agent))
  // A tool signed in on this machine shows even when it has no bound row and no virtual card was
  // synthesised (e.g. identity unknown): a bare「未登录/未获取」segment keeps the bar honest.
  const known = new Set([...bound, ...virtual].map(a => a.agent))
  const groups = (state?.groups || []).filter(g => g.id !== 'custom' && !known.has(g.id))
  return [...bound, ...virtual, ...groups.map(g => bareRow(g.id, g.name))]
}

function bareRow(agent: string, name: string): AccountRow {
  return { id: '', agent, agent_name: name, label: '', email: '', plan: '', model: '', base_url: '',
    has_key: false, active: false, login: 'unknown', login_account: '',
    usage: { percent: null, reset_at: '', updated_at: '' }, live: null, note: '' }
}

/** Status-bar segments: one per built-in agent that has something to say (a current account or a
 *  vendor reading), in the server's agent order. Custom models have no vendor quota and never show. */
export function usageStrip(state: AccountsState | null | undefined, now = Date.now()): StripSegment[] {
  const order = (state?.groups || []).map(g => g.id).filter(id => id !== 'custom')
  const rank = (id: string) => { const i = order.indexOf(id); return i < 0 ? 99 : i }
  return currentAccounts(state)
    .map(a => segment(a, state?.refreshing || '', now))
    // Nothing to say = no windows, never fetched, no current account name, not stale.
    .filter(s => s.windows.length || s.status !== 'never' || s.account || s.stale)
    .sort((x, y) => rank(x.agent) - rank(y.agent))
}

export function segment(a: AccountRow, refreshing = '', now = Date.now()): StripSegment {
  const live = a.live || null
  const windows = visibleWindows(live, now)
  const status = statusOf(live)
  const stale = isStale(live, now)
  const account = a.virtual ? '' : (a.label || a.email || '')
  const tip = [[a.agent_name, a.label || a.email].filter(Boolean).join(' · ')]
  for (const w of windows) tip.push(`${WINDOW_LABEL[w.kind] || w.kind}已用 ${round(w.used_percent)}%${w.reset_at ? `，${relativeReset(w.reset_at, now)}` : ''}`)
  if (windows.length && live?.fetched_at) tip.push(agoText(live.fetched_at, now))
  if (!windows.length) {
    if (stale && (live?.windows || []).length) tip.push('数据已过期')
    else if (a.usage?.percent !== null && a.usage?.percent !== undefined) tip.push(`本月已用 ${a.usage.percent}%`)
    else if (status === 'ok' && live?.reason) tip.push(live.reason)
    else tip.push(statusLabel(status, live) || live?.reason || '本月用量未统计')
    if (a.usage?.reset_at) tip.push(`额度重置 ${a.usage.reset_at}`)
  }
  if (stale && windows.length) tip.push('数据可能已过期，点击刷新')
  if (status === 'signed-out' || status === 'unknown') tip.push('点击到「设置 → 账号」登录')
  else tip.push('点击到「设置 → 账号」查看详情')
  return { agent: a.agent, name: a.agent_name, account, windows,
    monthPercent: windows.length ? null : a.usage?.percent ?? null,
    status, statusLabel: statusLabel(status, live), stale,
    refreshing: refreshing === 'all' || refreshing === a.agent, tip }
}
