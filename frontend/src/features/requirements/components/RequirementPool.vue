<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import PriorityTag from '../../../shared/components/PriorityTag.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import RequirementFilters from './RequirementFilters.vue'
import { useRequirements } from '../context'
import { STAGE_LABEL, type Requirement } from '../domain'

/* 需求池: same data source as 我的需求, read-mostly. Product managers follow a requirement to pull it
 * into their list; a followed requirement is highlighted and gets a「关注」badge. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = useRequirements()
const filters = ref<Record<string, string>>({})
const rows = computed(() => {
  if (!store.live) return store.pool
  const { stage, product, archived, q } = filters.value
  const query = q?.toLowerCase().trim()
  return (archived === '1' ? store.requirements : store.pool)
    .filter(r => (!stage || r.stage === stage) && (!product || r.productId === product) &&
      (!query || [r.code, r.title, r.owner].some(v => v.toLowerCase().includes(query))))
})
function toggle(req: Requirement) {
  if (store.live) return
  store.requirements = store.requirements.map(r => r.id === req.id ? { ...r, followed: !r.followed } : r)
}
</script>
<template>
  <div class="page">
    <header class="between sub-head"><h2>需求池</h2><span class="muted">共 {{ rows.length }} 条 · {{ store.live ? '本机各阶段需求' : '示例需求' }}</span></header>
    <RequirementFilters v-if="store.live" :filters="filters" mode="pool" @change="filters = $event" @reset="filters = {}" @create="store.open('edit', { kind: 'edit', id: 'new' })" />
    <ul class="req-pool">
      <li v-for="r in rows" :key="r.id" :class="{ followed: r.followed }">
        <button type="button" class="pool-main" @click="store.open('requirement', { kind: 'requirement', id: r.id })">
          <span class="mono">{{ r.code }}</span><span v-if="r.archived" class="tag">已归档</span><strong>{{ r.title || '（未命名）' }}</strong>
          <span class="muted">{{ store.productName(r.productId) }} · {{ store.projectName(r.projectId) }}</span>
        </button>
        <PriorityTag :value="r.priority" />
        <span class="tag" :class="r.stage">{{ STAGE_LABEL[r.stage] }}</span>
        <span class="muted">{{ r.owner || '—' }}</span>
        <button v-if="store.live" type="button" class="quiet" @click="store.open('requirement', { kind: 'requirement', id: r.id })">查看详情</button>
        <button v-else type="button" class="quiet" :class="{ on: r.followed }" @click="toggle(r)">
          <BaseIcon :path="r.followed ? (icons.check || '') : (icons.plus || '')" />{{ r.followed ? '已关注' : '关注' }}
        </button>
      </li>
    </ul>
    <EmptyState v-if="!rows.length" title="需求池为空" text="调整筛选条件，或新建一条需求。" />
  </div>
</template>
