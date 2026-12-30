import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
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
