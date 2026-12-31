import { describe, expect, it } from 'vitest'
import { applyEvent, buildChatTree, byRecent, commandOf, fmtSeconds, fmtTiming, mentionAt, parseOpenKey, pendingToMessage, sessionCaption, sessionTitle } from './selectors'
import type { ChatPending, ChatSessionSummary } from './types'
import type { ProjectProfile, ProjectTask } from '../projects/types'

const profiles: ProjectProfile[] = [
  { id: 'p1', project: 'Gridview', local_path: '/code/gridview' },
  { id: 'n1', parent_id: 'p1', project: '节点 A', zentao_id: '31' },
  { id: 'n2', parent_id: 'p1', project: '节点 B', zentao_id: '32' },
  { id: 'p2', project: 'SACP', local_path: '/code/sacp' }
]
const tasks: ProjectTask[] = [
  { key: 't1', profile_id: 'n1', name: '登录页', local_path: '/code/gridview' },
  { key: 't2', profile_id: 'p2', name: '接口联调', local_path: '/code/sacp' }
]
const projects = [{ id: 'x', name: 'su-shell', path: '/code/gridview/su-shell', nested: true }]
const session = (id: string, patch: Partial<ChatSessionSummary> = {}): ChatSessionSummary =>
  ({ id, title: id, agent: 'codex', model: '', updated: '2026-01-01T00:00:00', ...patch })

describe('chat tree', () => {
  it('is two levels only: tasks with sessions, no product / sub project rows', () => {
    const tree = buildChatTree([
      session('s1', { task_key: 't1' }),
      session('s2', { cwd: '/code/gridview' }),
      session('s3', { task_key: 't2' })
    ], profiles, tasks, projects)
    expect(tree.tasks.map(t => t.name)).toEqual(['登录页', '接口联调'])
    expect(tree.tasks[0]!.sessions.map(s => s.id)).toEqual(['s1'])
    expect(tree.tasks[1]!.sessions.map(s => s.id)).toEqual(['s3'])
    // Task-less sessions are flat, not nested under a product.
    expect(tree.other.map(s => s.id)).toEqual(['s2'])
  })
  it('never lists a task that has no session', () => {
    // t2 exists in the task list but no session references it.
    const tree = buildChatTree([session('s1', { task_key: 't1' })], profiles, tasks, projects)
    expect(tree.tasks.map(t => t.key)).toEqual(['t1'])
  })
  it('groups by task name when the key is missing, and keeps the folder caption for unregistered checkouts', () => {
    const tree = buildChatTree([
      session('a', { task_name: '登录页' }),
      session('b', { task_name: '登录页' }),
      session('s9', { cwd: '/code/gridview/su-shell' }),
      session('s10', { cwd: '/elsewhere' })
    ], profiles, tasks, projects)
    expect(tree.tasks).toHaveLength(1)
    expect(tree.tasks[0]!.key).toBe('')
    expect(tree.tasks[0]!.name).toBe('登录页')
    expect(tree.tasks[0]!.sessions.map(s => s.id).sort()).toEqual(['a', 'b'])
    expect(tree.other.map(s => s.id)).toEqual(['s9', 's10'])
    expect(tree.other[0]!._repo).toBe('su-shell')
  })
  it('searches titles, summaries, task names and workspaces', () => {
    const all = [
      session('s1', { task_key: 't1', task_name: '登录页' }),
      session('s2', { cwd: '/code/sacp', title: '部署脚本' }),
      session('s3', { title: 'zzz', summary: '修复登录超时' }),
      session('s4', { title: 'zzz2', first_message: '帮我看看构建为什么失败' })
    ]
    expect(buildChatTree(all, profiles, tasks, projects, '登录').tasks.flatMap(t => t.sessions.map(s => s.id))).toEqual(['s1'])
    expect(buildChatTree(all, profiles, tasks, projects, 'sacp').other.map(s => s.id)).toEqual(['s2'])
    expect(buildChatTree(all, profiles, tasks, projects, '超时').other.map(s => s.id)).toEqual(['s3'])
    expect(buildChatTree(all, profiles, tasks, projects, '构建').other.map(s => s.id)).toEqual(['s4'])
  })
  it('orders pinned first, then most recent', () => {
    const list = [session('old', { updated: '2026-01-01T00:00:00' }), session('pin', { updated: '2025-01-01T00:00:00', pinned: true }), session('new', { updated: '2026-02-01T00:00:00' })]
    expect([...list].sort(byRecent).map(s => s.id)).toEqual(['pin', 'new', 'old'])
    const tree = buildChatTree(list, profiles, tasks, projects)
    expect(tree.other.map(s => s.id)).toEqual(['pin', 'new', 'old'])
  })
  it('keeps a session whose task is no longer listed under its task name', () => {
    const tree = buildChatTree([session('s1', { task_key: 'gone', task_name: '旧任务', cwd: '/code/sacp' })], profiles, tasks, projects)
    expect(tree.tasks[0]!.name).toBe('旧任务')
    expect(tree.tasks[0]!.sessions.map(s => s.id)).toEqual(['s1'])
  })
  it('sorts task groups by their newest session', () => {
    const tree = buildChatTree([
      session('old', { task_key: 't1', updated: '2026-01-01T00:00:00' }),
      session('new', { task_key: 't2', updated: '2026-03-01T00:00:00' })
    ], profiles, tasks, projects)
    expect(tree.tasks.map(t => t.key)).toEqual(['t2', 't1'])
  })
})

