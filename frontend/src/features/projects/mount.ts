import { createApp, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import ProjectList from './components/ProjectList.vue'
import { useProjectsStore, type ProjectsSnapshot } from './store'

export interface ProjectsMount {
  app: App
  update: (snapshot: ProjectsSnapshot) => void
  unmount: () => void
}

/* Mount the project list on an element the legacy shell owns (its id stays for the existing
 * CSS). Buttons inside keep data-action / data-id so the shell's dispatcher keeps handling
 * edit dialogs, archive and navigation; this module only owns rendering, search and folding. */
export function mountProjects(el: Element, icons: Record<string, string>, snapshot: ProjectsSnapshot): ProjectsMount {
  const app = createApp(ProjectList, { icons })
  app.use(appPinia())
  app.mount(el)
  const store = useProjectsStore()
  store.replace(snapshot)
  return {
    app,
    update: next => store.replace(next),
    unmount: () => app.unmount()
  }
}
