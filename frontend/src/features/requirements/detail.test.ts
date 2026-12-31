/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import RequirementDetail from './components/RequirementDetail.vue'
import { requirementContext } from './context'
import { useRequirementStore, type RequirementSeed } from './store'

let app: ReturnType<typeof createApp>
afterEach(() => { app?.unmount(); document.body.replaceChildren(); vi.restoreAllMocks() })
const roleTabs = { ui: 'UI 设计', dev: '研发任务', qa: '测试验收', product: '需求详情' }
const requirement = { id: 'R', title: '权限校验', updated_at: 't1' }
const empty = { tasks: [], cases: [], bugs: [] }
const task = { id: 'T', req_id: 'R', title: '权限弹窗', status: 'pending' }
const bug = { id: 'B', req_id: 'R', title: '保存失败', status: 'active', severity: 2 }
function report(stage: string, to: string, updated_at = 't1') {
  return { id: 'R', stage, to, updated_at, token: 'round', model: '', preview: '',
    checks: [{ key: 'owner', level: 'pass', label: '接收人', detail: '已分工' }] }
}
const guide = {
  model: 'Codex 默认模型',
  skills: [{ id: 'one', name: '界面', description: '界面检查' }, { id: 'two', name: '接口', description: '校验' }],
  steps: [
    { id: 'align', label: '核对范围', purpose: '明确改动', draft: '读取验收要求', selected: ['two'] },
    { id: 'submit', label: '提测说明', purpose: '请核实结果', draft: '整理材料', selected: [] }
  ]
}

async function mount(role: RequirementSeed['role'], data: Record<string, unknown> = {}, fields: Record<string, unknown> = {}) {
  const pinia = createPinia()
  const store = useRequirementStore(pinia)
  const snapshot = { ...empty, ...data, requirement: { ...requirement, stage: role, ...fields } }
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce({ ...snapshot, requirements: [snapshot.requirement] })
  store.connect({ role, actor: '本机用户', profiles: [] }, { transport, navigate: vi.fn(), select: vi.fn() }, 'home', 'R')
  await vi.waitFor(() => expect(store.loading).toBe(false))
  const root = document.createElement('div')
  document.body.append(root)
  app = createApp({ render: () => h(RequirementDetail, { icons: {}, reqId: 'R', initialTab: roleTabs[role] }) })
  app.use(pinia).provide(requirementContext, store).mount(root)
  function button(label: string) {
    const el = [...root.querySelectorAll('button')].find(b => b.textContent?.trim().startsWith(label))
    if (!el) throw Error('找不到按钮 ' + label)
    return el
  }
  async function click(label: string) {
    button(label).click()
    await new Promise(resolve => setTimeout(resolve, 0))
    await nextTick()
  }
  async function input(selector: string, value: string) {
    const el = root.querySelector<HTMLInputElement | HTMLSelectElement>(selector)!
    el.value = value
    el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input'))
    await nextTick()
  }
  return { transport, root, button, click, input, store, snapshot }
}

