import { createApp, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import DashboardPage from './components/DashboardPage.vue'
import { useDashboardStore, type DashboardSeed } from './store'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import { useSyncStore } from '../work-index/sync'
import type { WorkspaceTransport } from '../../api/workspaceClient'

export interface DashboardMount {
  app: App
  /** The shell pushes a fresh snapshot after every ``load()`` (tasks, usage, chats, sync meta). */
  update: (seed: DashboardSeed) => void
  /** Re-read pipeline + Bugs (e.g. after the shell finished a synchronisation). */
  refresh: (background?: boolean) => Promise<void>
  /** Run one synchronisation for every page; resolves when the summary is persisted. */
  sync: (background?: boolean) => Promise<unknown>
  unmount: () => void
}

/* Mount the dashboard on an element the legacy shell owns. The shell keeps navigation, the CSRF
 * token and the dialogs; this module owns data loading (pipeline, Bugs), the shared sync state and
 * rendering. */
export function mountDashboard(el: Element, icons: Record<string, string>, transport: WorkspaceTransport, seed: DashboardSeed): DashboardMount {
  const app = createApp(DashboardPage, { icons })
  app.use(appPinia())
  app.provide(ICONS_KEY, icons)
  app.mount(el)
  const store = useDashboardStore()
  const sync = useSyncStore()
  store.configure(transport, seed)
  return {
    app,
    update: next => store.replace(next),
    refresh: async (background = true) => { await Promise.all([store.loadPipeline(), store.loadBugs(background)]) },
    sync: (background = false) => sync.run(transport, background),
    unmount: () => app.unmount()
  }
}
