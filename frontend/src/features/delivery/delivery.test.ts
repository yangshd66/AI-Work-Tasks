/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { decodeBoard } from './api'
import { mountDelivery } from './mount'
import { catalog, initial, metrics, pairKey, scope } from './selectors'

const node = { product:'59', product_name:'产品甲', project:'831', name:'项目一' }
const team = { enabled:true, online:true, directory:'/share/example' }
const req = {
  id:'one', code:'REQ-1', story_id:'55', stage:'dev', ...node, project_name:node.name,
  owner:'person', title:'告警筛选 https://internal.test/path', due:'2026-09-30', overdue:true, test_round:2,
  cases:{ total:4, passed:1, failed:2 },
  tasks:[{ id:'f', kind:'frontend', title:'布局', owner:'worker', status:'reopened', overdue:true, end:'2026-09-30' }],
  bugs:[{ id:'b', status:'resolved', title:'白屏', severity:2, task_id:'f' }]
}
const next = { ...req, id:'two', code:'REQ-2', story_id:'56', product:'60', title:'发布说明', stage:'acceptance',
  product_name:'产品乙', tasks:[], bugs:[], overdue:false }
const board = {
  today:'2026-10-01', updated_at:'2026-10-01T10:11:12', team, projects:[node],
  requirements:[next, req], warnings:[], remote:null
}
const receipt = {
  sender:'交接人甲', sent_at:'2026-09-28T12:05:50', origin:'ui', role:'dev', status:'partial',
  people:[{ actor:'研发乙', accepted_at:'2026-09-29T10:11:12' }, { actor:'研发丙', accepted_at:'' }]
}
const withReceipts = { ...board, requirements:[
  { ...req, receipt },
  { ...next, stage:'dev', receipt:{ ...receipt, status:'pending', sent_at:'2026-09-27T10:00:00', people:[{ actor:'研发丁', accepted_at:'' }] } },
  { ...req, id:'three', title:'已接手的需求', receipt:{ ...receipt, status:'accepted', people:receipt.people.slice(0,1) } },
  { ...req, id:'four', title:'未指派的需求', receipt:{ ...receipt, status:'unassigned', people:[] } },
  { ...req, id:'five', receipt:null }, { ...req, id:'six' }
] }

let app: ReturnType<typeof mountDelivery> | undefined
afterEach(() => { app?.unmount(); app = undefined; document.body.replaceChildren(); vi.restoreAllMocks() })
async function settle() {
  await new Promise(r => setTimeout(r,0))
  await nextTick()
}
async function setup(payload: unknown = board) {
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValue(payload)
  const summarize = vi.fn<(text:string) => Promise<string>>().mockResolvedValue('建议先解决延期')
  const root = document.createElement('div')
  document.body.append(root)
  app = mountDelivery(root, { transport, summarize, pickDirectory: async () => '/share/example' })
  await settle()
  async function click(label:string) {
    const btn = [...root.querySelectorAll('button')].find(b => b.textContent?.trim().startsWith(label))
    if (!btn) throw Error('找不到按钮 ' + label)
    btn.click()
    await settle()
  }
  async function change(label:string, value:string) {
    const el = root.querySelector<HTMLInputElement>(`[aria-label="${label}"]`)!
    el.value = value
    el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', { bubbles:true }))
    await settle()
  }
  return { root, click, change, transport, summarize }
}

