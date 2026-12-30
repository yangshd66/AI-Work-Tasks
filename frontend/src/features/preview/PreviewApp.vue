<script setup lang="ts">
import { computed } from 'vue'
import EmptyState from '../../shared/components/EmptyState.vue'
import { ROLE_PAGES, SHARED_PAGES } from '../roles'
import { usePreviewStore, type PreviewStore } from './store'
import { DEMO_PRODUCTS } from './demo'
import ProductHome from '../requirements/components/ProductHome.vue'
import ProductMine from '../requirements/components/ProductMine.vue'
import RequirementPool from '../requirements/components/RequirementPool.vue'
import RequirementDetail from '../requirements/components/RequirementDetail.vue'
import RequirementEdit from '../requirements/components/RequirementEdit.vue'
import RoleHome from '../requirements/components/RoleHome.vue'
import RoleTaskList from '../requirements/components/RoleTaskList.vue'
import SplitTasks from '../requirements/components/SplitTasks.vue'

/* Role preview body. The legacy shell mounts it on ``#content`` while the preview is active and
 * stops rendering its own pages; the frame (role menu,「角色预览 · 示例数据」strip, exit) lives in
 * MainLayout. This component owns the content area: a secondary menu for the previewed role's
 * sub-pages when it helps (product manager), the page body, and the notice layer. Every page reads
 * one shared preview store. */
const props = defineProps<{ icons: Record<string, string> }>()
const store: PreviewStore = usePreviewStore()
const role = computed(() => store.role)
const pages = computed(() => [...ROLE_PAGES[role.value], ...SHARED_PAGES])
const isSub = (p: { key: string }) => ['requirement', 'edit', 'split'].includes(store.page) && (p.key === 'mine' || p.key === 'designs' || p.key === 'tests' || p.key === 'tasks')
const projects = computed(() => DEMO_PRODUCTS.map(p => ({ ...p, open: store.requirements.filter(r => r.productId === p.id && !r.archived).length })))
const editingId = computed(() => store.detail?.id || '')
/** After a save the edit page gives way to the detail of the saved (or freshly created) requirement. */
function saved() {
  const id = editingId.value === 'new' ? store.requirements[0]?.id || '' : editingId.value
  store.open('requirement', { kind: 'requirement', id })
}
</script>
<template>
  <div class="preview-root" :class="'role-' + role">
    <nav v-if="role === 'product'" class="pv-subnav" aria-label="产品经理页面">
      <button v-for="p in pages.filter(x => x.group === 'work' && x.key !== 'home' && x.key !== 'projects')" :key="p.key" type="button" class="chip" :class="{ active: isSub(p) || store.page === p.key }" @click="store.open(p.key)">{{ p.label }}</button>
      <span class="muted">{{ store.requirements.filter(r => !r.archived).length }} 条需求 · {{ store.tasks.length }} 个任务</span>
    </nav>
    <p v-if="store.notice" class="notice" :class="{ error: store.notice.error }" role="status">{{ store.notice.text }} <button type="button" class="link" @click="store.notice = null">关闭</button></p>

    <template v-if="role === 'product'">
      <ProductHome v-if="store.page === 'home'" :icons="icons" />
      <ProductMine v-else-if="store.page === 'mine' && !store.detail" :icons="icons" />
      <RequirementPool v-else-if="store.page === 'pool' && !store.detail" :icons="icons" />
      <section v-else-if="store.page === 'projects'" class="page"><h2>项目</h2>
        <p class="muted">产品 → 项目（禅道执行）。需求挂在项目下，任务继承产品配置。</p>
        <ul class="pv-projects"><li v-for="p in projects" :key="p.id"><strong>{{ p.name }}</strong><span class="muted">{{ p.executions.map(e => e.name).join(' · ') }}</span><span class="tag product">{{ p.open }} 个进行中需求</span>
          <button type="button" class="link" @click="store.filters = { product: p.id }; store.open('mine')">查看需求</button></li></ul></section>
    </template>
    <template v-else-if="['ui', 'qa', 'dev'].includes(role)">
      <RoleHome v-if="store.page === 'home'" :icons="icons" :role="role" />
      <RoleTaskList v-else-if="['designs', 'tests', 'tasks', 'bugs'].includes(store.page) && !store.detail" :icons="icons" :role="role" />
      <section v-else-if="store.page === 'projects'" class="page"><EmptyState title="项目" text="研发视角下复用现有项目页；预览中仅展示示例需求。" /></section>
    </template>

    <RequirementDetail v-if="store.detail?.kind === 'requirement'" :key="store.detail.id + (store.detail.tab || '')" :icons="icons" :req-id="store.detail.id" :initial-tab="store.detail.tab" />
    <RequirementEdit v-else-if="store.detail?.kind === 'edit'" :key="store.detail.id" :icons="icons" :req-id="store.detail.id" @close="store.goBack()" @saved="saved" />
    <SplitTasks v-else-if="store.detail?.kind === 'split'" :icons="icons" :req="store.requirement || store.requirements[0]!" @close="store.open('requirement', { kind: 'requirement', id: store.detail?.id })" @submitted="store.open('requirement', { kind: 'requirement', id: store.detail?.id, tab: '研发任务' })" />
    <EmptyState v-if="store.page === 'sessions'" title="会话" text="会话页在预览中沿用当前工作台的真实会话，不使用示例数据。" />
  </div>
</template>
