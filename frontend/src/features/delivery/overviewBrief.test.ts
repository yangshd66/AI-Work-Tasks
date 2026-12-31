/* @vitest-environment jsdom */
import { describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { decodeBoard } from './api'
import { overviewBrief, overviewMetrics } from './overviewBrief'
import SummaryPanel from './SummaryPanel.vue'

const today = '2026-11-10'
const base = {
  id: 'one', title: '模拟需求一', project_name: '模拟项目', stage: 'dev', test_round: 1,
  tasks: [], bugs: [], cases: { total: 0, passed: 0, failed: 0 }
}
const receipt = {
  role: 'dev', status: 'partial', people: [{ actor: '甲', accepted_at: today }, { actor: '乙' }]
}
const pending = { kind: 'pending', role: 'dev', owners: ['乙'], detail: '部分接手', action: '确认接手' }
const quality = { kind: 'quality', role: 'qa', owners: ['模拟测试员'], detail: '回归异常', action: '核对失败用例' }
const blocked = { kind: 'dependency', role: 'ui', owners: ['丙'], detail: '前置任务未完成', action: '核对依赖' }
const attention = { role: 'dev', owners: ['甲', '乙'], signals: [quality, { ...quality, role: 'dev',
  owners: ['甲'], action: '核对修复进度' }, blocked, pending] }
const rows = (requirements: unknown[]) => decodeBoard({ today, team: {}, projects: [], requirements }).requirements
const selected = rows([
  { ...base, id: 'two', title: '模拟需求二', attention: { ...attention, signals: [
    { ...pending, kind: 'unassigned', owners: [], detail: '未指派', action: '核对分工' }] } },
  { ...base, attention, receipt },
  { ...base, id: 'three', title: '模拟需求三', attention: { ...attention, signals: [] } }
])

describe('当前筛选下的管理端简报', () => {
  it('跟进总数和每类风险分别按需求去重，本地按优先级保留各角色的处理建议', () => {
    expect(overviewMetrics(selected)).toMatchObject({
      需求总数: 3, 需跟进需求: 2, 待接手需求: 1, 未明确负责人需求: 1, 前置阻塞需求: 1, 质量风险需求: 1
    })
    const text = overviewBrief(selected, today)
    expect(text).toContain('需跟进 2 项')
    expect(text).toContain('待接手 1 项（含部分接手）')
    expect(text.match(/模拟需求一/g)).toHaveLength(1)
    expect(text.indexOf('模拟需求一')).toBeLessThan(text.indexOf('模拟需求二'))
    expect(text).not.toContain('模拟需求三')
    expect(text).toContain('测试 · 模拟测试员 · 核对失败用例')
    expect(text).toContain('研发 · 甲 · 核对修复进度')
    expect(text).toContain('UI 设计 · 丙 · 核对依赖')
    expect(text).toContain('研发 · 负责人待定 · 核对分工')
  })

  it('旧数据保留交接统计和延期需求，不把缺少的风险明细当作零', () => {
    const legacy = rows([{ ...base, receipt, overdue: true }])
    expect(overviewMetrics(legacy)).toMatchObject({ 待接手需求: 1, 延期需求: 1 })
    expect(overviewMetrics(legacy)).not.toHaveProperty('前置阻塞需求')
    const text = overviewBrief(legacy, today)
    expect(text).toContain('模拟需求一 · 研发中 · 已延期')
    expect(text).not.toContain('前置阻塞 0')
    expect(overviewBrief(selected.slice(2), today)).toContain('需求索引')
  })

  it('已发布的历史信号不计入跟进，简报明细上限不截断统计', () => {
    const pendingRows = Array.from({ length: 11 }, (_, i) => ({ ...base, id: String(i), attention }))
    const all = rows([...pendingRows, { ...base, title: '已发布记录', stage: 'done', attention }])
    expect(overviewMetrics(all)).toMatchObject({ 需求总数: 12, 需跟进需求: 11, 质量风险需求: 11 })
    const brief = overviewBrief(all, today)
    expect(brief).toContain('另有 1 项可在看板查看')
    expect(brief).not.toContain('已发布记录')
  })

  it('复制仅写入本地简报，主动生成 AI 汇总时只传数字', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    const summarize = vi.fn().mockResolvedValue('模拟汇总')
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const app = createApp(SummaryPanel, { rows: selected, today, summarize, transport: vi.fn().mockResolvedValue({}) })
    const root = document.createElement('div')
    try {
      app.mount(root)
      await nextTick()
      const click = (name: string) => [...root.querySelectorAll('button')].find(b => b.textContent === name)!.click()
      click('复制简报')
      await nextTick()
      expect(writeText).toHaveBeenCalledWith(overviewBrief(selected, today))
      expect(summarize).not.toHaveBeenCalled()
      click('生成 AI 汇总')
      const payload = summarize.mock.calls[0]![0]
      expect(JSON.parse(payload)).toEqual(overviewMetrics(selected))
      expect(Object.values(JSON.parse(payload)).every(Number.isInteger)).toBe(true)
      expect(payload).not.toMatch(/模拟|甲|乙|丙|核对|回归异常|前置任务|2026/)
    } finally {
      app.unmount()
      vi.unstubAllGlobals()
    }
  })
})
