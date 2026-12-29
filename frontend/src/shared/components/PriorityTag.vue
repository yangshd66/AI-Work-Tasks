<script setup lang="ts">
import { computed } from 'vue'

/** Priority / severity pill. ZenTao priorities are 1–4 (1 = highest); severity 1–4 the same way.
 * Higher numbers are quieter so a busy list still reads top-down by urgency. */
const props = defineProps<{ value: string | number | undefined; kind?: 'pri' | 'severity' }>()
const level = computed(() => {
  const n = Number(props.value)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const tone = computed(() => (level.value <= 1 ? 'p1' : level.value === 2 ? 'p2' : level.value === 3 ? 'p3' : 'p4'))
const label = computed(() => (level.value ? `${props.kind === 'severity' ? '严重' : 'P'}${level.value}` : '—'))
</script>
<template><span class="prio" :class="tone">{{ label }}</span></template>
