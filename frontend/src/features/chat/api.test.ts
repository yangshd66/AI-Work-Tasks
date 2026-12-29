import { describe, expect, it } from 'vitest'
import { parseSSE } from './api'

/* Build a fetch ``Body`` from raw SSE text, chunked the way a server would flush it. */
function body(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder()
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    }
  })
}

describe('SSE parser', () => {
  it('reads event, data and id lines; keeps multi-line data and skips comments', async () => {
    const frames = []
    for await (const f of parseSSE(body([
      'id: 1\nevent: delta\ndata: {"text":"a"}\n\n',
      ': keep-alive\n\n',
      'id: 2\nevent: delta\ndata: {"text":"b",\ndata: "steps":[]}\n\n',
      'event: done\ndata: {"state":"finished"}\n\n'
    ]))) frames.push(f)
    expect(frames).toEqual([
      { kind: 'delta', data: { text: 'a' }, cursor: 1 },
      { kind: 'delta', data: { text: 'b', steps: [] }, cursor: 2 },
      { kind: 'done', data: { state: 'finished' } }
    ])
  })
  it('handles CRLF, frames split across chunks and non-JSON data', async () => {
    const frames = []
    for await (const f of parseSSE(body(['event: x\r\ndata: {"te', 'xt":"split"}\r\n\r\ndata: plain\n\n']))) frames.push(f)
    expect(frames[0]).toEqual({ kind: 'x', data: { text: 'split' } })
    expect(frames[1]).toEqual({ kind: 'message', data: { text: 'plain' } })
  })
  it('ends cleanly on a truncated final frame', async () => {
    const frames = []
    for await (const f of parseSSE(body(['event: a\ndata: {}\n\n', 'event: b\ndata: {']))) frames.push(f)
    expect(frames).toHaveLength(2)
    expect(frames[1]!.kind).toBe('b')
  })
})
