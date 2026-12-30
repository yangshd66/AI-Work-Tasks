<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useDashboardStore } from '../store'
import HeroBanner from './HeroBanner.vue'
import MetricGrid from './MetricGrid.vue'
import HoursChart from './HoursChart.vue'
import TaskHoursList from './TaskHoursList.vue'
import TodoList from './TodoList.vue'
import RecentChats from './RecentChats.vue'
import DevTodayTile from '../../development/components/DevTodayTile.vue'
import LoadingBlock from '../../../shared/components/LoadingBlock.vue'
import { boardRows, rowWeek } from '../selectors'

/* The legacy shell keeps navigation, the request transport and the dialogs; this module owns the
 * dashboard's data + rendering. Rows / metric cards carry ``data-action`` so the shell's dispatcher
 * opens the task / Bug / chat page with the right selection. The 能力评分 card stays legacy (it can
 * take ~90s) and is rendered by the shell into ``#score-slot``. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = useDashboardStore()
const view = computed(() => store.view)
const syncing = computed(() => store.syncStore.syncing)
const syncError = computed(() => store.syncStore.error || (store.syncStore.failed ? '同步部分失败，显示上次数据' : ''))
/** Rows shown in the「本周任务」tile: this week's tasks + carried-over open ones (not old finished ones). */
const weekRows = computed(() => {
  const week = store.input.week
  const rows = boardRows(store.pipeline?.rows || [], week)
  return rows.filter(r => rowWeek(r, week) === week || !isDone(r))
})
function isDone(r: { status?: string; closed_reason?: string }) {
  return ['done', 'closed', 'cancel', 'cancelled', 'canceled'].includes(r.status || '')
}
onMounted(() => { void store.start() })
</script>
<template>
  <div class="page home-page">
    <HeroBanner :view="view" :syncing="syncing" :sync-error="syncError" :updated-at="store.syncStore.updatedAt" @sync="store.syncStore.run(store.transport!, false)" />
    <p v-if="store.pipelineError" class="warning">{{ store.pipelineError }}</p>
    <LoadingBlock v-if="store.loadingPipeline && !store.pipeline" text="正在读取任务面板…" />
    <section class="metrics-grid">
      <MetricGrid :metrics="view.metrics" />
      <!-- 能力评分（最多 ~90s 的禅道请求）仍由壳层渲染，避免 Vue 整页等待它。 -->
      <div id="score-slot" class="metric-slot"></div>
    </section>
    <section class="metrics-grid hours-metrics">
      <div class="metric hours"><span class="chip-icon">今</span><div><small>{{ view.today.label }}</small><strong>{{ view.today.value }}</strong><p>{{ view.today.note }}</p></div></div>
      <div class="metric hours"><span class="chip-icon">周</span><div><small>{{ view.week.label }}</small><strong>{{ view.week.value }}</strong><p>{{ view.week.note }}</p></div></div>
      <div class="metric hours"><span class="chip-icon">月</span><div><small>{{ view.month.label }}</small><strong>{{ view.month.value }}</strong><p>{{ view.month.note }}</p></div></div>
    </section>
    <div class="home-grid">
      <section class="tile"><HoursChart :trend="store.trend" :today="store.input.today" :week-offset="store.weekOffset" @page="store.weekOffset = $event" /></section>
      <section class="tile"><TaskHoursList :rows="weekRows" :week="store.input.week" /></section>
    </div>
    <div class="home-grid two">
      <section class="tile">
        <div class="between"><h3>待我处理</h3><button type="button" class="text" data-action="nav" data-id="tasks">查看全部</button></div>
        <p v-if="store.bugsError" class="hint">{{ store.bugsError }} <button type="button" class="text" @click="store.loadBugs(false)">重试</button></p>
        <TodoList :items="view.todo" :total-tasks="view.todoCount" />
      </section>
      <section class="tile">
        <div class="between"><h3>最近 AI 会话</h3><button type="button" class="text" data-action="nav" data-id="sessions">全部会话</button></div>
        <RecentChats :sessions="view.recentChats" :running="store.seed?.chats?.running || 0" />
      </section>
    </div>
    <div class="home-grid two">
      <DevTodayTile :transport="store.transport" :tasks="store.input.tasks" :today="store.input.today" />
      <section class="tile dev-quick">
        <div class="between"><h3>AI 总结与报告</h3></div>
        <div class="dev-quick-actions">
          <button type="button" data-action="nav" data-id="reports"><span>日报 / 周报</span><small>按日期范围从研发记录生成</small></button>
          <button type="button" data-action="nav" data-id="tasks"><span>任务成果整理</span><small>在任务详情中点「AI 整理工作成果」</small></button>
          <button type="button" data-action="nav" data-id="bugs"><span>Bug 处理方案</span><small>在 Bug 详情中查看分析与修复记录</small></button>
        </div>
      </section>
    </div>
  </div>
</template>