describe('管理端只读交付看板', () => {
  it('待接手包含部分接手，优先显示最早交接，可叠加风险与人员筛选', async () => {
    const { root, click, change, summarize, transport } = await setup(withReceipts)
    const visible = () => [...root.querySelectorAll('.dv-row')].map(b => b.textContent)
    expect(visible()).toHaveLength(6)
    await click('待接手 2')
    expect(visible()).toEqual([expect.stringContaining('研发丁'), expect.stringContaining('部分接手 1/2')])
    await click('已延期')
    expect(visible()).toHaveLength(1)
    await click('产品甲')
    const detail = root.querySelector('[aria-label="本轮交接回执"]')!.textContent!
    expect(detail).toContain('交接人甲（UI 设计） → 研发')
    expect(detail).toContain('2026-09-28 12:05:50')
    expect(detail).toMatch(/研发丙\s*待接手\s*研发乙\s*已接手 · 2026-09-29 10:11:12/)
    await click('交付简报与 AI 汇总')
    await click('生成 AI 汇总')
    const facts = summarize.mock.calls[0]![0]
    expect(JSON.parse(facts)).toMatchObject({ 需求总数:1, 延期需求:1 })
    expect(facts).not.toMatch(/研发乙|研发丙|交接人甲|2026|receipt|回执/)
    await click('重置')
    await change('搜索交付记录','研发丙')
    expect(visible()).toHaveLength(1)
    await change('搜索交付记录','交接人甲')
    expect(visible()).toHaveLength(4)
    expect(transport.mock.calls).toEqual([['delivery-board', { role:'admin' }], ['delivery-workflow-plan', { role:'admin' }]])
  })

  it('已接手、未明确负责人分组互斥，刷新到旧数据或离线时不保留无效筛选', async () => {
    const { root, click, transport } = await setup(withReceipts)
    await click('已接手 1')
    expect(root.querySelector('.dv-row')?.textContent).toContain('已接手的需求')
    await click('未明确负责人 1')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    await click('产品甲')
    expect(root.querySelector('.dv-detail')?.textContent).toContain('请联系交接人核对分工')
    transport.mockResolvedValueOnce(board)
    await click('刷新看板')
    expect(root.querySelector('[aria-label="本轮交接"]')).toBeNull()
    expect(root.querySelectorAll('.dv-row')).toHaveLength(2)
    transport.mockResolvedValueOnce({ ...withReceipts, team:{ ...team, online:false } })
    await click('刷新看板')
    expect(root.textContent).toContain('团队目录离线')
    expect(root.textContent).not.toMatch(/本轮交接|研发丙/)
  })

  it('跨产品同号项目按风险排序，点击项目对比可收起其他项目并筛选临期需求', async () => {
    const { root, click } = await setup({ ...board, requirements:[{ ...next, due_soon:true }, req] })
    const groups = root.querySelectorAll('.dv-projects button')
    expect(groups).toHaveLength(2)
    expect(groups[0]?.textContent).toContain('产品甲')
    expect(groups[1]?.textContent).toContain('临期 1')
    ;(groups[1] as HTMLButtonElement).click()
    await settle()
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    expect(root.querySelector('.dv-row')?.textContent).toContain('发布说明')
    await click('重置')
    await click('三日内到期')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
  })
  it('项目编号跨产品同名，按双编号去重并包含无项目需求', () => {
    const data = decodeBoard({ ...board, requirements:[...board.requirements,
      { ...next, project:'', project_name:'', id:'none', stage:'done' }] })
    expect(catalog(data)).toHaveLength(3)
    expect(scope(data.requirements, { ...initial(), project:pairKey(node) }).map(r => r.id)).toEqual(['one'])
    expect(scope(data.requirements, { ...initial(), keyword:'worker' }).map(r => r.id)).toEqual(['one'])
    expect(metrics(data.requirements)).toMatchObject({ 已发布需求:1, 待验收需求:1, 待回归缺陷:1, 延期需求:1 })
    expect(() => decodeBoard({ ...board, requirements:[{ ...req, stage:'bad' }] })).toThrow('不完整')
  })

  it('风险筛选、关键词、验收和任务明细都引用同一批需求', async () => {
    const { root, click, change, transport } = await setup()
    expect(transport).toHaveBeenCalledExactlyOnceWith('delivery-board', { role:'admin' })
    await click('已延期')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    await click('产品甲')
    expect(root.querySelector('.dv-detail')?.textContent).toContain('布局')
    expect(root.querySelector('.dv-detail')?.textContent).toContain('白屏')
    await click('待验收')
    expect(root.textContent).toContain('发布说明')
    expect(root.querySelector('.dv-detail')).toBeNull()
    await click('有未关闭 Bug')
    await change('搜索交付记录','查不到')
    expect(root.textContent).toContain('没有符合条件')
    await click('重置')
    await change('阶段','dev')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
  })

  it('仅在主动选择后读取项目，丢失的来源不显示为零，不混入协作数量', async () => {
    const { root, click, change, transport } = await setup()
    await change('产品','59')
    await change('项目',pairKey(node))
    expect(transport).toHaveBeenCalledTimes(1)
    transport.mockResolvedValueOnce({ ...board, remote:{ ...node, tasks:null, bugs:{ total:10, active:7, resolved:1, closed:2, unlinked:1 } } })
    await click('读取禅道项目')
    expect(transport).toHaveBeenLastCalledWith('delivery-board',{ role:'admin', product:'59', project:'831' })
    expect(root.textContent).toContain('未获取任务数据')
    expect(root.textContent).toContain('Bug 10 个')
    expect(root.textContent).toContain('待修复 0')
    await change('产品','60')
    expect(root.textContent).not.toContain('Bug 10 个')
    expect(root.textContent).toContain('发布说明')
  })

  it('AI 只接收筛选后计数，筛选变化丢弃旧回复，模型失败仍保留本地简报', async () => {
    const { root, click, summarize } = await setup()
    await click('已延期')
    await click('交付简报与 AI 汇总')
    expect(summarize).not.toHaveBeenCalled()
    expect(root.textContent).toContain('禅道 #55')
    let finish!: (v: string) => void
    summarize.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await click('生成 AI 汇总')
    const facts = JSON.parse(summarize.mock.calls[0]![0])
    expect(facts).toMatchObject({ 需求总数:1, 研发中需求:1, 待验收需求:0, 延期需求:1, 待回归缺陷:1 })
    expect(Object.values(facts).every(Number.isInteger)).toBe(true)
    expect(summarize.mock.calls[0]![0]).not.toMatch(/worker|person|http|产品甲|布局|白屏|告警/)
    await click('待验收')
    finish('上一批的结论')
    await settle()
    expect(root.textContent).not.toContain('上一批的结论')
    summarize.mockRejectedValueOnce(new Error('private logs'))
    await click('生成 AI 汇总')
    expect(root.textContent).toContain('AI 汇总未完成')
    expect(root.textContent).not.toContain('private logs')
    expect(root.querySelector('pre')?.textContent).toContain('发布说明')
    await click('生成 AI 汇总')
    expect(root.textContent).toContain('建议先解决延期')
  })

  it('连接和断开均在确认后提交，失败可重试，离开释放样式', async () => {
    const offline = { ...board, team:{ enabled:false, online:false, directory:'' }, requirements:[] }
    const { root, click, transport } = await setup(offline)
    const dialog = root.querySelector('dialog')!
    dialog.showModal = vi.fn()
    dialog.close = vi.fn()
    await click('连接团队目录')
    await click('选择目录')
    await click('连接目录')
    expect(transport).toHaveBeenCalledTimes(1)
    await click('取消')
    await click('连接目录')
    transport.mockRejectedValueOnce(new Error('目录离线'))
    await click('确认连接')
    expect(root.textContent).toContain('目录离线')
    await click('连接目录')
    transport.mockResolvedValueOnce(board)
    await click('确认连接')
    expect(transport).toHaveBeenLastCalledWith('delivery-connect',{ role:'admin', directory:team.directory, confirm:true })
    await click('团队目录')
    await click('断开连接')
    await click('确认断开')
    expect(transport).toHaveBeenLastCalledWith('delivery-connect',{ role:'admin', directory:'', confirm:true })
    expect(root.querySelector('.dv-row')).toBeNull()
    app?.unmount()
    app = undefined
    expect(document.head.textContent).not.toContain('.delivery-view')
  })
})

