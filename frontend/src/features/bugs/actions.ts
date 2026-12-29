import type { InjectionKey } from 'vue'

/** Write-back hooks implemented by ``mountBugs`` (reload snapshot, notice, navigate to the bound task). */
export interface BugsActions {
  resolve: (id: string) => Promise<string>
  bind: (id: string, key: string) => Promise<string | null>
  unbind: (id: string) => Promise<string>
}
export const BUGS_ACTIONS: InjectionKey<BugsActions> = Symbol('bugs-actions')
