import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { useBugsStore } from './store'
import type { BugsState } from './types'

const state: BugsState = {
  bugs: [{ id: '77', title: '登录失败', raw_status: 'active', severity: '严重', pri: 'P1', bound: { key: 'zt-18', task_id: '18', name: '修复登录', step: 'fix' } }],
  tasks: [{ key: 'zt-18', name: '修复登录', source: 'zentao', status: 'doing', project: '', deadline: '', selectable: true, bug: '77' }],
  account: 'dev01'
}

type Recorded = WorkspaceTransport & { calls: string[] }

function transport(over: Partial<Record<string, () => Promise<unknown>>> = {}): Recorded {
  const calls: string[] = []
  const t = ((action: string, body?: Record<string, unknown>) => {
    calls.push(action)
    if (over[action]) return over[action]!()
    if (action === 'bugs-state') return Promise.resolve(state)
    if (action === 'bug-open') return Promise.resolve({ bug: { ...state.bugs[0], steps: '打开登录页', history: [] } })
    if (action === 'bug-bind-task') return Promise.resolve({ key: 'zt-18', message: '已绑定。' })
    return Promise.resolve({ message: 'ok' })
  }) as Recorded
  t.calls = calls
  return t
}

describe('bugs store', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('keeps the previous list when a refresh fails and only sets error', async () => {
    const store = useBugsStore()
    store.configure(transport(), { ready: true, profiles: [] })
    await store.load(true)
    expect(store.bugs).toHaveLength(1)
    store.configure(transport({ 'bugs-state': () => Promise.reject(new Error('禅道不可达')) }), { ready: true, profiles: [] })
    await store.load(false)
    expect(store.error).toBe('禅道不可达')
    expect(store.bugs).toHaveLength(1)
  })

  it('opens the detail, binds to a task and resolves (write-back only after validation)', async () => {
    const t = transport()
    const store = useBugsStore()
    store.configure(t, { ready: true, profiles: [] })
    await store.load(true)
    await store.openDetail('77')
    expect(store.detail['77']?.steps).toBe('打开登录页')
    expect(t.calls).toContain('bug-open')

    store.openBind('77')
    expect(store.bindChoice).toBe('zt-18')
    expect(store.bindPicker.openCount).toBe(1)
    expect(await store.submitBind('77', 'zt-18')).toBe('zt-18')
    expect(t.calls).toContain('bug-bind-task')

    store.openResolve('77')
    expect(await store.submitResolve('77')).toBe('')
    expect(store.resolveError).toContain('请填写处理记录')
    expect(t.calls).not.toContain('bug-resolve-quick')
    store.resolveForm.comment = '根因：空指针'
    expect(await store.submitResolve('77')).toContain('ok')
    expect(store.resolveForm.comment).toBe('')
  })

  it('refuses to bind a closed task and unbinds a manually bound Bug', async () => {
    const t = transport()
    const store = useBugsStore()
    store.configure(t, { ready: true, profiles: [] })
    await store.load(true)
    store.state!.tasks[0]!.selectable = false
    await expect(store.submitBind('77', 'zt-18')).rejects.toThrow('已完成或已暂停')
    expect(t.calls).not.toContain('bug-bind-task')
    expect(await store.unbind('77')).toBe('ok')
    expect(t.calls).toContain('bug-unbind')
  })
})
