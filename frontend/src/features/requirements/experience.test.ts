/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, ref } from 'vue'
import { createPinia } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { useRequirementStore } from './store'
import { experiences, search, type Experience } from './experience'
import { plan } from './assist'
import TeamExperience from './components/TeamExperience.vue'

const peer: Experience = {
  id: 'g', revision: 'g1', title: '设计检查', content: '核对边界状态', step: '交付标注', scope: 'team',
  role: 'ui', source: 'R1', author: 'designer', created_at: 't0', updated_at: 't3', archived: false, mine: false
}
const own: Experience = {
  ...peer, id: 'd', revision: 'd1', step: '自测', role: 'dev', scope: 'product',
  title: '列表检查', content: '验证筛选结果', mine: true, author: 'worker', updated_at: 't1'
}
let app: ReturnType<typeof createApp>
afterEach(() => { app?.unmount(); document.body.replaceChildren(); vi.restoreAllMocks() })

async function mount({ shared = true, online = true, done = false } = {}) {
  const pinia = createPinia()
  const store = useRequirementStore(pinia)
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce({
    requirements: [{ id: 'r', code: 'R1', stage: done ? 'done' : 'dev', updated_at: 't1', team_revision: shared ? 'rev' : '' }],
    tasks: [], bugs: [], cases: [], sync: { enabled: true, directory: '/example', online }
  })
  await store.connect({ role: 'dev', actor: 'worker', profiles: [] },
    { transport, navigate: vi.fn(), select: vi.fn() }, 'home', 'r')
  transport.mockClear()
  const req = ref({ ...store.requirement! })
  const step = (await plan(async () => ({
    skills: [], steps: [{ id: 'check', label: '自测', draft: '仅本机输入' }]
  }), req.value)).steps[0]!
  step.output = '敏感草稿'
  const insert = vi.fn()
  const el = document.createElement('div')
  document.body.append(el)
  app = createApp({ render: () => h(TeamExperience, {
    req: req.value, step: done ? undefined : step, disabled: false, onInsert: insert
  }) })
  app.use(pinia).mount(el)
  async function click(label: string) {
    const target = [...el.querySelectorAll('button')].find(b => b.textContent?.trim() === label)
    if (!target) throw Error('未找到 ' + label + ' · ' + el.textContent)
    target.click()
    await new Promise(resolve => setTimeout(resolve, 0))
  }
  async function type(selector: string, text: string) {
    const node = el.querySelector<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(selector)!
    node.value = text
    node.dispatchEvent(new Event(node.tagName === 'SELECT' ? 'change' : 'input'))
    await nextTick()
  }
  return { req, el, type, click, transport, insert }
}

describe('团队经验', () => {
  it('按当前步骤优先，跨角色搜索时下架项仅作者可见', () => {
    const items = [peer, own, { ...peer, archived: true }]
    expect(search(items, 'active', '', '自测')).toEqual([own, peer])
    expect(search(items, 'active', 'ui 边界')).toEqual([peer])
    expect(search(items, 'archived', '')).toEqual([])
  })

  it.each([{ shared: false }, { online: false }])('未共享或离线时不读取目录', async state => {
    const { el, transport } = await mount(state)
    expect(el.querySelector('button')).toBeNull()
    expect(transport).not.toHaveBeenCalled()
  })

  it('按需查看，引用只传入用户主动选择的内容', async () => {
    const { el, click, insert, transport } = await mount()
    expect(transport).not.toHaveBeenCalled()
    transport.mockResolvedValueOnce({ items: [peer] })
    await click('团队经验')
    expect(transport).toHaveBeenCalledWith('requirements-experience-list', { id: 'r', expected_updated_at: 't1' })
    expect(el.textContent).not.toContain('编辑经验')
    await click('引用到本步')
    expect(insert).toHaveBeenCalledWith('团队经验 · 设计检查\n核对边界状态')
    expect(transport).toHaveBeenCalledTimes(1)
  })

  it('刷新失败时不允许继续引用或修改旧记录', async () => {
    const { el, click, transport } = await mount()
    transport.mockResolvedValueOnce({ items: [own] }).mockRejectedValueOnce(Error('共享目录离线'))
    await click('团队经验')
    expect(el.textContent).toContain(own.title)
    await click('刷新')
    expect(el.textContent).toContain('共享目录离线')
    expect(el.textContent).not.toContain(own.title)
    expect(el.textContent).not.toContain('引用到本步')
  })

  it('预览前不上传，失败保留内容，确认分享仅发送手工核对的字段', async () => {
    const { el, type, click, transport } = await mount()
    transport.mockResolvedValueOnce({ items: [] })
    await click('团队经验')
    await click('分享经验')
    expect(el.querySelector('textarea')?.value).toBe('')
    await type('input', own.title)
    await click('带入本步结果')
    expect(el.querySelector('textarea')?.value).toBe('敏感草稿')
    await type('textarea', own.content)
    await click('预览分享')
    expect(transport).toHaveBeenCalledTimes(1)
    transport.mockRejectedValueOnce(Error('目录不可用'))
    await click('已脱敏，确认分享')
    expect(el.textContent).toContain('目录不可用')
    expect(el.querySelector('textarea')?.value).toBe(own.content)
    await click('预览分享')
    transport.mockResolvedValueOnce({ items: [own] })
    await click('已脱敏，确认分享')
    expect(transport).toHaveBeenLastCalledWith('requirements-experience-save', {
      title: own.title, content: own.content, scope: 'product', step: '自测', id: 'r', expected_updated_at: 't1', confirm: true
    })
    expect(JSON.stringify(transport.mock.calls)).not.toMatch(/敏感草稿|仅本机输入/)
    expect(el.querySelector('summary')?.textContent).toContain(own.title)
  })

  it('已发布的需求可编辑、下架、恢复本人记录，操作携带最新修订', async () => {
    const { el, click, type, transport } = await mount({ done: true })
    const updated = { ...own, revision: 'd2', scope: 'team' }
    transport.mockResolvedValueOnce({ items: [own] })
      .mockResolvedValueOnce({ items: [updated] })
      .mockResolvedValueOnce({ items: [{ ...updated, archived: true, revision: 'd3' }] })
      .mockResolvedValueOnce({ items: [updated] })
    await click('团队经验')
    expect(el.textContent).not.toContain('引用到本步')
    await click('编辑经验')
    await type('select', 'team')
    await click('预览分享')
    await click('已脱敏，确认分享')
    expect(transport).toHaveBeenLastCalledWith('requirements-experience-save', expect.objectContaining({
      experience_id: 'd', expected_revision: 'd1', scope: 'team', confirm: true
    }))
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
    await click('下架')
    expect(transport).toHaveBeenCalledTimes(2)
    await click('下架')
    expect(transport).toHaveBeenLastCalledWith('requirements-experience-archive', expect.objectContaining({
      expected_revision: 'd2', archived: true, confirm: true
    }))
    await click('恢复')
    expect(transport).toHaveBeenLastCalledWith('requirements-experience-archive', expect.objectContaining({
      expected_revision: 'd3', archived: false, confirm: true
    }))
  })

  it('丢弃切换需求前发起的查询，拒绝格式不完整的数据', async () => {
    const { el, click, req, transport } = await mount()
    let finish!: (data: unknown) => void
    transport.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await click('团队经验')
    req.value = { ...req.value, id: 'next' }
    await nextTick()
    finish({ items: [peer] })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(el.textContent).not.toContain(peer.title)
    await expect(experiences(async () => ({ items: [{ ...peer, mine: 1 }] }), req.value).list()).rejects.toThrow('不完整')
  })
})
