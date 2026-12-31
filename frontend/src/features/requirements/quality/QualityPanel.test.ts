/* @vitest-environment jsdom */
import { afterEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, ref } from 'vue'
import type { WorkspaceTransport } from '../../../api/workspaceClient'
import QualityPanel from './QualityPanel.vue'

const first = { product: '11', project: '22' }
const second = { product: '12', project: '22' }
const options = { projects: [{ ...first, name: '共享项目', product_name: '甲' }, { ...second, name: '共享项目', product_name: '乙' }] }
const run = { id: '41', case_id: '51', test_task_id: '31', version: '3', result: 'fail', story_id: '71', title: '检查保存' }
const snapshot = {
  ...first, test_tasks: [{ id: '31', name: '主流程' }, { id: '32', name: '异常流程' }],
  runs: [run, { ...run, id: '42', test_task_id: '32', title: '检查删除', result: 'pass' }],
  bugs: [{ id: '66', title: '检查保存', task_id: '0' }, { id: '67', title: '检查保存', case_id: '51' }],
  warnings: []
}
const detail = {
  id: '51', version: '3', run_id: '41', precondition: '已登录', steps: [{ desc: '<b>点保存</b>', expect: '提示保存成功' }]
}
let app: ReturnType<typeof createApp>
afterEach(() => { app.unmount(); document.body.replaceChildren() })
const settle = () => new Promise(resolve => setTimeout(resolve, 0))
function mount(transport: WorkspaceTransport, role: 'dev' | 'qa', id?: string, imports: {
  importCase?: (body: Record<string, unknown>) => Promise<boolean>
  importedCases?: { remoteCaseId: string; remoteCaseVersion: string }[]
} = {}) {
  const requirementId = ref(id)
  const root = document.createElement('div')
  document.body.append(root)
  app = createApp({ render: () => h(QualityPanel, { transport, role, requirementId: requirementId.value, ...imports }) })
  app.mount(root)
  async function click(text: string) {
    const button = [...root.querySelectorAll('button')].find(b => b.textContent?.trim().startsWith(text))
    if (!button) throw Error('找不到按钮 ' + text)
    button.click()
    await settle()
  }
  async function change(label: string, value: string) {
    const picker = root.querySelector<HTMLSelectElement | HTMLInputElement>(`[aria-label="${label}"]`)!
    picker.value = value
    picker.dispatchEvent(new Event(picker.tagName === 'INPUT' ? 'input' : 'change'))
    await settle()
  }
  return { root, click, change, requirementId }
}

it('项目先读目录，点选后读取，区分三类编号和用例版本，支持筛选', async () => {
  const transport = vi.fn<WorkspaceTransport>()
    .mockResolvedValueOnce(options).mockResolvedValueOnce(snapshot).mockResolvedValueOnce(detail)
  const { root, click, change } = mount(transport, 'qa')
  expect(transport).not.toHaveBeenCalled()
  await click('查看项目')
  expect(transport.mock.calls).toEqual([['requirements-quality-options', {}]])
  await change('禅道项目', '11/22')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality', first)
  expect(root.textContent).toContain('执行 #41')
  await change('测试单', '31')
  expect(root.textContent).not.toContain('检查删除')
  await click('查看步骤')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality-case', {
    ...first, id: '', test_task_id: '31', case_id: '51', version: '3', run_id: '41'
  })
  expect(root.textContent).toContain('提示保存成功')
  expect(root.textContent).not.toContain('加入回归用例')
  expect(root.textContent).toContain('<b>点保存</b>')
  expect(root.querySelector('b')).toBeNull()
  await change('测试单', '')
  await change('执行结果', 'pass')
  expect(root.textContent).not.toContain('提示保存成功')
  expect(root.textContent).not.toContain('执行 #41')
  expect(root.textContent).toContain('执行 #42')
  await change('搜索测试与缺陷', '无匹配')
  expect(root.textContent).toContain('未找到匹配')
  expect(transport).toHaveBeenCalledTimes(3)
})

it('测试人员核对步骤后才能引用，发起一次请求，只发编号和版本，刷新后按版本去重', async () => {
  let resolve!: (v: boolean) => void
  const importCase = vi.fn(() => new Promise<boolean>(r => { resolve = r }))
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(snapshot).mockResolvedValueOnce(detail)
    .mockResolvedValueOnce({ ...detail, run_id: '42' })
  const { root, click } = mount(transport, 'qa', 'r1', {
    importCase, importedCases: [{ remoteCaseId: '51', remoteCaseVersion: '2' }]
  })
  await click('查看需求')
  expect(root.textContent).not.toContain('加入回归用例')
  await click('查看步骤')
  expect(importCase).not.toHaveBeenCalled()
  await click('加入回归用例')
  await click('正在加入')
  expect(importCase.mock.calls).toEqual([[{ ...first, test_task_id: '31', case_id: '51', version: '3', run_id: '41' }]])
  resolve(true)
  await settle()
  expect(root.textContent).toContain('该版本已加入回归用例')
  await click('查看步骤')
  expect(root.textContent).toContain('该版本已加入回归用例')
  expect(importCase).toHaveBeenCalledTimes(1)
})

