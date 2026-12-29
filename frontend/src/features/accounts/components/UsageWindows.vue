<script setup lang="ts">
import { computed } from 'vue'
import UsageMeter from './UsageMeter.vue'
import { WINDOW_LABEL, relativeReset, visibleWindows } from '../selectors'
import type { AccountRow } from '../types'

/* The usage block of an account card. Live vendor windows come first (Codex「5 小时 / 本周」with
 * reset times); only when nothing is readable does it show the manual「本月已用」number the user
 * typed — and when even that is absent it names the reason (未登录 / 尚未获取 / 不支持 / 过期)
 * instead of inventing a monthly percentage. */
const props = defineProps<{ row: AccountRow; now: number }>()
const windows = computed(() => visibleWindows(props.row.live, props.now))
const manual = computed(() => typeof props.row.usage?.percent === 'number' ? props.row.usage.percent : null)
const stale = computed(() => props.row.live?.stale === true)
const fetchedAgo = computed(() => {
  const secs = Number(props.row.live?.fetched_at) || 0
  if (!secs) return ''
  const mins = Math.max(0, Math.round((props.now / 1000 - secs) / 60))
  return mins < 1 ? '刚刚更新' : mins < 60 ? `${mins} 分钟前更新` : `${Math.round(mins / 60)} 小时前更新`
})
const statusText = computed(() => props.row.live?.status_label || '')
const showStatus = computed(() => !windows.value.length && (!manual.value && manual.value !== 0 || !props.row.usage?.reset_at))
</script>
<template>
  <div v-if="windows.length" class="account-usage live">
    <div class="usage-windows">
      <div v-for="w in windows" :key="w.kind" class="usage-window">
        <div class="usage-window-head"><span class="usage-window-label">{{ WINDOW_LABEL[w.kind] || w.kind }}</span>
          <UsageMeter :percent="w.used_percent" /><b>{{ Math.round(w.used_percent) }}%</b></div>
        <div v-if="w.reset_at" class="usage-window-reset">{{ relativeReset(w.reset_at, now) }}</div>
      </div>
    </div>
    <div class="usage-foot">{{ fetchedAgo }}<span v-if="stale"> · 数据可能已过期，请刷新</span><span v-if="row.plan"> · {{ row.plan }}</span></div>
  </div>
  <template v-else>
    <p v-if="manual !== null || row.usage?.reset_at" class="account-usage">
      <UsageMeter :percent="manual ?? 0" /> 本月已用 <b>{{ manual === null ? '未统计' : manual + '%' }}</b><span v-if="row.usage?.reset_at"> · 重置 {{ row.usage.reset_at }}</span><span v-if="row.usage?.updated_at"> · 更新于 {{ String(row.usage.updated_at).slice(0, 16).replace('T', ' ') }}</span>
    </p>
    <p v-if="statusText && showStatus" class="account-usage-note" :class="{ stale }">{{ statusText }}<span v-if="stale && manual === null"> · 点击「刷新用量」重新读取</span></p>
    <p v-else-if="!manual && manual !== 0 && !row.usage?.reset_at && stale" class="account-usage-note stale">数据已过期 · 点击「刷新用量」重新读取</p>
  </template>
</template>
