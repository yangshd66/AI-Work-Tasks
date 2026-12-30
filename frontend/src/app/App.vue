<script setup lang="ts">
import { computed } from 'vue'
import MainLayout from '../layouts/MainLayout.vue'
import SettingsLayout from '../layouts/SettingsLayout.vue'
import { useShellStore } from './shellStore'

/* Root of the Vue workbench. Two layouts share one instance: the main frame (navigation + status
 * bar) and the settings center (own left nav with a「返回」button, no main menu). Switching between
 * them — and between pages — never tears the root down, so shared Pinia state, the Vue chat stream
 * and the mounted feature pages survive navigation. ``#content`` and ``#page-actions`` are filled by
 * the legacy shell (one renderer per region); ``settings-body`` is the slot the settings pages
 * render into. */
const props = defineProps<{ icons: Record<string, string> }>()
const shell = useShellStore()
const inSettings = computed(() => shell.page === 'settings')
</script>
<template>
  <SettingsLayout v-if="inSettings" :icons="icons" />
  <MainLayout v-else :icons="icons" />
</template>
