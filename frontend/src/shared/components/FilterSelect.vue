<script setup lang="ts">
/** One native ``<select>`` in the legacy ``.filters`` grid. ``options`` is ``[value, label]``; an empty
 * value renders the "all" choice. Kept native (not Shoelace) inside dense filter rows so the control
 * matches the legacy height/typography; Shoelace ``<sl-select>`` is used for standalone pickers. */
defineProps<{ modelValue: string; options: [string, string][]; label: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
</script>
<template>
  <select :value="modelValue" :aria-label="label" :disabled="disabled" @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)">
    <option v-for="[value, text] in options" :key="value" :value="value">{{ text }}</option>
  </select>
</template>