describe('session captions', () => {
  it('does not repeat the task name when the title is just a copy of it', () => {
    expect(sessionTitle({ ...session('s'), title: '登录页', task_name: '登录页' }, '登录页')).toBe('')
    expect(sessionTitle({ ...session('s'), title: '登录页 · 会话 2', task_name: '登录页' }, '登录页')).toBe('')
    expect(sessionTitle({ ...session('s'), title: '修复样式', task_name: '登录页' }, '登录页')).toBe('修复样式')
  })
  it('prefers title, then summary, then first user line, then 新会话', () => {
    expect(sessionCaption({ ...session('s'), title: '自定义标题' }, '登录页')).toBe('自定义标题')
    expect(sessionCaption({ ...session('s'), title: '登录页', task_name: '登录页', summary: '首条摘要', first_message: '首条消息' }, '登录页')).toBe('首条摘要')
    expect(sessionCaption({ ...session('s'), title: '登录页', task_name: '登录页', first_message: '首条消息' }, '登录页')).toBe('首条消息')
    expect(sessionCaption({ ...session('s'), title: '' }, '')).toBe('新会话')
  })
})

describe('streamed events', () => {
  const base: ChatPending = { id: 'j', state: 'running', text: '', error: '', started: '', agent: 'codex', model: 'gpt', steps: [], usage: {} }
  it('folds delta, step, error and done into the running turn', () => {
    let p = base
    p = applyEvent(p, { kind: 'queued' })
    expect(p.phase).toBe('starting')
    p = applyEvent(p, { kind: 'phase', phase: 'thinking' })
    p = applyEvent(p, { kind: 'delta', text: '你好', steps: [{ title: 'ls', status: 'running' }], usage: { input_tokens: 5 } })
    expect(p.text).toBe('你好')
    expect(p.steps).toHaveLength(1)
    p = applyEvent(p, { kind: 'done', state: 'finished', text: '你好！', duration_ms: 1200, usage: { input_tokens: 5, output_tokens: 2 }, steps: [{ title: 'ls', status: 'done' }] })
    expect(p.state).toBe('finished')
    expect(p.text).toBe('你好！')
    expect(p.duration_ms).toBe(1200)
    expect(p.usage?.output_tokens).toBe(2)
    const msg = pendingToMessage(p, 'm1')
    expect(msg.role).toBe('assistant')
    expect(msg.stopped).toBe(false)
    expect(applyEvent(p, { kind: 'unknown' })).toBe(p)
  })
  it('marks an interrupted turn as stopped', () => {
    const p = applyEvent(base, { kind: 'done', state: 'interrupted' })
    expect(pendingToMessage(p).stopped).toBe(true)
  })
})

describe('composer helpers', () => {
  it('detects a slash command at the start of the input', () => {
    expect(commandOf('/plan')?.name).toBe('plan')
    expect(commandOf('/archify')?.insert).toBe('/archify ')
    expect(commandOf('/archify 画出登录流程')).toBeUndefined()
    expect(commandOf('/archify-extra')).toBeUndefined()
    expect(commandOf('/plan now')).toBeUndefined()
    expect(commandOf('hello /plan')).toBeUndefined()
    expect(commandOf('/nope')).toBeUndefined()
  })
  it('finds an @mention in progress before the caret', () => {
    expect(mentionAt('see @src/a', 10)).toEqual({ start: 5, query: 'src/a' })
    expect(mentionAt('see @', 5)).toEqual({ start: 5, query: '' })
    expect(mentionAt('mail@example.com', 7)).toBeNull()
    expect(mentionAt('a @b c', 6)).toBeNull()
  })
  it('formats seconds, timing and usage', () => {
    expect(fmtSeconds(0)).toBe('')
    expect(fmtSeconds(1234)).toBe('1.2s')
    expect(fmtSeconds(23456)).toBe('23s')
    expect(fmtTiming({ startup_ms: 300, first_token_ms: 1200, turn_ms: 9000 })).toBe('启动 0.3s · 首字 1.2s · 回合 9.0s')
    expect(fmtTiming(undefined)).toBe('')
  })
})

describe('parseOpenKey', () => {
  it('treats a session id as a session and an empty key as "nothing specific"', () => {
    expect(parseOpenKey('abc123')).toEqual({ kind: 'session', id: 'abc123' })
    expect(parseOpenKey('')).toEqual({ kind: 'session', id: '' })
    expect(parseOpenKey('new')).toEqual({ kind: 'new' })
  })
  it('decodes task:<key>:<name> including names that contain colons', () => {
    expect(parseOpenKey('task:t1:%E7%99%BB%E5%BD%95%E9%A1%B5')).toEqual({ kind: 'task', key: 't1', name: '登录页' })
    expect(parseOpenKey('task:k%3A1:a%3Ab%3Ac')).toEqual({ kind: 'task', key: 'k:1', name: 'a:b:c' })
    expect(parseOpenKey('task:t9')).toEqual({ kind: 'task', key: 't9', name: '' })
  })
  it('decodes bug:<id>:<name> for a Bug that has no task binding yet', () => {
    expect(parseOpenKey('bug:77:%E7%99%BB%E5%BD%95%E5%A4%B1%E8%B4%A5')).toEqual({ kind: 'bug', id: '77', name: '登录失败' })
    expect(parseOpenKey('bug:77')).toEqual({ kind: 'bug', id: '77', name: '' })
  })
})
