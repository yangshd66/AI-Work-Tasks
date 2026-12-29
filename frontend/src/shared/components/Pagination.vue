<script setup lang="ts">
/** "Show N more" pager: the legacy lists grow by ``rowLimit`` rows at a time and keep the scroll position,
 * which is what users expect on an infinite-scroll style list (no page numbers). */
defineProps<{ total: number; shown: number; step?: number; label?: string }>()
const emit = defineEmits<{ more: [] }>()
</script>
<template>
  <button v-if="shown < total" type="button" class="more quiet" @click="emit('more')">
    显示更多{{ label ? `（还有 ${total - shown} 条${label}）` : ` · 还有 ${total - shown} 条` }}
  </button>
  <p v-else-if="total > 8" class="hint more-end">已显示全部 {{ total }} 条</p>
</template>
