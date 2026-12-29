import { createApp, type App } from 'vue'
import { createPinia } from 'pinia'
import ChatPage from './components/ChatPage.vue'
import { useChatStore } from './store'
import type { ChatRuntime } from './store'
import type { ProjectProfile, ProjectTask } from '../projects/types'

export interface ChatMount {
  app: App
  /** The shell feeds the product tree + task list the sidebar groups sessions by. */
  update: (context: { profiles: ProjectProfile[]; tasks: ProjectTask[] }) => void
  /** Open a session / start a new one (``'new'``) / bind to a task (``task:<key>:<name>``). */
  show: (key: string) => void
  /** Re-read providers + sessions after a login or provider change (keeps the open conversation). */
  reload: () => Promise<void>
  unmount: () => void
}

/* Mount the chat screen on an element the legacy shell owns. The shell keeps the request transport,
 * the CSRF token, navigation and the legacy dialogs (login, workspace settings); this module owns
 * rendering, streaming and the per-conversation state. Buttons that must reach the shell keep
 * ``data-action`` so the legacy dispatcher still handles them. */
export function mountChat(el: Element, icons: Record<string, string>, runtime: ChatRuntime, openKey = ''): ChatMount {
  const app = createApp(ChatPage, { icons })
  app.use(createPinia())
  app.mount(el)
  const store = useChatStore()
  store.configure(runtime)
  void store.load(openKey === 'task' ? '' : openKey)
  return {
    app,
    update: context => store.setContext(context.profiles, context.tasks),
    show: key => {
      if (!key) return
      if (key === 'new') { store.startNew(); return }
      if (key.startsWith('task:')) {
        const [, taskKey, ...rest] = key.split(':')
        store.newForTask(decodeURIComponent(taskKey || ''), decodeURIComponent(rest.join(':') || ''))
        return
      }
      void store.open(key)
    },
    reload: () => store.reload(),
    unmount: () => app.unmount()
  }
}
