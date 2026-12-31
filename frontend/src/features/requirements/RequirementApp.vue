<script setup lang="ts">
import { computed } from 'vue'
import { useRequirementStore } from './store'
import EmptyState from '../../shared/components/EmptyState.vue'
import SyncPanel from './components/SyncPanel.vue'
import QualityPanel from './quality/QualityPanel.vue'
import ProductHome from './components/ProductHome.vue'
import ProductMine from './components/ProductMine.vue'
import RequirementPool from './components/RequirementPool.vue'
import RoleHome from './components/RoleHome.vue'
import RoleTaskList from './components/RoleTaskList.vue'
import RequirementEdit from './components/RequirementEdit.vue'
import RequirementDetail from './components/RequirementDetail.vue'
import SplitTasks from './components/SplitTasks.vue'

defineProps<{ icons: Record<string, string> }>()
const store = useRequirementStore()
const qualityVisible = computed(() => !store.loading && !store.failure && (
  store.detail ? store.detail.kind === 'requirement' && !!store.requirement : store.role === 'qa' && store.page === 'tests'
))
const importAllowed = computed(() => store.role === 'qa' && store.requirement?.stage === 'qa' &&
  !store.requirement.archived && store.requirement.handoff?.canWork !== false &&
  (!store.requirement.teamRevision || store.sync.online))
const editable = computed(() => store.role === 'product' && store.requirement &&
  !store.requirement.archived && store.requirement.stage !== 'done')
const defaultTab = computed(() => ({ dev: '研发任务', qa: '测试验收', ui: 'UI 设计', product: '需求详情' }[store.role]))
function previewRole() {
  document.dispatchEvent(new CustomEvent('aiw:preview', { detail: { role: store.role } }))
}
function showDetail(tab?: string) {
  if (store.detail) store.open('requirement', { kind: 'requirement', id: store.detail.id, tab })
}
</script>
<template>
  <div class="requirements-root" :class="'role-' + store.role">
    <SyncPanel v-if="!store.failure && (!store.detail || store.detail.kind === 'requirement')" :store="store" />
    <QualityPanel v-if="qualityVisible && store.role !== 'ui'" :transport="store.qualityTransport"
      :key="store.requirement?.id" :import-case="importAllowed ? store.importCase : undefined"
      :imported-cases="store.requirement ? store.casesOf(store.requirement.id) : []" :role="store.role" :requirement-id="store.requirement?.id" />
    <p v-if="store.notice" class="notice" :class="{ error: store.notice.error }" role="status">{{ store.notice.text }}
      <button type="button" class="link" @click="store.notice = null">关闭</button>
    </p>
    <p v-if="store.loading" class="muted" role="status">正在读取本机需求…</p>
    <p v-else-if="store.failure" role="alert" class="notice error">{{ store.failure }}
      <button type="button" class="link" @click="store.refresh()">重试</button>
    </p>
    <template v-else-if="store.detail">
      <RequirementDetail v-if="store.detail.kind === 'requirement' && store.requirement"
        :key="store.detail.id" :icons="icons" :req-id="store.detail.id" :initial-tab="store.detail.tab || defaultTab" />
      <RequirementEdit v-else-if="store.detail.kind === 'edit' && (editable || (store.role === 'product' && store.detail.id === 'new'))"
        :icons="icons" :req-id="store.detail.id" @close="store.goBack()" @saved="showDetail()" />
      <SplitTasks v-else-if="store.detail.kind === 'split' && editable && store.requirement"
        :req="store.requirement" :icons="icons" @close="showDetail()" @submitted="showDetail('研发任务')" />
      <p v-else class="notice" role="status">需求不存在或当前状态不允许此操作。
        <button type="button" class="link" @click="store.goBack()">返回列表</button>
      </p>
    </template>
    <template v-else-if="store.role === 'product'">
      <ProductHome v-if="store.page === 'home'" :icons="icons" />
      <RequirementPool v-else-if="store.page === 'pool'" :icons="icons" />
      <ProductMine v-else :icons="icons" />
    </template>
    <EmptyState v-else-if="!store.pool.length && store.page !== 'home'" title="还没有待处理的需求"
      text="可在「协作与禅道」连接团队目录，也可先用示例数据体验各角色的工作流程。">
      <button class="primary" type="button" @click="previewRole">预览示例流程</button>
    </EmptyState>
    <RoleHome v-else-if="store.page === 'home'" :icons="icons" :role="store.role" />
    <RoleTaskList v-else :icons="icons" :role="store.role" />
  </div>
</template>
