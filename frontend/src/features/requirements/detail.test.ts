/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import RequirementDetail from './components/RequirementDetail.vue'
import { requirementContext } from './context'
import { useRequirementStore, type RequirementSeed } from './store'

let app: ReturnType<typeof createApp>
afterEach(() => { app?.unmount(); document.body.replaceChildren() })
const roleTabs = { ui: 'UI 设计', dev: '研发任务', qa: '测试验收', product: '需求详情' }
const requirement = { id: 'R', title: '权限校验', updated_at: 't1' }
const empty = { tasks: [], cases: [], bugs: [] }
const task = { id: 'T', req_id: 'R', title: '权限弹窗', status: 'pending' }
const bug = { id: 'B', req_id: 'R', title: '保存失败', status: 'active', severity: 2 }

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

describe('本机需求详情', () => {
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
    transport.mockResolvedValueOnce(saved).mockRejectedValueOnce(new Error('移交失败'))
    await click('提交设计')
    expect(transport).toHaveBeenNthCalledWith(2, 'requirements-task', expect.objectContaining({ task_id: 'T', version: 'v2', deliverable: url }))
    expect(store.notice?.text).toBe('移交失败')
    transport.mockResolvedValueOnce({ ...saved, requirement: { ...saved.requirement, stage: 'dev' } })
    await click('提交设计')
    expect(transport).toHaveBeenCalledTimes(4)
    expect(transport).toHaveBeenLastCalledWith('requirements-transition', expect.objectContaining({ to: 'dev', expected_updated_at: 't2', deliverable: url }))
    expect(store.requirement?.stage).toBe('dev')
  })

  it('无拆分任务也能直接提交设计稿', async () => {
    const { transport, click, input, snapshot } = await mount('ui')
    transport.mockResolvedValueOnce({ ...snapshot, requirement: { ...requirement, stage: 'dev' } })
    await input('input[type=url]', 'https://design.test/r')
    await click('提交设计')
    expect(transport).toHaveBeenCalledTimes(2)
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