describe('团队交接回执', () => {
  const sync = { enabled: true, online: true }
  const receipt = { status: 'pending', mine: 'pending', accepted: 0, total: 2, sender: '设计甲',
    sent_at: '2026-12-29T11:10:00', origin: 'ui', role: 'dev', accepted_at: '' }
  const shared = { team_revision: 's1', receipt }

  it('仅经本人确认后接手和撤销，使用当前版本，不触发流转且保留助手输入', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const { root, click, transport, snapshot, store, input } = await mount('dev', { sync }, shared)
    expect(root.textContent).toContain('设计甲（UI 设计）')
    expect(root.textContent).toContain('2026-12-29 11:10:00')
    await click('确认接手')
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('不写入禅道'))
    expect(transport).toHaveBeenCalledTimes(1)
    transport.mockResolvedValueOnce(guide)
    await click('打开研发流程助手')
    await input('.assist-body textarea', '待确认的草稿')
    confirm.mockReturnValue(true)
    const accepted = { ...receipt, status: 'partial', mine: 'accepted', accepted: 1, accepted_at: '2026-12-29T11:20:00' }
    transport.mockResolvedValueOnce({ ...snapshot, requirement: { ...snapshot.requirement, updated_at: 't2', receipt: accepted } })
    const first = store.setReceipt(true)
    expect(await store.setReceipt(true)).toBe(false)
    expect(await first).toBe(true)
    expect(transport).toHaveBeenLastCalledWith('requirements-receipt',
      { id: 'R', expected_updated_at: 't1', accepted: true, confirm: true, role: 'dev' })
    expect(root.textContent).toContain('1 / 2 人已接手')
    expect(root.textContent).toContain('我已接手 2026-12-29 11:20:00')
    expect(store.assistDrafts.get('R')?.revision).toBe('t2')
    expect(root.querySelector<HTMLTextAreaElement>('.assist-body textarea')?.value).toBe('待确认的草稿')
    transport.mockResolvedValueOnce({ ...snapshot, requirement: { ...snapshot.requirement, updated_at: 't3' } })
    await click('撤销接手')
    expect(transport).toHaveBeenLastCalledWith('requirements-receipt',
      { id: 'R', expected_updated_at: 't2', accepted: false, confirm: true, role: 'dev' })
    expect(transport).toHaveBeenCalledTimes(4)
    expect(root.textContent).toContain('待我接手')
  })

  it('版本冲突后仅按需刷新团队状态，不重复确认、不丢提测说明', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const { root, click, input, store, transport, snapshot } = await mount('dev', { sync }, shared)
    await input('.handoff-note textarea', '回归权限校验')
    transport.mockRejectedValueOnce(new Error('版本冲突'))
    await click('确认接手')
    expect(store.notice?.text).toBe('版本冲突')
    confirm.mockReturnValueOnce(false)
    await click('刷新回执')
    expect(transport).toHaveBeenCalledTimes(2)
    transport.mockResolvedValueOnce({ ...snapshot, requirements: [{ ...snapshot.requirement, updated_at: 't2',
      receipt: { ...receipt, accepted: 1, status: 'partial' } }] })
    await click('刷新回执')
    expect(transport).toHaveBeenCalledTimes(3)
    expect(transport).toHaveBeenLastCalledWith('requirements-team-refresh', expect.anything())
    expect(root.textContent).toContain('部分接手')
    expect(root.querySelector<HTMLTextAreaElement>('.handoff-note textarea')?.value).toBe('回归权限校验')
  })

  it('离线只读，刷新后恢复操作，旧数据和非接手人无写入口', async () => {
    const { root, click, button, store, transport, snapshot } = await mount('dev', { sync: { ...sync, online: false } }, shared)
    expect(button('确认接手').disabled).toBe(true)
    expect(await store.setReceipt(true)).toBe(false)
    transport.mockResolvedValueOnce({ ...snapshot, sync, requirements: [snapshot.requirement] })
    await click('刷新回执')
    expect(button('确认接手').disabled).toBe(false)
    for (const fields of [{ receipt: { ...receipt, mine: '' } }, { receipt: { ...receipt, role: 'qa' } },
      { receipt: null }, { receipt: undefined }, { team_revision: '' }, { archived: true }]) {
      transport.mockResolvedValueOnce({ ...snapshot, sync, requirements: [{ ...snapshot.requirement, ...fields }] })
      await store.syncAction('team-refresh')
      expect(root.textContent).not.toContain('确认接手')
      expect(await store.setReceipt(true)).toBe(false)
    }
    expect(transport.mock.calls.some(([action]) => action === 'requirements-receipt')).toBe(false)
  })

  it('产品接手或撤销后仍显示上游真实退回理由和说明', async () => {
    const logs = [
      ...['确认接手本轮交接', '撤销本轮接手'].map(note => ({ from: 'handoff', to: 'handoff', role: 'product', note })),
      { from: 'ui', to: 'handoff', role: 'ui', time: receipt.sent_at, actor: receipt.sender,
        note: '请补充空状态', brief: '按新增权限分情况' }
    ]
    const { root } = await mount('product', { sync }, { ...shared, handoff: {}, stage: 'handoff', logs, rejected: true,
      receipt: { ...receipt, role: 'product' } })
    expect(root.querySelector('.handoff-overview .warning')?.textContent).toContain('请补充空状态')
    expect(root.querySelector('.assist-incoming')?.textContent).toContain('按新增权限分情况')
  })

  it('研发阶段内退回后按交接时间定位原因，不把后续编辑当成交接', async () => {
    const logs = [
      { role: 'product', actor: '产品甲', from: 'dev', to: 'dev', time: 't2', note: '需求内容更新为 v2' },
      { role: 'product', actor: '产品甲', from: 'dev', to: 'dev', time: 't1', note: '请修复提交校验' }
    ]
    const { root } = await mount('dev', { sync }, { ...shared, handoff: {}, logs, rejected: true,
      receipt: { ...receipt, origin: 'dev', sender: '产品甲', sent_at: 't1' } })
    expect(root.querySelector('.handoff-overview .warning')?.textContent).toContain('请修复提交校验')
  })
})