it('重入详情时依据已关联用例版本显示状态', async () => {
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(snapshot).mockResolvedValueOnce(detail)
  const { root, click } = mount(transport, 'qa', 'r1', {
    importCase: vi.fn(), importedCases: [{ remoteCaseId: '51', remoteCaseVersion: '3' }]
  })
  await click('查看需求')
  await click('查看步骤')
  expect(root.textContent).toContain('该版本已加入回归用例')
  expect([...root.querySelectorAll('button')].some(b => b.textContent?.includes('加入回归用例'))).toBe(false)
})

it('导入失败保留步骤并可重试，迟到响应不在另一需求中显示成功', async () => {
  let resolve!: (v: boolean) => void
  const importCase = vi.fn<() => Promise<boolean>>().mockRejectedValueOnce(Error('敏感信息'))
    .mockImplementationOnce(() => new Promise<boolean>(r => { resolve = r }))
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(snapshot).mockResolvedValueOnce(detail)
    .mockResolvedValueOnce(snapshot).mockResolvedValueOnce(detail)
  const { root, click, requirementId } = mount(transport, 'qa', 'r1', { importCase })
  await click('查看需求')
  await click('查看步骤')
  await click('加入回归用例')
  expect(root.textContent).toContain('未能加入')
  expect(root.textContent).not.toContain('敏感信息')
  expect(root.textContent).toContain('提示保存成功')
  await click('加入回归用例')
  requirementId.value = 'r2'
  await nextTick()
  await click('查看需求')
  await click('查看步骤')
  resolve(true)
  await settle()
  expect(root.textContent).not.toContain('该版本已加入')
  expect(root.textContent).toContain('加入回归用例')
})

it('研发即使获得回调也只能读取已关联用例', async () => {
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(snapshot).mockResolvedValueOnce(detail)
  const { root, click } = mount(transport, 'dev', 'r1', { importCase: vi.fn() })
  await click('查看需求')
  await click('查看步骤')
  expect(root.textContent).toContain('提示保存成功')
  expect(root.textContent).not.toContain('加入回归用例')
})

it('按明确编号归类，标题相同的 Bug 仍单列未关联，结果按十条展开', async () => {
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(options).mockResolvedValueOnce({
    ...snapshot, bugs: [...snapshot.bugs, ...Array.from({ length: 10 }, (_, i) => ({ id: String(100 + i), title: '保存' }))],
    warnings: ['部分执行记录暂不可见']
  })
  const { root, click, change } = mount(transport, 'qa')
  await click('查看项目')
  await change('禅道项目', '11/22')
  await click('Bug 12')
  expect(root.textContent).toContain('部分执行记录暂不可见')
  expect(root.querySelectorAll('article')).toHaveLength(10)
  await click('显示更多')
  expect(root.querySelectorAll('article')).toHaveLength(12)
  await click('未关联 11')
  expect(root.textContent).not.toContain('#67')
  expect(root.textContent).toContain('#66')
  await change('搜索测试与缺陷', '109')
  expect(root.querySelectorAll('article')).toHaveLength(1)
  expect(root.textContent).toContain('#109')
})

it('切换同项目的不同产品后，旧响应不能覆盖当前结果', async () => {
  let resolve!: (v: unknown) => void
  const slow = new Promise(r => { resolve = r })
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(options).mockReturnValueOnce(slow)
    .mockResolvedValueOnce({ ...snapshot, ...second, runs: [] })
  const { root, change, click } = mount(transport, 'qa')
  await click('查看项目')
  await change('禅道项目', '11/22')
  await change('禅道项目', '12/22')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality', second)
  resolve(snapshot)
  await settle()
  expect(root.textContent).toContain('暂无可显示的执行记录')
  expect(root.textContent).not.toContain('检查删除')
})

it('错误项目响应不可见，切换项目后忽略之前打开的用例步骤', async () => {
  let resolve!: (v: unknown) => void
  const slow = new Promise(r => { resolve = r })
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(options).mockResolvedValueOnce(snapshot)
    .mockReturnValueOnce(slow).mockResolvedValueOnce(snapshot)
  const { root, click, change } = mount(transport, 'qa')
  await click('查看项目')
  await change('禅道项目', '11/22')
  await click('查看步骤')
  await change('禅道项目', '12/22')
  resolve(detail)
  await settle()
  expect(root.textContent).toContain('无法读取禅道数据')
  expect(root.textContent).not.toContain('执行 #41')
  expect(root.textContent).not.toContain('提示保存成功')
})

it('需求页只查当前需求，拒绝错误执行编号，避免泄露异常内容', async () => {
  const transport = vi.fn<WorkspaceTransport>()
    .mockRejectedValueOnce(new Error('敏感报错')).mockResolvedValueOnce({ ...snapshot, bugs: [] })
    .mockResolvedValueOnce({ ...detail, run_id: '42' })
  const { root, click, requirementId } = mount(transport, 'dev', 'r1')
  await click('查看需求')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality', { id: 'r1' })
  expect(root.textContent).toContain('访问权限')
  expect(root.textContent).not.toContain('敏感报错')
  await click('重试')
  await click('查看步骤')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality-case', expect.objectContaining({ id: 'r1' }))
  expect(root.textContent).toContain('无法读取用例步骤')
  expect(root.textContent).not.toContain('提示保存成功')
  await click('关联 Bug 0')
  expect(root.textContent).toContain('未查到明确关联的 Bug')
  requirementId.value = undefined
  await nextTick()
  expect(root.querySelector('section')).toBeNull()
  expect(transport).toHaveBeenCalledTimes(3)
})
