<script setup lang="ts">
import BaseIcon from './BaseIcon.vue'
defineProps<{ action: string; label: string; actionId?: string; variant?: string; iconPath?: string }>()
</script>
<template><button type="button" :class="variant || ''" :data-action="action" :data-id="actionId"><BaseIcon v-if="iconPath" :path="iconPath" />{{ label }}</button></template>
