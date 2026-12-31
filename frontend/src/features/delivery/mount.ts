import { createApp } from 'vue'
import DeliveryApp from './DeliveryApp.vue'
import type { DeliveryRuntime } from './api'
import styles from './delivery.css?inline'

export function mountDelivery(el: HTMLElement, runtime: DeliveryRuntime) {
  const app = createApp(DeliveryApp, { runtime })
  // The desktop shell ships a single JS bundle. Keep these local rules scoped to this mount.
  const style = el.ownerDocument.createElement('style')
  style.textContent = styles
  app.mount(el)
  el.ownerDocument.head.append(style)
  return { unmount() { app.unmount(); style.remove() } }
}
