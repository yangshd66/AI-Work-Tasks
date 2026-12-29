<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import UsageMeter from './UsageMeter.vue'
import { WINDOW_LABEL } from '../selectors'
import { useAccountsStore } from '../store'
import type { StripSegment } from '../types'

/* The status bar's account segment, rendered by Vue from the same store as the accounts page
 * (Antumi's UsageBar): one compact「Codex ▬▬ 16% · ▬▬ 3%」per signed-in agent that has a live
 * reading, side by side, plus one short「N 个工具」summary for the signed-in tools without one.
 * Hover uses the shell's own data-tip card (``|`` = line break). States without a number are named
 * (未登录 / 尚未获取 / 不支持 / 数据过期) instead of a fake percentage. Only segments with real
 * numbers take space on the bar, so it never wraps at a normal window width. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = useAccountsStore()
const strip = computed(() => store.strip)
const shown = computed(() => strip.value.filter(s => s.windows.length))
const quiet = computed(() => strip.value.filter(s => !s.windows.length))
const refreshing = computed(() => strip.value.some(s => s.refreshing))
const quietTip = computed(() => {
  const lines = ['已登录但没有可读取额度的工具']
  for (const s of quiet.value) lines.push(`${s.name} · ${s.account || s.statusLabel || '未获取'}`)
  lines.push('点击查看账号与额度')
  return lines.join('|')
})
const label = (s: StripSegment) => s.account || s.name
const short = (k: string) => ({ session: '5h', daily: '天', weekly: '周', monthly: '月' } as Record<string, string>)[k] || (WINDOW_LABEL[k] || k)
</script>
<template>
  <div class="sb-strip" role="status" aria-label="智能体额度">
    <button v-for="s in shown" :key="s.agent" type="button" class="sb-item sb-segment" :class="{ stale: s.stale, refreshing: s.refreshing }"
      data-action="nav" data-id="settings" data-section="accounts" :data-tip="s.tip.join('|')" :aria-label="s.name + ' ' + s.tip.slice(1).join('，')">
      <span class="sb-segment-name">{{ label(s) }}</span>
      <span v-if="s.refreshing" class="spinner"></span>
      <template v-for="w in s.windows" :key="w.kind">
        <UsageMeter :percent="w.used_percent" thin /><span class="sb-segment-pair">{{ short(w.kind) }} <b>{{ Math.round(w.used_percent) }}%</b></span>
      </template>
    </button>
    <button v-if="quiet.length" type="button" class="sb-item sb-segment muted" :class="{ refreshing }"
      data-action="nav" data-id="settings" data-section="accounts" :data-tip="quietTip" aria-label="没有可读取额度的工具">
      <span class="sb-segment-name">{{ quiet.length }} 个工具</span><span v-if="refreshing" class="spinner"></span>
    </button>
    <button v-if="!strip.length" type="button" class="sb-item" data-action="nav" data-id="settings" data-section="accounts" data-tip="还没有可显示额度的账号。|绑定或登录后底部状态栏会显示各智能体的额度。">
      <BaseIcon :path="icons.account || ''" />账号 <b>未绑定</b>
    </button>
  </div>
</template>
