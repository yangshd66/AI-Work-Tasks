import { createPinia } from 'pinia'
import { createApp } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { usePreviewStore } from '../preview/store'
import { requirementContext, useRequirements } from './context'
import { useRequirementStore, type RequirementSeed } from './store'

const seed: RequirementSeed = {
  role: 'product', actor: 'user-a',
  profiles: [{ id: 'p', name: '产品', parent_id: '' }, { id: 'e', name: '项目', parent_id: 'p' }]
}
const record = {
  id: 'r1', code: 'REQ-1', stage: 'draft', title: '本机需求', updated_at: 'v1',
  product_id: 'p', project_id: 'e', doc: { goal: '旧目标' }
}
const empty = { tasks: [], cases: [], bugs: [] }
const list = {
  ...empty, today: '2026-12-30', requirements: [record, { ...record, id: 'r2', archived: true }],
  tasks: [{ id: 't1', req_id: 'r1' }, { id: 't2', req_id: 'r2' }]
}

async function setup(key = 'edit:r1') {
  const pinia = createPinia()
  const store = useRequirementStore(pinia)
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValueOnce(list)
  const runtime = { transport, select: vi.fn(), navigate: vi.fn() }
  store.connect(seed, runtime, 'mine', key)
  await vi.waitFor(() => expect(store.loading).toBe(false), { interval: 1 })
  return { pinia, store, transport, runtime }
}

