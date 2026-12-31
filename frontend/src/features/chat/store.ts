import { computed, reactive, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { chatApi, openChatStream, type StreamReader } from './api'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { applyEvent, buildChatTree, emptyPending, parseOpenKey, providerOf, type ChatTreeView, type TaskChatTarget } from './selectors'
import type {
  ChatBrief, ChatDraft, ChatEvent, ChatPending, ChatProvider, ChatSessionDetail, ChatSessionSummary, ChatState
} from './types'
import type { ProjectProfile, ProjectTask } from '../projects/types'

export interface ChatRuntime {
  transport: WorkspaceTransport
  /** Same-origin base for the SSE feed and image URLs. */
  stream: { token: string; url: (path: string) => string }
  /** Shell navigation for「回到任务」and the settings link. */
  openTask: (key: string) => Promise<void>
  openSettings: (section: string) => void
  /** The legacy「会话设置」dialog (workspace / task binding); resolves with the chosen cwd or ``''``. */
  openContext: (current: { cwd: string; task_key: string; task_name: string }) => Promise<{ cwd: string; task_key: string; task_name: string } | null>
  notify: (message: string, error?: boolean) => void
}

/* Layout memory is local to this machine (like the shell's sidebar state); it never leaves the
 * browser and is keyed under the existing AI-Work namespace. */
const LAYOUT_KEY = 'aiw.chat.layout.v1'
interface Layout { width: number; collapsed: boolean; folded: string[] }

export const useChatStore = defineStore('chat', () => {
  // ---- snapshot ------------------------------------------------------------------------
  const state = shallowRef<ChatState>({ sessions: [], providers: [], brief: { count: 0, running: 0 } })
  const profiles = shallowRef<ProjectProfile[]>([])
  const tasks = shallowRef<ProjectTask[]>([])
  const loading = ref(false)
  const error = ref('')
  const runtime = shallowRef<ChatRuntime | null>(null)

  // ---- current conversation --------------------------------------------------------------
  /** ``null`` = the welcome page; ``{ id: '' }`` = a new conversation being composed. */
  const current = shallowRef<ChatSessionDetail | null>(null)
  const composing = ref(false)
  const freshKey = ref('')           // identifies the「new」conversation while it has no id yet
  const opening = ref('')
  const reopenTick = ref(0)          // bumped when the open conversation is clicked again → scroll to latest
  const pending = ref<ChatPending | null>(null)
  const sending = ref(false)
  const stopping = ref(false)
  /** Per-session event cursors so switching away and back (or reconnecting) resumes, not restarts. */
  const cursors = reactive<Record<string, number>>({})
  /** Jobs that finished while we were on another conversation: their ``done`` is applied on return. */
  const finishedElsewhere = reactive<Record<string, ChatEvent>>({})
  const notifiedErrors = reactive<Record<string, string>>({})

  // ---- sidebar ---------------------------------------------------------------------------
  const query = ref('')
  const collapsed = ref(false)
  const width = ref(296)
  const folded = ref<Set<string>>(new Set())
  const layoutReady = ref(false)
  const runningIds = reactive<Record<string, boolean>>({})

  // ---- composer ----------------------------------------------------------------------------
  const drafts = reactive<Record<string, ChatDraft>>({})
  const freshDraft = reactive<ChatDraft>(blankDraft())
  let explicitAgent = false
  let explicitWorkspace = false
  const popover = ref<'' | 'agent' | 'model' | 'account' | 'files' | 'commands'>( '' )
  const files = shallowRef<{ cwd: string; items: { path: string; dir: boolean }[] } | null>(null)
  const filesQuery = ref('')
  const mention = ref<{ start: number; query: string } | null>(null)
  const caret = ref(0)
  const scrollHint = ref(false)    //「回到底部」button
  const streamState = ref<'idle' | 'streaming' | 'polling' | 'reconnecting' | 'offline'>('idle')

  // ---- internals ---------------------------------------------------------------------------
  let reader: StreamReader | null = null
  let pollTimer: ReturnType<typeof setTimeout> | null = null
  let failures = 0
  let frame = 0
  let queued: ChatEvent[] = []
  let applyQueued = false

  function blankDraft(): ChatDraft {
    return { text: '', agent: '', model: '', account: '', cwd: '', mode: 'agent', task_key: '', task_name: '', images: [] }
  }

  function configure(rt: ChatRuntime) {
    runtime.value = rt
    try {
      const raw = localStorage.getItem(LAYOUT_KEY)
      if (raw) {
        const saved = JSON.parse(raw) as Partial<Layout>
        if (saved.width) width.value = Math.min(480, Math.max(200, saved.width))
        if (typeof saved.collapsed === 'boolean') collapsed.value = saved.collapsed
        if (Array.isArray(saved.folded)) folded.value = new Set(saved.folded)
      }
    } catch { /* storage may be unavailable; defaults apply */ }
    layoutReady.value = true
  }

  function persistLayout() {
    const layout: Layout = { width: width.value, collapsed: collapsed.value, folded: [...folded.value] }
    try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout)) } catch { /* ignore */ }
  }

  async function load(openId = '') {
    loading.value = true
    error.value = ''
    try {
      const rt = must()
      const next = await chatApi.state(rt.transport)
      state.value = next
      if (openId) { await show(openId); return }
      if (!current.value && !composing.value) {
        const first = [...next.sessions].sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')))[0]
        if (first) await open(first.id); else startNew()
      } else {
        ensureDraftAgent()
      }
    } catch (e) {
      error.value = (e as Error).message || '会话读取失败。'
    } finally { loading.value = false }
  }

  /** The composer may be opened before the first ``state`` arrives (or while a login page is
   * shown); once providers are known, a fresh draft without an agent takes the first usable one. */
  function ensureDraftAgent() {
    if (!composing.value || explicitAgent) return
    const known = state.value.providers.some(p => p.id === freshDraft.agent)
    if (known && providerOf(state.value.providers, freshDraft.agent)?.usable) return
    const usable = state.value.providers.find(p => p.usable)
    if (usable || !known) setAgent(usable?.id || state.value.providers[0]?.id || '')
  }

  function must(): ChatRuntime {
    if (!runtime.value) throw new Error('会话模块尚未接入运行环境。')
    return runtime.value
  }

  // ---- session list ----------------------------------------------------------------------

  /** Refresh the session list and providers (after login / provider change); the open conversation
   *  and its stream are left alone. */
  async function reload() {
    const rt = must()
    try {
      const next = await chatApi.state(rt.transport)
      state.value = next
      syncRunning()
      ensureDraftAgent()
      if (current.value && !pending.value && current.value.status !== 'running') void refreshSummary(current.value.id)
    } catch (e) {
      rt.notify((e as Error).message || '会话列表刷新失败。', true)
    }
  }

  function patchSummary(detail: ChatSessionDetail) {
    const { messages, ...summary } = detail
    void messages
    state.value = {
      ...state.value,
      sessions: state.value.sessions.some(s => s.id === summary.id)
        ? state.value.sessions.map(s => (s.id === summary.id ? { ...s, ...summary, pending: detail.pending ?? null } : s))
        : [summary, ...state.value.sessions]
    }
  }

  function syncRunning() {
    const map: Record<string, boolean> = {}
    for (const s of state.value.sessions) if (s.status === 'running') map[s.id] = true
    for (const id of Object.keys(runningIds)) if (!map[id]) delete runningIds[id]
    for (const id of Object.keys(map)) runningIds[id] = true
  }

  // ---- opening ----------------------------------------------------------------------------

  async function show(key: string) {
    try {
      const target = parseOpenKey(key)
      if (target.kind === 'new') return startNew()
      if (target.kind === 'bug') return newForBug(target.id, target.name)
      if (target.kind === 'session') return await open(target.id)
      if (target.thread || target.session) {
        if (!target.key || !target.agent || !target.thread || !['cursor', 'claude', 'codebuddy', 'dsh'].includes(target.agent)) {
          throw new Error('该智能体暂不支持在工作台恢复此会话，请检查任务绑定。')
        }
        const id = target.session || state.value.sessions.find(s =>
          s.agent === target.agent && s.thread === target.thread && (!s.task_key || s.task_key === target.key))?.id
        if (id) return await open(id, target)
      }
      newForTask(target.key, target.name, target)
    } catch (e) {
      must().notify((e as Error).message || '会话打开失败。', true)
    }
  }

  async function open(id: string, bound?: TaskChatTarget) {
    if (!id) { startNew(); return }
    if (!bound && current.value?.id === id && !opening.value) { reopenTick.value++; return }
    const rt = must()
    opening.value = id
    detach()
    composing.value = false
    try {
      const detail = await chatApi.open(rt.transport, id)
      if (opening.value !== id) return
      if (bound) {
        if (detail.agent !== bound.agent || detail.thread !== bound.thread ||
            (detail.task_key && detail.task_key !== bound.key) ||
            (bound.workspace && detail.cwd && detail.cwd !== bound.workspace)) {
          throw new Error('会话绑定已变化，请从任务重新进入。')
        }
        // A previous, unsent choice in the picker must not redirect a bound continuation.
        drafts[id] = { ...(drafts[id] || blankDraft()), agent: detail.agent, model: detail.model || '', resume_thread: bound.thread,
          account: detail.account || '', mode: detail.mode || 'agent', cwd: detail.cwd || bound.workspace || '',
          task_key: bound.key, task_name: bound.name }
      }
      adopt(detail)
    } catch (e) {
      if (opening.value !== id) return
      current.value = null
      rt.notify((e as Error).message || '会话打开失败。', true)
    } finally { if (opening.value === id) opening.value = '' }
  }

  function adopt(detail: ChatSessionDetail) {
    current.value = detail
    freshKey.value = ''
    const key = detail.id
    if (!drafts[key]) {
      drafts[key] = { ...blankDraft(), agent: detail.agent, model: detail.model || '', account: detail.account || '',
        cwd: detail.cwd || '', mode: detail.mode || 'agent', task_key: detail.task_key || '', task_name: detail.task_name || '' }
    }
    pending.value = detail.pending || null
    // A job that finished elsewhere: apply its final event now instead of trusting a stale summary.
    const late = finishedElsewhere[key]
    if (late) { applyDone(late); delete finishedElsewhere[key] }
    if (detail.status === 'running' || pending.value) attach()
    else detach()
    patchSummary(detail)
    syncRunning()
  }

  function startNew(key = '') {
    detach()
    opening.value = ''
    current.value = null
    pending.value = null
    composing.value = true
    freshKey.value = key || `new-${Date.now()}`
    // A fresh conversation starts unbound; agent/model/cwd defaults are kept, task binding is not.
    freshDraft.task_key = ''
    freshDraft.task_name = ''
    delete freshDraft.resume_thread
    explicitAgent = explicitWorkspace = false
    ensureDraftAgent()
    if (!freshDraft.cwd) freshDraft.cwd = state.value.projects?.[0]?.path || ''
  }

  /** New conversation for a task (legacy shell resolved the task → cwd binding). The task group is
   *  expanded so the new draft is visible right under the row that spawned it. */
  function newForTask(key: string, name: string, target?: TaskChatTarget) {
    startNew()
    freshDraft.task_key = key
    freshDraft.task_name = name
    if (target?.agent) {
      explicitAgent = true
      setAgent(target.agent)
      if (target.thread) {
        freshDraft.resume_thread = target.thread
        freshDraft.model = freshDraft.account = ''
      }
      freshDraft.cwd = target.workspace || ''
      explicitWorkspace = !!target.workspace
    }
    bindTaskContext(name)
    folded.value = new Set([...folded.value].filter(id => id !== 't:' + key))
  }

  /** Put prepared text into the composer of the open draft (never sends it). Used by「开始 AI 开发」:
   *  the context is shown first so the user can trim it; sending stays a separate click. */
  function prefill(text: string) {
    const target = activeDraft()
    if (!target) return
    const value = String(text || '').trim()
    if (!value) return
    // Avoid pasting the same context twice when the button is clicked again.
    if (target.text && target.text.includes(value.slice(0, 200))) return
    target.text = target.text ? target.text.replace(/\s+$/, '') + '\n\n' + value : value
  }

  /** New conversation for a Bug that is not bound to a task yet: no task binding, the Bug is only
   * named in the draft title so the user (and the AI) knows what the thread is about. */
  function newForBug(id: string, name: string) {
    startNew()
    freshDraft.task_key = ''
    freshDraft.task_name = name ? `Bug #${id} ${name}` : `Bug #${id}`
  }

  /** Fill ``task_name`` / ``cwd`` of the task-bound draft from the latest product tree + task list. The
   * shell may hand the ``task:`` key over before ``setContext`` has delivered the lists, so this also
   * runs again from ``setContext``. */
  function bindTaskContext(fallbackName = '') {
    const key = freshDraft.task_key
    if (!key) return
    const task = tasks.value.find(t => t.key === key)
    if (!freshDraft.task_name) freshDraft.task_name = fallbackName || String(task?.name || key)
    // The server already resolved the checkout the task works in (side + repo_index into the product →
    // sub project chain, or the task's own override). Never prefer the product's flat checkout: on a
    // product with several frontend repositories that would silently open the wrong one.
    const cwd = String(task?.local_path || '')
    if (cwd && !explicitWorkspace) freshDraft.cwd = cwd
  }

  // ---- streaming ---------------------------------------------------------------------------

  function attach() {
    const id = current.value?.id
    if (!id || reader || pollTimer) return
    const rt = must()
    const from = cursors[id] || 0
    failures = 0
    streamState.value = 'streaming'
    reader = openChatStream(rt.stream, id, from, {
      onEvent: (event, cursor) => {
        if (current.value?.id !== id) { reader?.cancel(); reader = null; return false }
        cursors[id] = cursor
        enqueue(event.kind, event.data)
        return undefined
      },
      onEnd: () => {
        reader = null
        // Feed closed: the turn either finished (``done`` delivered) or the server timed out an idle
        // feed. Reconcile from the persisted truth either way.
        void settle(id)
      },
      onError: (_e, retry) => {
        reader = null
        failures += 1
        if (current.value?.id !== id) return
        if (failures <= 2) { streamState.value = 'reconnecting'; retry(); return }
        fallbackPoll(id)
      }
    })
  }

  /** Apply streamed events once per animation frame so a fast stream does not re-render per token. */
  function enqueue(kind: string, data: Record<string, unknown>) {
    queued.push({ kind, ...data } as ChatEvent)
    if (applyQueued) return
    applyQueued = true
    frame = requestAnimationFrame(() => {
      frame = 0
      applyQueued = false
      const batch = queued
      queued = []
      const base = pending.value || emptyPending(current.value?.agent, current.value?.model)
      let next = base
      let done: ChatEvent | null = null
      for (const ev of batch) {
        if (ev.kind === 'done') done = ev
        next = applyEvent(next, ev)
      }
      if (current.value) pending.value = next
      if (done) applyDone(done)
    })
  }

  function applyDone(event: ChatEvent) {
    const id = current.value?.id
    if (!id) return
    const finished = pending.value
    detach()
    void settle(id, finished ? undefined : event)
    if (finished) {
      // Optimistic: the final message is exactly what we streamed. ``settle`` then replaces it with
      // the persisted row (which carries timing/steps the stream may not have).
      const msg = { id: '', role: 'assistant' as const, text: finished.text, agent: finished.agent, model: finished.model,
        error: finished.error || undefined, stopped: finished.state === 'interrupted', runtime: finished.runtime, fallback: finished.fallback,
        duration_ms: finished.duration_ms, usage: finished.usage, steps: finished.steps }
      if (current.value && !current.value.messages.some(m => m.id && m.text === msg.text && m.role === 'assistant' && m.time === undefined)) {
        current.value = { ...current.value, messages: [...current.value.messages.filter(m => m.id), msg], pending: null, status: 'idle' }
      }
      pending.value = null
      notifyError(current.value, id)
    }
  }

  async function settle(id: string, event?: ChatEvent) {
    const rt = must()
    try {
      const detail = await chatApi.open(rt.transport, id)
      if (current.value?.id !== id) { if (detail.status !== 'running') finishedElsewhere[id] = event || { kind: 'done' }; return }
      const wasRunning = !!pending.value || current.value.status === 'running'
      current.value = { ...detail, pending: detail.status === 'running' ? (pending.value || detail.pending || null) : null }
      if (detail.status === 'running') { if (!reader && !pollTimer) attach(); return }
      pending.value = null
      patchSummary(detail)
      syncRunning()
      if (wasRunning) notifyError(current.value, id)
    } catch (e) {
      rt.notify((e as Error).message || '会话状态读取失败。', true)
    }
  }

  function notifyError(detail: ChatSessionDetail | null, id: string) {
    const last = detail?.messages[detail.messages.length - 1]
    if (last?.error && notifiedErrors[`${id}|${last.id}`] !== last.error) {
      notifiedErrors[`${id}|${last.id}`] = last.error
      must().notify(last.error, true)
    }
  }

  function fallbackPoll(id: string) {
    streamState.value = 'polling'
    const rt = must()
    const tick = async () => {
      if (current.value?.id !== id) return
      try {
        const result = await chatApi.events(rt.transport, id, cursors[id] || 0)
        if (current.value?.id !== id) return
        for (const ev of result.events) { cursors[id] = result.cursor; enqueue(ev.kind, ev as unknown as Record<string, unknown>) }
        failures = 0
        if (result.events.some(e => e.kind === 'done') || !result.pending) { await settle(id); return }
        schedule(400)
      } catch (e) {
        failures += 1
        if (failures === 1) rt.notify('会话连接暂时中断，正在自动重试。', true)
        if (failures >= 6) { streamState.value = 'offline'; rt.notify((e as Error).message || '会话连接中断。', true); return }
        schedule(Math.min(5000, 400 * 2 ** Math.min(failures, 4)))
      }
    }
    const schedule = (delay: number) => { pollTimer = setTimeout(() => void tick(), delay) }
    void tick()
  }

  function detach() {
    if (reader) { reader.cancel(); reader = null }
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
    if (frame) { cancelAnimationFrame(frame); frame = 0; applyQueued = false }
    queued = []
    streamState.value = 'idle'
  }

  // ---- actions -----------------------------------------------------------------------------

  async function send(text: string, images: { data: string; name: string }[] = []) {
    const rt = must()
    const draft = activeDraft()
    if (!draft.agent) throw new Error('请先选择一个智能体。')
    if (!text.trim() && !images.length) throw new Error('请输入消息内容。')
    if (current.value && (pending.value || current.value.status === 'running')) throw new Error('当前会话正在回复中，请等待结束或先停止。')
    const body = { id: current.value?.id, text, agent: draft.agent, model: draft.model || '', account: draft.account || '', cwd: draft.cwd || '',
      resume_thread: draft.resume_thread,
      mode: draft.mode || 'agent', task_key: draft.task_key || '', task_name: draft.task_name || '', images: images.length ? images : undefined }
    sending.value = true
    detach()
    try {
      const result = await chatApi.send(rt.transport, body)
      state.value = { ...state.value, brief: result.brief || state.value.brief }
      const detail = result.session
      const optimistic = emptyPending(detail.agent, detail.model)
      optimistic.id = detail.pending?.id || ''
      current.value = { ...detail, pending: optimistic, status: 'running' }
      pending.value = optimistic
      composing.value = false
      freshKey.value = ''
      cursors[detail.id] = 0
      const key = detail.id
      if (!drafts[key]) drafts[key] = { ...blankDraft(), agent: detail.agent, model: detail.model || '', account: detail.account || '', cwd: detail.cwd || '', mode: detail.mode || 'agent', task_key: detail.task_key || '', task_name: detail.task_name || '' }
      draft.text = ''
      draft.images = []
      delete draft.resume_thread
      patchSummary({ ...detail, pending: optimistic })
      syncRunning()
      attach()
    } finally { sending.value = false }
  }

  async function stop() {
    const id = current.value?.id
    if (!id) return
    const rt = must()
    stopping.value = true
    try {
      const result = await chatApi.stop(rt.transport, id)
      if (current.value?.id !== id) return
      if (result.session.status === 'running' && result.session.pending) { pending.value = result.session.pending; attach(); return }
      await settle(id)
    } catch (e) {
      attach()
      throw e
    } finally { stopping.value = false }
  }

  async function regenerate(messageId: string) {
    const id = current.value?.id
    if (!id) throw new Error('请先打开一个会话。')
    if (pending.value || current.value?.status === 'running') throw new Error('当前会话正在回复中，请先停止。')
    const rt = must()
    detach()
    const result = await chatApi.regenerate(rt.transport, id, messageId)
    const detail = result.session
    const optimistic = emptyPending(detail.agent, detail.model)
    current.value = { ...detail, pending: optimistic, status: 'running' }
    pending.value = optimistic
    cursors[id] = 0
    patchSummary({ ...detail, pending: optimistic })
    syncRunning()
    attach()
  }

  async function rename(id: string, title: string) {
    const rt = must()
    await chatApi.rename(rt.transport, id, title)
    await refreshSummary(id)
  }

  async function togglePin(id: string) {
    const rt = must()
    const target = state.value.sessions.find(s => s.id === id)
    await chatApi.pin(rt.transport, id, !target?.pinned)
    await refreshSummary(id)
  }

  async function remove(id: string) {
    const rt = must()
    await chatApi.remove(rt.transport, id)
    state.value = { ...state.value, sessions: state.value.sessions.filter(s => s.id !== id) }
    if (current.value?.id === id) { detach(); current.value = null; pending.value = null; composing.value = false; startNew() }
    delete drafts[id]
    delete cursors[id]
  }

  async function refreshSummary(id: string) {
    const rt = must()
    try {
      const detail = await chatApi.open(rt.transport, id)
      if (current.value?.id === id) { const keep = pending.value; current.value = { ...detail, pending: detail.status === 'running' ? keep || detail.pending : null } }
      else patchSummary(detail)
    } catch { /* removed meanwhile */ }
  }

  // ---- drafts --------------------------------------------------------------------------------

  function activeDraft(): ChatDraft {
    const key = current.value?.id
    if (key && drafts[key]) return drafts[key]!
    return freshDraft
  }

  function draftFor(id?: string): ChatDraft {
    if (id && drafts[id]) return drafts[id]!
    return freshDraft
  }

  function setMode(mode: string) {
    const d = activeDraft()
    d.mode = mode === 'plan' ? 'plan' : 'agent'
  }

  function setAgent(id: string) {
    const d = activeDraft()
    if (d.agent !== id) {
      d.model = d.account = ''
      delete d.resume_thread
    }
    d.agent = id
    const provider = providerOf(state.value.providers, id)
    if (provider && !provider.models.some(m => m.id === d.model)) d.model = ''
    if (id !== 'custom') d.account = ''
    else if (provider?.accounts?.length && !d.account) d.account = provider.models[0]?.account || provider.accounts[0]?.id || ''
  }

  function setModel(model: string, account?: string) {
    const d = activeDraft()
    d.model = model
    if (account !== undefined) d.account = account
  }

  function setWorkspace(cwd: string, taskKey = '', taskName = '') {
    const d = activeDraft()
    if (d === freshDraft) explicitWorkspace = !!cwd
    d.cwd = cwd
    d.task_key = taskKey
    d.task_name = taskName
  }

  // ---- files (@ mention) ----------------------------------------------------------------------

  async function loadFiles(cwd: string) {
    const rt = must()
    try { files.value = await chatApi.files(rt.transport, cwd) } catch { files.value = null }
  }

  // ---- layout -----------------------------------------------------------------------------------

  function toggleFold(id: string) {
    const next = new Set(folded.value)
    if (next.has(id)) next.delete(id); else next.add(id)
    folded.value = next
    persistLayout()
  }

  function setCollapsed(value: boolean) { collapsed.value = value; persistLayout() }
  function setWidth(value: number) { width.value = Math.min(480, Math.max(200, value)); persistLayout() }

  // ---- derived -----------------------------------------------------------------------------------

  const providers = computed(() => state.value.providers)
  const brief = computed<ChatBrief>(() => state.value.brief)
  const runningCount = computed(() => Object.keys(runningIds).length)
  const tree = computed<ChatTreeView>(() => buildChatTree(state.value.sessions, profiles.value, tasks.value, state.value.projects || [], query.value))
  const active = computed(() => current.value)
  const draft = computed<ChatDraft>(() => (current.value?.id && drafts[current.value.id]) || freshDraft)
  const provider = computed(() => providerOf(providers.value, draft.value.agent))

  return {
    state, profiles, tasks, loading, error, runtime, current, composing, freshKey, opening, reopenTick, pending, sending, stopping,
    query, collapsed, width, folded, layoutReady, runningIds, drafts, freshDraft, popover, files, filesQuery, mention, caret, scrollHint, streamState,
    providers, brief, runningCount, tree, active, provider, draft,
    configure, load, show, reload, open, startNew, newForTask, newForBug, prefill, send, stop, regenerate, rename, togglePin, remove, refreshSummary,
    activeDraft, draftFor, setMode, setAgent, setModel, setWorkspace, loadFiles, toggleFold, setCollapsed, setWidth, syncRunning,
    setContext: (p: ProjectProfile[], t: ProjectTask[]) => {
      profiles.value = p
      tasks.value = t
      // A task-bound draft created before the lists arrived gets its working directory now.
      if (composing.value && freshDraft.task_key) bindTaskContext()
    }
  }
})
