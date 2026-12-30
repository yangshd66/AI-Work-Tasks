<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { usePreviewStore } from '../../preview/store'
import { STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL } from '../domain'

/* Workbench for the UI / QA / Dev preview roles. It answers "what is on my plate right now": the
 * requirements waiting for this role, the tasks in progress, and (for QA / Dev) the open Bugs.
 * Every row opens the shared requirement detail on the matching tab. */
const props = defineProps<{ icons: Record<string, string>; role: 'ui' | 'qa' | 'dev' }>()
const store = usePreviewStore()
const STAGE = { ui: 'ui', qa: 'qa', dev: 'dev' } as const
const waiting = computed(() => store.requirements.filter(r => !r.archived && r.stage === STAGE[props.role]))
const kindOf = computed(() => (props.role === 'ui' ? 'ui' : props.role === 'qa' ? 'test' : null))
const myTasks = computed(() => store.tasks.filter(t => (kindOf.value ? t.kind === kindOf.value : t.kind === 'frontend' || t.kind === 'backend') && (t.status === 'doing' || t.status === 'reopened')))
const openBugs = computed(() => store.bugs.filter(b => b.status === 'active'))
/* Requirements whose Bugs the developer already marked fixed while the requirement itself is still
 * in 研发中 (a rejected requirement only returns to 测试中 when the developer re-submits it). Listed
 * on the QA workbench so the tester sees the fix coming; once re-submitted it moves to 等待我处理. */
const regress = computed(() => store.bugs.filter(b => b.status === 'resolved' && b.regression === 'pending'))
const regressReqs = computed(() => [...new Set(regress.value.map(b => b.reqId))].map(id => store.requirements.find(r => r.id === id)).filter((r): r is NonNullable<typeof r> => !!r && !r.archived && r.stage !== 'qa'))
const headline = computed(() => ({ ui: '设计任务', qa: '测试任务', dev: '研发任务' }[props.role]))
const subline = computed(() => ({ ui: '处于 UI 设计阶段的需求', qa: '处于测试中的需求', dev: '处于研发中的需求' }[props.role]))
const tabFor = computed(() => (props.role === 'ui' ? 'UI 设计' : props.role === 'qa' ? '测试验收' : '研发任务'))
const emptyText = computed(() => ({ ui: '没有等待设计的需求。产品经理交接后会出现在这里。', qa: '没有等待测试的需求。研发提测后会出现在这里。', dev: '没有研发中的需求。UI 提交设计（或纯后端需求进入研发）后会出现在这里。' }[props.role]))
function open(id: string) { store.open('requirement', { kind: 'requirement', id, tab: tabFor.value }) }
</script>
<template>
  <div class="page role-home">
    <section class="role-hero">
      <div><h2>{{ headline }} <strong>{{ waiting.length }}</strong></h2><p class="muted">{{ subline }}</p></div>
      <div class="role-stats"><span><strong>{{ myTasks.length }}</strong>进行中任务</span><span v-if="role !== 'ui'"><strong>{{ openBugs.length }}</strong>未解决 Bug</span></div>
    </section>
    <section class="role-cols">
      <div>
        <h3>等待我处理</h3>
        <ul class="role-list">
          <li v-for="r in waiting" :key="r.id"><button type="button" class="pm-row" @click="open(r.id)"><span class="mono">{{ r.code }}</span><strong>{{ r.title }}</strong>
            <span class="muted">{{ store.productName(r.productId) }} · {{ store.projectName(r.projectId) }}</span><span class="tag" :class="r.stage">{{ STAGE_LABEL[r.stage] }}</span></button></li>
          <li v-if="!waiting.length" class="muted">{{ emptyText }}</li>
        </ul>
      </div>
      <div v-if="role === 'qa' && regressReqs.length">
        <h3>研发修复中 <span class="muted">· Bug 已标记修复，等待研发重新提测后回归</span></h3>
        <ul class="role-list">
          <li v-for="r in regressReqs" :key="'regress-' + r.id"><button type="button" class="pm-row" @click="open(r.id)"><span class="mono">{{ r.code }}</span><strong>{{ r.title }}</strong>
            <span class="muted">{{ regress.filter(b => b.reqId === r.id).length }} 个 Bug 待回归</span><span class="tag">{{ STAGE_LABEL[r.stage] }}</span></button></li>
        </ul>
      </div>
      <div>
        <h3>{{ role === 'ui' ? '我的设计稿' : role === 'qa' ? '用例与 Bug' : '我的交付' }}</h3>
        <ul class="task-cards">
          <li v-for="t in store.tasks.filter(x => (kindOf ? x.kind === kindOf : x.kind === 'frontend' || x.kind === 'backend') && x.status !== 'pending').slice(0, 6)" :key="t.id" class="task-card">
            <div class="between"><strong>{{ t.title }}</strong><span class="tag" :class="t.status">{{ TASK_STATUS_LABEL[t.status] }}</span></div>
            <p class="muted">{{ TASK_KIND_LABEL[t.kind] }} · {{ t.owner || '待定' }} · 截止 {{ t.end || '—' }}</p>
            <details v-if="t.deliverables.length" class="deliv"><summary>交付物 {{ t.deliverables.length }}</summary><a v-for="d in t.deliverables" :key="d.url + d.label" :href="d.url" target="_blank" rel="noopener">{{ d.label }}<em v-if="d.version">{{ d.version }}</em></a></details>
          </li>
          <li v-if="!store.tasks.some(x => (kindOf ? x.kind === kindOf : x.kind === 'frontend' || x.kind === 'backend') && x.status !== 'pending')" class="muted">还没有开始的任务。</li>
        </ul>
      </div>
    </section>
  </div>
</template>
