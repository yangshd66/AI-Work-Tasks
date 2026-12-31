/* @vitest-environment jsdom */
import { afterEach, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createPinia } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import PreviewApp from '../preview/PreviewApp.vue'
import { usePreviewStore } from '../preview/store'
import RequirementApp from './RequirementApp.vue'
import { requirementContext } from './context'
import { useRequirementStore, type RequirementRuntime, type RequirementSeed } from './store'

const task = { id: '31', title: '本周交付', owner: 'demo', status: 'doing' }
const draft = { id: 'r', code: 'R-1', title: '草稿需求', stage: 'draft', updated_at: 't1',
  remote_tasks: [task, task, { ...task, id: '32' }, { ...task, id: '' }] }
const split = { id: 't', title: '本地拆分', kind: 'frontend', req_id: 'r', remote_id: '31', status: 'pending' }
const data = {
  requirements: [draft, { ...draft, id: 's', title: '开发中', stage: 'dev' }, { ...draft, id: 'a', title: '已归档', archived: true }],
  tasks: [split, { ...split, id: 't2', title: '已发布拆分', remote_id: '33' }], cases: [], bugs: []
}
let app: ReturnType<typeof createApp>
afterEach(() => { app?.unmount(); document.body.replaceChildren() })

async function mount(role: RequirementSeed['role'], key = '', snapshot: unknown = data) {
  const pinia = createPinia()
  const store = useRequirementStore(pinia)
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(snapshot)
  const openWork = vi.fn<NonNullable<RequirementRuntime['openWork']>>().mockResolvedValue(undefined)
  const page = { dev: 'collaboration', qa: 'tests', ui: 'designs', product: 'mine' }[role]
  await store.connect({ role, actor: 'demo', profiles: [] }, { transport, openWork, select: vi.fn(), navigate: vi.fn() }, page, key)
  const root = document.body.appendChild(document.createElement('div'))
  app = createApp(RequirementApp, { icons: {} })
  app.use(pinia).provide(requirementContext, store).mount(root)
  const buttons = (name: string) => [...root.querySelectorAll('button')].filter(b => b.textContent?.trim() === name)
  async function click(name: string, index = 0) {
    const button = buttons(name)[index]
    if (!button) throw Error('缺少按钮 ' + name)
    button.click()
    await new Promise(resolve => setTimeout(resolve, 0))
  }
  return { root, transport, openWork, click, buttons }
}

it('研发默认包含匹配的草稿，按禅道编号合并任务，打开任务或会话时传递需求和任务编号', async () => {
  const { root, openWork, click, buttons, transport } = await mount('dev')
  expect(root.textContent).toContain('草稿需求')
  expect(root.textContent).not.toContain('已归档')
  expect(root.textContent).not.toContain('查看项目测试与 Bug')
  await click('当前阶段')
  expect(root.textContent).not.toContain('草稿需求')
  await click('与我相关')
  await click('草稿需求')
  expect(root.textContent).toContain('我的禅道任务 3 项')
  expect(root.textContent).toContain('#31 本地拆分')
  expect(root.textContent).toContain('#32 本周交付')
  expect(root.textContent).toContain('#33 已发布拆分')
  expect(buttons('查看任务')).toHaveLength(3)
  expect(buttons('打开会话')).toHaveLength(3)
  openWork.mockRejectedValueOnce(Error('请先同步任务'))
  await click('查看任务')
  expect(root.querySelector('[role=alert]')?.textContent).toBe('请先同步任务')
  await click('打开会话', 2)
  expect(root.querySelector('[role=alert]')).toBeNull()
  expect(openWork.mock.calls).toEqual([['r', '31', false], ['r', '32', true]])
  expect(transport).toHaveBeenCalledTimes(1)
})

it('保留本地交付操作，跳转期间阻止重复点击', async () => {
  const { openWork, buttons } = await mount('dev', 'r', { ...data, requirements: [{ ...draft, stage: 'dev' }] })
  expect(buttons('开始研发')).toHaveLength(2)
  let finish!: () => void
  openWork.mockReturnValueOnce(new Promise<void>(resolve => { finish = resolve }))
  buttons('查看任务')[0]!.click()
  buttons('打开会话')[1]!.click()
  await nextTick()
  expect(buttons('打开会话')[1]!.disabled).toBe(true)
  expect(openWork).toHaveBeenCalledTimes(1)
  finish()
})

