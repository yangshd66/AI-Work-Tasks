<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import RequirementList from './RequirementList.vue'
import RequirementFilters from './RequirementFilters.vue'
import { usePreviewStore } from '../../preview/store'
import { STAGE_LABEL, TASK_STATUS_LABEL } from '../domain'

/* Shared list pages for the UI / QA / Dev previews. Each role sees the requirements that are in
 * its stage (UI: ui; QA: qa; Dev: dev + reopened tasks), with the same compact table and the same
 * detail page — so a design submitted as UI is immediately visible to the developer. */
const props = defineProps<{ icons: Record<string, string>; role: 'ui' | 'qa' | 'dev' }>()
const store = usePreviewStore()
const ROLE_STAGE = { ui: 'ui', qa: 'qa', dev: 'dev' } as const
const rows = computed(() => store.requirements.filter(r => {
  if (r.archived) return false
  const f = store.filters
  if (f.stage && r.stage !== f.stage) return false
  if (f.product && r.productId !== f.product) return false
  if (f.q) { const q = f.q.toLowerCase(); return [r.code, r.title].some(v => (v || '').toLowerCase().includes(q)) }
  if (store.filters.tab === 'all') return true
  if (props.role === 'dev') return r.stage === 'dev' || (r.stage === 'qa' && store.tasksOf(r.id).some(t => (t.kind === 'frontend' || t.kind === 'backend') && t.status === 'reopened'))
  return r.stage === ROLE_STAGE[props.role]
}))
const tab = ref<'mine' | 'all'>('mine')
const title = computed(() => ({ ui: '我的设计任务', qa: '我的测试任务', dev: '我的任务' }[props.role]))
const hint = computed(() => ({ ui: '处于「UI 设计」阶段的需求；提交设计后进入研发。', qa: '处于「测试中」阶段的需求；登记 Bug 可退回研发。', dev: '处于「研发中」的需求；被退回的任务会重新出现。' }[props.role]))
const taskKind = computed(() => (props.role === 'ui' ? 'ui' : props.role === 'qa' ? 'test' : null))
const taskOf = (reqId: string) => store.tasksOf(reqId).find(t => (taskKind.value ? t.kind === taskKind.value : t.kind === 'frontend' || t.kind === 'backend'))
const subtitle = (r: { id: string }) => { const t = taskOf(r.id); return t ? `${t.title.split(' · ').pop()} · ${t.owner || '待定'} · ${t.estimate}h · ${TASK_STATUS_LABEL[t.status]}` : '尚未拆分任务' }
function setTab(next: 'mine' | 'all') { tab.value = next; store.filters = { ...store.filters, tab: next } }
</script>
<template>
  <div class="page">
    <header class="between sub-head"><div><h2>{{ title }}</h2><p class="muted">{{ hint }}</p></div>
      <div class="row-actions"><button type="button" class="chip" :class="{ active: tab === 'mine' }" @click="setTab('mine')">与我相关</button><button type="button" class="chip" :class="{ active: tab === 'all' }" @click="setTab('all')">全部需求</button></div></header>
    <RequirementFilters :filters="store.filters" mode="pool" @change="store.filters = $event" @reset="store.filters = {}">
      <template #create><span /></template>
    </RequirementFilters>
    <div class="role-list">
      <RequirementList :icons="icons" :rows="rows" mode="pool" :product-name="store.productName" :project-name="store.projectName" :selected-id="store.detail?.id"
        @open="id => store.open('requirement', { kind: 'requirement', id })" @edit="() => {}" @duplicate="() => {}" @follow="() => {}" @archive="() => {}" />
    </div>
    <section v-if="role === 'dev'" class="dev-bugs">
      <h3>与我相关的 Bug</h3>
      <ul class="bug-list">
        <li v-for="b in store.bugs.filter(x => x.status === 'active')" :key="b.id"><span class="prio" :class="'p' + b.severity">严重{{ b.severity }}</span><strong>{{ b.title }}</strong>
          <button type="button" class="link" @click="store.open('requirement', { kind: 'requirement', id: b.reqId, tab: '测试验收' })">{{ store.requirements.find(r => r.id === b.reqId)?.code }}</button></li>
        <li v-if="!store.bugs.some(x => x.status === 'active')" class="muted">没有待处理的 Bug。</li>
      </ul>
    </section>
  </div>
</template>
