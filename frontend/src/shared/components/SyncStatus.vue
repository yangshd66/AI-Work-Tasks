<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from './BaseIcon.vue'
import { useIcons } from '../composables/useIcons'

/** 「禅道同步」indicator shared by the dashboard, task list, Bug list and status bar. It only renders
 * what it is given (the shared sync store owns the real state); the refresh button keeps ``data-action``
 * so the legacy dispatcher (or the store, through the shell) runs one synchronisation for everyone. */
const props = defineProps<{
  syncing?: boolean
  error?: string
  /** Unix ms of the last successful synchronisation; 0 = never. */
  updatedAt?: number
  summary?: string
  compact?: boolean
  action?: string
}>()
const icons = useIcons()
const time = computed(() => {
  if (!props.updatedAt) return '尚未同步'
  const diff = Date.now() - props.updatedAt
  if (diff < 60_000) return '刚刚更新'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前更新`
  const d = new Date(props.updatedAt)
  const today = new Date()
  const sameDay = d.toDateString() === today.toDateString()
  const hhmm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  return sameDay ? `今天 ${hhmm} 更新` : `${d.getMonth() + 1}/${d.getDate()} ${hhmm} 更新`
})
const state = computed(() => (props.error ? 'error' : props.syncing ? 'syncing' : 'ok'))
</script>
<template>
  <span class="sync-status" :class="[state, { compact }]" :title="error || summary || ''" role="status">
    <span v-if="state === 'syncing'" class="spinner"></span>
    <BaseIcon v-else :path="state === 'error' ? (icons.warning || icons.bug || '') : (icons.check || '')" />
    <span class="sync-text">{{ state === 'error' ? '同步失败，显示上次数据' : state === 'syncing' ? '正在同步禅道…' : time }}</span>
    <button v-if="action && state !== 'syncing'" type="button" class="text" :data-action="action">{{ state === 'error' ? '重试' : '刷新' }}</button>
  </span>
</template>
