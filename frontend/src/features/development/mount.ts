import { createApp, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import DevPanel from './components/DevPanel.vue'
import ReportsPage from './components/ReportsPage.vue'
import { useDevelopmentStore } from './store'
import { ICONS_KEY } from '../../shared/composables/useIcons'
import type { WorkspaceTransport } from '../../api/workspaceClient'

export interface DevPanelMount {
  app: App
  /** Show another task / Bug (the shell calls this when the selected task changes). */
  show: (key: string, open?: string) => void
  unmount: () => void
}

export type DevelopHandler = (key: string, payload: { text: string; full: boolean }) => void

/** Mount the development block (timeline / delivery / summary / 开始 AI 开发) on the shell-owned slot.
 * ``onDevelop`` is the shell's bridge into the chat page (new or existing session, prefill only). */
export function mountDevPanel(el: Element, icons: Record<string, string>, transport: WorkspaceTransport, key: string, onDevelop: DevelopHandler, open = ''): DevPanelMount {
  let app: App
  function build(next: string, section: string) {
    app = createApp(DevPanel, { icons, taskKey: next, open: section, onDevelop })
    app.use(appPinia())
    app.provide(ICONS_KEY, icons)
    useDevelopmentStore().configure(transport)
    app.mount(el)
  }
  function unmount() { try { app.unmount() } catch { /* already gone */ } }
  build(key, open)
  return {
    get app() { return app },
    show: (next, section = '') => { unmount(); build(next, section) },
    unmount
  }
}

export interface ReportsMount {
  app: App
  unmount: () => void
}

/** 日报 / 周报 page (workbench entry). Owns range, generation, editing, drafts and export. */
export function mountReports(el: Element, icons: Record<string, string>, transport: WorkspaceTransport): ReportsMount {
  const app = createApp(ReportsPage, { icons })
  app.use(appPinia())
  app.provide(ICONS_KEY, icons)
  useDevelopmentStore().configure(transport)
  app.mount(el)
  return { app, unmount: () => app.unmount() }
}