describe('本机需求工作台', () => {
  it('自动导入的无关记录只进需求池，自己负责或有指派任务的进入我的需求', async () => {
    const { store, transport } = await setup('')
    const imported = { ...record, remote_seed: true, owner: 'user-b' }
    transport.mockResolvedValueOnce({ ...list, requirements: [record, { ...imported, id: 'other' },
      { ...imported, id: 'owner', owner: seed.actor },
      { ...imported, id: 'task', remote_tasks: [{ id: '91', owner: seed.actor }] }] })
    await store.backgroundSync()
    expect(transport).toHaveBeenLastCalledWith('requirements-sync', { background: true })
    expect(store.mine.map(r => r.id)).toEqual(['r1', 'owner', 'task'])
    expect(store.pool.map(r => r.id)).toEqual(['r1', 'other', 'owner', 'task'])
    store.open('edit', { kind: 'edit', id: 'r1' })
    await store.backgroundSync(true)
    expect(transport).toHaveBeenCalledTimes(2)
  })

  it('按本机目录加载产品和项目，已归档仅在完整列表中可查，刷新失败保留上次结果', async () => {
    const { store, transport } = await setup()
    expect(transport).toHaveBeenCalledWith('requirements-list', { archived: true })
    expect(store.requirements.map(r => r.id)).toEqual(['r1', 'r2'])
    expect(store.mine.map(r => r.id)).toEqual(['r1'])
    expect(store.products[0]?.executions).toEqual([seed.profiles[1]])
    expect(store.requirement).toMatchObject({ id: 'r1', productId: 'p', projectId: 'e', updatedAt: 'v1' })
    transport.mockRejectedValueOnce(new Error('暂时无法读取'))
    await store.refresh()
    expect(store.failure).toBe('暂时无法读取')
    expect(store.requirement?.title).toBe('本机需求')
  })

  it('新建时只提交一次，正式编号返回后才清除新建草稿并切换详情', async () => {
    const { store, transport } = await setup('edit:new')
    const doc = store.mine[0]!.doc
    store.drafts.new = { title: '新需求', doc }
    transport.mockResolvedValueOnce({ ...empty, requirement: { ...record, id: 'r3', title: '新需求' } })
    const pending = store.save(null, doc, { title: '新需求' })
    expect(store.busy).toBe(true)
    expect(store.drafts.new?.title).toBe('新需求')
    expect(store.detail?.id).toBe('new')
    expect(await store.save(null, doc, { title: '新需求' })).toBeNull()
    expect((await pending)?.id).toBe('r3')
    expect(transport).toHaveBeenCalledTimes(2)
    expect(transport).toHaveBeenLastCalledWith('requirements-save', expect.objectContaining({ id: '', expected_updated_at: '' }))
    expect(store.drafts.new).toBeUndefined()
    expect(store.requirement?.id).toBe('r3')
    expect(store.busy).toBe(false)
  })

  it('更新携带旧版本号，冲突时保留正文和草稿，成功后只替换当前需求及其关联任务', async () => {
    const { store, transport } = await setup()
    const current = store.requirement!
    const doc = { ...current.doc, goal: '新目标' }
    store.drafts.r1 = { doc, updatedAt: current.updatedAt }
    transport.mockRejectedValueOnce(new Error('需求已更新'))
    expect(await store.save(current, doc, current)).toBeNull()
    expect(transport).toHaveBeenLastCalledWith('requirements-save', expect.objectContaining({
      id: 'r1', expected_updated_at: 'v1', product_id: 'p', project_id: 'e', doc
    }))
    expect(store.notice).toMatchObject({ error: true, text: '需求已更新' })
    expect(store.requirement?.doc.goal).toBe('旧目标')
    expect(store.drafts.r1).toEqual({ doc, updatedAt: 'v1' })
    expect(store.busy).toBe(false)
    transport.mockResolvedValueOnce({ ...empty, requirement: { ...record, updated_at: 'v2', doc } })
    await store.save(current, doc, current)
    expect(store.notice).toBeNull()
    expect(store.drafts.r1).toBeUndefined()
    expect(store.requirement).toMatchObject({ updatedAt: 'v2', doc: { goal: '新目标' } })
    expect(store.requirements).toHaveLength(2)
    expect(store.tasksOf('r1')).toEqual([])
    expect(store.tasksOf('r2')[0]?.id).toBe('t2')
  })

  it('断开后迟到的读取和写入都不能覆盖本机快照或清除草稿', async () => {
    const { store, transport, runtime } = await setup()
    transport.mockResolvedValueOnce({ ...list, requirements: [] })
    const reading = store.refresh()
    store.disconnect()
    await reading
    expect(store.requirement?.id).toBe('r1')
    transport.mockResolvedValueOnce(list)
    store.connect(seed, runtime, 'mine', 'edit:r1')
    await vi.waitFor(() => expect(store.loading).toBe(false), { interval: 1 })
    const current = store.requirement!
    store.drafts.r1 = { title: '未保存' }
    transport.mockResolvedValueOnce({ ...empty, requirement: { ...record, title: '迟到响应', updated_at: 'v2' } })
    const saving = store.save(current, current.doc, current)
    store.disconnect()
    expect(await saving).toBeNull()
    expect(store.busy).toBe(false)
    expect(store.requirement?.updatedAt).toBe('v1')
    expect(store.drafts.r1?.title).toBe('未保存')
  })

  it.each([{ actor: 'user-b' }, { role: 'qa' as const }])('切换身份 %o 时立即清空上一个身份的草稿、筛选和数据', async change => {
    const { store, transport, runtime } = await setup()
    store.drafts.r1 = { title: '未保存' }
    store.filters = { q: '本机' }
    store.disconnect()
    transport.mockResolvedValueOnce({ ...empty, requirements: [] })
    store.connect({ ...seed, ...change }, runtime, 'home', 'edit:r1')
    expect(store.drafts).toEqual({})
    expect(store.filters).toEqual({})
    expect(store.requirements).toEqual([])
    if (store.role === 'qa') expect(store.detail).toBeNull()
    await vi.waitFor(() => expect(store.loading).toBe(false), { interval: 1 })
  })

  it('同一个 Pinia 下只有正式工作台注入本机接口，预览创建、保存和退出均不改本机数据', async () => {
    const { pinia, store, transport } = await setup()
    const preview = usePreviewStore(pinia)
    const liveApp = createApp({}).use(pinia).provide(requirementContext, store)
    const previewApp = createApp({}).use(pinia)
    expect(liveApp.runWithContext(useRequirements)).toBe(store)
    expect(previewApp.runWithContext(useRequirements)).toBe(preview)
    store.drafts.r1 = { title: '本机草稿' }
    preview.enter('product')
    const demo = preview.create()
    preview.save(demo, demo.doc, { title: '仅供预览' })
    expect(preview.requirements.some(r => r.title === '仅供预览')).toBe(true)
    preview.exit()
    expect(transport).toHaveBeenCalledTimes(1)
    expect(store.mine.map(r => r.title)).toEqual(['本机需求'])
    expect(store.drafts.r1?.title).toBe('本机草稿')
  })
})
