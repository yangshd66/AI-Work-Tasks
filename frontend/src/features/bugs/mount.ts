import { createApp, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import BugsPage from './components/BugsPage.vue'
import { BUGS_ACTIONS, type BugsActions } from './actions'
import { useBugsStore, type BugsSeed } from './store'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import { useSyncStore } from '../work-index/sync'
import type { WorkspaceTransport } from '../../api/workspaceClient'

export interface BugsMount {
  app: App
  update: (seed: BugsSeed) => void
  /** Re-read the Bug list; keeps the previous list when the read fails. */
  refresh: (background?: boolean) => Promise<void>
  /** Run one synchronisation (tasks + project tree + Bugs) and reload the list. */
  sync: (background?: boolean) => Promise<unknown>
  /** Bind Bug ``id`` to task ``key`` (or create a 修 Bug task when ``key`` is empty). Resolves to the task key. */
  bind: (id: string, key: string) => Promise<string | null>
  /** Write the resolution form back to ZenTao; returns the server message or '' when it failed. */
  resolve: (id: string) => Promise<string>
  /** Unlink Bug ``id`` from its task (manual binding only). */
  unbind: (id: string) => Promise<string>
  /** Dialog entry points used by ``data-action`` buttons (the shell forwards them). */
  openDetail: (id: string) => void
  openBind: (id: string) => void
  openResolve: (id: string) => void
  unmount: () => void
}

/* Mount the Bug page on an element the legacy shell owns. The shell keeps navigation and the CSRF
 * token; this module owns list / dialog rendering, filters and the shared sync state. Write-back
 * goes through ``actions`` so one place does「write → reload → notice」. */
export function mountBugs(el: Element, icons: Record<string, string>, transport: WorkspaceTransport, seed: BugsSeed): BugsMount {
  const app = createApp(BugsPage, { icons })
  app.use(appPinia())
  app.provide(ICONS_KEY, icons)
  const store = useBugsStore()
  const sync = useSyncStore()
  const actions: BugsActions = {
    bind: async (id, key) => {
      try {
        const taskKey = await store.submitBind(id, key)
        await store.load(true)
        store.closeDialogs()
        // The shell opens the bound task (same flow as the legacy「绑定并打开任务」).
        document.dispatchEvent(new CustomEvent('aiw:bug-bound', { detail: { id, key: taskKey } }))
        return taskKey
      } catch (e) { store.bindError = (e as Error).message || '绑定失败。'; return null }
    },
    resolve: async id => {
      const message = await store.submitResolve(id)
      if (message) { store.closeDialogs(); await store.load(true); document.dispatchEvent(new CustomEvent('aiw:bug-resolved', { detail: { id, message } })) }
      return message
    },
    unbind: async id => {
      try { const message = await store.unbind(id); await store.load(true); return message }
      catch (e) { store.bindError = (e as Error).message || '解除关联失败。'; return '' }
    }
  }
  app.provide(BUGS_ACTIONS, actions)
  app.mount(el)
  store.configure(transport, seed)
  return {
    app,
    update: next => store.replace(next),
    refresh: async (background = true) => { await store.load(background) },
    sync: (background = false) => sync.run(transport, background),
    bind: actions.bind,
    resolve: actions.resolve,
    unbind: actions.unbind,
    openDetail: id => store.openDetail(id),
    openBind: id => store.openBind(id),
    openResolve: id => store.openResolve(id),
    unmount: () => app.unmount()
  }
}
