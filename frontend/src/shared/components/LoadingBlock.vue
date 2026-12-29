<script setup lang="ts">
/** Inline「加载中」line (legacy ``.loading``); used inside list panes instead of a full-page spinner. */
defineProps<{ text?: string }>()
</script>
<template><div class="loading-line"><span class="spinner"></span><span>{{ text || '正在读取…' }}</span></div></template>
