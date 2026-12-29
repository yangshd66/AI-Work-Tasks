<script setup lang="ts">
import { computed } from 'vue'

/** Small status pill that reuses the legacy ``.tag`` + tone classes so it matches every other list.
 * ``tone`` is the legacy tone class (``product``/``ui``/``dev``/``qa``/``release``/``done``/``wait``/
 * ``pause``/``cancel``/``doing``/``closed``); unknown tones fall back to the accent tint. */
const props = defineProps<{ label: string; tone?: string }>()
const cls = computed(() => ['tag', props.tone || 'wait'].join(' '))
</script>
<template><span :class="cls">{{ label }}</span></template>
