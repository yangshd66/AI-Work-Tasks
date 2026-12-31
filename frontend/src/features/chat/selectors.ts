/* Pure views over the chat store: the session tree, ordering, search, and the fold of streamed
 * events into the running turn. Everything here is deterministic and unit-tested. */

import type {
  ChatEvent, ChatMessage, ChatPending, ChatProject, ChatProvider, ChatSessionSummary, ChatStep, ChatTiming, ChatUsage
} from './types'
import type { ProjectProfile, ProjectTask } from '../projects/types'

export interface ChatTreeTask {
  /** Stable group id: the task key, or ``name:<task_name>`` for sessions that only carry a name. */
  id: string
  key: string
  name: string
  /** '' when the group is not a listed task (Bug / detached sessions that only share a name). */
  project: string
  deadline: string
  /** Sessions of this task, pinned first then most recent. */
  sessions: ChatSessionSummary[]
}
export interface ChatTreeView { tasks: ChatTreeTask[]; other: ChatSessionSummary[] }

export interface TaskChatTarget {
  kind: 'task'
  key: string
  name: string
  agent?: string
  workspace?: string
  thread?: string
  session?: string
}

/** Split the drawer options before decoding. An encoded '?' or ':' belongs to the task name. */
export function parseOpenKey(openKey: string): TaskChatTarget | { kind: 'bug'; id: string; name: string } | { kind: 'new' } | { kind: 'session'; id: string } {
  if (openKey.startsWith('task:')) {
    const [path, query] = openKey.split('?', 2)
    const [, taskKey, ...rest] = (path || '').split(':')
    const target: TaskChatTarget = { kind: 'task', key: decodeURIComponent(taskKey || ''), name: decodeURIComponent(rest.join(':')) }
    const options = new URLSearchParams(query)
    for (const key of ['agent', 'workspace', 'thread', 'session'] as const) {
      const value = options.get(key)
      if (value) target[key] = value
    }
    return target
  }
  if (openKey.startsWith('bug:')) {
    const [, id, ...rest] = openKey.split(':')
    return { kind: 'bug', id: decodeURIComponent(id || ''), name: decodeURIComponent(rest.join(':') || '') }
  }
  if (openKey === 'new') return { kind: 'new' }
  return { kind: 'session', id: openKey }
}

/** Normalise a title for the "does this just repeat the task name?" check. */
const norm = (s: string | undefined) => String(s || '').replace(/\s+/g, ' ').trim().toLowerCase()

/** The title shown in the sidebar for a session. Older sessions were auto-named after their task, which
 * made every row under a task read the same; in that case ``''`` is returned so the row shows the
 * summary / first user line instead (``sessionCaption``). A real summary always wins. */
export function sessionTitle(session: ChatSessionSummary, taskName = ''): string {
  const title = String(session.title || '').trim()
  if (!title) return ''
  if (taskName && norm(title) === norm(taskName)) return ''
  // Auto names like「登录页 · 会话 2」are still the task name with a counter.
  if (taskName && new RegExp('^' + norm(taskName).replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*([·:：-]\\s*(会话|对话|chat)\\s*\\d+)?$', 'i').test(norm(title))) return ''
  return title
}

/** Text the sidebar shows when the title is empty or repeats the task: the session's summary, else its
 * first user message, else a stable placeholder. Never the task name twice. */
export function sessionCaption(session: ChatSessionSummary, taskName = ''): string {
  return sessionTitle(session, taskName) || String(session.summary || '').trim() || String(session.first_message || '').trim() || '新会话'
}

/* Two levels only (Antumi-style): **task → session**. Products / sub projects are no longer shown in
 * the sidebar. A session is placed through its task binding (``task_key``); sessions that only carry a
 * ``task_name`` (Bug threads, detached tasks) group under that name so they stay together; sessions with
 * neither are listed flat at the bottom. Tasks without sessions are not listed. */
export function buildChatTree(
  sessions: ChatSessionSummary[],
  _profiles: ProjectProfile[],
  tasks: ProjectTask[],
  projects: ChatProject[],
  query = ''
): ChatTreeView {
  const q = query.trim().toLowerCase()
  const visible = q
    ? sessions.filter(s => [s.title, s.task_name, s.summary, s.first_message, s.workspace, s.cwd].some(v => String(v || '').toLowerCase().includes(q)))
    : sessions
  // Folder caption for task-less sessions whose working directory is a registered checkout.
  const repoOf = (cwd: string) => projects.find(p => p.nested && p.path && (cwd === p.path || cwd.startsWith(p.path + '/')))?.name
    || projects.find(p => p.path && (cwd === p.path || cwd.startsWith(p.path + '/')))?.name || ''
  const withRepo = (s: ChatSessionSummary): ChatSessionSummary => {
    const name = s.task_key ? '' : repoOf(String(s.cwd || ''))
    return name ? { ...s, _repo: name } : s
  }
  const taskById = new Map(tasks.filter(t => !t.archived).map(t => [t.key, t]))
  const groups = new Map<string, ChatTreeTask>()
  const other: ChatSessionSummary[] = []
  for (const raw of visible) {
    const s = withRepo(raw)
    const key = String(s.task_key || '')
    const nameOnly = !key ? String(s.task_name || '').trim() : ''
    if (!key && !nameOnly) { other.push(s); continue }
    const id = key || `name:${nameOnly}`
    let entry = groups.get(id)
    if (!entry) {
      const task = key ? taskById.get(key) : undefined
      entry = { id, key, name: String(task?.name || s.task_name || key || nameOnly), project: String(task?.project || ''),
        deadline: String(task?.deadline || ''), sessions: [] }
      groups.set(id, entry)
    }
    entry.sessions.push(s)
  }
  const list = [...groups.values()]
  for (const t of list) t.sessions.sort(byRecent)
  const hasPin = (t: ChatTreeTask) => t.sessions.some(s => s.pinned)
  list.sort((a, b) => {
    if (hasPin(a) !== hasPin(b)) return hasPin(a) ? -1 : 1
    return stamp(b).localeCompare(stamp(a)) || a.name.localeCompare(b.name, 'zh')
  })
  return { tasks: list, other: other.sort(byRecent) }
}

const stamp = (t: ChatTreeTask) => t.sessions.map(s => String(s.updated || '')).sort().pop() || ''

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
  { name: 'archify', label: '/archify', hint: '空格后描述要画的图', insert: '/archify ' },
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
