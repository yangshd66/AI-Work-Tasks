import { createApp } from 'vue'
import { appPinia } from '../../app/pinia'
import RequirementApp from './RequirementApp.vue'
import { requirementContext } from './context'
import { useRequirementStore, type RequirementRuntime, type RequirementSeed } from './store'

export function mountRequirements(el: Element, icons: Record<string, string>, seed: RequirementSeed,
  runtime: RequirementRuntime, route: string, key = '') {
  const app = createApp(RequirementApp, { icons })
  const pinia = appPinia()
  app.use(pinia)
  const store = useRequirementStore(pinia)
  app.provide(requirementContext, store)
  let disposed = false
  const poll = () => {
    if (!disposed && !document.hidden) void store.backgroundSync()
  }
  const timer = window.setInterval(poll, 30000)
  document.addEventListener('visibilitychange', poll)
  void store.connect(seed, runtime, route, key).then(poll)
  app.mount(el)
  return {
    busy: () => store.busy,
    update: (profiles: RequirementSeed['profiles']) => store.updateProfiles(profiles),
    syncNow: () => store.syncAction('sync'),
    refreshBindings: () => store.backgroundSync(true),
    unmount() {
      disposed = true
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', poll)
      app.unmount()
      store.disconnect()
    }
  }
}
