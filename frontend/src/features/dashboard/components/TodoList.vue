<script setup lang="ts">
import type { TodoItem } from '../types'

/** 「待我处理」: open Bugs first (they come from ZenTao and are usually urgent), then unfinished tasks.
 * Each row opens the Bug / task page with that item selected. */
defineProps<{ items: TodoItem[]; totalTasks: number }>()

function hours(estimate: number, consumed: number) {
  const remaining = Math.max(0, estimate - consumed)
  const percent = estimate ? Math.min(100, Math.round((consumed / estimate) * 100)) : 0
  return { estimate, consumed, remaining, percent }
}
</script>
<template>
  <ul v-if="items.length" class="todo-list">
    <li v-for="item in items" :key="item.kind + item.key">
      <button type="button" class="todo-row" :data-action="item.kind === 'bug' ? 'dashboard-bug' : 'dashboard-task'" :data-id="item.key" :title="item.name">
        <span class="tag" :class="item.tone">{{ item.kind === 'bug' ? 'Bug' : ({ wait: '未开始', doing: '进行中', pause: '已暂停', done: '已完成', closed: '已关闭', cancel: '已取消' }[item.status] || '未开始') }}</span>
        <span class="clip">{{ item.name }}</span>
        <span v-if="item.kind === 'task'" class="hours-bar" :title="`预计 ${hours(item.estimate, item.consumed).estimate}h · 已消耗 ${item.consumed}h · 剩余 ${hours(item.estimate, item.consumed).remaining}h`">
          <i :style="{ width: hours(item.estimate, item.consumed).percent + '%' }"></i><b>{{ item.consumed }}<small>/{{ item.estimate }}h</small></b>
        </span>
      </button>
    </li>
  </ul>
  <p v-else class="empty-line">{{ totalTasks ? '本周任务都已完成。' : '本周还没有任务。' }}</p>
</template>
