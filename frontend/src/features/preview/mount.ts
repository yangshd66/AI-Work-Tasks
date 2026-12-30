import { createApp, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import PreviewApp from './PreviewApp.vue'
import { usePreviewStore, type PreviewPending } from './store'
import type { EmployeeRole } from '../roles'

export interface PreviewMount {
  app: App
  /** Enter (or switch) the previewed role. ``keep`` is what ``exit`` hands back to the shell. */
  enter: (role: EmployeeRole, keep?: PreviewPending) => void
  switchTo: (role: EmployeeRole) => void
  /** Leave the preview; returns the page / filters the shell should restore. */
  exit: () => PreviewPending | null
  reset: () => void
  /** Open a page of the previewed role (the layout's nav buttons during the preview). */
  open: (page: string) => void
  unmount: () => void
}

/* Mount the role preview on an element the legacy shell owns. The shell calls ``enter`` after the
 * user picked a role from the bottom-left menu, keeps the mounted instance alive while the user
 * switches roles, and calls ``exit`` + ``unmount`` when the strip's 退出 is used. The preview store
 * lives in the shared Pinia so the layout (role menu + strip) and every page see the same state. */
export function mountPreview(el: Element, icons: Record<string, string>): PreviewMount {
  const app = createApp(PreviewApp, { icons })
  app.use(appPinia())
  app.mount(el)
  const store = usePreviewStore()
  return {
    app,
    enter: (role, keep) => store.enter(role, keep),
    switchTo: role => store.switchTo(role),
    exit: () => store.exit(),
    reset: () => store.reset(),
    open: page => store.open(page),
    unmount: () => app.unmount()
  }
}
