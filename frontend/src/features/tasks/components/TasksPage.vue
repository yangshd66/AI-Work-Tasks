<script setup lang="ts">
import { computed, nextTick, onMounted } from 'vue'
import { useTasksStore } from '../store'
import type { TaskDetail } from '../types'
import TaskListPane from './TaskListPane.vue'
import TaskHero from './TaskHero.vue'
import TaskFooter from './TaskFooter.vue'
import LoadingBlock from '../../../shared/components/LoadingBlock.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import SyncStatus from '../../../shared/components/SyncStatus.vue'
import { useIcons } from '../../../shared/composables/useIcons'
import BaseIcon from '../../../shared/components/BaseIcon.vue'

/* 我的任务. The list pane and the detail hero are Vue; the edit form (tabs: 配置 / 需求 / 验收 /
 * 流转) and the weekly hours block stay legacy markup that the shell renders into
 * ``#task-form-wrap`` / ``#task-week`` — same interaction, same dialogs, same ``data-action`` wire. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = useTasksStore()
const icons = useIcons()
const selectedTask = computed(() => store.selectedTask)
// Keep the shell-owned form mounted across tab changes, including edits not yet saved.
const outsideScope = computed(() => store.personal && !store.dirty && !!selectedTask.value?.personal_scope
  && selectedTask.value.personal_scope !== store.scope && !selectedTask.value.archived)

onMounted(() => {
  // The shell opens the first row right after mounting (``resume``), because it — not this module —
  // reads the detail and renders the legacy form; dispatching from here would race the mount.
  void nextTick().then(() => store.loadDay())
})

/** Row click → remember the key and ask the shell to read the detail and render the legacy form. */
function open(key: string) {
  store.open(key)
  document.dispatchEvent(new CustomEvent('aiw:task-open', { detail: { key } }))
}

const emptyTitle = computed(() => (store.filters.query || store.filters.project ? '没有匹配的任务' : '从一项任务开始'))
const emptyText = computed(() => (store.seed.zentaoReady ? '读取指派给你的任务和工时，保留已补充的本机资料。' : '连接禅道，获取指派给你的任务。也可以先建一项本机任务。'))
/** The shell sets this while the legacy "new task" form is open (``select('')`` is not enough: it
 * also means "nothing selected"). */
const creating = computed(() => store.creating)
/** Virtual (unsaved) task for the footer while the legacy "new task" form is open. */
const newTask = computed<TaskDetail>(() => ({ key: '', revision: '', id: '', name: '', stage: '', history: [] }))
</script>
<template>
  <div class="split" id="tasks-split">
    <TaskListPane />
    <section id="detail" class="detail">
      <SyncStatus v-if="selectedTask" :syncing="store.syncStore.syncing" :error="store.syncStore.error" :updated-at="store.syncStore.updatedAt" action="sync" compact />
      <LoadingBlock v-if="store.detailLoading" text="正在读取任务…" />
      <p v-else-if="store.detailError" class="warning">{{ store.detailError }}</p>
      <template v-else-if="store.detail">
        <p v-if="outsideScope" class="blank">{{ store.shown.length ? '请从左侧选择任务。' : '当前范围没有可显示的任务。' }}</p>
        <TaskHero v-show="!outsideScope" :task="store.detail" />
        <!-- The shell renders the legacy edit form + weekly hours into this slot. Vue never patches
             its children (the slot is empty in the template), so unsaved input survives. -->
        <div id="task-legacy-slot" v-show="!outsideScope"></div>
        <TaskFooter v-show="!outsideScope" :task="store.detail" />
      </template>
      <EmptyState v-else-if="!store.selected && !creating" :title="emptyTitle" :text="emptyText">
        <button v-if="store.seed.zentaoReady" type="button" class="primary" data-action="sync"><BaseIcon :path="icons.sync || ''" />同步禅道</button>
        <button v-else type="button" class="primary" data-action="nav" data-id="settings" data-section="connections"><BaseIcon :path="icons.link || ''" />连接禅道</button>
        <button type="button" data-action="new"><BaseIcon :path="icons.plus || ''" />新建本机任务</button>
      </EmptyState>
      <!-- 新建任务：壳层把旧版表单渲染进这个 slot（与编辑态共用同一套表单与弹窗）；footer 由 Vue 渲染。 -->
      <template v-else-if="creating">
        <div class="task-hero"><div class="between title"><div><div class="byline">本机任务</div><h2>新建任务</h2></div></div></div>
        <div id="task-legacy-slot"></div>
        <TaskFooter :task="newTask" />
      </template>
    </section>
  </div>
</template>
