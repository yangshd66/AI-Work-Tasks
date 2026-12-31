<script setup lang="ts">
import { PERSONAL_SCOPES, type PersonalScope, type ProjectTask } from '../types'

defineProps<{ groups: Record<PersonalScope, ProjectTask[]>; current: PersonalScope }>()
defineEmits<{ (e: 'change', scope: PersonalScope): void }>()
</script>
<template>
  <div class="scopes personal-scopes" role="group" aria-label="我的任务范围">
    <button v-for="(label, scope) in PERSONAL_SCOPES" :key="scope" type="button"
      :aria-pressed="current === scope" :class="{ current: current === scope }"
      @click="$emit('change', scope)">{{ label }} {{ groups[scope].length }}</button>
  </div>
</template>
