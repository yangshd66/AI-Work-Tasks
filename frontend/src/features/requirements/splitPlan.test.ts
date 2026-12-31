/* @vitest-environment jsdom */
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import SplitTasks from './components/SplitTasks.vue'
import { requirementContext } from './context'
import { useRequirementStore } from './store'
import { extendPlan, planErrors } from './splitPlan'

let app: ReturnType<typeof createApp>
afterEach(() => { app?.unmount(); document.body.replaceChildren() })

async function mount(needsUi = true, existing: Record<string, unknown>[] = []) {
  const pinia = createPinia()
  const store = useRequirementStore(pinia)
  const req = { id: 'R', code: 'ZT-99', title: '选择范围', stage: 'review', needs_ui: needsUi, updated_at: 'v1',
    due: '2026-11-26', doc: { features: '选择时间', rules: '限当年', acceptance: '手动输入\n检验范围' } }
  const bundle = { tasks: existing, cases: [], bugs: [] }
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce({ requirements: [req], ...bundle })
  await store.connect({ role: 'product', actor: 'pm', profiles: [] },
    { transport, navigate: vi.fn(), select: vi.fn() }, 'mine', 'split:R')
  const root = document.body.appendChild(document.createElement('div'))
  app = createApp({ render: () => h(SplitTasks, { icons: {}, req: store.requirement! }) })
  app.use(pinia).provide(requirementContext, store).mount(root)
  function button(text: string) {
    return [...root.querySelectorAll('button')].find(b => (b.textContent?.trim() || b.ariaLabel)?.startsWith(text))!
  }
  async function click(text: string) {
    button(text).click()
    await new Promise(resolve => setTimeout(resolve, 0))
  }
  function owners() { return [...root.querySelectorAll<HTMLInputElement>('input[placeholder="禅道账号"]')] }
  function edit(input: HTMLInputElement, value: string) {
    input.value = value
    input.dispatchEvent(new Event('input'))
  }
  return { root, button, click, transport, owners, edit, store, req, bundle }
}

it('根据需求生成分工，补齐任务保留手填内容且不猜测账号', async () => {
  const { root, click, owners, edit } = await mount()
  expect(owners().map(t => t.value)).toEqual(['', '', '', ''])
  const notes = [...root.querySelectorAll('textarea')].map(t => t.value)
  expect(notes.slice(0, 2)).toEqual(['选择时间', '手动输入\n检验范围'])
  expect(notes[4]).toBe('限当年')
  edit(owners()[0]!, 'designer')
  await click('删除第 3 项')
  expect(owners()).toHaveLength(3)
  await click('补齐建议任务')
  expect(owners().map(t => t.value)).toEqual(['designer', '', '', ''])
})

it('无 UI 和前端时保留后端与测试，预览仅本机，确认后才保存拆分', async () => {
  const { root, click, owners, edit, transport, req, bundle } = await mount(false)
  expect(owners()).toHaveLength(3)
  await click('删除第 1 项')
  edit(owners()[0]!, 'dev')
  edit(owners()[1]!, 'tester')
  await click('预览并提交')
  expect(root.textContent).toContain('无需 UI 设计')
  expect(root.textContent).toContain('前置任务　选择范围 · 后端')
  expect(transport).toHaveBeenCalledTimes(1)
  transport.mockResolvedValueOnce({ ...bundle, requirement: req })
  await click('确认拆分')
  expect(transport).toHaveBeenCalledTimes(2)
  expect(transport).toHaveBeenLastCalledWith('requirements-split', expect.objectContaining({
    id: 'R', expected_updated_at: 'v1',
    tasks: [expect.objectContaining({ id: 'R-be', owner: 'dev', depends_on: [] }),
      expect.objectContaining({ owner: 'tester', depends_on: ['R-be'] })]
  }))
})

it('账号格式、日期、工时、循环及逆向依赖均需在保存前修复', async () => {
  const { store, click, owners, edit, button, root } = await mount()
  const req = store.requirement!
  const rows = extendPlan(req, [])
  rows[1]!.dependsOn.push(rows[2]!.id)
  rows[2]!.dependsOn.push(rows[1]!.id)
  rows[0]!.dependsOn.push(rows[3]!.id)
  rows[0]!.start = '2026-12-01'
  rows[3]!.estimate = -1
  const issues = planErrors(req, rows, true).join(' ')
  for (const label of ['循环依赖', '后续阶段', '晚于截止日期', '整数工时']) expect(issues).toContain(label)
  edit(owners()[0]!, '显示姓名')
  await click('预览并提交')
  expect(root.querySelector('[role="alert"]')?.textContent).toContain('禅道登录账号')
  expect(button('确认拆分').disabled).toBe(true)
  await click('返回修改')
  expect(owners()[0]!.value).toBe('显示姓名')
})

it('已关联的任务锁定拆分，服务端写入冲突保留输入', async () => {
  const locked = await mount(true, [{ id: 't', req_id: 'R', kind: 'frontend', remote_id: '999', status: 'pending' }])
  expect(locked.root.textContent).toContain('无法重新拆分')
  expect(locked.owners()).toHaveLength(0)
  app.unmount()
  const { click, owners, edit, transport, root } = await mount()
  owners().forEach((input, i) => edit(input, 'user' + i))
  await nextTick()
  await click('预览并提交')
  transport.mockRejectedValueOnce(new Error('版本冲突'))
  await click('确认拆分')
  expect(root.textContent).toContain('版本冲突')
  await click('返回修改')
  expect(owners()[2]?.value).toBe('user2')
})
