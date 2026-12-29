/* Pure views over the chat store: the session tree, ordering, search, and the fold of streamed
 * events into the running turn. Everything here is deterministic and unit-tested. */

import type {
  ChatEvent, ChatMessage, ChatPending, ChatProject, ChatProvider, ChatSessionSummary, ChatStep, ChatTiming, ChatUsage
} from './types'
import type { ProjectProfile, ProjectTask } from '../projects/types'

export interface ChatTreeTask { key: string; name: string; project: string; deadline: string; sessions: ChatSessionSummary[] }
export interface ChatTreeNode {
  id: string
  name: string
  /** The parent product, shown in brackets behind the node name (Antumi-style). */
  parent: string
  /** Sessions bound straight to the node (no task), pinned first. */
  sessions: ChatSessionSummary[]
  tasks: ChatTreeTask[]
}
export interface ChatTreeOther { sessions: ChatSessionSummary[] }
export interface ChatTreeView { nodes: ChatTreeNode[]; other: ChatSessionSummary[] }

/** Parse the shell's navigation key. ``task:<key>:<name>`` (both parts URI-encoded, the name may itself
 * contain ``:``) asks for a new conversation bound to that task; ``new`` asks for a blank one; anything
 * else is a session id (``''`` = "whatever is open / most recent"). */
export function parseOpenKey(openKey: string): { kind: 'task'; key: string; name: string } | { kind: 'bug'; id: string; name: string } | { kind: 'new' } | { kind: 'session'; id: string } {
  if (openKey.startsWith('task:')) {
    const [, taskKey, ...rest] = openKey.split(':')
    return { kind: 'task', key: decodeURIComponent(taskKey || ''), name: decodeURIComponent(rest.join(':') || '') }
  }
  if (openKey.startsWith('bug:')) {
    const [, id, ...rest] = openKey.split(':')
    return { kind: 'bug', id: decodeURIComponent(id || ''), name: decodeURIComponent(rest.join(':') || '') }
  }
  if (openKey === 'new') return { kind: 'new' }
  return { kind: 'session', id: openKey }
}

/* Sessions are grouped by **sub project (node)**; the product (主项目) is the bracketed hint.
 * A session is placed through its task binding (task → profile → parent product / node) or, for
 * task-less sessions, through its working directory. Nodes with nothing in them are hidden. */
