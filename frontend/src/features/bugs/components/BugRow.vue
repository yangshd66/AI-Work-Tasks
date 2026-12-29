<script setup lang="ts">
import { computed } from 'vue'
import type { BugRow } from '../types'
import { bugLabel, stepLabel } from '../selectors'

/** One Bug card. Buttons keep ``data-action`` so the legacy dispatcher (and the shell bridge) handle them. */
const props = defineProps<{ bug: BugRow; projectName: string }>()
const label = computed(() => bugLabel(props.bug))
</script>
<template>
  <article class="bug-row" :data-bug="bug.id">
    <div class="between">
      <div class="bug-row-head"><span class="bug-id">#{{ bug.id }}</span><h3>{{ bug.title || '（无标题）' }}</h3></div>
      <span class="row-status" :class="label.tone">{{ label.label }}</span>
    </div>
    <div class="bug-row-meta">
      <span v-if="projectName">{{ projectName }}</span>
      <span v-if="bug.severity">严重程度 {{ bug.severity }}</span>
      <span v-if="bug.pri">优先级 {{ bug.pri }}</span>
      <span v-if="bug.opened_at">{{ bug.opened_at }}</span>
      <span v-if="bug.deadline">截止 {{ bug.deadline }}</span>
      <span v-if="stepLabel(bug.bound?.step)">修复进度：{{ stepLabel(bug.bound?.step) }}</span>
    </div>
    <p v-if="bug.bound?.key" class="bug-row-bind">已绑定任务 <button type="button" class="link" data-action="bug-open-task" :data-key="bug.bound.key">{{ bug.bound.name || bug.bound.key }}</button><span v-if="bug.bound.auto" class="tag auto">自动关联</span></p>
    <div class="bug-row-actions">
      <button type="button" class="quiet" data-action="bug-detail-open" :data-id="bug.id">查看详情</button>
      <button v-if="bug.bound?.key" type="button" class="quiet" data-action="bug-open-task" :data-key="bug.bound.key">打开任务</button>
      <button v-else type="button" class="quiet" data-action="bug-bind-open" :data-id="bug.id">绑定到任务</button>
      <button type="button" class="quiet" data-action="bug-chat" :data-id="bug.id">进入会话</button>
      <button v-if="bug.raw_status !== 'closed'" type="button" class="primary" data-action="bug-resolve-open" :data-id="bug.id">解决 Bug</button>
      <a v-if="bug.url" class="button text" :href="bug.url" target="_blank" rel="noopener">禅道</a>
    </div>
  </article>
</template>
