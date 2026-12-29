import { onScopeDispose, ref, shallowRef } from 'vue'

export interface RequestOptions {
  /** Keep the previous value visible while the next one loads (default: only the very first load is "loading"). */
  keepPrevious?: boolean
}

/**
 * One in-flight request per slot. Repeated calls while a request is running return the **same**
 * promise (no duplicate submits); a response that lands after the owning scope was disposed (component
 * unmounted) is dropped; errors keep the last good value so a failed refresh does not blank the page.
 *
 * Returns ``run`` (idempotent), ``value`` (last good data), ``error`` (last error message),
 * ``loading`` and ``timestamp`` (when ``value`` was last replaced, for「最后更新」labels).
 */
export function useRequest<T, A extends unknown[]>(fn: (...args: A) => Promise<T>, options: RequestOptions = {}) {
  const value = shallowRef<T | null>(null)
  const error = ref('')
  const loading = ref(false)
  const timestamp = ref(0)
  let seq = 0
  let inFlight: Promise<T> | null = null
  let disposed = false

  function run(...args: A): Promise<T> {
    if (inFlight) return inFlight
    const mine = ++seq
    loading.value = value.value === null || !options.keepPrevious
    error.value = ''
    const job = fn(...args).then(
      next => {
        if (disposed || mine !== seq) return next
        value.value = next
        timestamp.value = Date.now()
        return next
      },
      e => {
        if (!disposed && mine === seq) error.value = (e as Error).message || '请求失败。'
        throw e
      }
    ).finally(() => {
      if (mine === seq) { loading.value = false; inFlight = null }
    })
    // A rejected promise must not surface as an unhandled rejection just because some callers fire and
    // forget; the error is on ``error`` and ``run`` still rejects for callers that care.
    job.catch(() => {})
    inFlight = job
    return job
  }

  onScopeDispose(() => { disposed = true; seq++ })
  return { run, value, error, loading, timestamp }
}
