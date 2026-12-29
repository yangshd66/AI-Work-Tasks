<script setup lang="ts">
defineProps<{ text: string }>()
</script>
<template><div class="blank loading"><div class="loading-line"><span class="spinner"></span><span>{{ text }}</span></div></div></template>
