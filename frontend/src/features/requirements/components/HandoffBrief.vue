<script setup lang="ts">
import { computed } from 'vue'
import { STAGE_LABEL, type Requirement, type SplitTask, type TestCase, type BugRecord } from '../domain'
import DeliverableLink from './DeliverableLink.vue'

const props = defineProps<{ req: Requirement; tasks: SplitTask[]; cases: TestCase[]; bugs: BugRecord[] }>()
const emit = defineEmits<{ (e: 'tab', tab: '需求详情' | 'UI 设计' | '研发任务' | '测试验收'): void }>()
const h = computed(() => props.req.handoff)
// A receipt or a scope change can be newer than the actual handoff, even on the same stage.
const stageLogs = computed(() => {
  const { receipt, logs, stage } = props.req
  const events = logs.filter(l => l.to === stage &&
    (l.from !== l.to || (l.note !== '确认接手本轮交接' && l.note !== '撤销本轮接手')))
  const sent = receipt && events.find(l => l.time === receipt.sentAt && l.from === receipt.origin && l.actor === receipt.sender)
  return sent ? [sent] : events
})
const upstream = computed(() => stageLogs.value.find(l => l.from !== l.to || l.brief || (l.role === 'product' && l.to === 'dev')))
const returned = computed(() => props.req.rejected
  ? stageLogs.value.find(l => l.note && (l.from !== l.to || l.role === 'product')) : null)
const passed = computed(() => props.cases.filter(c => c.status === 'pass').length)
const dev = computed(() => props.tasks.filter(t => ['frontend', 'backend'].includes(t.kind)))
const deliveries = computed(() => dev.value.flatMap(t => {
  const latest = t.deliverables[t.deliverables.length - 1]
  return latest && t.status === 'done' ? [{ id: t.id, title: t.title, latest }] : []
}))
</script>
<template>
  <section v-if="h" class="handoff-overview" aria-label="交接进度">
    <div class="handoff-stages">
      <button type="button" :class="{ here: ['draft','review','handoff'].includes(req.stage) }" @click="emit('tab', '需求详情')">
        <strong>产品需求</strong><span>{{ req.storyId ? '禅道 #' + req.storyId : req.code }} · v{{ req.version }}</span>
      </button>
      <button v-if="req.needsUi" type="button" :class="{ here: req.stage === 'ui' }" @click="emit('tab', 'UI 设计')">
        <strong>设计交付</strong><span>{{ h.design.length ? h.design.length + ' 份设计稿' : '待交付' }}</span>
      </button>
      <button type="button" :class="{ here: req.stage === 'dev' }" @click="emit('tab', '研发任务')">
        <strong>研发提测</strong><span>{{ h.devCount ? h.devDone + ' / ' + h.devCount + ' 项完成' : '未拆分研发任务' }}</span>
      </button>
      <button type="button" :class="{ here: ['qa','acceptance','release','done'].includes(req.stage) }" @click="emit('tab', '测试验收')">
        <strong>{{ ['acceptance','release','done'].includes(req.stage) ? STAGE_LABEL[req.stage] : '测试回归' }}</strong>
        <span>{{ h.round ? '第 ' + h.round + ' 轮 · ' + passed + ' / ' + cases.length + ' 通过' : '待提测' }}</span>
      </button>
    </div>
    <details v-if="upstream?.brief" class="assist-incoming" open>
      <summary>交接说明　{{ upstream.actor }} · {{ STAGE_LABEL[upstream.from] }} → {{ STAGE_LABEL[upstream.to] }}</summary>
      <p class="handoff-text">{{ upstream.brief }}</p>
    </details>
    <p v-if="returned" class="warning">退回原因　{{ returned.note }}</p>
    <p v-if="!req.teamRevision" class="muted">当前仅本机可见。跨设备交接需由产品经理在「协作与禅道」共享此需求，成员连接同一团队目录。</p>
    <template v-if="['qa','acceptance','release','done'].includes(req.stage)">
      <p v-if="h.submission" class="handoff-text"><strong>提测说明</strong>　{{ h.submission }}
        <small class="muted">{{ h.submittedBy }} · {{ h.submittedAt.replace('T',' ') }}</small>
      </p>
      <p v-if="req.doc.acceptance" class="handoff-text"><strong>验收条件</strong>　{{ req.doc.acceptance }}</p>
      <div v-if="deliveries.length || h.design.length" class="handoff-links">
        <span v-for="(d, i) in h.design" :key="i"><DeliverableLink :label="d.label" :url="d.url" :version="d.version" /></span>
        <span v-for="d in deliveries" :key="d.id">{{ d.title }} · <DeliverableLink v-bind="d.latest" /></span>
      </div>
      <p v-if="bugs.length" class="muted">Bug 共 {{ bugs.length }} 项，已关闭 {{ bugs.filter(b => b.status === 'closed').length }} 项，待回归 {{ bugs.filter(b => b.status === 'resolved').length }} 项。</p>
    </template>
  </section>
</template>
