import { createApp, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import AccountsPage from './components/AccountsPage.vue'
import UsageStrip from './components/UsageStrip.vue'
import { useAccountsStore, type AccountsState } from './store'

export interface AccountsMount {
  app: App
  update: (state: AccountsState | null) => void
  unmount: () => void
}

/* Both mounts share one Pinia per element so the page and the status bar always show the same
 * numbers. Buttons keep data-action / data-id / data-agent so the shell's dispatcher keeps
 * handling every dialog (add / edit / rename / record usage / delete / login); the Vue side only
 * owns rendering, the「…」menu contents and the usage blocks. */
function mount(el: Element, component: typeof AccountsPage | typeof UsageStrip, props: Record<string, unknown>) {
  const pinia = appPinia()
  const app = createApp(component, props)
  app.use(pinia)
  app.mount(el)
  const store = useAccountsStore(pinia)
  return { app, store }
}

export function mountAccounts(el: Element, icons: Record<string, string>, state: AccountsState | null): AccountsMount {
  const { app, store } = mount(el, AccountsPage, { icons })
  store.replace(state)
  return { app, update: next => store.replace(next), unmount: () => app.unmount() }
}

export function mountUsageStrip(el: Element, icons: Record<string, string>, state: AccountsState | null): AccountsMount {
  const { app, store } = mount(el, UsageStrip, { icons })
  store.replace(state)
  return { app, update: next => store.replace(next), unmount: () => app.unmount() }
}
