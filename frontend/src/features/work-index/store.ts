import { computed, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { buildWorkIndexView } from './selectors'
import type { WorkIndexSnapshot } from './types'

// Transitional shell passes a snapshot after fetching. Keep derivation and
// component view state in the feature store; only the shell controls navigation.
export const useWorkIndexStore = defineStore('work-index', () => {
  const snapshot = shallowRef<WorkIndexSnapshot>({
    result: null, loading: false, error: '', scope: 'open', role: 'dev'
  })
  const view = computed(() => buildWorkIndexView(snapshot.value.result, snapshot.value.scope))
  const warnings = computed(() => [
    ...(snapshot.value.result?.warnings || []),
    ...(snapshot.value.error ? [snapshot.value.error] : [])
  ])
  function replace(next: WorkIndexSnapshot) {
    snapshot.value = next
  }
  return { snapshot, view, warnings, replace }
})