describe('本机需求详情', () => {
  it('按选择顺序组合技能，手动接续结果，只有确认的说明跟随阶段流转', async () => {
    const { root, transport, click, input, snapshot } = await mount('dev', {}, { handoff: { dev_count: 1, dev_done: 1 } })
    expect(transport).toHaveBeenCalledTimes(1)
    transport.mockResolvedValueOnce(guide)
    await click('打开研发流程助手')
    expect(transport).toHaveBeenLastCalledWith('requirements-assist-plan', { id: 'R', expected_updated_at: 't1' })
    root.querySelector<HTMLInputElement>('.assist-skills input')!.click()
    await input('.assist-body textarea', '已核实输入')
    transport.mockResolvedValueOnce({ text: '请核对验收环境' })
    await click('生成本步草稿')
    expect(transport).toHaveBeenLastCalledWith('requirements-assist-run', {
      id: 'R', expected_updated_at: 't1', step: 'align', input: '已核实输入', selected: ['two', 'one']
    })
    await click('传给下一步')
    expect(root.querySelector<HTMLTextAreaElement>('.assist-body textarea')?.value).toContain('请核对验收环境')
    await input('.assist-body label:last-of-type textarea', '用测试账号验证权限')
    await click('填入提测说明')
    await click('确认用作交接说明')
    expect(transport).toHaveBeenCalledTimes(3)
    expect(root.querySelector('.assist-share')?.textContent).toContain('用测试账号验证权限')
    transport.mockResolvedValueOnce(report('dev', 'qa')).mockResolvedValueOnce({ ...snapshot, requirement: { ...snapshot.requirement, stage: 'qa' } })
    await click('完成并提测')
    await click('确认并提交测试')
    expect(transport).toHaveBeenLastCalledWith('requirements-transition', expect.objectContaining({
      brief: '用测试账号验证权限', confirm_brief: true, note: '用测试账号验证权限', to: 'qa'
    }))
    expect(root.querySelector('.role-assist')).toBeNull()
  })

  it('显示上游说明，未启用模型仍可编辑，取消附带后无草稿进入正式记录', async () => {
    const { root, transport, button, click, input, snapshot } = await mount('dev', {}, {
      logs: [{ role:'ui', actor:'设计', from:'ui', to:'dev', time:'t0', brief:'补充空状态' }], handoff: {}
    })
    expect(root.querySelector('.assist-incoming')?.textContent).toContain('补充空状态')
    transport.mockResolvedValueOnce({ ...guide, model:'' })
    await click('打开研发流程助手')
    expect(button('生成本步草稿').disabled).toBe(true)
    await input('.assist-body textarea', '内部记录')
    await click('确认用作交接说明')
    await click('取消附带')
    await input('.handoff-note textarea', '验证权限')
    transport.mockResolvedValueOnce(report('dev', 'qa')).mockResolvedValueOnce({ ...snapshot, requirement: { ...snapshot.requirement, stage: 'qa' } })
    await click('完成并提测')
    await click('确认并提交测试')
    expect(transport.mock.calls.at(-1)?.[1]).not.toHaveProperty('brief')
    expect(JSON.stringify(transport.mock.calls)).not.toContain('内部记录')
  })

  it('更新需求期间迟到的模型结果不得覆盖工作草稿', async () => {
    const { root, click, transport, snapshot, store } = await mount('dev', { tasks: [{ ...task, kind:'frontend' }] })
    transport.mockResolvedValueOnce(guide)
    await click('打开研发流程助手')
    let finish!: (data: unknown) => void
    transport.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await click('生成本步草稿')
    transport.mockResolvedValueOnce({ ...snapshot, requirement: { ...snapshot.requirement, updated_at: 't2' } })
    await store.setTaskStatus(store.tasksOf('R')[0]!, 'doing')
    await nextTick()
    finish({ text: '不应写入' })
    await nextTick()
    await nextTick()
    expect(root.textContent).toContain('需求有更新')
    expect(root.querySelector<HTMLTextAreaElement>('.assist-body label:last-of-type textarea')?.value).toBe('')
  })

  it('研发可查看团队设计稿，个人完成后仍需等其他研发交付', async () => {
    const design = [{ label:'布局', url:'https://design.test/a', version:'v1' },
      { label:'空状态', url:'https://design.test/b', version:'v2' }]
    const { root, button, input, click } = await mount('dev', {
      tasks: [{ ...task, kind:'frontend', status:'done' }]
    }, { needs_ui:true, handoff: { design, dev_count:2, dev_done:1 } })
    await input('.handoff-note textarea', '验证筛选')
    expect(button('完成并提测').disabled).toBe(true)
    expect(root.textContent).toContain('1 / 2')
    await click('设计交付')
    expect([...root.querySelectorAll('.design-versions a')].map(a => a.getAttribute('href'))).toEqual(design.map(d => d.url))
  })

  it('从失败用例带入复现信息，关联用例未通过不能关闭缺陷', async () => {
    const c = { id:'C', req_id:'R', title:'重复保存', steps:'连续点击', expected:'提交一次', actual:'提交两次', status:'fail' }
    const { root, button, click, transport, snapshot } = await mount('qa', { cases:[c] })
    await click('从失败用例登记 Bug')
    expect(root.querySelector<HTMLTextAreaElement>('.bug-form textarea')?.value).toContain('提交两次')
    transport.mockResolvedValueOnce({ ...snapshot, bugs:[{ ...bug, case_id:'C', status:'resolved' }] })
    await click('添加')
    expect(transport).toHaveBeenLastCalledWith('requirements-bug', expect.objectContaining({ op:'add', case_id:'C', title:'重复保存' }))
    expect(button('回归通过').disabled).toBe(true)
    expect(button('测试通过').disabled).toBe(true)
  })

  it('多人回归时不提供其他测试负责人的用例操作', async () => {
    const { root } = await mount('qa', {
      tasks:[{ ...task, kind:'test', can_work:false }, { ...task, id:'mine', kind:'test', can_work:true }],
      cases:[{ id:'C', task_id:'T', req_id:'R', title:'筛选', status:'fail' }],
      bugs:[{ ...bug, case_id:'C', status:'resolved' }]
    })
    expect(root.textContent).toContain('等待关联用例负责人回归')
    expect(root.textContent).not.toContain('编辑用例')
    expect(root.textContent).not.toContain('从失败用例登记 Bug')
  })

  it('设计稿先保存再移交，移交失败后重试不重复交付', async () => {
    const { transport, click, input, store, snapshot } = await mount('ui', { tasks: [{ ...task, kind: 'ui' }] })
    await click('提交设计')
    expect(transport).toHaveBeenCalledTimes(1)
    const url = 'https://design.test/r'
    await input('input[type=url]', url)
    await input('.ui-actions label:last-of-type input', 'v2')
    const saved = { ...snapshot, requirement: { ...snapshot.requirement, updated_at: 't2' },
      tasks: [{ ...task, kind: 'ui', status: 'done', deliverables: [{ url, version: 'v2', label: '设计稿' }] }] }
    transport.mockResolvedValueOnce(report('ui', 'dev')).mockResolvedValueOnce(saved).mockRejectedValueOnce(new Error('移交失败'))
    await click('提交设计')
    expect(transport).toHaveBeenLastCalledWith('requirements-preflight', expect.objectContaining({ task_id: 'T', note: 'v2', deliverable: url }))
    await click('确认并提交设计')
    expect(transport).toHaveBeenNthCalledWith(3, 'requirements-task', expect.objectContaining({ task_id: 'T', version: 'v2', deliverable: url }))
    expect(store.notice?.text).toBe('移交失败')
    transport.mockResolvedValueOnce(report('ui', 'dev', 't2')).mockResolvedValueOnce({ ...saved, requirement: { ...saved.requirement, stage: 'dev' } })
    await click('提交设计')
    await click('确认并提交设计')
    expect(transport).toHaveBeenCalledTimes(6)
    expect(transport).toHaveBeenLastCalledWith('requirements-transition', expect.objectContaining({ to: 'dev', expected_updated_at: 't2', deliverable: url }))
    expect(store.requirement?.stage).toBe('dev')
  })

  it('无拆分任务也能直接提交设计稿', async () => {
    const { transport, click, input, snapshot } = await mount('ui')
    transport.mockResolvedValueOnce(report('ui', 'dev')).mockResolvedValueOnce({ ...snapshot, requirement: { ...requirement, stage: 'dev' } })
    await input('input[type=url]', 'https://design.test/r')
    await click('提交设计')
    await click('确认并提交设计')
    expect(transport).toHaveBeenCalledTimes(3)
    expect(transport).toHaveBeenLastCalledWith('requirements-transition', expect.objectContaining({ to: 'dev', deliverable: 'https://design.test/r' }))
  })

  it('研发须同时修复 Bug 并完成任务才可提测', async () => {
    const { transport, click, button, snapshot, input } = await mount('dev', { tasks: [{ ...task, kind: 'frontend' }], bugs: [bug] })
    expect(button('完成并提测').disabled).toBe(true)
    const done = { ...snapshot, tasks: [{ ...task, kind: 'frontend', status: 'done' }] }
    transport.mockResolvedValueOnce(done)
    expect(button('标记完成').disabled).toBe(true)
    await input('input[aria-label="交付链接或说明"]', '已修复')
    await click('标记完成')
    expect(transport).toHaveBeenLastCalledWith('requirements-task', expect.objectContaining({ status: 'done', deliverable: '已修复' }))
    expect(button('完成并提测').disabled).toBe(true)
    await click('测试验收')
    transport.mockResolvedValueOnce({ ...done, bugs: [{ ...bug, status: 'resolved' }] })
    await click('标记已修复')
    expect(transport).toHaveBeenLastCalledWith('requirements-bug', expect.objectContaining({ bug_id: 'B', op: 'resolve' }))
    await click('研发任务')
    expect(button('完成并提测').disabled).toBe(true)
    await input('.handoff-note textarea', '验证表单登录')
    expect(button('完成并提测').disabled).toBe(false)
  })

  it('用例失败重试保留输入，未通过或有 Bug 待回归时禁止验收', async () => {
    const { transport, click, button, root, input, snapshot } = await mount('qa', { bugs: [{ ...bug, status: 'resolved' }] })
    await click('新增用例')
    await input('form input', '重复保存')
    transport.mockRejectedValueOnce(new Error('保存失败'))
    await click('保存用例')
    expect(root.querySelector<HTMLInputElement>('form input')?.value).toBe('重复保存')
    const test = { id: 'C', req_id: 'R', title: '重复保存', status: 'pending' }
    const pending = { ...snapshot, cases: [test] }
    transport.mockResolvedValueOnce(pending)
    await click('保存用例')
    expect(button('测试通过').disabled).toBe(true)
    const closed = { ...pending, bugs: [{ ...bug, status: 'closed' }] }
    transport.mockResolvedValueOnce(closed)
    await click('回归通过')
    expect(button('测试通过').disabled).toBe(true)
    await click('编辑用例')
    await input('form select', 'pass')
    transport.mockResolvedValueOnce({ ...closed, cases: [{ ...test, status: 'pass' }] })
    await click('保存用例')
    expect(transport).toHaveBeenLastCalledWith('requirements-case', expect.objectContaining({ case_id: 'C', status: 'pass' }))
    expect(button('测试通过').disabled).toBe(false)
  })

  it('登记 Bug 后须填写退回原因，失败时仍能修改并重试', async () => {
    const { transport, click, root, input, button, snapshot } = await mount('qa')
    await click('登记 Bug')
    expect(button('退回研发').disabled).toBe(true)
    await input('.bug-form input', '保存失败')
    await input('.bug-form textarea', '重复提交')
    transport.mockResolvedValueOnce({ ...snapshot, bugs: [bug] })
    await click('添加')
    expect(transport).toHaveBeenLastCalledWith('requirements-bug', expect.objectContaining({ op: 'add', steps: '重复提交' }))
    expect(button('测试通过').disabled).toBe(true)
    await click('退回研发')
    expect(button('确认退回').disabled).toBe(true)
    await input('.dialog textarea', '保存异常')
    transport.mockRejectedValueOnce(new Error('更新冲突'))
    await click('确认退回')
    expect(root.querySelector('.dialog [role=alert]')?.textContent).toBe('更新冲突')
    expect(root.querySelector<HTMLTextAreaElement>('.dialog textarea')?.value).toBe('保存异常')
  })

  it('纯后端需求不能退回 UI', async () => {
    const { root } = await mount('product', {}, { stage: 'acceptance', needs_ui: false })
    expect(root.textContent).toContain('退回研发')
    expect(root.textContent).not.toContain('退回 UI')
  })
})

