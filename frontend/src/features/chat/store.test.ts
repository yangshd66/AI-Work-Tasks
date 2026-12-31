import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useChatStore } from './store'
import type { ProjectProfile, ProjectTask } from '../projects/types'

/* Task → working directory binding of a new conversation (7.3 regression). The checkout is the one the
 * server resolved for the task (``side`` + ``repo_index`` through the product → sub project chain, or the
 * task's own override). The product's flat ``local_path`` must never win: on a product with several
 * frontend repositories it names only the first one, so the conversation would start in the wrong repo. */

const profiles: ProjectProfile[] = [
  { id: 'p1', project: '主站', local_path: '/code/web', repositories: [
    { name: '主站', side: 'frontend', local_path: '/code/web', branch: 'main' },
    { name: '大屏', side: 'frontend', local_path: '/code/screen', branch: 'develop' }
  ] } as ProjectProfile,
  { id: 'n1', parent_id: 'p1', project: '节点 A', zentao_id: '31' } as ProjectProfile
]
const tasks: ProjectTask[] = [
  { key: 'zt-1', profile_id: 'n1', name: '主站任务', local_path: '/code/web', repo_index: 0 } as ProjectTask,
  { key: 'zt-2', profile_id: 'n1', name: '大屏任务', local_path: '/code/screen', repo_index: 1 } as ProjectTask
]

beforeEach(() => setActivePinia(createPinia()))

function drawerStore() {
  const store = useChatStore()
  const providers = ['codex', 'cursor', 'claude'].map(id => ({ id, name: id, usable: true, models: [] }))
  const transport = vi.fn(async (action: string, _body?: Record<string, unknown>) => {
    if (action === 'chat-state') return { providers, sessions: [], projects: [], brief: { count: 0, running: 0 } }
    throw new Error('mock transport')
  })
  const notify = vi.fn()
  store.configure({ transport, stream: { token: '', url: path => path }, notify,
    openTask: async () => {}, openContext: async () => null, openSettings: vi.fn() })
  return { store, transport, providers, notify }
}

describe('chat store · development drawer', () => {
  it('sends the original external thread, agent and explicit workspace even after a task refresh', async () => {
    const { store, transport } = drawerStore()
    const name = '研发:列表?agent=codex & 进度#1'
    const cwd = '/tmp/开发 + 100% & 测试'
    await store.load(`task:zt-2:${encodeURIComponent(name)}?agent=cursor&thread=ext-1&workspace=${encodeURIComponent(cwd)}`)
    store.setContext(profiles, tasks)
    await expect(store.send('继续')).rejects.toThrow('mock transport')
    expect(transport).toHaveBeenCalledWith('chat-send', expect.objectContaining({
      agent: 'cursor', resume_thread: 'ext-1', cwd, task_key: 'zt-2', task_name: name, model: '', account: ''
    }))
    store.setAgent('claude')
    expect(store.draft.resume_thread).toBeUndefined()
    await store.show('task:zt-1:主站任务?agent=cursor')
    expect(store.draft).toMatchObject({ agent: 'cursor', cwd: '/code/web', task_name: '主站任务' })
    expect(store.draft.resume_thread).toBeUndefined()
  })

  it('does not switch a requested agent on refresh, or carry its credentials into another draft', async () => {
    const { store, providers } = drawerStore()
    await store.load('task:zt-2:演示?agent=cursor&thread=ext-1')
    store.setModel('cursor-only', 'acc')
    providers[1]!.usable = false
    await store.reload()
    expect(store.draft.agent).toBe('cursor')
    store.startNew()
    expect(store.draft).toMatchObject({ agent: 'codex', model: '', account: '' })
    expect(store.draft.resume_thread).toBeUndefined()
  })

  it('refuses an unsupported external thread without composing an unrelated chat', async () => {
    const { store, notify } = drawerStore()
    await store.load('task:zt-2:演示?agent=workbuddy&thread=old')
    expect(notify).toHaveBeenCalledWith(expect.stringContaining('不支持'), true)
    expect(store.composing).toBe(false)
  })
})

describe('chat store · task-bound draft', () => {
  it('uses the checkout the server resolved for the task, not the product flat path (multi frontend repositories)', () => {
    const store = useChatStore()
    store.setContext(profiles, tasks)
    store.newForTask('zt-2', '大屏任务')
    expect(store.freshDraft.task_key).toBe('zt-2')
    expect(store.freshDraft.task_name).toBe('大屏任务')
    expect(store.freshDraft.cwd).toBe('/code/screen')
    // The other task on the same sub project resolves to the first repository.
    store.newForTask('zt-1', '主站任务')
    expect(store.freshDraft.cwd).toBe('/code/web')
  })

  it('binds again once the task list arrives after the draft was opened (shell handed the key first)', () => {
    const store = useChatStore()
    store.freshDraft.cwd = '/somewhere/default'
    store.newForTask('zt-2', '')
    // Without the lists the draft keeps its default cwd and falls back to the key as the title.
    expect(store.freshDraft.cwd).toBe('/somewhere/default')
    expect(store.freshDraft.task_name).toBe('zt-2')
    store.setContext(profiles, tasks)
    expect(store.freshDraft.cwd).toBe('/code/screen')
    expect(store.freshDraft.task_name).toBe('zt-2')          // an explicit title is never overwritten
  })

  it('a task without a resolved checkout leaves the current working directory untouched', () => {
    const store = useChatStore()
    store.setContext(profiles, tasks)
    store.freshDraft.cwd = '/code/scratch'
    store.newForTask('zt-404', '未解析的任务')
    expect(store.freshDraft.cwd).toBe('/code/scratch')
    expect(store.freshDraft.task_key).toBe('zt-404')
  })
})
