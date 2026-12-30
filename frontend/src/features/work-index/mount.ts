import { createApp, h, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import SyncStatus from '../../shared/components/SyncStatus.vue'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import { useSyncStore } from './sync'

export interface SyncStatusMount {
  app: App
  update: (meta: unknown) => void
  unmount: () => void
}

/** Mount the shared「禅道同步」indicator on a status-bar slot. It reads the same Pinia sync store as
 * the dashboard / task / Bug pages of this bundle, so one ``sync-all`` run lights every instance. */
export function mountSyncStatus(el: Element, icons: Record<string, string>, meta: unknown, action = 'sync'): SyncStatusMount {
  const app = createApp({ render: () => h(SyncStatus, { compact: true, action }) })
  app.use(appPinia())
  app.provide(ICONS_KEY, icons)
  app.mount(el)
  const store = useSyncStore()
  store.seed(meta as never)
  return { app, update: next => store.seed(next as never), unmount: () => app.unmount() }
}
