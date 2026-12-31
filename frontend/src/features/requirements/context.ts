import { inject, type InjectionKey } from 'vue'
import { usePreviewStore } from '../preview/store'
import type { useRequirementStore } from './store'

export const requirementContext: InjectionKey<ReturnType<typeof useRequirementStore>> = Symbol('local requirements')

/** Only the bound workbench provides a live store. A preview tree never acquires its transport. */
export function useRequirements() {
  return inject(requirementContext, null) ?? usePreviewStore()
}
