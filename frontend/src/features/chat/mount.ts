import { createApp, watch, type App } from 'vue'
import { appPinia } from '../../app/pinia'
import ChatPage from './components/ChatPage.vue'
import { useChatStore } from './store'
import { parseOpenKey } from './selectors'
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
  /** The open session's id ('' on the welcome page / a composing draft with no id yet). Keeps the
   * hash deep link (#/sessions/<id>) in step when the user switches conversations in-app. */
  currentKey: () => string
  /** Put text into the composer of the open draft without sending (used by「开始 AI 开发」). */
  prefill: (text: string) => void
  unmount: () => void
}

/* Mount the chat screen on an element the legacy shell owns. The shell keeps the request transport,
 * the CSRF token, navigation and the legacy dialogs (login, workspace settings); this module owns
 * rendering, streaming and the per-conversation state. Buttons that must reach the shell keep
 * ``data-action`` so the legacy dispatcher still handles them. */
export function mountChat(el: Element, icons: Record<string, string>, runtime: ChatRuntime, openKey = ''): ChatMount {
  const app = createApp(ChatPage, { icons })
  app.use(appPinia())
  app.mount(el)
  const store = useChatStore()
  store.configure(runtime)
  // ``task:<key>:<name>`` (first entry from a task) is turned into a task-bound draft by the store;
  // any other key is a session id to open, '' opens the most recent conversation.
  void store.load(openKey)
  // Tell the shell which conversation is open so it can keep the hash deep link (#/sessions/<id>)
  // in step with in-app switches (sidebar click, delete → new). Same event-bridge pattern as
  // ``aiw:task-open``; the shell answers with an in-place route replace, never a navigation.
  const stopWatch = watch(() => store.current?.id || '', id => {
    document.dispatchEvent(new CustomEvent('aiw:chat-open', { detail: { id } }))
  })
  return {
    app,
    update: context => store.setContext(context.profiles, context.tasks),
    show: key => {
      if (!key) return
      const target = parseOpenKey(key)
      if (target.kind === 'new') { store.startNew(); return }
      if (target.kind === 'task') { store.newForTask(target.key, target.name); return }
      if (target.kind === 'bug') { store.newForBug(target.id, target.name); return }
      void store.open(target.id)
    },
    reload: () => store.reload(),
    currentKey: () => store.current?.id || '',
    prefill: text => store.prefill(text),
    unmount: () => { stopWatch(); app.unmount() }
  }
}
