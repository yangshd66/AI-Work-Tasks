<script setup lang="ts">
import { computed, inject, onMounted } from 'vue'
import { useBugsStore } from '../store'
import { BUG_SCOPE_NAMES, ownerName } from '../selectors'
import { BUGS_ACTIONS } from '../actions'
import SearchBox from '../../../shared/components/SearchBox.vue'
import FilterSelect from '../../../shared/components/FilterSelect.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import SyncStatus from '../../../shared/components/SyncStatus.vue'
import BugRow from './BugRow.vue'
import BugDialog from './BugDialog.vue'

/** 指派给我的 Bug. The list is Vue; write-back dialogs live here too and call the shell through
 * ``BUGS_ACTIONS``. Mounting loads the list once; later visits reuse the cached state unless the user
 * asks for a refresh. A failed load keeps the previous list and only shows the error. */
const store = useBugsStore()
const actions = inject(BUGS_ACTIONS)!
const scopes = computed(() => (['active', 'resolved', 'closed'] as const).map(s => [s, `${BUG_SCOPE_NAMES[s]} ${store.counts[s] || 0}`] as [string, string]))

onMounted(() => { void store.start() })

async function onBind(id: string, key: string, createNew: boolean) {
  try { await actions.bind(id, createNew ? '' : key) } catch (e) { store.bindError = (e as Error).message || '绑定失败。' }
}
async function onResolve(id: string) {
  const message = await actions.resolve(id)
  if (message) store.closeDialogs()
}
async function onUnbind(id: string) {
  try { await actions.unbind(id) } catch (e) { store.bindError = (e as Error).message || '解除关联失败。' }
}
/* 7.0：Bug 详情里的「打开任务」「开始 AI 分析」由壳层处理（导航 / 会话预填），和绑定成功的桥接方式一致。 */
function openTask(key: string) { document.dispatchEvent(new CustomEvent('aiw:bug-open-task', { detail: { key } })) }
function develop(payload: { key: string; text: string; full: boolean }) { document.dispatchEvent(new CustomEvent('aiw:bug-develop', { detail: payload })) }
</script>
<template>
  <div class="page bug-page">
    <div class="between">
      <div><h2>指派给我的 Bug</h2><p class="hint" style="margin:2px 0 0">{{ store.subtitle }}</p></div>
      <SyncStatus :syncing="store.syncStore.syncing" :error="store.syncStore.error" :updated-at="store.syncStore.updatedAt" :summary="store.syncStore.summary" action="bugs-refresh" />
    </div>
    <div v-if="store.error && !store.state" class="blank">
      <p class="warning">{{ store.error }}</p>
      <button type="button" class="primary" data-action="bugs-refresh">重试</button>
    </div>
    <div v-else-if="!store.state && store.loading" class="bug-list-skeleton"><div v-for="i in 4" :key="i" class="bug-skel"><span class="bone w40"></span><span class="bone"></span><span class="bone w70"></span></div></div>
    <div v-else-if="store.state">
      <!-- A failed refresh keeps the previous rows; the exact error stays visible until the next successful read. -->
      <p v-if="store.error" class="warning bug-refresh-error" role="alert">{{ store.error }} <span>（显示上次读取的 Bug）</span></p>
      <div class="filters">
        <SearchBox :model-value="store.filters.query" placeholder="搜索 Bug 编号、标题或已绑定任务" icon="search" @update:model-value="store.setFilter('query', $event)" />
        <div class="inline">
          <FilterSelect :model-value="store.filters.project" :options="[['', '全部项目'], ...store.options.projects.map(p => [p, p] as [string, string])]" label="按项目筛选" @update:model-value="store.setFilter('project', $event)" />
          <FilterSelect :model-value="store.filters.severity" :options="[['', '全部严重程度'], ...store.options.severities.map(s => [s, s] as [string, string])]" label="严重程度" @update:model-value="store.setFilter('severity', $event)" />
          <FilterSelect :model-value="store.filters.pri" :options="[['', '全部优先级'], ...store.options.pris.map(p => [p, p] as [string, string])]" label="优先级" @update:model-value="store.setFilter('pri', $event)" />
          <FilterSelect :model-value="store.filters.status" :options="[['', '全部状态'], ...store.options.statuses.map(s => [s, s] as [string, string])]" label="状态" @update:model-value="store.setFilter('status', $event)" />
        </div>
        <div class="scopes">
          <button v-for="[s, label] in scopes" :key="s" type="button" :class="{ current: store.filters.scope === s }" @click="store.setFilter('scope', s as 'active' | 'resolved' | 'closed')">{{ label }}</button>
          <button type="button" :class="{ current: store.filters.scope === '' }" @click="store.setFilter('scope', '')">全部 {{ store.bugs.length }}</button>
        </div>
      </div>
      <div class="bug-list">
        <BugRow v-for="bug in store.shown" :key="bug.id" :bug="bug" :project-name="ownerName(bug, store.profiles)" />
        <EmptyState v-if="!store.shown.length" :title="store.hasAny ? '没有符合条件的 Bug。' : '禅道里没有指派给你的 Bug。'" />
      </div>
    </div>
    <BugDialog @resolve-submit="onResolve" @bind-submit="onBind" @unbind="onUnbind" @open-task="openTask" @develop="develop" />
  </div>
</template>