describe('项目总览和跟进定位', () => {
  const overdue = { role:'dev', kind:'overdue', owners:['研发甲'], detail:'1 项任务已延期', action:'核对交付计划' }
  const quality = { role:'qa', kind:'quality', owners:['回归人乙'], detail:'1 个缺陷待回归', action:'验证修复' }
  const blocked = { role:'ui', kind:'dependency', owners:[], detail:'1 项前置任务未完成', action:'核对设计进度' }
  const risk = { ...req, attention:{ role:'dev', owners:['研发甲'], signals:[overdue, quality, blocked] } }
  const other = { ...next, attention:{ role:'product', owners:['产品丙'], signals:[
    { role:'product', kind:'acceptance', owners:['产品丙'], detail:'1 项待验收', action:'确认结果' }
  ] } }

  it('相同的项目号分产品显示，按需跟进的需求数去重，最多只显示首要问题', async () => {
    const { root, transport, summarize } = await setup({ ...board, requirements:[other, risk] })
    const projects = root.querySelectorAll('.dv-project')
    expect(projects).toHaveLength(2)
    expect(projects[0]?.textContent).toContain('产品甲')
    expect(projects[0]?.textContent).toContain('研发 1')
    expect(projects[0]?.textContent).toContain('1 项需跟进')
    expect(projects[0]?.textContent).toContain('已延期 1 · 质量风险 1 · 前置阻塞 1')
    expect(projects[0]?.textContent).toContain('1 项任务已延期')
    expect(projects[0]?.querySelector('.dv-first-title')?.textContent).toContain('告警筛选')
    expect(projects[0]?.textContent).not.toContain('回归人乙')
    const select = root.querySelector<HTMLButtonElement>('.dv-project-select')!
    select.click()
    await settle()
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    expect(root.querySelector('.dv-overview')?.textContent).toContain('取消筛选')
    select.click()
    await settle()
    expect(root.querySelectorAll('.dv-row')).toHaveLength(2)
    expect(transport).toHaveBeenCalledTimes(1)
    expect(summarize).not.toHaveBeenCalled()
  })

  it('角色和原因匹配同一条建议，单个项目可定位到人，未指派时不猜测', async () => {
    const { root, click, change, transport } = await setup({ ...board, requirements:[other, risk] })
    await click('测试 1')
    await change('跟进原因', 'overdue')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(0)
    await change('跟进原因', 'quality')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    expect(root.querySelector('.dv-follow')?.textContent).toContain('回归人乙')
    await click('定位详情')
    const details = root.querySelectorAll('.dv-signals .dv-entry')
    expect(details).toHaveLength(3)
    expect(details[0]?.textContent).toContain('验证修复')
    expect(details[2]?.textContent).toContain('UI 设计 · 负责人待定')
    expect(document.activeElement).toBe(root.querySelector('.dv-row'))
    await click('重置')
    expect(root.querySelector('.dv-detail')).toBeNull()
    await change('搜索交付记录', '回归人乙')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    await change('搜索交付记录', '')
    await change('跟进原因', 'dependency')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
    transport.mockResolvedValueOnce(board)
    await click('刷新看板')
    expect(root.querySelector('.dv-follow-filter')).toBeNull()
    expect(root.querySelectorAll('.dv-row')).toHaveLength(2)
  })

  it('定位可展开第二页的需求，已发布的旧信号不显示', async () => {
    const finished = Array.from({ length: 32 }, (_, i) => ({
      ...other, id:'closed' + i, stage:'done', due:'2025-01-01'
    }))
    const { root, click, change } = await setup({ ...board, requirements:[...finished, other] })
    expect(root.querySelectorAll('.dv-row')).toHaveLength(30)
    expect(root.querySelector('.dv-follow')?.textContent).toContain('1 项需跟进')
    await click('定位详情')
    expect(root.querySelector('.dv-item[data-requirement-id="two"] .dv-signals')?.textContent).toContain('确认结果')
    await change('跟进原因','any')
    expect(root.querySelectorAll('.dv-row')).toHaveLength(1)
  })

  it('拒绝未知角色和未知跟进原因，人员去重且不泄露原始属性', () => {
    const read = (signal: unknown) => decodeBoard({ ...board, requirements:[
      { ...risk, attention:{ ...risk.attention, signals:[signal] } }
    ] }).requirements[0]?.attention?.signals[0]
    expect(() => read({ ...quality, role:'admin' })).toThrow('不完整')
    expect(() => read({ ...quality, kind:'constructor' })).toThrow('不完整')
    expect(read({ ...quality, owners:['回归人乙','回归人乙',''], note:'忽略说明' })).toEqual(quality)
  })
})
