<script setup lang="ts">
import { storeToRefs } from 'pinia'
import ActionButton from '../../../shared/components/ActionButton.vue'
import LoadingState from '../../../shared/components/LoadingState.vue'
import WorkIndexGroup from '../components/WorkIndexGroup.vue'
import { useWorkIndexStore } from '../store'
import { SCOPES } from '../selectors'
defineProps<{ icons: Record<string, string> }>()
const { snapshot, view, warnings } = storeToRefs(useWorkIndexStore())
</script>
<template>
  <LoadingState v-if="!snapshot.result && snapshot.loading" text="正在同步本人任务、Bug 与禅道归属…" />
  <div v-else-if="!snapshot.result" class="blank" :class="snapshot.role"><svg class="art" aria-hidden="true"><use :href="'#' + snapshot.role" /></svg><h2>无法读取禅道工作</h2><p>{{ snapshot.error || '进入页面后会自动同步。' }}</p><div class="actions"><ActionButton action="work-index-refresh" label="重新同步" variant="primary" :icon-path="icons.sync" /></div></div>
  <div v-else class="page work-index-page"><div class="between"><div><h2>自动归类 · 本人的禅道工作</h2><p class="hint">按禅道产品、项目、执行与工作项展示。代码仓库仍按需选择；同步只读取，不写回禅道。</p></div>
    <div class="scopes"><ActionButton v-for="scope in SCOPES" :key="scope.id" action="work-index-scope" :action-id="scope.id" :label="scope.label + ' ' + view.counts[scope.id]" :variant="snapshot.scope === scope.id ? 'current' : ''" /></div>
    </div><div class="work-index-meta"><strong>{{ view.taskCount }} 条任务 · {{ view.bugCount }} 条 Bug</strong><span class="hint">{{ snapshot.result.fetched_at?.slice(0,19).replace('T',' ') || '' }} · 多产品归属按工作项去重计数{{ snapshot.loading ? ' · 正在刷新' : '' }}</span></div>
    <details v-if="warnings.length" class="source"><summary class="warning">有 {{ warnings.length }} 条同步提示（未知关系不猜测）</summary><p v-for="(warning, index) in warnings" :key="index">{{ warning }}</p></details>
    <template v-if="view.groups.length"><WorkIndexGroup v-for="group in view.groups" :key="snapshot.scope + ':' + group.id" :group="group" :icons="icons" /></template>
    <div v-else class="nothing">当前没有匹配的禅道工作项。</div>
  </div>
</template>
