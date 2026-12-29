<script setup lang="ts">
import BaseIcon from './BaseIcon.vue'
import { useIcons } from '../composables/useIcons'

const props = defineProps<{ modelValue: string; placeholder?: string; id?: string; ariaLabel?: string; icon?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const icons = useIcons()
const inputId = props.id || `search-${Math.random().toString(36).slice(2, 8)}`
</script>
<template>
  <label class="search">
    <BaseIcon :path="icons[icon || 'search'] || ''" />
    <input type="search" :id="inputId" data-vue="1" :value="modelValue" :placeholder="placeholder" :aria-label="ariaLabel || placeholder"
      @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)" />
  </label>
</template>
