/** Chat contracts as the local shell's ``/api/workspace`` payload carries them. The backend
 *  (``workspace_chat.py``) owns the shapes; only the fields the page renders are typed. */

export type ChatRole = 'user' | 'assistant' | 'system'

export interface ChatImage { file: string; name?: string }

/** One tool call the agent made inside a turn, folded under the reply by default. */
export interface ChatStep {
  id?: string
  kind?: string
  title: string
  status?: 'running' | 'done' | 'error' | string
  output?: string
  /** Wall-clock duration of the step in ms, when the runtime reported it. */
  duration_ms?: number
  started?: number
}

/** Timing of one resident app-server turn: process + thread startup, first token, whole turn. */
export interface ChatTiming {
  startup_ms?: number
  first_token_ms?: number
  turn_ms?: number
}

export interface ChatUsage {
  input_tokens?: number
  output_tokens?: number
  cached_input_tokens?: number
  reasoning_output_tokens?: number
  total_tokens?: number
}

export interface ChatMessage {
  id: string
  role: ChatRole
  text: string
  time?: string
  images?: ChatImage[]
  agent?: string
  model?: string
  error?: string
  stopped?: boolean
  /** How the reply was produced: ``app-server`` (resident) or ``cli`` (one-shot fallback). */
  runtime?: string
  fallback?: string
  duration_ms?: number
  timing?: ChatTiming
  usage?: ChatUsage
  steps?: ChatStep[]
  /** Set on the placeholder the backend appends for a failed-but-retried send. */
  system?: string
}

/** The running turn, streamed to the page through SSE (``pending`` on a summary/detail view). */
export interface ChatPending {
  id: string
  state: string
  text: string
  error: string
  started: string
  agent: string
  model: string
  usage?: ChatUsage
  duration_ms?: number
  phase?: string
  phase_hint?: string
  runtime?: string
  fallback?: string
  steps?: ChatStep[]
  thread?: string
}

export interface ChatSessionSummary {
  id: string
  title: string
  /** Short summary of the conversation (preferred over a task-named ``title`` in the sidebar). */
  summary?: string
  /** First user message, the fallback caption when there is no summary. */
  first_message?: string
  agent: string
  agent_name?: string
  model: string
  account?: string
  cwd?: string
  workspace?: string
  task_key?: string
  task_name?: string
  mode?: 'agent' | 'plan' | string
  thread?: string
  created?: string
  updated?: string
  pinned?: boolean
  count?: number
  status?: 'running' | 'idle' | string
  branch?: string
  pending?: ChatPending | null
  /** Caption for sessions under a nested checkout (not a registered product). */
  _repo?: string
}

export interface ChatSessionDetail extends ChatSessionSummary {
  messages: ChatMessage[]
}

export interface ChatBrief { count: number; running: number; recent?: ChatSessionSummary[] }

export interface ChatModel {
  id: string
  name: string
  note?: string
  account?: string
}

export interface ChatProviderAccount {
  id: string
  label: string
  email?: string
  plan?: string
  model?: string
  active?: boolean
}

export interface ChatProvider {
  id: string
  name: string
  icon?: string
  usable: boolean
  state?: string
  reason?: string
  models: ChatModel[]
  accounts?: ChatProviderAccount[]
}

/** A git checkout the user works in (from the registered roots). */
export interface ChatProject {
  id: string
  name: string
  path: string
  root?: string
  parent?: string
  branch?: string
  nested?: boolean
}

export interface ChatState {
  sessions: ChatSessionSummary[]
  providers: ChatProvider[]
  brief: ChatBrief
  projects?: ChatProject[]
  error?: string
}

export interface ChatSendBody {
  id?: string
  resume_thread?: string
  text: string
  agent: string
  model?: string
  account?: string
  cwd?: string
  mode?: string
  task_key?: string
  task_name?: string
  images?: { data: string; name: string }[]
}

export interface ChatSendResult {
  session: ChatSessionDetail
  brief: ChatBrief
}

export interface ChatPollResult {
  id: string
  pending?: ChatPending | null
  session?: ChatSessionDetail
  brief?: ChatBrief
}

/** One streamed event of a running turn. ``kind`` is the SSE ``event:`` name. */
export type ChatEventKind = 'queued' | 'phase' | 'fallback' | 'delta' | 'step' | 'error' | 'done'

export interface ChatEvent {
  kind: ChatEventKind | string
  at?: number
  cursor?: number
  text?: string
  steps?: ChatStep[]
  usage?: ChatUsage
  state?: string
  error?: string
  duration_ms?: number
  timing?: ChatTiming
  [key: string]: unknown
}

export interface ChatEventsResult {
  id: string
  events: ChatEvent[]
  cursor: number
  pending?: ChatPending | null
}

export interface ChatFileItem { path: string; dir: boolean }

export interface ChatFilesResult { cwd: string; items: ChatFileItem[] }

export interface ChatDraft {
  resume_thread?: string
  text: string
  agent: string
  model: string
  account: string
  cwd: string
  mode: string
  task_key: string
  task_name: string
  images: ChatImageDraft[]
}

export interface ChatImageDraft { name: string; data: string; preview: string }
