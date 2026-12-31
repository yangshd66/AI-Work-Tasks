<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import PriorityTag from '../../../shared/components/PriorityTag.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import { RECEIPT_LABEL, STAGE_LABEL, type Requirement } from '../domain'

/* Compact requirement list: number, title, product, project, priority, stage, owner, due, actions.
 * Sortable columns; clicking the row opens the detail drawer (parent decides). Used by both 我的需求
 * and 需求池 (same data source, different default filter). Names are resolved by the parent so the
 * list never guesses a product from a title. */
const props = defineProps<{
  icons: Record<string, string>; rows: Requirement[]; readonly?: boolean; busy?: boolean; loading?: boolean; error?: string; selectedId?: string; mode: 'mine' | 'pool'
  productName: (id: string) => string; projectName: (id: string) => string
}>()
const emit = defineEmits<{ open: [id: string]; edit: [id: string]; duplicate: [id: string]; archive: [id: string, value: boolean]; follow: [id: string]; retry: [] }>()
type SortKey = 'code' | 'priority' | 'stage' | 'due'
const sort = ref<{ key: SortKey; dir: 1 | -1 }>({ key: 'code', dir: 1 })
const stageOrder = Object.fromEntries(Object.keys(STAGE_LABEL).map((k, i) => [k, i])) as Record<string, number>
const sorted = computed(() => [...props.rows].sort((a, b) => {
  const k = sort.value.key
  const va = k === 'priority' ? a.priority : k === 'stage' ? (stageOrder[a.stage] ?? 0) : ((a as unknown as Record<string, string>)[k] || '')
  const vb = k === 'priority' ? b.priority : k === 'stage' ? (stageOrder[b.stage] ?? 0) : ((b as unknown as Record<string, string>)[k] || '')
  return (va < vb ? -1 : va > vb ? 1 : 0) * sort.value.dir
}))
function toggle(key: SortKey) { sort.value = sort.value.key === key ? { key, dir: sort.value.dir === 1 ? -1 : 1 } : { key, dir: 1 } }
const arrow = (key: SortKey) => (sort.value.key === key ? (sort.value.dir === 1 ? '↑' : '↓') : '')
</script>
<template>
  <div class="req-list-wrap">
    <p v-if="error" class="warning" role="alert">{{ error }} <button type="button" class="text" @click="emit('retry')">重试</button></p>
    <div v-if="loading" class="blank loading"><div class="loading-line"><span class="spinner"></span><span>正在读取需求…</span></div></div>
    <EmptyState v-else-if="!sorted.length" :title="mode === 'mine' ? '没有匹配的需求' : '需求池为空'" :text="readonly ? '调整筛选条件，或等待上游交接。' : '调整筛选条件，或新建一条需求。'">
      <slot name="empty" />
    </EmptyState>
    <div v-else class="table-scroll">
      <table class="req-table">
        <thead><tr>
          <th><button type="button" class="sort" data-vue="1" @click="toggle('code')">需求编号 {{ arrow('code') }}</button></th>
          <th>需求名称</th>
          <th>所属产品</th><th>所属项目</th>
          <th><button type="button" class="sort" data-vue="1" @click="toggle('priority')">优先级 {{ arrow('priority') }}</button></th>
          <th><button type="button" class="sort" data-vue="1" @click="toggle('stage')">当前阶段 {{ arrow('stage') }}</button></th>
          <th>负责人</th>
          <th><button type="button" class="sort" data-vue="1" @click="toggle('due')">计划完成 {{ arrow('due') }}</button></th>
          <th>操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="r in sorted" :key="r.id" :class="{ selected: r.id === selectedId, archived: r.archived }" @click="emit('open', r.id)">
            <td class="mono">{{ r.code }}</td>
            <td class="title-cell"><button type="button" class="link" :title="r.title">{{ r.title || '（未命名）' }}</button><b v-if="r.rejected" class="dot" title="被退回"></b><span v-if="r.archived" class="tag">已归档</span></td>
            <td>{{ productName(r.productId) }}</td><td>{{ projectName(r.projectId) }}</td>
            <td><PriorityTag :value="r.priority" /></td>
            <td><span class="tag" :class="r.stage">{{ STAGE_LABEL[r.stage] }}</span>
              <div v-if="r.teamRevision && r.receipt && !r.archived" class="muted">
                {{ r.receipt.mine === 'pending' ? '待我接手' : r.receipt.mine === 'accepted' ? '我已接手' : RECEIPT_LABEL[r.receipt.status] }}
                <span v-if="r.receipt.total > 1">{{ r.receipt.accepted }}/{{ r.receipt.total }}</span>
              </div>
            </td>
            <td>{{ r.owner || '—' }}</td>
            <td class="mono">{{ r.due || '—' }}</td>
            <td class="row-actions" @click.stop>
              <button type="button" class="mini" title="查看需求" @click="emit('open', r.id)"><BaseIcon :path="icons.notes || ''" /></button>
              <button v-if="!readonly && mode === 'mine' && !r.archived && r.stage !== 'done'" type="button" class="mini" :disabled="busy" title="编辑" @click="emit('edit', r.id)"><BaseIcon :path="icons.edit || ''" /></button>
              <button v-if="!readonly" type="button" class="mini" :disabled="busy" title="复制需求" @click="emit('duplicate', r.id)"><BaseIcon :path="icons.copy || ''" /></button>
              <button v-if="!readonly && mode === 'mine' && !r.archived" :disabled="busy" type="button" class="mini" title="归档" @click="emit('archive', r.id, true)"><BaseIcon :path="icons.archive || ''" /></button>
              <button v-else-if="!readonly && mode === 'mine'" :disabled="busy" type="button" class="mini" title="恢复" @click="emit('archive', r.id, false)"><BaseIcon :path="icons.back || ''" /></button>
              <button v-if="!readonly && mode === 'pool'" type="button" class="mini" :title="r.followed ? '取消关注' : '关注'" @click="emit('follow', r.id)"><BaseIcon :path="r.followed ? (icons.check || '') : (icons.plus || '')" /></button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
