import { describe, expect, it } from 'vitest'
import { applyEvent, buildChatTree, byRecent, commandOf, fmtSeconds, fmtTiming, mentionAt, parseOpenKey, pendingToMessage } from './selectors'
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
  it('groups sessions by sub project with the product in brackets; product-level sessions sit on the product row', () => {
    const tree = buildChatTree([
      session('s1', { task_key: 't1' }),
      session('s2', { cwd: '/code/gridview' }),
      session('s3', { task_key: 't2' })
    ], profiles, tasks, projects)
    // Node A (task-bound s1) is a row of its own; Gridview (task-less s2) and SACP follow by recency.
    expect(tree.nodes.map(n => n.name)).toEqual(['节点 A', 'Gridview', 'SACP'])
    const node = tree.nodes[0]!
    expect(node.parent).toBe('Gridview')
    expect(node.tasks[0]!.sessions.map(s => s.id)).toEqual(['s1'])
    const grid = tree.nodes[1]!
    expect(grid.tasks).toEqual([])
    expect(grid.sessions.map(s => s.id)).toEqual(['s2'])
    expect(grid.parent).toBe('')
    const sacp = tree.nodes[2]!
    expect(sacp.name).toBe('SACP')
    expect(sacp.tasks[0]!.name).toBe('接口联调')
  })
  it('hides nodes without sessions and sends unregistered checkouts to 其他会话 with the folder caption', () => {
    const tree = buildChatTree([session('s9', { cwd: '/code/gridview/su-shell' }), session('s10', { cwd: '/elsewhere' })], profiles, tasks, projects)
    expect(tree.nodes.map(n => n.name)).toEqual(['Gridview'])
    expect(tree.nodes[0]!.sessions.map(s => s.id)).toEqual(['s9'])
    expect(tree.nodes[0]!.sessions[0]!._repo).toBe('su-shell')
    expect(tree.other.map(s => s.id)).toEqual(['s10'])
  })
  it('searches titles, task names and workspaces', () => {
    const all = [session('s1', { task_key: 't1', task_name: '登录页' }), session('s2', { cwd: '/code/sacp', title: '部署脚本' }), session('s3', { title: 'zzz' })]
    expect(buildChatTree(all, profiles, tasks, projects, '登录').nodes.flatMap(n => n.tasks.flatMap(t => t.sessions.map(s => s.id)))).toEqual(['s1'])
    expect(buildChatTree(all, profiles, tasks, projects, 'sacp').nodes.flatMap(n => n.sessions.map(s => s.id))).toEqual(['s2'])
    expect(buildChatTree(all, profiles, tasks, projects, 'zzz').other.map(s => s.id)).toEqual(['s3'])
  })
  it('orders pinned first, then most recent', () => {
    const list = [session('old', { updated: '2026-01-01T00:00:00' }), session('pin', { updated: '2025-01-01T00:00:00', pinned: true }), session('new', { updated: '2026-02-01T00:00:00' })]
    expect([...list].sort(byRecent).map(s => s.id)).toEqual(['pin', 'new', 'old'])
    const tree = buildChatTree(list, profiles, tasks, projects)
    expect(tree.other.map(s => s.id)).toEqual(['pin', 'new', 'old'])
  })
  it('keeps a session whose task is no longer listed under its task name', () => {
    const tree = buildChatTree([session('s1', { task_key: 'gone', task_name: '旧任务', cwd: '/code/sacp' })], profiles, tasks, projects)
    const sacp = tree.nodes.find(n => n.name === 'SACP')!
    expect(sacp.tasks[0]!.name).toBe('旧任务')
    expect(sacp.tasks[0]!.sessions.map(s => s.id)).toEqual(['s1'])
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
