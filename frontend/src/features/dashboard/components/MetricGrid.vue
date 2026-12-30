<script setup lang="ts">
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'
import type { Metric } from '../types'

/** Metric cards. A card with a ``link`` is a button that navigates (the shell opens the page with the
 * scope / week preselected); one without is a plain tile. The parent supplies the grid container.
 *
 * The ``score`` card is special: Vue renders the button (so the whole card is clickable and the
 * route goes through the shell) and leaves a ``#score-slot`` child that the legacy shell fills with
 * the live score — the ZenTao request behind it can take ~90s and must not block the dashboard. */
defineProps<{ metrics: Metric[] }>()
const icons = useIcons()
</script>
<template>
  <template v-for="m in metrics" :key="m.id">
    <button v-if="m.link && m.id === 'score'" id="score-card" type="button" class="metric score" data-action="dashboard-metric"
      :data-page="m.link.page" title="查看能力评分明细">
      <span class="chip-icon"><BaseIcon :path="icons[m.icon] || ''" /></span>
      <div id="score-slot"><small>{{ m.label }}</small><strong>—</strong><p>{{ m.note }}</p></div>
    </button>
    <button v-else-if="m.link" type="button" class="metric" :class="m.tone" data-action="dashboard-metric"
      :data-page="m.link.page" :data-scope="m.link.scope || ''" :data-week="m.link.week || ''" :title="`查看${m.label}`">
      <span class="chip-icon"><BaseIcon :path="icons[m.icon] || ''" /></span>
      <div><small>{{ m.label }}</small><strong>{{ m.value }}</strong><p>{{ m.note }}</p></div>
    </button>
    <div v-else class="metric" :class="m.tone">
      <span class="chip-icon"><BaseIcon :path="icons[m.icon] || ''" /></span>
      <div><small>{{ m.label }}</small><strong>{{ m.value }}</strong><p>{{ m.note }}</p></div>
    </div>
  </template>
</template>
