<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'
import { useTasksStore } from '../store'
import { hoursOf, isFinished, statusLabel } from '../selectors'
import { taskNumber } from '../../projects/personal'
import type { TaskDetail } from '../types'

/** Detail pane header for a saved task: what it is, where it stands and the actions that matter.
 * Buttons keep ``data-action`` so the legacy dispatcher handles finish / develop / chat / drawer. */
const props = defineProps<{ task: TaskDetail }>()
const store = useTasksStore()
const icons = useIcons()
const finished = computed(() => isFinished(props.task))
const hours = computed(() => hoursOf(props.task))
const late = computed(() => !!props.task.deadline && !String(props.task.deadline).startsWith('0000') && props.task.deadline < store.seed.today && !finished.value)
const status = computed(() => statusLabel(props.task))
const remote = computed(() => store.personal ? props.task.key.startsWith('zt-') : !!props.task.week)
const labels = computed(() => props.task.labels || [])
const bugfix = computed(() => (props.task.bugfix as { bug?: string; detail?: { url?: string; title?: string; severity?: string } } | undefined))
</script>
<template>
  <div class="task-hero" :class="{ finished }">
    <div class="between title">
      <div>
        <div class="byline">
          <a v-if="remote && task.url" :href="task.url" target="_blank" rel="noopener">禅道 #{{ task.id }}</a>
          <span v-else-if="remote">禅道 #{{ task.id }}</span>
          <span v-else>{{ store.personal ? taskNumber(task) : '本机任务' }}</span>
          <span>·</span>{{ task.project || '未分配项目' }} {{ task.release }}
        </div>
        <h2>
          {{ task.name }}
          <button v-if="task.profile_id && store.selectedTask?.personal_scope !== 'pending'" type="button" class="text" data-action="goto-project"
            :data-id="task.profile_id" :data-scope="store.personal ? store.selectedTask?.personal_scope : undefined">查看项目</button>
          <button v-if="task.personal_scope && (task.remote_story_id || task.has_requirement)" type="button" class="text" data-action="task-requirement"
            :data-id="task.key" :title="task.remote_story_id ? '禅道需求 #' + task.remote_story_id : '关联的协作需求'">查看需求</button>
        </h2>
      </div>
      <div v-if="task.key && !task.archived" class="actions">
        <button type="button" class="mini" data-action="archive" data-tip="归档任务" aria-label="归档任务"><BaseIcon :path="icons.archive || ''" /></button>
        <button type="button" class="mini" data-action="task-delete" data-tip="删除任务" aria-label="删除任务"><BaseIcon :path="icons.trash || ''" /></button>
      </div>
    </div>
    <div class="task-facts">
      <span class="status" :class="task.status">{{ status }}</span>
      <span v-if="task.personal_scope === 'pending'" class="fact">项目归属待确认</span>
      <span v-for="id in labels" :key="id" class="fact task-label" :class="'label-' + id">{{ { dev: '开发', bug: '修 Bug', optimize: '优化' }[id] || id }}</span>
      <a v-if="bugfix?.bug" class="fact bug-tag" :href="bugfix.detail?.url || '#'" target="_blank" rel="noopener" :title="bugfix.detail?.title || ''">Bug #{{ bugfix.bug }}{{ bugfix.detail?.severity ? ' · ' + bugfix.detail.severity : '' }}</a>
      <span v-if="(task.sides || []).length > 1" class="fact side-fact" :class="task.side">{{ { frontend: '前端', backend: '后端', fullstack: '全栈' }[task.side || ''] || '' }}</span>
      <span v-if="task.deadline && !task.deadline.startsWith('0000')" class="fact" :class="{ late }">{{ task.deadline.slice(5) }} 截止{{ late ? ' · 已逾期' : '' }}</span>
      <span v-if="task.missing?.length" class="fact incomplete" :title="'点击「配置与资料」补齐：' + task.missing.join('、')"><i class="dot"></i>待完善 {{ task.missing.length }} 项</span>
      <span v-if="task.week" class="fact"><span class="hours-bar" :title="`预计 ${hours.estimate}h · 已消耗 ${hours.consumed}h · 剩余 ${hours.remaining}h`"><i :style="{ width: hours.percent + '%' }"></i><b>{{ hours.consumed }}<small>/{{ hours.estimate }}h</small></b></span></span>
      <span v-if="task.week && Number(task.remaining)" class="fact">剩余 <b>{{ task.remaining }}</b> 小时</span>
    </div>
    <div class="task-hero-actions">
      <button v-if="!finished" type="button" class="primary finish-hero" data-action="finish"><BaseIcon :path="icons.check || ''" />完成</button>
      <button type="button" data-action="develop"><BaseIcon :path="icons.code || ''" />开发</button>
      <button type="button" data-action="task-chat" :data-id="task.key"><BaseIcon :path="icons.terminal || ''" />会话</button>
      <button type="button" data-action="config"><BaseIcon :path="icons.settings || ''" />配置与资料</button>
    </div>
  </div>
</template>
