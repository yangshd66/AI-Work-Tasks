<script setup lang="ts">
import type { BoardRow } from '../types'
import { isFinished, weekLabel } from '../selectors'

/** 「本周任务」with per-task hours: open ones first, finished last (same order as the legacy list). */
defineProps<{ rows: BoardRow[]; week: string }>()
function hours(r: BoardRow) {
  const estimate = Number(r.estimate ?? r.consumed ?? 0) || 0
  const consumed = Number(r.consumed) || 0
  const percent = estimate ? Math.min(100, Math.round((consumed / estimate) * 100)) : 0
  return { estimate, consumed, remaining: Math.max(0, estimate - consumed), percent }
}
</script>
<template>
  <div class="between"><h3>{{ weekLabel(week) }}</h3><small>{{ rows.length }} 项任务</small></div>
  <ul v-if="rows.length" class="hours-list">
    <li v-for="r in rows" :key="r.key" class="hours-row" :class="{ finished: isFinished(r) }">
      <button type="button" class="clip" data-action="dashboard-task" :data-id="r.key" :title="r.name">{{ r.name }}</button>
      <span class="hours-bar" :title="`预计 ${hours(r).estimate}h · 已消耗 ${hours(r).consumed}h · 剩余 ${hours(r).remaining}h`">
        <i :style="{ width: hours(r).percent + '%' }"></i><b>{{ hours(r).consumed }}<small>/{{ hours(r).estimate }}h</small></b></span>
    </li>
  </ul>
  <p v-else class="empty-line">本周还没有任务。</p>
</template>