export function buildChatTree(
  sessions: ChatSessionSummary[],
  profiles: ProjectProfile[],
  tasks: ProjectTask[],
  projects: ChatProject[],
  query = ''
): ChatTreeView {
  const q = query.trim().toLowerCase()
  const visible = q
    ? sessions.filter(s => (s.title || '').toLowerCase().includes(q) || (s.task_name || '').toLowerCase().includes(q)
      || (s.workspace || s.cwd || '').toLowerCase().includes(q))
    : sessions
  const roots = profiles.filter(p => !p.parent_id && p.local_path)
  const nodes = profiles.filter(p => p.parent_id)
  const byPath = new Map<string, { id: string; name: string; product: string }>()
  const nameOf = (p: ProjectProfile, fallback: string) => p.project || String(p.zentao_id || '') || fallback
  for (const r of roots) {
    const product = nameOf(r, String(r.local_path || r.id).split('/').pop() || r.id)
    for (const n of nodes.filter(n => n.parent_id === r.id)) {
      byPath.set(`${r.id}/${n.id}`, { id: n.id, name: nameOf(n, '子项目'), product })
    }
    byPath.set(r.id, { id: r.id, name: product, product: '' })
  }
  const extra = new Map<string, string>()
  for (const p of projects) {
    if (p.nested) extra.set(p.path, p.name)
  }
  const taskById = new Map(tasks.filter(t => !t.archived).map(t => [t.key, t]))
  const ownerOf = (path: string): { node: { id: string; name: string; product: string } | null; repo: string } => {
    if (!path) return { node: null, repo: '' }
    for (const r of roots) {
      const base = r.local_path || ''
      if (!base) continue
      if (path === base || path.startsWith(base + '/')) {
        // Deeper checkout (a nested repo under the product): list under the product, with the folder as caption.
        const nested = [...extra.entries()].find(([p]) => path === p || path.startsWith(p + '/'))
        return { node: byPath.get(r.id) || null, repo: nested ? nested[1] : '' }
      }
    }
    for (const [p, name] of extra) if (path === p || path.startsWith(p + '/')) return { node: null, repo: name }
    return { node: null, repo: '' }
  }
  const place = (session: ChatSessionSummary): { node: { id: string; name: string; product: string } | null; task: ProjectTask | null; repo: string } => {
    const task = session.task_key ? taskById.get(session.task_key) : undefined
    if (task) {
      const profile = task.profile_id ? profiles.find(p => p.id === task.profile_id) : undefined
      if (profile) {
        if (profile.parent_id) {
          const parent = roots.find(r => r.id === profile.parent_id)
          const node = parent ? byPath.get(`${parent.id}/${profile.id}`) : undefined
          if (node) return { node, task, repo: '' }
          return { node: { id: profile.id, name: nameOf(profile, '子项目'), product: parent ? nameOf(parent, parent.id) : '' }, task, repo: '' }
        }
        return { node: byPath.get(profile.id) || null, task, repo: '' }
      }
      // Task without a profile binding: fall through to its checkout folder.
      const folder = ownerOf(String(task.local_path || ''))
      if (folder.node) return { node: folder.node, task, repo: folder.repo }
    }
    const folder = ownerOf(session.cwd || '')
    return { node: folder.node, task: null, repo: folder.repo }
  }
  const buckets = new Map<string, ChatTreeNode>()
  const nodeOf = (key: string, spec: { id: string; name: string; product: string }) => {
    let node = buckets.get(key)
    if (!node) { node = { id: spec.id, name: spec.name, parent: spec.product, sessions: [], tasks: [] }; buckets.set(key, node) }
    return node
  }
  const other: ChatSessionSummary[] = []
  for (const s of visible) {
    const { node, task, repo } = place(s)
    if (!node) { other.push(repo ? { ...s, _repo: repo } : s); continue }
    const n = nodeOf(node.id, node)
    const row: ChatSessionSummary = repo ? { ...s, _repo: repo } : s
    const taskKey = task?.key || s.task_key || ''
    if (taskKey) {
      let entry = n.tasks.find(t => t.key === taskKey)
      if (!entry) {
        const created: ChatTreeTask = { key: taskKey, name: String(task?.name || s.task_name || taskKey), project: String(task?.project || ''),
          deadline: String(task?.deadline || ''), sessions: [] }
        n.tasks.push(created)
        entry = created
      }
      entry.sessions.push(row)
    } else {
      n.sessions.push(row)
    }
  }
  const latest = (s: ChatSessionSummary) => String(s.updated || '')
  const list = [...buckets.values()]
  for (const n of list) {
    n.sessions.sort(byRecent)
    n.tasks.sort((a, b) => latest(b.sessions[0] ?? { updated: '' } as ChatSessionSummary).localeCompare(latest(a.sessions[0] ?? { updated: '' } as ChatSessionSummary)) || a.name.localeCompare(b.name, 'zh'))
    for (const t of n.tasks) t.sessions.sort(byRecent)
  }
  const hasPin = (n: ChatTreeNode) => n.sessions.some(s => s.pinned) || n.tasks.some(t => t.sessions.some(s => s.pinned))
  list.sort((a, b) => {
    if (hasPin(a) !== hasPin(b)) return hasPin(a) ? -1 : 1
    return stamp(b).localeCompare(stamp(a)) || a.name.localeCompare(b.name, 'zh')
  })
  return { nodes: list, other: other.sort(byRecent) }
}

const stamp = (n: ChatTreeNode) => [...n.sessions, ...n.tasks.flatMap(t => t.sessions)].map(s => String(s.updated || '')).sort().pop() || ''

/** Pinned first, then most recently updated. */
export function byRecent(a: ChatSessionSummary, b: ChatSessionSummary): number {
  if (!!b.pinned !== !!a.pinned) return b.pinned ? 1 : -1
  return String(b.updated || '').localeCompare(String(a.updated || ''))
}

/* ------------------------------------------------------------------ running turn ---------- */

export const emptyPending = (agent = '', model = ''): ChatPending =>
  ({ id: '', state: 'running', text: '', error: '', started: '', agent, model, steps: [], usage: {}, phase: '', phase_hint: '' })

/** Fold one streamed event into the running turn. Returns the same object when nothing changed. */
export function applyEvent(pending: ChatPending, event: ChatEvent): ChatPending {
  switch (event.kind) {
    case 'queued':
      return { ...pending, state: 'queued', phase: 'starting' }
    case 'phase':
      return { ...pending, phase: String(event.phase || ''), phase_hint: String(event.hint || '') }
    case 'fallback':
      return { ...pending, fallback: String(event.fallback || event.text || ''), phase_hint: String(event.hint || pending.phase_hint) }
    case 'delta': {
      const steps = Array.isArray(event.steps) ? event.steps as ChatStep[] : pending.steps
      return {
        ...pending, text: String(event.text ?? pending.text), steps, usage: (event.usage as ChatUsage | undefined) || pending.usage,
        phase: pending.phase === 'starting' ? '' : pending.phase
      }
    }
    case 'step':
      return { ...pending, steps: Array.isArray(event.steps) ? event.steps as ChatStep[] : pending.steps }
    case 'error':
      return { ...pending, error: String(event.error || '') }
    case 'done':
      return {
        ...pending, state: String(event.state || 'finished'), text: String(event.text ?? pending.text), error: String(event.error || ''),
        steps: Array.isArray(event.steps) ? event.steps as ChatStep[] : pending.steps, usage: (event.usage as ChatUsage | undefined) || pending.usage,
        duration_ms: Number(event.duration_ms || pending.duration_ms || 0), thread: String(event.thread || pending.thread || '')
      }
    default:
      return pending
  }
}

