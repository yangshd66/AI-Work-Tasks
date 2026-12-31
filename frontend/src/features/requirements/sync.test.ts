/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive } from 'vue'
import { createPinia } from 'pinia'
import RequirementDetail from './components/RequirementDetail.vue'
import SyncPanel from './components/SyncPanel.vue'
import { requirementContext } from './context'
import { useRequirementStore } from './store'
import { decodePreview, decodeSync } from './sync'

const preview = {
  project: '831', story: '42', ticket: 'one-use',
  row: { type: 'devel', name: '首页', pri: 2, assignedTo: 'dev01', desc: '<b>修改导航</b>', estimate: 6, estStarted: '2026-12-30', deadline: '2027-01-03' }
}
function mount(role = 'product') {
  const syncAction = vi.fn<(action: string, body?: Record<string, unknown>) => Promise<unknown>>().mockResolvedValue({})
  const req = {
    id: 'r', title: '需求', productId: 'p', projectId: 'v', archived: false, stage: 'draft',
    storyId: '42', storyStatus: 'active', teamRevision: '', updatedAt: 'a',
    remoteTasks: [{ id: '123', title: '原始任务', status: 'done', owner: 'dev01' }]
  }
  const tasks = reactive([{ id: 't', title: '首页', kind: 'frontend', remoteId: '', remoteStatus: '', publishId: '' }])
  const store = reactive({
    role, syncAction, pickDirectory: vi.fn(async () => '/share/team'), tasksOf: () => tasks,
    requirement: req as typeof req | null, busy: false, loading: false,
    products: [{ id: 'p', product_id: '59', executions: [{ id: 'v', zentao_id: '831' }] }],
    sync: decodeSync({
      enabled: true, online: true, directory: '/share/old', synced_at: '2026-12-31T15:22:00',
      stories: [{ id: '42', product_id: '59', title: '对应需求' }, { id: '43', product_id: '59', title: '同一产品' }, { id: '44', product_id: '60', title: '其他产品' }]
    })
  })
  const root = document.body.appendChild(document.createElement('div'))
  app = createApp(SyncPanel, { store })
  app.mount(root)
  function find(name: string) { return [...root.querySelectorAll('button')].find(button => button.textContent?.trim() === name) }
  async function click(name: string) {
    const button = find(name)
    if (!button) throw Error('未找到按钮 ' + name)
    button.click()
    await nextTick()
    await nextTick()
  }
  async function input(selector: string, value: string) {
    const el = root.querySelector<HTMLInputElement | HTMLSelectElement>(selector)!
    el.value = value
    el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input'))
    await nextTick()
  }
  return { root, click, find, input, store, syncAction, task: tasks[0]!, req: store.requirement! }
}
let app: ReturnType<typeof createApp> | undefined
afterEach(() => { app?.unmount(); app = undefined; document.body.replaceChildren(); vi.restoreAllMocks() })

