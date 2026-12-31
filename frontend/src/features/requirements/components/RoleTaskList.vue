<script setup lang="ts">
import { computed } from 'vue'
import RequirementList from './RequirementList.vue'
import RequirementFilters from './RequirementFilters.vue'
import { useRequirements } from '../context'

const props = defineProps<{ icons: Record<string, string>; role: 'ui' | 'qa' | 'dev' }>()
const store = useRequirements()
// Live development snapshots already contain only the current developer's requirements.
// A synced task may still belong to a draft, before the local development stage.
const personal = computed(() => store.live && props.role === 'dev')
const tab = computed(() => store.filters.tab === 'all' || (personal.value && !store.filters.tab) ? 'all' : 'mine')
const rows = computed(() => store.requirements.filter(r => {
  const f = store.filters
  if (r.archived) return false
  if (tab.value !== 'all' && (r.stage !== props.role || r.handoff?.canWork === false)) return false
  if (f.stage && r.stage !== f.stage) return false
  if (f.product && r.productId !== f.product) return false
  const q = f.q?.trim().toLowerCase()
  return !q || [r.code, r.title, r.owner].some(v => v.toLowerCase().includes(q))
}))
const activeBugs = computed(() => store.bugs.filter(b => b.status === 'active' && rows.value.some(r => r.id === b.reqId)))
const title = computed(() => ({ ui: '我的设计任务', qa: '我的测试任务', dev: store.live ? '需求协作' : '我的任务' }[props.role]))
const hint = computed(() => ({ ui: '提交设计稿后，需求进入研发阶段。', qa: '登记 Bug 后可将需求退回研发。', dev: '完成研发任务并解决相关 Bug 后，可以提测。' }[props.role]))
const tabFor = computed(() => ({ ui: 'UI 设计', qa: '测试验收', dev: '研发任务' }[props.role]))
function setTab(next: 'mine' | 'all') {
  const filters: Record<string, string> = { ...store.filters, tab: next }
  delete filters.stage
  store.filters = filters
}
function setFilters(filters: Record<string, string>) {
  if (filters.stage && filters.stage !== props.role) filters.tab = 'all'
  store.filters = filters
}
</script>
<template>
  <div class="page">
    <header class="between sub-head"><div><h2>{{ title }}</h2><p class="muted">{{ hint }}</p></div>
      <div class="row-actions"><button type="button" class="chip" :class="{ active: tab === 'mine' }" @click="setTab('mine')">当前阶段</button><button type="button" class="chip" :class="{ active: tab === 'all' }" @click="setTab('all')">{{ personal ? '与我相关' : '全部需求' }}</button></div></header>
    <RequirementFilters :filters="store.filters" mode="pool" readonly @change="setFilters" @reset="store.filters = {}" />
    <div class="role-list">
      <RequirementList :icons="icons" :rows="rows" mode="pool" readonly :product-name="store.productName" :project-name="store.projectName" :selected-id="store.detail?.id"
        @open="id => store.open('requirement', { kind: 'requirement', id, tab: tabFor })" />
    </div>
    <section v-if="role === 'dev'" class="dev-bugs">
      <h3>与我相关的 Bug</h3>
      <ul class="bug-list">
        <li v-for="b in activeBugs" :key="b.id"><span class="prio" :class="'p' + b.severity">严重{{ b.severity }}</span><strong>{{ b.title }}</strong>
          <button type="button" class="link" @click="store.open('requirement', { kind: 'requirement', id: b.reqId, tab: '测试验收' })">{{ store.requirements.find(r => r.id === b.reqId)?.code }}</button></li>
        <li v-if="!activeBugs.length" class="muted">没有待处理的 Bug。</li>
      </ul>
    </section>
  </div>
</template>