describe('正式交接前检查', () => {
  it('产品可复查阻塞项，纯后端跳过设计仍需明确确认', async () => {
    const { transport, click, root, button, snapshot } = await mount('product', {}, { stage:'handoff', needs_ui:false })
    const first = report('handoff', 'dev')
    transport.mockResolvedValueOnce({ ...first, checks:[{ key:'scope', label:'范围', level:'block', detail:'缺少验收条件' }] })
    await click('无需设计')
    expect(button('确认进入研发').disabled).toBe(true)
    expect(root.textContent).toContain('缺少验收条件')
    transport.mockResolvedValueOnce({ ...first, checks:[{ key:'owner', label:'交接人', level:'unknown', detail:'待补分工' }] })
    await click('重新检查')
    expect(button('确认进入研发').disabled).toBe(false)
    expect(transport).toHaveBeenCalledTimes(3)
    transport.mockResolvedValueOnce({ ...snapshot, requirement:{ ...snapshot.requirement, stage:'dev' } })
    await click('确认进入研发')
    expect(transport).toHaveBeenLastCalledWith('requirements-transition', expect.objectContaining({ to:'dev' }))
  })

  it('未满足提测条件仍可查看原因，修改说明后旧报告失效', async () => {
    const { transport, click, root, input, button } = await mount('dev')
    transport.mockResolvedValueOnce(report('dev', 'qa'))
    expect(button('完成并提测').disabled).toBe(true)
    await click('交付检查')
    expect(button('确认并提交测试').disabled).toBe(true)
    await input('.handoff-note textarea', '核对校验')
    expect(root.querySelector('.req-check')).toBeNull()
    transport.mockResolvedValueOnce(report('dev', 'qa', 'outdated'))
    await click('完成并提测')
    expect(button('确认并提交测试').disabled).toBe(true)
    expect(root.querySelector('.req-check')?.textContent).toContain('重新检查')
    await click('返回修改')
    expect(root.querySelector<HTMLTextAreaElement>('.handoff-note textarea')?.value).toBe('核对校验')
  })

  it('最后一个测试任务在人工确认后才完成，取消、预检失败和重复点击均不提前写入', async () => {
    const tasks = [{ ...task, kind:'test' }]
    const { transport, click, button, snapshot } = await mount('qa', {
      tasks, cases:[{ id:'C', task_id:'T', req_id:'R', status:'pass', title:'提交表单' }]
    })
    transport.mockRejectedValueOnce(Error('检查暂不可用')).mockResolvedValueOnce(report('qa', 'acceptance'))
    await click('测试通过')
    expect(button('确认提交验收').disabled).toBe(true)
    await click('重新检查')
    await click('返回修改')
    expect(transport.mock.calls.map(c => c[0])).toEqual(['requirements-list','requirements-preflight','requirements-preflight'])
    transport.mockResolvedValueOnce(report('qa', 'acceptance'))
    await click('测试通过')
    expect(transport).toHaveBeenLastCalledWith('requirements-preflight', expect.objectContaining({ to:'acceptance', task_id:'T' }))
    transport.mockResolvedValueOnce({ ...snapshot, tasks:[{ ...task, kind:'test', status:'done' }],
      requirement:{ ...snapshot.requirement, updated_at:'t2' } }).mockResolvedValueOnce({
        ...snapshot, requirement:{ ...snapshot.requirement, stage:'acceptance', updated_at:'t3' }
      })
    const submit = button('确认提交验收')
    submit.click()
    submit.click()
    await vi.waitFor(() => expect(transport).toHaveBeenLastCalledWith('requirements-transition',
      expect.objectContaining({ to:'acceptance', expected_updated_at:'t2' })))
    expect(transport.mock.calls.filter(c => c[0] === 'requirements-task')).toHaveLength(1)
  })

  it('只按需查禅道和 AI，预览不带入需求正文，取消、重试和修改材料均可恢复', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
    const { root, transport, click, input, button } = await mount('dev', {}, { doc:{ goal:'不发送的内容' } })
    await input('.handoff-note textarea', '按步骤回归')
    transport.mockResolvedValueOnce({ ...report('dev','qa'), model:'Codex', preview:'规则 1 项', quality_available:true })
    await click('完成并提测')
    expect(transport).toHaveBeenCalledTimes(2)
    expect(root.querySelector('.req-check pre')?.textContent).toBe('规则 1 项')
    expect(root.querySelector<HTMLTextAreaElement>('.req-check textarea')?.value).toBe('')
    await input('.req-check textarea', '只看表单')
    await click('发送给 AI 复核')
    expect(confirm).toHaveBeenCalledOnce()
    expect(transport).toHaveBeenCalledTimes(2)
    transport.mockResolvedValueOnce({ token:'round', checks:[{ key:'risk', level:'warn', label:'回归', detail:'待回归 3 项' }] })
    await click('核对禅道')
    expect(root.textContent).toContain('待回归 3 项')
    expect(transport.mock.calls.at(-1)?.[1]).not.toHaveProperty('context')
    transport.mockRejectedValueOnce(Error('模型离线'))
    await click('发送给 AI 复核')
    expect(root.textContent).toContain('模型离线')
    expect(button('确认并提交测试').disabled).toBe(false)
    transport.mockResolvedValueOnce({ token:'round', text:'建议补充边界条件' })
    await click('发送给 AI 复核')
    expect(transport).toHaveBeenLastCalledWith('requirements-preflight-ai',
      expect.objectContaining({ context:'只看表单', token:'round', confirm:true }))
    expect(JSON.stringify(transport.mock.calls.at(-1))).not.toMatch(/不发送的内容|待回归 3 项/)
    expect(root.textContent).toContain('建议补充边界条件')
    await input('.req-check textarea', '查询')
    expect(root.textContent).not.toContain('建议补充边界条件')
  })

  it('待协作的设计稿先单独保存，最后一稿才会触发预检', async () => {
    const tasks = [{ ...task, kind:'ui' }, { ...task, kind:'ui', id:'T2' }]
    const { transport, input, click, snapshot } = await mount('ui', { tasks })
    transport.mockResolvedValueOnce({ ...snapshot, tasks:[{ ...tasks[0], status:'done' }, tasks[1]] })
    await input('input[type=url]', 'https://design.test/r')
    await click('提交当前设计稿')
    expect(transport.mock.calls.map(c => c[0])).toEqual(['requirements-list','requirements-task'])
  })
})
