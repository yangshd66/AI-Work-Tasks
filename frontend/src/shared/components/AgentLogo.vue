<script setup lang="ts">
/* Official brand mark for a coding agent (inline SVG, offline-safe, follows ``currentColor`` so both
 * themes work). Agents without a public brand glyph (WorkBuddy, custom) fall back to a shell line icon.
 * ``label`` renders the display name next to the mark for places that show「图标 + 名称」. */
import { computed } from 'vue'
import { AGENT_LABELS, AGENT_LOGOS } from '../../shared/agentLogos'

const props = withDefaults(defineProps<{ agent: string; icons?: Record<string, string>; label?: boolean; tint?: boolean }>(), { icons: () => ({}), label: false, tint: false })
const logo = computed(() => AGENT_LOGOS[props.agent])
const brand = computed(() => (logo.value?.kind === 'brand' ? logo.value.color : ''))
const name = computed(() => AGENT_LABELS[props.agent] || props.agent)
const lineIcon = computed(() => (logo.value?.kind === 'line' ? logo.value.icon : 'ai'))
const linePath = computed(() => props.icons[lineIcon.value] || props.icons.ai || '')
void brand
</script>

<template>
  <span class="agent-logo" :class="{ brand: !!brand, tinted: tint }" :data-agent="agent" :title="name">
    <svg v-if="logo?.kind === 'brand'" class="icon agent-brand" aria-hidden="true" viewBox="0 0 24 24"><path fill="currentColor" :d="logo.d" /></svg>
    <svg v-else class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="linePath" /></svg>
    <span v-if="label" class="agent-logo-name">{{ name }}</span>
  </span>
</template>
