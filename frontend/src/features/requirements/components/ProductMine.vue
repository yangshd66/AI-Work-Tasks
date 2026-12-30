<script setup lang="ts">
import { computed } from 'vue'
import RequirementList from './RequirementList.vue'
import RequirementFilters from './RequirementFilters.vue'
import { usePreviewStore } from '../../preview/store'
import { bucketOf, type Bucket } from '../domain'

/* 我的需求: the compact list with the filter bar. The dashboard writes ``filters.bucket`` before
 * opening this page so the number the user clicked is the list they land on. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = usePreviewStore()
const rows = computed(() => store.mine.filter(r => {
  const f = store.filters
  if (f.archived !== '1' && r.archived) return false
  if (f.stage && r.stage !== f.stage) return false
  if (f.product && r.productId !== f.product) return false
  if (f.bucket && bucketOf(r, store.today) !== (f.bucket as Bucket)) return false
  if (f.q) { const q = f.q.toLowerCase(); return [r.code, r.title, r.owner].some(v => (v || '').toLowerCase().includes(q)) }
  return true
}))
const bucketLabel = computed(() => store.filters.bucket ? ({ incomplete: '待完善需求', review: '待评审需求', handoff: '待交接需求', rejected: '被退回需求', acceptance: '待验收需求', due: '临近截止' } as Record<string, string>)[store.filters.bucket] : '')
</script>
<template>
  <div class="page">
    <header class="between sub-head">
      <h2>我的需求 <span v-if="bucketLabel" class="tag product">{{ bucketLabel }}</span> <span class="muted">{{ rows.length }} 条</span></h2>
    </header>
    <RequirementFilters :filters="store.filters" mode="mine" @change="store.filters = $event" @reset="store.filters = {}" @create="store.open('edit', { kind: 'edit', id: 'new' })" />
    <RequirementList :icons="icons" :rows="rows" mode="mine" :product-name="store.productName" :project-name="store.projectName" :selected-id="store.detail?.id"
      @open="id => store.open('requirement', { kind: 'requirement', id })" @edit="id => store.open('edit', { kind: 'edit', id })" @duplicate="id => store.duplicate(store.requirements.find(r => r.id === id)!)"
      @archive="(id, v) => store.archive(store.requirements.find(r => r.id === id)!, v)" @follow="() => {}" />
  </div>
</template>
