<script setup lang="ts">
import { computed } from 'vue'
import { meterTone } from '../selectors'

/* Same markup as the legacy meterHTML(): one .meter component shared by status bar, cards and
 * hover cards; colour follows usage (<60 accent, <85 warn, else danger). */
const props = withDefaults(defineProps<{ percent: number; thin?: boolean; done?: boolean }>(), { thin: false, done: false })
const n = computed(() => Math.max(0, Math.min(100, Math.round(Number(props.percent) || 0))))
const tone = computed(() => (props.done ? 'done' : meterTone(n.value)))
</script>
<template>
  <span class="meter" :class="{ thin }" :data-tone="tone || undefined" role="progressbar"
    :aria-valuenow="n" aria-valuemin="0" aria-valuemax="100" aria-hidden="true"><i :style="{ width: n + '%' }"></i></span>
</template>
