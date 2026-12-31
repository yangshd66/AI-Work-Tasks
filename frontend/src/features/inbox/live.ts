import { mountInbox, type InboxRuntime } from './mount'

// Product, design and QA already run this poll through the requirements store.
// The developer home has no requirements instance, so refresh it here instead.
export function mountHome(el: HTMLElement, runtime: InboxRuntime & { developer: boolean; assignments: () => Promise<void>; paused: () => boolean }) {
  let nextAssignments = Date.now() + 180000
  let enabled = false, stopped = false, pulling = false, nextRemote = 0
  const view = mountInbox(el, {
    ...runtime,
    async transport(action, body) {
      const result = await runtime.transport(action, body)
      if (action === 'requirements-inbox') enabled = !!(result as {team_enabled?:boolean})?.team_enabled
      return result
    }
  })
  async function poll() {
    if (stopped || document.hidden || pulling || runtime.paused()) return
    const remote = Date.now() >= nextRemote
    pulling = true
    try {
      // Login has already refreshed the full worklog. Later reads only need the
      // assignment index (including Bug changes), not every task's log history.
      if (Date.now() >= nextAssignments) {
        nextAssignments = Date.now() + 180000
        try { await runtime.assignments() } catch { /* Still refresh the independent team source. */ }
        if (stopped || runtime.paused()) return
      }
      if (runtime.developer && (remote || enabled)) {
        await runtime.transport(remote ? 'requirements-sync' : 'requirements-team-refresh', { background: true })
        if (remote) nextRemote = Date.now() + 180000
      }
    } catch { /* Read the preserved local snapshot and its source warnings. */ }
    finally {
      pulling = false
      if (!stopped) await view.refresh()
    }
  }
  const timer = window.setInterval(poll, 30000)
  document.addEventListener('visibilitychange', poll)
  if (runtime.developer) void Promise.resolve().then(poll)
  return {
    ...view,
    synced() { nextAssignments = nextRemote = Date.now() + 180000 },
    unmount() {
      stopped = true
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', poll)
      view.unmount()
    }
  }
}
