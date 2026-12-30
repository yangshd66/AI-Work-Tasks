import { createPinia, type Pinia } from 'pinia'

/** The one Pinia instance every part of the workbench shares. The legacy per-page mounts used to
 * create their own; with a single instance the shared stores (ZenTao sync, accounts usage, shell
 * snapshot) are genuinely shared between the status bar, the dashboard and the task / Bug pages. */
let pinia: Pinia | null = null

export function appPinia(): Pinia {
  if (!pinia) pinia = createPinia()
  return pinia
}

/** Tests only: the next ``appPinia()`` hands out a fresh instance, like an app restart. Production
 * code never calls this — the whole workbench runs on one instance for the lifetime of the page. */
export function resetAppPinia(): void {
  pinia = null
}
