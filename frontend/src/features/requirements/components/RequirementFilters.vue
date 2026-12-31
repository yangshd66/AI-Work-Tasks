<script setup lang="ts">
import { computed } from 'vue'
import { useRequirements } from '../context'
import { BUCKET_LABEL, REQ_STAGES, type Bucket } from '../domain'

/* Filter bar above the requirement lists: text, stage, bucket (from the dashboard), product, archived.
 * Writes go straight into the current workspace's ``filters`` so the dashboard → list hand-off and the
 * detail → back path keep the same state. Native selects / inputs upgrade automatically to Shoelace
 * through components.js (date inputs included). */
const store = useRequirements()
const props = defineProps<{ readonly?: boolean; filters: Record<string, string>; mode: 'mine' | 'pool' }>()
const emit = defineEmits<{ change: [next: Record<string, string>]; create: []; reset: [] }>()
const buckets = computed(() => (Object.keys(BUCKET_LABEL) as Bucket[]).filter(b => b !== 'due' || props.mode === 'mine'))
function set(key: string, value: string) {
  const next = { ...props.filters }
  if (value) next[key] = value
  else delete next[key]
  emit('change', next)
}
</script>
<template>
  <div class="req-filters" data-vue="1">
    <label class="grow"><span class="sr-only">搜索需求</span>
      <input type="search" data-vue="1" placeholder="搜索编号 / 名称 / 负责人" :value="filters.q || ''" @input="set('q', ($event.target as HTMLInputElement).value)" /></label>
    <label><span>阶段</span>
      <select data-vue="1" :value="filters.stage || ''" @change="set('stage', ($event.target as HTMLSelectElement).value)">
        <option value="">全部阶段</option>
        <option v-for="s in REQ_STAGES" :key="s.key" :value="s.key">{{ s.label }}</option>
      </select></label>
    <label v-if="mode === 'mine'"><span>待处理</span>
      <select data-vue="1" :value="filters.bucket || ''" @change="set('bucket', ($event.target as HTMLSelectElement).value)">
        <option value="">全部</option>
        <option v-for="b in buckets" :key="b" :value="b">{{ BUCKET_LABEL[b] }}</option>
      </select></label>
    <label><span>产品</span>
      <select data-vue="1" :value="filters.product || ''" @change="set('product', ($event.target as HTMLSelectElement).value)">
        <option value="">全部产品</option>
        <option v-for="p in store.products" :key="p.id" :value="p.id">{{ p.name }}</option>
      </select></label>
    <label v-if="!readonly" class="check"><input type="checkbox" data-vue="1" :checked="filters.archived === '1'" @change="set('archived', ($event.target as HTMLInputElement).checked ? '1' : '')" /><span>含已归档</span></label>
    <button v-if="Object.keys(filters).length" type="button" class="quiet" @click="emit('reset')">清除筛选</button>
    <button v-if="!readonly" type="button" class="primary" :disabled="store.busy" @click="emit('create')"><slot name="create">新建需求</slot></button>
  </div>
</template>