it('测试页无本机需求仍可按需读取项目目录', async () => {
  const { click, transport } = await mount('qa', '', { ...data, requirements: [], tasks: [] })
  expect(transport).toHaveBeenCalledTimes(1)
  transport.mockResolvedValueOnce({ projects: [] })
  await click('查看项目测试与 Bug')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality-options', {})
})

it.each(['dev', 'qa', 'product'] as const)('%s 正式需求详情按需读取需求范围，不显示项目视图', async role => {
  const { root, transport, click } = await mount(role, 'r')
  expect(root.textContent).not.toContain('查看项目测试与 Bug')
  expect(transport).toHaveBeenCalledTimes(1)
  transport.mockResolvedValueOnce({ product: '1', project: '2', test_tasks: [], runs: [], bugs: [], warnings: [] })
  await click('查看需求测试与 Bug')
  expect(transport).toHaveBeenLastCalledWith('requirements-quality', { id: 'r' })
  if (role !== 'dev') {
    await click('研发任务')
    expect(root.textContent).not.toContain('打开会话')
  }
})

it('UI 角色没有质量面板，非研发默认仍按当前阶段查看', async () => {
  const { root, click } = await mount('ui')
  expect(root.textContent).not.toContain('草稿需求')
  await click('全部需求')
  await click('草稿需求')
  expect(root.textContent).not.toContain('查看需求测试与 Bug')
})

it('列表按本人回执和团队进度区分待接手、已接手、未指派，查看详情不自动回执', async () => {
  const receipt = { status: 'partial', total: 2, accepted: 1, role: 'dev', mine: 'pending' }
  const req = { ...draft, team_revision: 's1', stage: 'dev', title: '需求甲', receipt }
  const { root, click, transport } = await mount('dev', '', { ...data, sync: { enabled: true, online: true }, requirements: [
    req, { ...req, id: 's', receipt: { ...receipt, mine: 'accepted' } },
    { ...req, id: 'n', receipt: { ...receipt, status: 'unassigned', total: 0, accepted: 0, mine: '' } }
  ] })
  expect(root.textContent).toContain('待我接手')
  expect(root.textContent).toContain('我已接手')
  expect(root.textContent).toContain('未指定接手人')
  await click('需求甲')
  expect(root.textContent).toContain('确认接手')
  expect(transport).toHaveBeenCalledTimes(1)
})

it('预览测试页和研发详情没有真实读取或任务跳转入口', async () => {
  const pinia = createPinia()
  const preview = usePreviewStore(pinia)
  preview.enter('qa')
  preview.open('tests')
  const root = document.body.appendChild(document.createElement('div'))
  app = createApp(PreviewApp, { icons: {} })
  app.use(pinia).mount(root)
  expect(root.textContent).not.toContain('查看项目测试与 Bug')
  preview.switchTo('dev')
  const req = preview.requirements[0]!
  req.remoteTasks = [task]
  req.teamRevision = 'demo'
  req.receipt = { status: 'pending', role: 'dev', origin: 'ui', sender: 'demo', sentAt: 'demo', acceptedAt: '',
    total: 1, accepted: 0, mine: 'pending' }
  preview.open('requirement', { kind: 'requirement', id: req.id, tab: '研发任务' })
  await nextTick()
  expect(root.textContent).toContain(req.title)
  expect(root.textContent).not.toContain('查看需求测试与 Bug')
  expect(root.textContent).not.toContain('打开会话')
  expect(root.textContent).not.toContain('确认接手')
  expect(root.textContent).not.toContain('刷新回执')
})

it('产品编辑页保存成功后按新版本预检，取消不会提交评审', async () => {
  const req = { ...draft, owner:'pm', product_id:'p' }
  const { root, click, transport } = await mount('product', 'edit:r', { ...data, requirements:[req] })
  transport.mockResolvedValueOnce({ ...data, requirement:{ ...req, updated_at:'t2' } })
    .mockResolvedValueOnce({ id:'r', updated_at:'t2', stage:'draft', to:'review', token:'one', model:'', preview:'',
      checks:[{ key:'owner', level:'pass', label:'接收人', detail:'已分工' }] })
  await click('保存并提交评审')
  expect(transport).toHaveBeenLastCalledWith('requirements-preflight', expect.objectContaining({ expected_updated_at:'t2', to:'review' }))
  expect(root.textContent).toContain('已保存修改，确认后才会流转')
  await click('返回修改')
  expect(transport.mock.calls.map(c => c[0])).toEqual(['requirements-list','requirements-save','requirements-preflight'])
})
