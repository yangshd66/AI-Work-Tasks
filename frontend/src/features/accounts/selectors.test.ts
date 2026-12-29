import { describe, expect, it } from 'vitest'
import { agoText, currentAccounts, isStale, meterTone, relativeReset, rowTip, segment, statusLabel, usageStrip, visibleWindows } from './selectors'
import type { AccountRow, AccountsState, LiveUsage } from './types'

const at = <T,>(list: T[], i = 0): T => list[i] as T
const NOW = new Date('2026-12-29T10:00:00').getTime()
const live = (windows: LiveUsage['windows'], extra: Partial<LiveUsage> = {}): LiveUsage =>
  ({ agent: 'codex', windows, status: 'ok', fetched_at: NOW / 1000 - 60, ...extra })
const row = (agent: string, overrides: Partial<AccountRow> = {}): AccountRow => ({
  id: `${agent}-1`, agent, agent_name: agent === 'codex' ? 'Codex' : agent === 'claude' ? 'Claude Code' : agent,
  label: `${agent} 工作号`, email: `${agent}@example.com`, plan: '', model: '', base_url: '', has_key: false,
  active: false, login: 'in', login_account: `${agent}@example.com`,
  usage: { percent: null, reset_at: '', updated_at: '' }, live: null, note: '', ...overrides
})
const state = (accounts: AccountRow[], extra: Partial<AccountsState> = {}): AccountsState => ({
  accounts, groups: [], standalone: [], active: {}, autoSwitch: false, ...extra
})

describe('visibleWindows', () => {
  it('sorts shortest period first and drops windows that already reset', () => {
    const windows = visibleWindows(live([
      { kind: 'weekly', used_percent: 3, reset_at: '2027-01-04 00:00' },
      { kind: 'session', used_percent: 16, reset_at: '2026-12-29 14:05' },
      { kind: 'session', used_percent: 90, reset_at: '2026-12-29 09:00' } // reset an hour ago
    ]), NOW)
    expect(windows.map(w => w.used_percent)).toEqual([16, 3])
  })
  it('ignores malformed percentages', () => {
    expect(visibleWindows(live([{ kind: 'daily', used_percent: 'n/a' as unknown as number }]), NOW)).toEqual([])
  })
})

describe('isStale / statusLabel', () => {
  it('is stale when the server flagged it, on error, or when the read is older than 10 minutes', () => {
    expect(isStale(live([{ kind: 'session', used_percent: 1 }]), NOW)).toBe(false)
    expect(isStale(live([{ kind: 'session', used_percent: 1 }], { stale: true }), NOW)).toBe(true)
    expect(isStale(live([], { status: 'error' }), NOW)).toBe(true)
    expect(isStale(live([{ kind: 'session', used_percent: 1 }], { fetched_at: NOW / 1000 - 601 }), NOW)).toBe(true)
    // every window already reset → nothing current to show
    expect(isStale(live([{ kind: 'session', used_percent: 1, reset_at: '2026-12-29 09:00' }]), NOW)).toBe(true)
  })
  it('keeps the four vendor states apart and never invents a monthly number', () => {
    expect(statusLabel('signed-out')).toBe('未登录')
    expect(statusLabel('never')).toBe('尚未获取额度')
    expect(statusLabel('unsupported')).toBe('该工具不提供可读取的额度')
    expect(statusLabel('no-quota')).toBe('API Key 登录没有额度窗口')
    expect(statusLabel('error')).toBe('读取失败')
    expect(statusLabel('ok')).toBe('')
    expect(statusLabel('error', { agent: 'codex', windows: [], status: 'error', status_label: '读取失败：网络超时' })).toBe('读取失败：网络超时')
  })
})

describe('currentAccounts', () => {
  it('prefers the bound row the block points at, else the tool login, else a bare segment', () => {
    const codex = row('codex', { id: 'a', active: true })
    const claude = row('claude', { id: '', virtual: true, label: 'me@example.com' })
    const s = state([codex, claude], { active: { codex: 'a', cursor: 'missing' }, groups: [
      { id: 'codex', name: 'Codex', login: 'in', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: true, docs: '', active: 'a', virtual: false, accounts: ['a'] },
      { id: 'claude', name: 'Claude Code', login: 'in', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: true, docs: '', active: '', virtual: true, accounts: [] },
      { id: 'cursor', name: 'Cursor', login: 'out', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: true, docs: '', active: 'missing', virtual: false, accounts: [] },
      { id: 'custom', name: '自定义模型', login: 'unknown', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: false, docs: '', active: '', virtual: false, accounts: [] }
    ] })
    const current = currentAccounts(s)
    expect(current.map(a => a.agent)).toEqual(['codex', 'claude', 'cursor'])
    expect(at(current).id).toBe('a')
    expect(at(current, 1).virtual).toBe(true)
    expect(at(current, 2).id).toBe('')
    expect(current.some(a => a.agent === 'custom')).toBe(false)
  })
})

