<script setup lang="ts">
defineProps<{ url?: string; label?: string; version?: string }>()
</script>
<template>
  <a v-if="url && /^https?:\/\//i.test(url)" :href="url" target="_blank" rel="noopener noreferrer">{{ label || url }}<em v-if="version"> {{ version }}</em></a>
  <span v-else>{{ label || url }} {{ version }}</span>
</template>
