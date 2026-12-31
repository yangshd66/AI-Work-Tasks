/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive } from 'vue'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import WorkflowEditor from './components/WorkflowEditor.vue'
import { decodeWorkflow, type WorkflowConfig } from './workflow'

let app: ReturnType<typeof createApp> | undefined
afterEach(() => {
  app?.unmount()
  app = undefined
  document.body.replaceChildren()
  vi.restoreAllMocks()
})
function settings(): WorkflowConfig {
  return {
    stage: 'dev', revision: 'r1', custom: false,
    steps: [
      { id: 'align', label: '核对范围', enabled: true, mode: 'auto', skills: [], condition: '' },
      { id: 'fix', label: '定位修复', enabled: true, mode: 'auto', skills: [], condition: '发生退回时' },
      { id: 'submit', label: '提交测试', enabled: true, mode: 'auto', skills: [], condition: '' }
    ]
  }
}
async function mount(workflow = settings()) {
  const req = reactive({ id: 'R', updatedAt: 't1' })
  const session = {
    workflow, stage: workflow.stage, active: 0, revision: 't1', turn: 'T', model: '', warning: '',
    skills: Array.from({ length: 9 }, (_, i) => ({ id: 's' + i, name: '技能' + i, description: '' })),
    steps: workflow.steps.filter(s => !s.condition).map(s => ({
      ...s, purpose: '', draft: '输入', input: '输入', output: s.id === 'submit' ? '测试结果' : '',
      selected: ['s2', 's0'], from: '', reason: ''
    }))
  }
  const transport = vi.fn<WorkspaceTransport>()
  const onSaved = vi.fn()
  const root = document.createElement('div')
  document.body.append(root)
  app = createApp({ render: () => h(WorkflowEditor, { req, session, disabled: false, transport, onSaved }) })
  app.mount(root)
  function button(text: string) {
    const b = [...root.querySelectorAll('button')].find(el => el.textContent?.trim() === text || el.ariaLabel === text)
    if (!b) throw Error('找不到 ' + text)
    return b
  }
  async function click(text: string) {
    button(text).click()
    await nextTick()
  }
  async function toggle(label: string) {
    root.querySelector<HTMLInputElement>(`input[aria-label="启用${label}"]`)!.click()
    await nextTick()
  }
  await click('默认流程')
  return { root, button, click, toggle, session, req, transport, onSaved }
}

describe('角色默认流程', () => {
  it('拒绝残缺、重复和没有常规步骤的响应', () => {
    const config = settings()
    expect(decodeWorkflow(config)).toEqual(config)
    const step = config.steps[0]!
    for (const steps of [[step, step], [{ ...step, enabled: 'yes' }], [config.steps[1]], [{ ...step, skills: [0] }]]) {
      expect(() => decodeWorkflow({ ...config, steps })).toThrow('默认流程')
    }
  })
  it('按步骤标识重排，复用当前选择，保存时仅发送个人配置', async () => {
    const { root, session, click, toggle, transport, onSaved } = await mount()
    expect(root.textContent).toContain('发生退回时')
    await click('固定核对范围的当前选择')
    await click('下移核对范围')
    await toggle('定位修复')
    expect(root.textContent).toContain('技能2 → 技能0')
    expect(session.workflow).toEqual(settings())
    expect(transport).not.toHaveBeenCalled()
    const accepted = { ...settings(), revision: 'r2', custom: true }
    transport.mockResolvedValueOnce(accepted)
    await click('保存默认流程')
    expect(transport).toHaveBeenCalledWith('requirements-workflow-save', {
      id: 'R', expected_updated_at: 't1', revision: 'r1',
      steps: [
        { id: 'fix', enabled: false, mode: 'auto', skills: [] },
        { id: 'align', enabled: true, mode: 'fixed', skills: ['s2', 's0'] },
        { id: 'submit', enabled: true, mode: 'auto', skills: [] }
      ]
    })
    await vi.waitFor(() => expect(onSaved).toHaveBeenCalledWith(accepted))
  })
  it('保留一个常规步骤，停用含草稿的步骤先确认，可撤销未保存调整', async () => {
    const { button, click, toggle, root, transport } = await mount()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await toggle('提交测试')
    await toggle('核对范围')
    expect(root.textContent).toContain('至少启用一个')
    expect(button('保存默认流程').disabled).toBe(true)
    await toggle('核对范围')
    await click('保存默认流程')
    expect(confirm).toHaveBeenCalledOnce()
    expect(transport).not.toHaveBeenCalled()
    await click('撤销修改')
    expect(button('保存默认流程').disabled).toBe(true)
  })
  it('失效技能可显式移除，固定空组合，冲突后保留修改，可恢复系统默认', async () => {
    const config = settings()
    config.custom = true
    Object.assign(config.steps[0]!, { mode: 'fixed', skills: ['removed'] })
    const { button, root, click, transport, onSaved } = await mount(config)
    expect(button('保存默认流程').disabled).toBe(true)
    await click('移除已失效技能「removed」')
    transport.mockRejectedValueOnce(Error('另一窗口已修改'))
    await click('保存默认流程')
    await vi.waitFor(() => expect(root.textContent).toContain('另一窗口已修改'))
    expect(root.textContent).toContain('不使用技能')
    expect(transport.mock.calls[0]?.[1]?.steps).toContainEqual({ id: 'align', mode: 'fixed', skills: [], enabled: true })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    transport.mockResolvedValueOnce(settings())
    await click('恢复系统默认')
    await vi.waitFor(() => expect(onSaved).toHaveBeenCalledWith(settings()))
    expect(transport).toHaveBeenLastCalledWith('requirements-workflow-save', {
      id: 'R', expected_updated_at: 't1', revision: 'r1', reset: true
    })
  })
  it('限制 8 项，保存中无法重复提交，切换需求后忽略迟到结果', async () => {
    const { click, root, req, transport, onSaved, button } = await mount()
    await click('固定核对范围的当前选择')
    root.querySelector<HTMLElement>('.workflow-row summary')!.click()
    const boxes = [...root.querySelectorAll<HTMLInputElement>('.assist-skills input')]
    for (const el of boxes.slice(0, 8)) {
      if (!el.checked) el.click()
      await nextTick()
    }
    expect(boxes[8]?.disabled).toBe(true)
    let finish!: (v: WorkflowConfig) => void
    transport.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await click('保存默认流程')
    expect(button('正在保存…').disabled).toBe(true)
    req.id = 'R2'
    await nextTick()
    finish(settings())
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(onSaved).not.toHaveBeenCalled()
  })
})
