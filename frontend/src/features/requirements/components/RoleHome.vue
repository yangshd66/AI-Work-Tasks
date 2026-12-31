<script setup lang="ts">
import { computed } from 'vue'
import DeliverableLink from './DeliverableLink.vue'
import { useRequirements } from '../context'
import { STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL } from '../domain'

/* Workbench for the UI / QA / Dev roles. It answers "what is on my plate right now": the
 * requirements waiting for this role, the tasks in progress, and (for QA / Dev) the open Bugs.
 * Every row opens the shared requirement detail on the matching tab. */
const props = defineProps<{ icons: Record<string, string>; role: 'ui' | 'qa' | 'dev' }>()
const store = useRequirements()
const waiting = computed(() => store.requirements.filter(r => !r.archived && r.stage === props.role))
const visible = computed(() => new Set(store.requirements.filter(r => !r.archived).map(r => r.id)))
const kindOf = computed(() => (props.role === 'ui' ? 'ui' : props.role === 'qa' ? 'test' : null))
const myTasks = computed(() => store.tasks.filter(t => visible.value.has(t.reqId) && t.status !== 'pending' &&
  (kindOf.value ? t.kind === kindOf.value : t.kind === 'frontend' || t.kind === 'backend')))
const inProgress = computed(() => myTasks.value.filter(t => (t.status === 'doing' || t.status === 'reopened') && waiting.value.some(r => r.id === t.reqId)))
const openBugs = computed(() => store.bugs.filter(b => b.status === 'active' && visible.value.has(b.reqId)))
/* Requirements whose Bugs the developer already marked fixed while the requirement itself is still
 * in 研发中 (a rejected requirement only returns to 测试中 when the developer re-submits it). Listed
 * on the QA workbench so the tester sees the fix coming; once re-submitted it moves to 等待我处理. */
const regress = computed(() => store.bugs.filter(b => b.status === 'resolved' && b.regression === 'pending'))
const regressReqs = computed(() => [...new Set(regress.value.map(b => b.reqId))].map(id => store.requirements.find(r => r.id === id)).filter((r): r is NonNullable<typeof r> => !!r && !r.archived && r.stage !== 'qa'))
const headline = computed(() => ({ ui: '设计任务', qa: '测试任务', dev: '研发任务' }[props.role]))
const subline = computed(() => ({ ui: '处于 UI 设计阶段的需求', qa: '处于测试中的需求', dev: '处于研发中的需求' }[props.role]))
const tabFor = computed(() => (props.role === 'ui' ? 'UI 设计' : props.role === 'qa' ? '测试验收' : '研发任务'))
const emptyText = computed(() => store.live ? '本机暂无需要处理的需求。' : ({ ui: '没有等待设计的需求。产品经理交接后会出现在这里。', qa: '没有等待测试的需求。研发提测后会出现在这里。', dev: '没有研发中的需求。UI 提交设计（或纯后端需求进入研发）后会出现在这里。' }[props.role]))
function open(id: string) { store.open('requirement', { kind: 'requirement', id, tab: tabFor.value }) }
</script>
<template>
  <div class="page role-home">
    <section class="role-hero">
      <div><h2>{{ headline }} <strong>{{ waiting.length }}</strong></h2><p class="muted">{{ subline }}</p></div>
      <div class="role-stats"><span><strong>{{ inProgress.length }}</strong>进行中任务</span><span v-if="role !== 'ui'"><strong>{{ openBugs.length }}</strong>未解决 Bug</span></div>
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
          <li v-for="t in myTasks.slice(0, 6)" :key="t.id" class="task-card">
            <div class="between"><button type="button" class="link" @click="open(t.reqId)">{{ t.title }}</button><span class="tag" :class="t.status">{{ TASK_STATUS_LABEL[t.status] }}</span></div>
            <p class="muted">{{ TASK_KIND_LABEL[t.kind] }} · {{ t.owner || '待定' }} · 截止 {{ t.end || '—' }}</p>
            <details v-if="t.deliverables.length" class="deliv"><summary>交付物 {{ t.deliverables.length }}</summary><DeliverableLink v-for="(d, i) in t.deliverables" :key="i" v-bind="d" /></details>
          </li>
          <li v-if="!myTasks.length" class="muted">还没有开始的任务。</li>
        </ul>
      </div>
    </section>
  </div>
</template>
