import { computed, nextTick, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { dashboardApi } from './api'
import { buildDashboard, hoursTrend, type HoursTrend } from './selectors'
import type { BugsState, DashboardInput, DashboardView, PipelineState, SyncMeta } from './types'
import { useSyncStore } from '../work-index/sync'

/** What the legacy shell hands over after each ``load()``: the parts of ``/api/workspace`` the
 * dashboard needs plus the transport for its own requests (pipeline, Bugs, sync). */
export interface DashboardSeed {
  personalView?: boolean
  tasks: DashboardInput['tasks']
  usage: DashboardInput['usage'] | null
  chats: DashboardInput['chats'] | null
  sync: SyncMeta | null
  role: string
  today: string
  week: string
  zentaoReady: boolean
}

export const useDashboardStore = defineStore('dashboard', () => {
  const transport = shallowRef<WorkspaceTransport | null>(null)
  const seed = shallowRef<DashboardSeed | null>(null)
  const pipeline = shallowRef<PipelineState | null>(null)
  const bugs = shallowRef<BugsState | null>(null)
  const pipelineError = ref('')
  const bugsError = ref('')
  const loadingPipeline = ref(false)
  const loadingBugs = ref(false)
  /** The chart can page to earlier / later weeks; 0 = the current week. */
  const weekOffset = ref(0)
  const syncStore = useSyncStore()

  function configure(t: WorkspaceTransport, s: DashboardSeed) {
    transport.value = t
    seed.value = s
    syncStore.seed(s.sync)
  }

  /** Called by ``DashboardPage`` on mount. ``configure`` may run *after* mount (the shell calls it
   * right after ``mountDashboard``), so wait a tick for the transport instead of skipping the load. */
  async function start() {
    await nextTick()
    if (!transport.value) return
    await Promise.all([loadPipeline(), loadBugs(true)])
  }

  function replace(s: DashboardSeed) {
    seed.value = s
    syncStore.seed(s.sync)
  }

  async function loadPipeline() {
    if (!transport.value) return
    loadingPipeline.value = true
    pipelineError.value = ''
    try { pipeline.value = await dashboardApi.pipeline(transport.value) }
    catch (e) { pipelineError.value = (e as Error).message || '任务面板读取失败。' }
    finally { loadingPipeline.value = false }
  }

  /** Bugs never block the dashboard: a failure keeps the previous rows and shows a hint. */
  async function loadBugs(background = true) {
    if (!transport.value) return
    loadingBugs.value = true
    try {
      const next = await dashboardApi.bugs(transport.value, background)
      bugs.value = next
      bugsError.value = ''
      if (next.sync) syncStore.seed(next.sync)
    } catch (e) { bugsError.value = (e as Error).message || 'Bug 列表读取失败。' }
    finally { loadingBugs.value = false }
  }

  const input = computed<DashboardInput>(() => ({
    personalView: seed.value?.personalView,
    tasks: seed.value?.tasks || [], pipeline: pipeline.value, usage: seed.value?.usage || null,
    chats: seed.value?.chats || null, bugs: bugs.value, sync: syncStore.meta,
    role: seed.value?.role || '', today: seed.value?.today || '', week: seed.value?.week || '',
    zentaoReady: !!seed.value?.zentaoReady
  }))
  /** The dashboard follows the current week; the chart alone can page to other weeks. */
  const view = computed<DashboardView>(() => buildDashboard(input.value))
  const trend = computed<HoursTrend>(() => {
    const hours = pipeline.value?.hours || {}
    const base = input.value.week || input.value.today
    if (!weekOffset.value) return hoursTrend(hours, base)
    const d = new Date(base + 'T00:00:00')
    d.setDate(d.getDate() + weekOffset.value * 7)
    const monday = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    return hoursTrend(hours, monday)
  })

  return {
    transport, seed, pipeline, bugs, pipelineError, bugsError, loadingPipeline, loadingBugs, weekOffset, syncStore,
    input, view, trend, configure, replace, start, loadPipeline, loadBugs
  }
})
