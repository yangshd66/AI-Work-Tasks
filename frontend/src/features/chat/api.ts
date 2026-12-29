import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type {
  ChatEventsResult, ChatFilesResult, ChatPollResult, ChatSendBody, ChatSendResult, ChatSessionDetail, ChatState
} from './types'

function obj(value: unknown, label: string): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(`${label}数据格式无效。`)
  return value as Record<string, unknown>
}

/* Decoders are deliberately shallow: the backend owns the shapes and the page is its only client.
 * What they guard against is a stale proxy or a half-written response replacing a good snapshot. */
const decodeState = (value: unknown): ChatState => {
  const data = obj(value, '会话')
  if (!Array.isArray(data.sessions) || !Array.isArray(data.providers)) throw new Error('会话数据格式无效。')
  return data as unknown as ChatState
}
const decodeSend = (value: unknown): ChatSendResult => {
  const data = obj(value, '发送')
  obj(data.session, '发送')
  return data as unknown as ChatSendResult
}
const decodePoll = (value: unknown): ChatPollResult => {
  const data = obj(value, '会话')
  if (data.pending !== undefined && data.pending !== null) obj(data.pending, '会话')
  return data as unknown as ChatPollResult
}
const decodeEvents = (value: unknown): ChatEventsResult => {
  const data = obj(value, '事件')
  if (!Array.isArray(data.events) || typeof data.cursor !== 'number') throw new Error('事件流数据格式无效。')
  return data as unknown as ChatEventsResult
}
const decodeFiles = (value: unknown): ChatFilesResult => {
  const data = obj(value, '文件')
  if (!Array.isArray(data.items)) throw new Error('文件列表格式无效。')
  return data as unknown as ChatFilesResult
}

export const chatApi = {
  state: (t: WorkspaceTransport) => workspaceRequest(t, 'chat-state', {}, decodeState),
  open: (t: WorkspaceTransport, id: string) =>
    workspaceRequest(t, 'chat-open', { id }, v => obj(obj(v, '会话').session, '会话') as unknown as ChatSessionDetail),
  send: (t: WorkspaceTransport, body: ChatSendBody) => workspaceRequest(t, 'chat-send', { ...body }, decodeSend),
  poll: (t: WorkspaceTransport, id: string) => workspaceRequest(t, 'chat-poll', { id }, decodePoll),
  events: (t: WorkspaceTransport, id: string, cursor: number) =>
    workspaceRequest(t, 'chat-events', { id, cursor }, decodeEvents),
  stop: (t: WorkspaceTransport, id: string) => workspaceRequest(t, 'chat-stop', { id }, decodeSend),
  rename: (t: WorkspaceTransport, id: string, title: string) => workspaceRequest(t, 'chat-rename', { id, title }, v => obj(v, '会话')),
  remove: (t: WorkspaceTransport, id: string) => workspaceRequest(t, 'chat-delete', { id }, v => obj(v, '会话')),
  pin: (t: WorkspaceTransport, id: string, pinned: boolean) => workspaceRequest(t, 'chat-pin', { id, pinned }, v => obj(v, '会话')),
  regenerate: (t: WorkspaceTransport, id: string, message: string) =>
    workspaceRequest(t, 'chat-regenerate', { id, message }, decodeSend),
  files: (t: WorkspaceTransport, cwd: string) => workspaceRequest(t, 'chat-files', { cwd }, decodeFiles)
}

/* ------------------------------------------------------------------------------------------------
 * Streaming transport
 *
 * Primary: ``fetch`` on the SSE endpoint with a local token (same origin, same CSP as every other
 * request; ``EventSource`` cannot send the token as a header and would leak it into the referrer).
 * Fallback: the ``chat-events`` action, polled with the same cursor protocol.
 * ---------------------------------------------------------------------------------------------- */

export interface StreamHandlers {
  /** Called for every event in order. Return ``false`` to ask the reader to stop. */
  onEvent: (event: { kind: string; data: Record<string, unknown> }, cursor: number) => boolean | void
  /** The server closed the feed normally (turn finished). */
  onEnd?: () => void
  /** Transport failed; ``retry`` reconnects from the last delivered cursor. */
  onError?: (error: unknown, retry: () => void) => void
}

export interface StreamReader { cancel: () => void }

export function openChatStream(base: { token: string; url: (path: string) => string }, id: string, cursor: number, handlers: StreamHandlers): StreamReader {
  const controller = new AbortController()
  let cancelled = false
  let lastCursor = cursor
  const retry = () => { if (!cancelled) void read(lastCursor) }

  async function read(from: number) {
    try {
      const response = await fetch(base.url(`/api/workspace/chat-events?token=${encodeURIComponent(base.token)}&id=${encodeURIComponent(id)}&cursor=${from}`), {
        signal: controller.signal, cache: 'no-store', headers: { Accept: 'text/event-stream' }
      })
      if (!response.ok) throw new Error(`事件流连接失败（HTTP ${response.status}）。`)
      if (!response.body) throw new Error('浏览器不支持流式读取。')
      lastCursor = from
      for await (const frame of parseSSE(response.body)) {
        if (cancelled) return
        if (frame.cursor !== undefined) lastCursor = frame.cursor
        if (frame.kind === 'end') { handlers.onEnd?.(); return }
        if (handlers.onEvent({ kind: frame.kind, data: frame.data }, lastCursor) === false) { cancelled = true; controller.abort(); return }
        // ``done`` closes the turn: the server ends the feed right after it.
        if (frame.kind === 'done') { handlers.onEnd?.(); return }
      }
      // Server closed without ``done``/``end`` (idle timeout): keep following from the cursor.
      handlers.onEnd?.()
    } catch (error) {
      if (cancelled || (error as { name?: string })?.name === 'AbortError') return
      handlers.onError?.(error, retry)
    }
  }

  void read(cursor)
  return { cancel: () => { cancelled = true; controller.abort() } }
}

export interface SSEFrame { kind: string; data: Record<string, unknown>; cursor?: number }

/** Minimal SSE parser over a fetch ``Body``: handles multi-line ``data:``, comments and CRLF. */
export async function* parseSSE(body: ReadableStream<Uint8Array>): AsyncGenerator<SSEFrame> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let event = 'message'
  let data: string[] = []
  let cursor: number | undefined
  const flush = (): SSEFrame | null => {
    if (!data.length && event === 'message') return null
    const raw = data.join('\n')
    let parsed: Record<string, unknown> = {}
    if (raw) { try { parsed = JSON.parse(raw) as Record<string, unknown> } catch { parsed = { text: raw } } }
    const frame: SSEFrame = { kind: event, data: parsed }
    if (cursor !== undefined) frame.cursor = cursor
    event = 'message'; data = []; cursor = undefined
    return frame
  }
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let index: number
      while ((index = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, index).replace(/\r$/, '')
        buffer = buffer.slice(index + 1)
        if (!line) { const frame = flush(); if (frame) yield frame; continue }
        if (line.startsWith(':')) continue
        const colon = line.indexOf(':')
        const field = colon < 0 ? line : line.slice(0, colon)
        let valueText = colon < 0 ? '' : line.slice(colon + 1)
        if (valueText.startsWith(' ')) valueText = valueText.slice(1)
        if (field === 'event') event = valueText
        else if (field === 'data') data.push(valueText)
        else if (field === 'id' && /^\d+$/.test(valueText)) cursor = Number(valueText)
      }
    }
    const frame = flush()
    if (frame) yield frame
  } finally {
    reader.releaseLock()
  }
}
