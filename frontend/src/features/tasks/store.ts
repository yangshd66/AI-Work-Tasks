import { computed, nextTick, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { tasksApi } from './api'
import { defaultFilters, filterPersonalTasks, filterTasks, hoursOf, inPersonalWeek, personalProjects, projectOptions,
  scopeCounts, sortTasks, statusLabel, toListItem, weekOptions, type TaskListItem } from './selectors'
import { isPersonal, personalGroups } from '../projects/personal'
import { PERSONAL_SCOPES, type PersonalScope } from '../projects/types'
import type { TaskDetail, TaskFilters, TaskRow, TasksSeed } from './types'
import { useSyncStore } from '../work-index/sync'
export type { TasksSeed } from './types'

export const useTasksStore = defineStore('tasks', () => {
  const transport = shallowRef<WorkspaceTransport | null>(null)
  const seed = shallowRef<TasksSeed>({ tasks: [], profiles: [], role: '', today: '', week: '', zentaoReady: false, sync: null, tools: {} })
  const filters = ref<TaskFilters>(defaultFilters(''))
  const scope = ref<PersonalScope>('active')
  const rowLimit = ref(80)
  /** Selected task key; the shell opens the legacy detail form for it. */
  const selected = ref('')
  /** The legacy "new task" form is open (shell-owned); the page then shows an empty slot for it. */
  const creating = ref(false)
  const detail = shallowRef<TaskDetail | null>(null)
  const detailLoading = ref(false)
  const detailError = ref('')
  /** Unsaved edits in the (legacy) form; the shell reports it so the footer line stays truthful. */
  const dirty = ref(false)
  const dayHours = shallowRef<Record<string, { written: number; draft: number }>>({})
  const dayDate = ref('')
  const syncStore = useSyncStore()
  let openSeq = 0
  let hoursSeq = 0

  function configure(t: WorkspaceTransport, s: TasksSeed) {
    transport.value = t
    seed.value = s
    syncStore.seed(s.sync)
    if (personal.value) {
      reset()
      if (!dirty.value) open('')
    } else filters.value.week = s.week
  }
  function replace(s: TasksSeed) {
    const wasPersonal = personal.value
    seed.value = s
    syncStore.seed(s.sync)
    if (wasPersonal !== personal.value) reset()
    // Keep the viewed week unless the shell moves to another page (the shell resets filters then).
    if (!personal.value && !filters.value.week) filters.value.week = s.week
    if (personal.value && filters.value.project && !projects.value.some(([key]) => key === filters.value.project)) setFilter('project', '')
    if (personal.value && selected.value && !selectedTask.value && !dirty.value) open('')
  }

  const tasks = computed<TaskRow[]>(() => seed.value.tasks || [])
  const personal = computed(() => isPersonal(seed.value) && filters.value.scope !== 'removed')
  const groups = computed(() => personalGroups(tasks.value.filter(t => inPersonalWeek(t, filters.value.week))))
  const filtered = computed(() => sortTasks(personal.value
    ? filterPersonalTasks(groups.value[scope.value], filters.value)
    : filterTasks(tasks.value, filters.value), filters.value.sort))
  const shown = computed<TaskListItem[]>(() => filtered.value.slice(0, rowLimit.value).map(t => withDay(toListItem(t, seed.value.today))))
  const counts = computed(() => scopeCounts(tasks.value, filters.value.week))
  const projects = computed(() => personal.value ? personalProjects(groups.value[scope.value]) : projectOptions(tasks.value, filters.value.scope === 'removed'))
  const weeks = computed(() => weekOptions(tasks.value, seed.value.week))
  const hasAny = computed(() => tasks.value.some(t => !!t.archived === (filters.value.scope === 'removed')))
  const selectedTask = computed<TaskRow | null>(() => tasks.value.find(t => t.key === selected.value) || null)

  function withDay(item: TaskListItem): TaskListItem {
    const h = dayHours.value[item.task.id]
    return h && dayDate.value === seed.value.today ? { ...item, task: { ...item.task, today: h } } : item
  }

  function setFilter<K extends keyof TaskFilters>(key: K, value: TaskFilters[K]) {
    filters.value = { ...filters.value, [key]: value }
    if (key === 'week' && personal.value && filters.value.project && !projects.value.some(([id]) => id === filters.value.project)) {
      filters.value.project = ''
    }
    rowLimit.value = 80
  }
  function setScope(next: PersonalScope) {
    scope.value = next
    setFilter('project', '')
  }
  function setWeek(week: string) { setFilter('week', personal.value ? week : week || seed.value.week) }
  function shiftWeek(offset: number) {
    const d = new Date((filters.value.week || seed.value.week) + 'T00:00:00')
    if (Number.isNaN(d.getTime())) { setWeek(seed.value.week); return }
    d.setDate(d.getDate() + offset * 7)
    const next = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    setWeek(next)
  }
  function reset() {
    scope.value = 'active'
    filters.value = defaultFilters(isPersonal(seed.value) ? '' : seed.value.week)
    rowLimit.value = 80
  }
  function more() { rowLimit.value += 80 }
  /** Back on the task page after the legacy "new task" form was open: select the first row again.
   * Returns the key the shell should open (or '' when nothing changed). */
  function resume(preferred = ''): string {
    if (creating.value) { creating.value = false; selected.value = ''; detail.value = null }
    const hidden = personal.value && !dirty.value && !shown.value.some(row => row.task.key === preferred)
    if (preferred && (selected.value !== preferred || hidden)) { open(preferred); return preferred }
    if (!selected.value) { const first = shown.value[0]; if (first) { open(first.task.key); return first.task.key } }
    return ''
  }
  /** Apply a scope / week preselected elsewhere (dashboard metric card); empty values are ignored. */
  function applyFilters(patch: { scope?: string; week?: string }) {
    if (isPersonal(seed.value) && patch.scope !== 'removed') {
      reset()
      if (patch.scope && Object.prototype.hasOwnProperty.call(PERSONAL_SCOPES, patch.scope)) scope.value = patch.scope as PersonalScope
      else if (patch.scope === 'done' || patch.scope === 'cancelled') scope.value = 'history'
      if (patch.week) setWeek(patch.week)
      return
    }
    const next = { ...filters.value }
    if (patch.scope === 'open' || patch.scope === 'done' || patch.scope === 'cancelled' || patch.scope === 'removed' || patch.scope === '') next.scope = patch.scope
    if (patch.week) next.week = patch.week
    filters.value = next
    rowLimit.value = 80
  }

  /** Record the selected row. The shell loads the detail (one request, shared with the legacy form)
   * and hands it back through ``showDetail``; ``loading`` stays true until then. */
  function open(key: string) {
    openSeq++
    // A project, chat or dashboard link may target a different tab or a filtered-out row.
    if (key && personal.value) {
      const target = tasks.value.find(t => t.key === key)
      if (target?.personal_scope && !target.archived) {
        scope.value = target.personal_scope
        if (!inPersonalWeek(target, filters.value.week) || !filterPersonalTasks([target], filters.value).length) filters.value = defaultFilters('')
        const index = filtered.value.findIndex(t => t.key === key)
        rowLimit.value = Math.max(rowLimit.value, index + 1)
      }
    }
    selected.value = key
    creating.value = false
    detail.value = null
    detailError.value = ''
    detailLoading.value = !!key && !!transport.value
  }
  /** Open the legacy "new task" form (no row selected, empty slot for the shell). */
  function startCreating() {
    openSeq++
    selected.value = ''
    creating.value = true
    detail.value = null
    detailError.value = ''
    detailLoading.value = false
  }
  /** The shell finished loading the detail for ``key`` (or failed with ``message``). Resolves after
   * the hero + legacy slot have been rendered so the shell can fill the slot synchronously. */
  async function showDetail(key: string, next: TaskDetail | null, message = '') {
    if (selected.value !== key) return
    if (next) { detail.value = next; detailError.value = '' } else detailError.value = message || '任务读取失败。'
    detailLoading.value = false
    await nextTick()
  }

  async function refresh() {
    await Promise.all([open(selected.value), loadDay()])
  }

  /** Today's hours per task for the list badge; never blocks the list. */
  async function loadDay() {
    const seq = ++hoursSeq
    if (!transport.value || !seed.value.zentaoReady) return
    try {
      const day = await tasksApi.dayState(transport.value)
      if (seq !== hoursSeq || day.date !== seed.value.today) return
      dayDate.value = day.date
      const map: Record<string, { written: number; draft: number }> = {}
      // Both values are hours. A written row is the local receipt of an existing log.
      const rows = day.draft?.rows || []
      const logs = day.logs || []
      for (const r of rows) {
        if (r.finished_at && !r.finished_at.startsWith(day.date)) continue
        const slot = (map[r.task_id] ||= { written: 0, draft: 0 })
        const hours = Number(r.hours || 0)
        if (r.status === 'draft') slot.draft += hours
        else if (r.status === 'written' && !logs.some(log => (r.log_id && log.id === r.log_id) ||
          (r.mode === 'finish' && log.task_id === r.task_id && log.hours === hours && log.work === r.work))) slot.written += hours
      }
      for (const l of logs) { const slot = (map[l.task_id] ||= { written: 0, draft: 0 }); slot.written += Number(l.hours || 0) }
      dayHours.value = map
    } catch { /* badge is optional */ }
  }

  const heroHours = computed(() => (selectedTask.value ? hoursOf(selectedTask.value) : null))
  const selectedStatus = computed(() => (selectedTask.value ? statusLabel(selectedTask.value) : ''))

  return {
    transport, seed, filters, rowLimit, selected, creating, detail, detailLoading, detailError, dirty, syncStore,
    tasks, filtered, shown, counts, projects, weeks, hasAny, selectedTask, heroHours, selectedStatus,
    personal, groups, scope, setScope,
    configure, replace, setFilter, setWeek, shiftWeek, reset, more, open, startCreating, showDetail, resume, applyFilters, refresh, loadDay,
    setDirty: (next: boolean) => { dirty.value = next }
  }
})
