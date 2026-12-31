import { createApp, nextTick, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import TasksPage from './components/TasksPage.vue'
import { useTasksStore, type TasksSeed } from './store'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import type { TaskDetail } from './types'
import type { WorkspaceTransport } from '../../api/workspaceClient'

export interface TasksMount {
  app: App
  update: (seed: TasksSeed) => void
  refresh: () => Promise<void>
  refreshHours: () => Promise<void>
  /** Select a row (``''`` = open the legacy "new task" form). The shell follows up with ``showDetail``. */
  select: (key: string) => void
  /** The shell read the detail for ``key`` (one request, shared with the legacy form). */
  showDetail: (key: string, detail: TaskDetail | null, message?: string) => Promise<void>
  /** Resolves after Vue painted the current state (used before filling the legacy slot). */
  rendered: () => Promise<void>
  /** Preselect scope / week coming from a dashboard metric card. Empty values are ignored. */
  applyFilters: (patch: { scope?: string; week?: string }) => void
  /** Re-entering the page: leave the "new task" form and select ``preferred`` (or the first row).
   * Returns the key the shell should open ('' when the current selection is kept). */
  resume: (preferred?: string) => string
  /** The legacy form has unsaved edits (drives the footer's save-state line). */
  setDirty: (dirty: boolean) => void
  unmount: () => void
}

/* Mount the task list on an element the legacy shell owns. The shell keeps navigation, the CSRF
 * token, the detail request and the edit dialogs (buttons carry data-action); this module owns list
 * rendering, filters, the hero and the shared sync state. */
export function mountTasks(el: Element, icons: Record<string, string>, transport: WorkspaceTransport, seed: TasksSeed): TasksMount {
  const app = createApp(TasksPage, { icons })
  app.use(appPinia())
  app.provide(ICONS_KEY, icons)
  app.mount(el)
  const store = useTasksStore()
  store.configure(transport, seed)
  return {
    app,
    update: next => store.replace(next),
    refresh: () => store.refresh(),
    refreshHours: () => store.loadDay(),
    select: key => (key ? store.open(key) : store.startCreating()),
    showDetail: (key, detail, message) => store.showDetail(key, detail, message),
    rendered: () => nextTick(),
    resume: preferred => store.resume(preferred),
    applyFilters: patch => store.applyFilters(patch),
    setDirty: value => store.setDirty(value),
    unmount: () => app.unmount()
  }
}
