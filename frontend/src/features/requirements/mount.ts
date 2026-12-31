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
  store.connect(seed, runtime, route, key)
  app.mount(el)
  return {
    busy: () => store.busy,
    update: (profiles: RequirementSeed['profiles']) => store.updateProfiles(profiles),
    unmount() { app.unmount(); store.disconnect() }
  }
}