describe('团队目录和禅道同步', () => {
  it('旧工作台缺少同步字段时默认关闭，异常预览不会生成确认请求', () => {
    expect(decodeSync()).toEqual({ enabled: false, online: false, directory: '', synced_at: '', stories: [], warnings: [] })
    expect(decodeSync({ stories: [null, {}, { id: 8, product_id: 1 }] }).stories).toHaveLength(1)
    expect(() => decodePreview({ ...preview, ticket: '' })).toThrow('预览')
    expect(() => decodePreview({ ...preview, row: { ...preview.row, assignedTo: '' } })).toThrow('预览')
  })

  it('研发可选择目录，选择后须显式启用，取消关闭不触发写入', async () => {
    const { store, click, syncAction } = mount('dev')
    store.requirement = null
    store.sync = decodeSync()
    await nextTick()
    await click('协作与禅道')
    await click('选择目录')
    expect(syncAction).not.toHaveBeenCalled()
    await click('启用共享')
    expect(syncAction).toHaveBeenCalledWith('team-set', { directory: '/share/team', confirm: true })
    store.sync = decodeSync({ enabled: true, directory: '/share/team' })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await nextTick()
    await click('关闭共享')
    expect(syncAction).toHaveBeenCalledTimes(1)
    confirm.mockReturnValue(true)
    await click('关闭共享')
    expect(syncAction).toHaveBeenLastCalledWith('team-set', { directory: '', confirm: true })
  })

  it('共享需确认可见范围，已共享条目离线时不提供写操作，冲突直接可见', async () => {
    const { store, req, click, find, syncAction, root } = mount()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await click('协作与禅道')
    await click('共享这条需求')
    expect(syncAction).not.toHaveBeenCalled()
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('/share/old'))
    confirm.mockReturnValue(true)
    await click('共享这条需求')
    expect(syncAction).toHaveBeenCalledWith('team-share', { confirm: true })
    req.teamRevision = 'rev2'
    store.sync.online = false
    store.sync.warnings.push('目录冲突')
    await nextTick()
    expect(find('预览创建')).toBeUndefined()
    await click('收起')
    expect(root.textContent).toContain('已共享')
    expect(root.textContent).toContain('目录冲突')
    await click('立即同步')
    expect(syncAction.mock.calls.at(-1)?.[0]).toBe('sync')
  })

  it('仅可关联对应产品的需求，关联后允许主动解绑，已创建任务禁止改绑', async () => {
    const { root, click, input, syncAction, task } = mount()
    await click('协作与禅道')
    expect(root.textContent).not.toContain('其他产品')
    await input('select', '43')
    await click('确认关联')
    expect(syncAction).toHaveBeenCalledWith('story-bind', { story_id: '43' })
    await input('select', '')
    await click('解除关联')
    expect(syncAction).toHaveBeenCalledWith('story-bind', { story_id: '' })
    task.remoteId = '123'
    task.remoteStatus = 'done'
    await nextTick()
    expect(root.querySelector('select')).toBeNull()
    expect(root.textContent).not.toContain('原始任务')
    expect(root.textContent).toContain('禅道任务 #123')
    expect(root.textContent).toContain('已完成')
  })

  it('仅预览不会写回，正文按纯文本展示，确认只发凭据和任务编号且防止重复点击', async () => {
    const { click, root, find, syncAction } = mount()
    syncAction.mockResolvedValueOnce(preview)
    await click('协作与禅道')
    await click('预览创建')
    expect(syncAction).toHaveBeenCalledWith('publish-preview', { task_id: 't' })
    expect(root.textContent).toContain('<b>修改导航</b>')
    expect(root.querySelector('.req-sync-preview b')).toBeNull()
    expect(root.textContent).not.toContain('one-use')
    expect(root.textContent).toContain('dev01')
    await click('取消')
    expect(syncAction).toHaveBeenCalledTimes(1)
    syncAction.mockResolvedValueOnce(preview)
    await click('预览创建')
    const button = find('确认创建禅道任务')!
    button.click(); button.click()
    await nextTick()
    expect(syncAction).toHaveBeenCalledTimes(3)
    expect(syncAction).toHaveBeenLastCalledWith('publish-confirm', { task_id: 't', ticket: 'one-use', confirm: true })
    expect(find('确认创建禅道任务')).toBeUndefined()
  })

  it('写回失败后保留核验入口，结果未确认时拒绝再次创建', async () => {
    const { click, find, syncAction, input, root, task } = mount()
    syncAction.mockResolvedValueOnce(preview).mockImplementationOnce(async () => {
      task.publishId = 'pending'
      throw Error('未收到结果')
    })
    await click('协作与禅道')
    await click('预览创建')
    await click('确认创建禅道任务')
    expect(root.textContent).toContain('未收到结果')
    expect(find('预览创建')).toBeUndefined()
    await input('input[inputmode=numeric]', '2x')
    expect(find('核验并关联')?.disabled).toBe(true)
    await input('input[inputmode=numeric]', '501')
    await click('核验并关联')
    expect(syncAction).toHaveBeenLastCalledWith('publish-reconcile', { task_id: 't', remote_id: '501', confirm: true })
  })

  it('待核验只有产品经理可明确确认未创建，冷却期内仍保持锁定，解除后不自动重试', async () => {
    const { store, click, syncAction, task, root, find } = mount('dev')
    task.publishId = 'pending'
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await click('协作与禅道')
    expect(find('确认未创建')).toBeUndefined()
    store.role = 'product'
    await nextTick()
    expect(root.textContent).toContain('5 分钟')
    await click('确认未创建')
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('在禅道核实「首页」'))
    expect(syncAction).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    syncAction.mockRejectedValueOnce(Error('请等待冷却期结束')).mockImplementationOnce(async () => { task.publishId = '' })
    await click('确认未创建')
    expect(root.textContent).toContain('请等待冷却期结束')
    expect(find('预览创建')).toBeUndefined()
    await click('确认未创建')
    expect(syncAction).toHaveBeenCalledTimes(2)
    expect(syncAction).toHaveBeenLastCalledWith('publish-clear', { task_id: 't', confirm: true, checked_absent: true })
    expect(find('确认未创建')).toBeUndefined()
    expect(find('预览创建')).toBeTruthy()
    expect(root.textContent).toContain('系统不会自动重试')
  })

  it('可先核对已有禅道任务编号，匹配成功前不创建任务', async () => {
    const { click, syncAction, input } = mount()
    await click('协作与禅道')
    await click('关联已有任务')
    await input('input[inputmode=numeric]', '123')
    await click('核验并关联')
    expect(syncAction).toHaveBeenCalledTimes(1)
    expect(syncAction).toHaveBeenLastCalledWith('publish-reconcile', { task_id: 't', remote_id: '123', confirm: true })
  })

  it('团队记录仅有远端项目编号时可查看，但没有本机绑定不能创建禅道任务', async () => {
    const { store, click, root, find, req } = mount()
    store.products[0]!.executions = []
    Object.assign(req, { teamRevision: 'rev1', remoteProjectId: '831' })
    await click('协作与禅道')
    expect(root.textContent).toContain('请先选择对应的本机项目')
    expect(find('预览创建')).toBeUndefined()
  })

  it('正式详情对离线共享需求只读，恢复后已关联的任务仍不可重新拆分', async () => {
    const pinia = createPinia()
    const store = useRequirementStore(pinia)
    const snapshot = {
      requirements: [{ id: 'R', title: '试点', stage: 'draft', updated_at: 't', team_revision: 'rev1', remote_product_id: '59' }],
      tasks: [{ id: 'T', req_id: 'R', title: '首页', status: 'pending', kind: 'frontend', remote_id: '501' }],
      cases: [], bugs: [], sync: { enabled: true, online: false }
    }
    const transport = vi.fn().mockResolvedValueOnce(snapshot).mockResolvedValueOnce({ ...snapshot, sync: { enabled: true, online: true } })
    await store.connect({ role: 'product', actor: 'pm', profiles: [] }, { transport, select: vi.fn(), navigate: vi.fn() }, 'home', 'R')
    const root = document.body.appendChild(document.createElement('div'))
    app = createApp({ render: () => h(RequirementDetail, { icons: {}, reqId: 'R' }) })
    app.use(pinia).provide(requirementContext, store).mount(root)
    expect(root.textContent).toContain('团队目录离线')
    expect(root.textContent).toContain('禅道产品 #59')
    expect(root.querySelector('.req-actions')).toBeNull()
    await store.syncAction('sync')
    await nextTick()
    expect(root.querySelector('.req-actions')?.textContent).toContain('编辑')
    expect(root.textContent).not.toContain('拆分任务')
  })

  it('忽略错项目的任务预览，需求更新后旧的确认按钮失效', async () => {
    const { click, syncAction, req, find, root } = mount()
    syncAction.mockResolvedValueOnce({ ...preview, project: '832' }).mockResolvedValueOnce(preview)
    await click('协作与禅道')
    await click('预览创建')
    expect(find('确认创建禅道任务')).toBeUndefined()
    expect(root.textContent).toContain('不符')
    await click('预览创建')
    expect(find('确认创建禅道任务')).toBeTruthy()
    req.updatedAt = 'b'
    await nextTick()
    expect(find('确认创建禅道任务')).toBeUndefined()
  })

  it('归档、发布、非产品角色均不允许共享和写回，已关联的远端任务仍可查看', async () => {
    const { store, click, root, req, find } = mount('qa')
    await click('协作与禅道')
    expect(root.textContent).toContain('原始任务')
    expect(find('共享这条需求')).toBeUndefined()
    expect(find('预览创建')).toBeUndefined()
    store.role = 'product'
    req.archived = true
    await nextTick()
    expect(find('预览创建')).toBeUndefined()
    req.archived = false
    req.stage = 'done'
    await nextTick()
    expect(find('预览创建')).toBeUndefined()
  })
})
