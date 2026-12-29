import { describe, expect, it } from 'vitest'
import { effectScope } from 'vue'
import { useRequest } from './useRequest'

/* useRequest touches onBeforeUnmount, which needs a component scope; a bare effect scope is enough for
 * the reactive parts and we do not rely on the unmount hook in these tests. */
function setup<T>(fn: () => Promise<T>) {
  const scope = effectScope()
  const r = scope.run(() => useRequest(fn))!
  return { r, stop: () => scope.stop() }
}

describe('useRequest', () => {
  it('returns the same promise while a request is in flight (no duplicate submits)', async () => {
    let calls = 0
    let release!: (v: string) => void
    const { r, stop } = setup(() => { calls++; return new Promise<string>(res => { release = res }) })
    const a = r.run()
    const b = r.run()
    expect(a).toBe(b)
    expect(calls).toBe(1)
    release('x')
    await a
    expect(r.value.value).toBe('x')
    expect(r.loading.value).toBe(false)
    stop()
  })

  it('ignores a response that arrives after the slot was invalidated (component unmounted)', async () => {
    let release!: (v: string) => void
    const { r, stop } = setup(() => new Promise<string>(res => { release = res }))
    const job = r.run()
    stop()
    release('late')
    await job
    expect(r.value.value).toBeNull()
  })

  it('keeps the last good value and exposes the error when a refresh fails', async () => {
    let fail = false
    const { r, stop } = setup(async () => { if (fail) throw new Error('网络断了'); return 'ok' })
    await r.run()
    fail = true
    await r.run().catch(() => {})
    expect(r.value.value).toBe('ok')
    expect(r.error.value).toBe('网络断了')
    expect(r.loading.value).toBe(false)
    stop()
  })
})
