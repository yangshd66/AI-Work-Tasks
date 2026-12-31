<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { planRows, type Inbox, type InboxItem, type InboxRuntime, type PlanFilter } from './api'

const props = defineProps<{ snapshot: Inbox; transport: InboxRuntime['transport']; disabled: boolean; filter: PlanFilter }>()
const emit = defineEmits<{ open: [item: InboxItem] }>()
const plan = computed(() => props.snapshot.plan && planRows(props.snapshot.plan, props.filter).slice(0, 12))
const choices = computed(() => {
  if (plan.value) return plan.value.map(r => r.item)
  const unique = new Map<string, InboxItem>()
  for (const item of props.snapshot.items) {
    if (item.target === 'sync' || !['todo','confirm','risk'].includes(item.kind)) continue
    const key = JSON.stringify([item.target, item.key, item.target === 'hours' ? item.time : ''])
    if (!unique.has(key)) unique.set(key, item)
    if (unique.size === 12) break
  }
  return [...unique.values()]
})
const running = ref(false), failed = ref(false)
const answer = ref<{ id: string; reason: string }>()
const choice = computed(() => choices.value.find(i => i.id === answer.value?.id))
let sequence = 0
watch(() => JSON.stringify([props.snapshot.token, props.snapshot.today, props.filter, plan.value ?? choices.value]), () => {
  sequence++
  running.value = failed.value = false
  answer.value = undefined
})
onBeforeUnmount(() => { sequence++ })
async function recommend() {
  if (running.value || props.disabled) return
  const ticket = ++sequence
  running.value = true
  failed.value = false
  answer.value = undefined
  try {
    const result = await props.transport('requirements-inbox-advice', {
      ids: choices.value.map(i => i.id), token: props.snapshot.token,
      ...(plan.value && { plan_filter: props.filter })
    }) as { id?: unknown; reason?: unknown }
    if (ticket !== sequence) return
    if (typeof result?.id !== 'string' || typeof result.reason !== 'string'
        || !result.reason.trim() || !choices.value.some(i => i.id === result.id)) throw Error()
    answer.value = { id: result.id, reason: result.reason }
  } catch {
    if (ticket === sequence) failed.value = true
  } finally {
    if (ticket === sequence) running.value = false
  }
}
</script>
<template>
  <div v-if="choices.length > 1" class="wi-advice" aria-live="polite">
    <button type="button" class="link" :disabled="disabled || running" @click="recommend">
      {{ running ? '正在排序…' : answer || failed ? '重新排序' : 'AI 帮我排优先级' }}
    </button>
    <template v-if="answer && choice">
      <button type="button" class="link" :disabled="disabled" @click="emit('open', choice)">先处理「{{ choice.title }}」</button>
      <span>{{ answer.reason }}</span>
    </template>
    <span v-else-if="failed">未能获取 AI 建议，仍可按下方提示处理。请检查 Codex 配置或刷新待办。</span>
    <span v-else>仅提供前 {{ choices.length }} 项的类型、优先级、时限{{ plan ? '及交接和阻塞标记' : '' }}。</span>
  </div>
</template>
