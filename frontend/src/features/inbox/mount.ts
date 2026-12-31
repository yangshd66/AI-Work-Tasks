import { createApp } from 'vue'
import InboxApp from './InboxApp.vue'
import type { InboxRuntime } from './api'
import styles from './inbox.css?inline'

export type { InboxRuntime, InboxItem } from './api'

export function mountInbox(el: HTMLElement, runtime: InboxRuntime) {
  const app = createApp(InboxApp, { runtime })
  const view = app.mount(el) as InstanceType<typeof InboxApp>
  const style = el.ownerDocument.createElement('style')
  style.textContent = styles
  el.ownerDocument.head.append(style)
  return {
    refresh: view.refresh,
    showMessages: view.showMessages,
    unmount() { app.unmount(); style.remove() }
  }
}
