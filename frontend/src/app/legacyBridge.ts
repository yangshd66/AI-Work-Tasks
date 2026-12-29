import { createApp } from 'vue'
import { createPinia, disposePinia } from 'pinia'
import WorkIndexPage from '../features/work-index/pages/WorkIndexPage.vue'
import { useWorkIndexStore } from '../features/work-index/store'
import type { WorkIndexSnapshot } from '../features/work-index/types'
export { fetchWorkIndex } from '../features/work-index/api'

/** Independent Vue island. The legacy shell still owns navigation and delegated
 *  actions via the original data-action attributes. Mount/unmount on shell
 *  changes, with no global state, styles, or duplicate event listeners. */
export function mountWorkIndex(host: HTMLElement, snapshot: WorkIndexSnapshot, icons: Record<string, string>) {
  const pinia = createPinia()
  const store = useWorkIndexStore(pinia)
  store.replace(snapshot)
  const app = createApp(WorkIndexPage, { icons })
  app.use(pinia)
  app.mount(host)
  return {
    update: (next: WorkIndexSnapshot) => store.replace(next),
    unmount: () => { app.unmount(); disposePinia(pinia) }
  }
}
