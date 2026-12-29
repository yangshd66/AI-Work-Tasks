<script setup lang="ts">
/** The legacy ``.blank`` block: a headline, one line of explanation and optional action buttons
 * (buttons keep ``data-action`` so the legacy dispatcher still handles them). */
defineProps<{ title: string; text?: string; icon?: string }>()
</script>
<template>
  <div class="blank">
    <slot name="art" />
    <h2>{{ title }}</h2>
    <p v-if="text">{{ text }}</p>
    <div v-if="$slots.default" class="actions"><slot /></div>
  </div>
</template>
