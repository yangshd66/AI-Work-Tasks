import { computed, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { usageStrip, visibleWindows, isStale, statusLabel, rowTip } from './selectors'
import type { AccountsState, AccountGroup, AccountRow, StripSegment } from './types'

export type { AccountsState } from './types'

/* The legacy shell owns the requests (``accounts-state`` and its write actions) and hands every
 * result here; the accounts page and the status bar both read this one store, so they can never
 * show different numbers. ``now`` is refreshed by the shell on each tick so reset countdowns age. */
export const useAccountsStore = defineStore('accounts', () => {
  const state = shallowRef<AccountsState | null>(null)
  const error = shallowRef('')
  const refreshing = shallowRef('')
  const loading = shallowRef(true)
  const now = shallowRef(Date.now())

  const accounts = computed<AccountRow[]>(() => state.value?.accounts || [])
  const groups = computed<AccountGroup[]>(() => state.value?.groups || [])

  /** Rows of one group; the server already attaches the virtual「本机登录」card when needed. */
  const rowsOf = (group: string) => accounts.value.filter(a => a.agent === group)
  const groupOf = (agent: string) => groups.value.find(g => g.id === agent)

  const strip = computed<StripSegment[]>(() => usageStrip(state.value ? { ...state.value, refreshing: refreshing.value } : null, now.value))
  const currentRow = (agent: string) => {
    const active = state.value?.active?.[agent]
    return accounts.value.find(a => a.agent === agent && a.id && a.id === active)
      || accounts.value.find(a => a.agent === agent && a.virtual) || null
  }
  const tipOf = (a: AccountRow) => rowTip(a, now.value)

  function replace(next: AccountsState | null) {
    state.value = next
    error.value = next?.error || ''
    refreshing.value = next?.refreshing || ''
    loading.value = false
  }
  function setRefreshing(agent: string) { refreshing.value = agent }
  function tick() { now.value = Date.now() }

  return { state, error, refreshing, loading, now, accounts, groups, strip,
    rowsOf, groupOf, currentRow, tipOf, replace, setRefreshing, tick,
    windowsOf: (a: AccountRow) => visibleWindows(a.live, now.value),
    staleOf: (a: AccountRow) => isStale(a.live, now.value),
    statusText: (a: AccountRow) => statusLabel(a.live?.status || 'never', a.live) }
})