describe('usageStrip', () => {
  it('shows one segment per signed-in agent in server order, with live windows and reset times', () => {
    const s = state([
      row('codex', { id: 'a', active: true, live: live([
        { kind: 'weekly', used_percent: 3.2, reset_at: '2027-01-04 00:00' },
        { kind: 'session', used_percent: 16.4, reset_at: '2026-12-29 14:05' } ]) }),
      row('claude', { id: '', virtual: true, label: 'me@example.com', email: 'me@example.com',
        live: live([{ kind: 'session', used_percent: 41, reset_at: '2026-12-29 12:00' }], { agent: 'claude' }) }),
      row('custom', { id: 'c', usage: { percent: 50, reset_at: '', updated_at: '' } })
    ], { active: { codex: 'a' }, groups: [
      { id: 'claude', name: 'Claude Code', login: 'in', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: true, docs: '', active: '', virtual: true, accounts: [] },
      { id: 'codex', name: 'Codex', login: 'in', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: true, docs: '', active: 'a', virtual: false, accounts: ['a'] },
      { id: 'custom', name: '自定义模型', login: 'unknown', login_account: '', identity: '', login_cmd: '', login_hint: '', login_exec: false, docs: '', active: '', virtual: false, accounts: ['c'] }
    ] })
    const strip = usageStrip(s, NOW)
    expect(strip.map(x => x.agent)).toEqual(['claude', 'codex'])
    const codex = strip.find(x => x.agent === 'codex')!
    expect(codex.windows.map(w => w.kind)).toEqual(['session', 'weekly'])
    expect(codex.windows.map(w => w.used_percent)).toEqual([16, 3])
    expect(codex.account).toBe('codex 工作号')
    expect(codex.status).toBe('ok')
    expect(codex.stale).toBe(false)
    expect(codex.tip[1]).toBe('5 小时已用 16%，4 小时后重置（周二 12月29日 14:05）')
    expect(codex.tip[2]).toBe('本周已用 3%，6 天后重置（周一 1月4日 00:00）')
    expect(codex.tip[codex.tip.length - 1]).toContain('设置 → 账号')
    const claude = strip.find(x => x.agent === 'claude')!
    expect(claude.account).toBe('')
    expect(claude.tip[0]).toBe('Claude Code · me@example.com')
  })

  it('falls back to the manual month number only when no live window exists', () => {
    const s = state([row('codex', { id: 'a', active: true, usage: { percent: 42, reset_at: '', updated_at: '2026-12-28T10:00:00' } })],
      { active: { codex: 'a' } })
    const seg = at(usageStrip(s, NOW))
    expect(seg.windows).toEqual([])
    expect(seg.monthPercent).toBe(42)
    expect(seg.tip[1]).toBe('本月已用 42%')
  })

  it('says 未登录 / 尚未获取 / 不支持 instead of a fake percentage', () => {
    const signedOut = state([row('cursor', { login: 'out', active: true, live: live([], { status: 'signed-out' }) })], { active: { cursor: 'cursor-1' } })
    expect(at(usageStrip(signedOut, NOW)).statusLabel).toBe('未登录')
    expect(at(usageStrip(signedOut, NOW)).tip[1]).toBe('未登录')
    const never = state([row('codex', { active: true, live: live([], { status: 'never', fetched_at: 0 }) })], { active: { codex: 'codex-1' } })
    expect(at(usageStrip(never, NOW)).statusLabel).toBe('尚未获取额度')
    const unsupported = state([row('codex', { active: true, live: live([], { status: 'unsupported' }) })], { active: { codex: 'codex-1' } })
    expect(at(usageStrip(unsupported, NOW)).statusLabel).toBe('该工具不提供可读取的额度')
  })

  it('marks an expired read as stale and flags the refreshing agent', () => {
    const s = state([row('codex', { active: true, live: live([{ kind: 'session', used_percent: 10 }], { fetched_at: NOW / 1000 - 900 }) })],
      { active: { codex: 'codex-1' }, refreshing: 'codex' })
    const seg = at(usageStrip(s, NOW))
    expect(seg.stale).toBe(true)
    expect(seg.refreshing).toBe(true)
    expect(seg.tip.some(l => l.includes('过期'))).toBe(true)
  })

  it('keeps a segment whose windows all reset as「数据过期」instead of a stale number', () => {
    const s = state([row('codex', { active: true, label: '', email: '', live: live([{ kind: 'session', used_percent: 10, reset_at: '2026-12-29 08:00' }], { fetched_at: 0 }) })],
      { active: { codex: 'codex-1' } })
    const seg = at(usageStrip(s, NOW))
    expect(seg.windows).toEqual([])
    expect(seg.stale).toBe(true)
    expect(seg.tip[1]).toBe('数据已过期')
  })
  it('drops a segment with no current account and no reading at all', () => {
    expect(usageStrip(state([row('codex', { id: '', label: '', email: '' })]), NOW)).toEqual([])
  })
})

describe('rowTip / helpers', () => {
  it('describes a manual row without pretending it is live', () => {
    const lines = rowTip(row('codex', { label: '工作', email: 'w@example.com', plan: 'Plus',
      usage: { percent: 30, reset_at: '2027-01-01', updated_at: '2026-12-28T09:30:00' } }), NOW)
    expect(lines).toEqual(['Codex · 工作', '本月已用 30%', '套餐 / 说明：Plus', '登录标识：w@example.com',
      '额度重置：2027-01-01', '更新于 2026-12-28 09:30'])
  })
  it('shows the vendor reason when nothing is readable', () => {
    expect(rowTip(row('claude', { live: live([], { status: 'no-quota', status_label: 'API Key 登录没有额度窗口' }) }), NOW)[1])
      .toBe('API Key 登录没有额度窗口')
  })
  it('formats relative times and tones', () => {
    expect(meterTone(59)).toBe('')
    expect(meterTone(60)).toBe('warn')
    expect(meterTone(85)).toBe('danger')
    expect(agoText(NOW / 1000, NOW)).toBe('刚刚更新')
    expect(agoText(NOW / 1000 - 5 * 60, NOW)).toBe('5 分钟前更新')
    expect(agoText(0, NOW)).toBe('')
    expect(relativeReset('2026-12-29 10:30', NOW)).toBe('30 分钟后重置（今天 10:30）')
    expect(relativeReset('', NOW)).toBe('')
    expect(segment(row('codex'), '', NOW).status).toBe('never')
  })
})