/** Convert the finished turn into the message the backend persists (same shape as ``_detail``). */
export function pendingToMessage(pending: ChatPending, id = ''): ChatMessage {
  return {
    id, role: 'assistant', text: pending.text, time: new Date().toISOString(), agent: pending.agent, model: pending.model,
    error: pending.error || undefined, stopped: pending.state === 'interrupted', runtime: pending.runtime, fallback: pending.fallback,
    duration_ms: pending.duration_ms, usage: pending.usage, steps: pending.steps, timing: undefined
  }
}

/* ------------------------------------------------------------------ formatting ----------- */

export const fmtSeconds = (ms: number | undefined) => {
  if (!ms || ms <= 0) return ''
  return ms < 10000 ? (ms / 1000).toFixed(1) + 's' : Math.round(ms / 1000) + 's'
}

export const fmtTiming = (timing: ChatTiming | undefined) => {
  if (!timing) return ''
  return `启动 ${fmtSeconds(timing.startup_ms) || '—'} · 首字 ${fmtSeconds(timing.first_token_ms) || '—'} · 回合 ${fmtSeconds(timing.turn_ms) || '—'}`
}

export const fmtUsage = (usage: ChatUsage | undefined) => {
  if (!usage) return ''
  const parts: string[] = []
  if (usage.input_tokens) parts.push(`输入 ${usage.input_tokens.toLocaleString()}`)
  if (usage.output_tokens) parts.push(`输出 ${usage.output_tokens.toLocaleString()}`)
  return parts.join(' · ')
}

export const fmtTokens = (usage: ChatUsage | undefined) => {
  const total = usage?.total_tokens || ((usage?.input_tokens || 0) + (usage?.output_tokens || 0))
  return total ? total.toLocaleString() : ''
}

export const relativeTime = (iso: string | undefined) => {
  if (!iso) return ''
  const then = new Date(iso.includes('T') ? iso : iso + 'T00:00:00').getTime()
  if (!then) return ''
  const diff = Date.now() - then
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return Math.floor(diff / 60_000) + ' 分钟前'
  if (diff < 86_400_000) return Math.floor(diff / 3_600_000) + ' 小时前'
  if (diff < 7 * 86_400_000) return Math.floor(diff / 86_400_000) + ' 天前'
  return iso.slice(5, 10)
}

export const clock = (iso: string | undefined) => (iso ? iso.slice(11, 16) : '')

export const agentLabel = (provider: ChatProvider | undefined, id: string) => provider?.name || id || 'Agent'

export const modelLabel = (provider: ChatProvider | undefined, model: string) => {
  if (!model) return 'Auto'
  const hit = provider?.models.find(m => m.id === model)
  return hit ? hit.name : model
}

export interface ChatCommand { name: string; label: string; hint: string; insert: string }

export const CHAT_COMMANDS: ChatCommand[] = [
  { name: 'plan', label: '/plan', hint: '切换到 Plan 模式', insert: '' },
  { name: 'agent', label: '/agent', hint: '切换到 Agent 模式', insert: '' },
  { name: 'clear', label: '/clear', hint: '新建会话', insert: '' },
  { name: 'compact', label: '/compact', hint: '让智能体压缩上下文', insert: '/compact ' }
]

/** Slash command the user typed at the very start of the input (``/plan`` …). */
export const commandOf = (text: string): ChatCommand | undefined => {
  const m = /^\/(\w+)\s*$/.exec(text)
  return m ? CHAT_COMMANDS.find(c => c.name === m![1]) : undefined
}

/** ``@`` mention in progress: the text before the caret ends with ``@query``. */
export const mentionAt = (text: string, caret: number): { start: number; query: string } | null => {
  const before = text.slice(0, caret)
  const m = /(^|\s)@([^\s@]*)$/.exec(before)
  if (!m) return null
  return { start: caret - m[2]!.length, query: m[2]! }
}

export const providerOf = (providers: ChatProvider[], id: string) => providers.find(p => p.id === id)

/** Per-session draft key: a draft belongs to one conversation, never leaks into another. */
export const draftKey = (sessionId: string | undefined, freshKey: string) => sessionId || `new:${freshKey}`
