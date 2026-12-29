import { computed, nextTick, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { bugsApi } from './api'
import { candidatePicker, defaultFilters, filterBugs, filterOptions, isClosed, scopeCounts } from './selectors'
import type { BugCandidate, BugDetail, BugFilters, BugRow, BugsSeed, BugsState } from './types'
import { useSyncStore } from '../work-index/sync'

export type { BugFilters, BugsSeed } from './types'

/** Whether a drawer / dialog is open so the shell can skip legacy handlers on the same click. */
export interface BugDialogs {
  detail: string
  bind: string
  resolve: string
}

export const useBugsStore = defineStore('bugs', () => {
  const transport = shallowRef<WorkspaceTransport | null>(null)
  const seed = shallowRef<BugsSeed>({ ready: false, profiles: [] })
  const state = shallowRef<BugsState | null>(null)
  const error = ref('')
  const loading = ref(false)
  const filters = ref<BugFilters>(defaultFilters())
  const rowLimit = ref(80)
  const detail = shallowRef<Record<string, BugDetail>>({})
  const detailLoading = ref('')
  const detailError = ref('')
  const dialogs = ref<BugDialogs>({ detail: '', bind: '', resolve: '' })
  /** Resolve form: kept in the store so a failed write-back never clears the typed text. */
  const resolveForm = ref({ comment: '', resolvedBuild: 'trunk', resolution: 'fixed', log_task: true })
  const resolveError = ref('')
  const submitting = ref(false)
  const syncStore = useSyncStore()
  let loadSeq = 0
  let detailSeq: Record<string, number> = {}

  function configure(t: WorkspaceTransport, s: BugsSeed) {
    transport.value = t
    seed.value = s
    syncStore.seed(s.sync)
  }
  /** First load on mount; ``configure`` may run right after mount, so wait a tick for the transport. */
  async function start() {
    await nextTick()
    if (transport.value && !state.value && !error.value) await load(true)
  }
  function replace(s: BugsSeed) {
    seed.value = s
    syncStore.seed(s.sync)
  }

  const bugs = computed<BugRow[]>(() => state.value?.bugs || [])
  const tasks = computed<BugCandidate[]>(() => state.value?.tasks || [])
  const profiles = computed(() => seed.value.profiles.map(p => ({ id: p.id, name: p.name })))
  const counts = computed(() => scopeCounts(bugs.value))
  const filtered = computed(() => filterBugs(bugs.value, filters.value, profiles.value))
  const shown = computed(() => filtered.value.slice(0, rowLimit.value))
  const options = computed(() => filterOptions(bugs.value, profiles.value))
  const subtitle = computed(() => {
    if (!state.value) return '读取禅道里指派给你的 Bug，可绑定到任务，或直接解决并回写禅道。'
    const total = bugs.value.length
    return `${state.value.account ? `禅道账号 ${state.value.account} · ` : ''}共 ${total} 个。读取 Bug 后可绑定到任务，或直接解决并回写禅道。`
  })
  const hasAny = computed(() => bugs.value.length > 0)

  function setFilter<K extends keyof BugFilters>(key: K, value: BugFilters[K]) {
    filters.value = { ...filters.value, [key]: value }
    rowLimit.value = 80
  }
  function reset() { filters.value = defaultFilters(); rowLimit.value = 80 }
  function more() { rowLimit.value += 80 }

  /** Read Bugs from the server. A failed refresh keeps the previous list; only ``error`` changes. */
  async function load(background = true) {
    if (!transport.value) return
    const seq = ++loadSeq
    loading.value = true
    error.value = ''
    try {
      const next = await bugsApi.state(transport.value, background)
      if (seq !== loadSeq) return
      state.value = next
      // A refresh may change which task a Bug is bound to: drop cached details.
      detail.value = {}
    } catch (e) {
      if (seq !== loadSeq) return
      error.value = (e as Error).message || '读取禅道 Bug 失败。'
    } finally { if (seq === loadSeq) loading.value = false }
  }

  async function refresh() {
    if (!transport.value) return
    await syncStore.run(transport.value, false)
    await load(false)
  }

  function row(id: string): BugRow | undefined { return bugs.value.find(b => String(b.id) === String(id)) }

  async function openDetail(id: string) {
    dialogs.value = { detail: id, bind: '', resolve: '' }
    if (detail.value[id]) return
    const seq = (detailSeq[id] = (detailSeq[id] || 0) + 1)
    detailError.value = ''
    detailLoading.value = id
    try {
      const next = await bugsApi.detail(transport.value!, id)
      if (detailSeq[id] !== seq) return
      detail.value = { ...detail.value, [id]: next }
    } catch (e) {
      if (detailSeq[id] !== seq) return
      detailError.value = (e as Error).message || '读取禅道 Bug 详情失败。'
    } finally { if (detailSeq[id] === seq) detailLoading.value = '' }
  }
  function closeDialogs() { dialogs.value = { detail: '', bind: '', resolve: '' }; resolveError.value = ''; bindError.value = '' }

  function openBind(id: string) {
    dialogs.value = { detail: '', bind: id, resolve: '' }
    bindError.value = ''
    bindChoice.value = row(id)?.bound?.key || ''
  }
  function openResolve(id: string) {
    dialogs.value = { detail: '', bind: '', resolve: id }
    resolveError.value = ''
    resolveForm.value = { comment: '', resolvedBuild: 'trunk', resolution: 'fixed', log_task: true }
  }

  const bindPicker = computed(() => (dialogs.value.bind ? candidatePicker(tasks.value, row(dialogs.value.bind)?.bound?.key || '') : { items: [], openCount: 0, closedCount: 0 }))
  const localBugCount = computed(() => tasks.value.filter(t => t.source === 'local' && t.selectable !== false).length)
  const bindChoice = ref('')
  const bindError = ref('')

  /** Bind the Bug to ``key`` or create a new 修 Bug task. Returns the task key so the shell can open it. */
  async function submitBind(id: string, key: string): Promise<string | null> {
    const createNew = !key
    if (!createNew) {
      const picked = tasks.value.find(t => t.key === key)
      if (picked && picked.selectable === false) throw new Error(`「${picked.name}」已完成或已暂停，不能再绑定 Bug。请选择一个进行中的任务。`)
    }
    const result = await bugsApi.bind(transport.value!, id, createNew ? undefined : key)
    return result.key || null
  }

  /** Write the resolution back to ZenTao. The form is only cleared when the write succeeded. */
  async function submitResolve(id: string): Promise<string> {
    resolveError.value = ''
    const missing = String(resolveForm.value.comment || '').trim() ? '' : '请填写处理记录（根因、改动文件或验证步骤）后再回写禅道。'
    if (missing) { resolveError.value = missing; return '' }
    if (submitting.value) return ''
    submitting.value = true
    try {
      const result = await bugsApi.resolve(transport.value!, id, resolveForm.value)
      resolveForm.value = { comment: '', resolvedBuild: 'trunk', resolution: 'fixed', log_task: true }
      return result.message || `已回写禅道 Bug #${id}。`
    } catch (e) {
      resolveError.value = (e as Error).message || '回写禅道失败。'
      return ''
    } finally { submitting.value = false }
  }

  async function unbind(id: string): Promise<string> {
    const result = await bugsApi.unbind(transport.value!, id)
    return result.message || `已解除 Bug #${id} 与任务的关联。`
  }

  return {
    transport, seed, state, error, loading, filters, rowLimit, detail, detailLoading, detailError, dialogs,
    resolveForm, resolveError, submitting, bindError, syncStore,
    bugs, tasks, profiles, counts, filtered, shown, options, subtitle, hasAny, bindPicker, localBugCount, bindChoice,
    configure, replace, start, setFilter, reset, more, load, refresh, row, openDetail, closeDialogs, openBind, openResolve,
    submitBind, submitResolve, unbind, isClosed: (id: string) => !!row(id) && isClosed(row(id)!)
  }
})
