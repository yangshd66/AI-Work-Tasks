<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import PriorityTag from '../../../shared/components/PriorityTag.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import { usePreviewStore } from '../../preview/store'
import { STAGE_LABEL, type Requirement } from '../domain'

/* 需求池: same data source as 我的需求, read-mostly. Product managers follow a requirement to pull it
 * into their list; a followed requirement is highlighted and gets a「关注」badge. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = usePreviewStore()
const rows = computed(() => store.pool.filter(r => !r.followed || true))
function toggle(req: Requirement) {
  store.requirements = store.requirements.map(r => r.id === req.id ? { ...r, followed: !r.followed } : r)
}
</script>
<template>
  <div class="page">
    <header class="between sub-head"><h2>需求池</h2><span class="muted">共 {{ rows.length }} 条 · 按产品汇总有权限的禅道需求</span></header>
    <ul class="req-pool">
      <li v-for="r in rows" :key="r.id" :class="{ followed: r.followed }">
        <button type="button" class="pool-main" @click="store.open('requirement', { kind: 'requirement', id: r.id })">
          <span class="mono">{{ r.code }}</span><strong>{{ r.title || '（未命名）' }}</strong>
          <span class="muted">{{ store.productName(r.productId) }} · {{ store.projectName(r.projectId) }}</span>
        </button>
        <PriorityTag :value="r.priority" />
        <span class="tag" :class="r.stage">{{ STAGE_LABEL[r.stage] }}</span>
        <span class="muted">{{ r.owner || '—' }}</span>
        <button type="button" class="quiet" :class="{ on: r.followed }" @click="toggle(r)">
          <BaseIcon :path="r.followed ? (icons.check || '') : (icons.plus || '')" />{{ r.followed ? '已关注' : '关注' }}
        </button>
      </li>
    </ul>
    <EmptyState v-if="!rows.length" title="需求池为空" text="当前账号有权限的禅道需求会显示在这里。" />
  </div>
</template>
