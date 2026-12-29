<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import SyncStatus from '../../../shared/components/SyncStatus.vue'
import { useIcons } from '../../../shared/composables/useIcons'
import type { DashboardView } from '../types'

const props = defineProps<{ view: DashboardView; syncing: boolean; syncError: string; updatedAt: number }>()
const emit = defineEmits<{ sync: [] }>()
const icons = useIcons()
const roleLine = computed(() => (props.view.roleName ? `${props.view.dateLabel} · ${props.view.roleName}视角` : props.view.dateLabel))
</script>
<template>
  <section class="hero">
    <div>
      <p class="eyebrow">{{ roleLine }}</p>
      <h2>{{ view.heroTitle }}</h2>
      <p>{{ view.heroText }}</p>
    </div>
    <div class="actions">
      <SyncStatus :syncing="syncing" :error="syncError" :updated-at="updatedAt" :summary="view.sync.summary" />
      <button type="button" class="quiet" :disabled="syncing" @click="emit('sync')">
        <BaseIcon :path="icons.sync || ''" />{{ syncing ? '同步中…' : '同步禅道' }}
      </button>
    </div>
  </section>
</template>
