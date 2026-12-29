<script setup lang="ts">
/* Per-turn footer facts: token usage (input / output, cached & reasoning when present), first-token
 * latency and total duration. Startup / first-token / turn timing sit in a hover tip. */
import { computed } from 'vue'
import type { ChatPending, ChatTiming, ChatUsage } from '../types'
import { fmtSeconds, fmtTiming } from '../selectors'

const props = defineProps<{ usage?: ChatUsage; timing?: ChatTiming; durationMs?: number; runtime?: string; fallback?: string }>()
const parts = computed(() => {
  const u = props.usage
  const out: string[] = []
  if (u?.input_tokens) out.push(`输入 ${u.input_tokens.toLocaleString()}`)
  if (u?.output_tokens) out.push(`输出 ${u.output_tokens.toLocaleString()}`)
  if (u?.cached_input_tokens) out.push(`缓存 ${u.cached_input_tokens.toLocaleString()}`)
  if (u?.reasoning_output_tokens) out.push(`推理 ${u.reasoning_output_tokens.toLocaleString()}`)
  return out
})
const total = computed(() => props.usage?.total_tokens || ((props.usage?.input_tokens || 0) + (props.usage?.output_tokens || 0)))
const tip = computed(() => [fmtTiming(props.timing), props.runtime === 'app-server' ? '常驻连接' : props.runtime === 'cli' ? '命令行' : '', props.fallback ? `回退：${props.fallback}` : ''].filter(Boolean).join(' · '))
</script>

<template>
  <div v-if="parts.length || durationMs || total" class="chat-usage" :title="tip || undefined">
    <span v-if="total" class="chat-usage-total" :title="parts.join(' · ')">{{ total.toLocaleString() }} tokens</span>
    <span v-if="timing?.first_token_ms" class="chat-usage-item" title="首字耗时">首字 {{ fmtSeconds(timing.first_token_ms) }}</span>
    <span v-if="durationMs || timing?.turn_ms" class="chat-usage-item" title="本回合总耗时">{{ fmtSeconds(durationMs || timing?.turn_ms) }}</span>
    <span v-if="runtime === 'app-server'" class="chat-usage-item chat-usage-runtime" title="常驻 app-server 连接，无需每次启动">常驻</span>
    <span v-else-if="runtime === 'cli'" class="chat-usage-item chat-usage-runtime" title="命令行一次性运行">CLI</span>
  </div>
</template>
