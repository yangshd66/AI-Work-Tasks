<script setup lang="ts">
import { computed } from 'vue'
import { RECEIPT_LABEL, REQ_STAGES, STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL } from '../requirements/domain'
import { ROLE_META } from '../roles'
import { bugLabels, signalLabels, type Requirement } from './api'
import { completed, openBugs, productLabel, projectLabel, signalOwner, signalsFor, trace, type FollowUp } from './selectors'

const props = defineProps<{ req: Requirement; expanded: boolean; followUp: FollowUp }>()
const emit = defineEmits<{ toggle: [] }>()
const signals = computed(() => {
  const matches = signalsFor(props.req, props.followUp)
  return [...matches, ...signalsFor(props.req).filter(s => !matches.includes(s))]
})
const receipt = computed(() => props.req.receipt)
const origin = computed(() => REQ_STAGES.find(s => s.key === receipt.value?.origin)?.label || receipt.value?.origin)
const when = (time: string) => time.replace('T', ' ').slice(0, 19)
const nextOwners = computed(() => {
  const r = props.req
  if (r.stage === 'done') return '已完成交付'
  if (r.attention) return r.attention.owners.join('、') || '负责人待定'
  if (r.receipt && r.receipt.status !== 'accepted') {
    const pending = r.receipt.people.filter(p => !p.acceptedAt)
    return pending.length ? '待接手 · ' + pending.map(p => p.actor).join('、') : ROLE_META[r.receipt.role].name
  }
  const waiting = r.tasks.filter(t => t.status !== 'done' && (
    (r.stage === 'dev' && (t.kind === 'frontend' || t.kind === 'backend')) ||
    (r.stage === 'ui' && t.kind === 'ui') || (r.stage === 'qa' && t.kind === 'test')
  ))
  return [...new Set(waiting.map(t => t.owner).filter(Boolean))].join('、')
})
</script>

<template>
  <article class="dv-item" :data-requirement-id="req.id">
    <button type="button" class="dv-row" :aria-expanded="expanded" @click="emit('toggle')">
      <span class="dv-title">
        <small>{{ productLabel(req) }} / {{ projectLabel(req) }} · {{ trace(req) }}</small>
        <strong>{{ req.title || '未命名需求' }}</strong>
        <small v-if="receipt">
          {{ RECEIPT_LABEL[receipt.status] }}{{ receipt.people.length > 1 ? ' ' + receipt.accepted + '/' + receipt.people.length : '' }}
          <span v-if="receipt.sentAt"> · {{ when(receipt.sentAt).slice(0,16) }} 交接</span>
        </small>
      </span>
      <span>
        <b class="dv-stage">{{ STAGE_LABEL[req.stage] }}</b>
        <small>{{ nextOwners || ('需求负责人 · ' + (req.owner || '待定')) }}</small>
      </span>
      <span v-if="req.tasks.length">完成 {{ completed(req) }} / {{ req.tasks.length }}
        <progress :value="completed(req)" :max="req.tasks.length" aria-label="任务完成数" />
      </span>
      <span v-else>未拆分</span>
      <span :class="{ 'dv-late': openBugs(req) }">未关闭 {{ openBugs(req) }}
        <small>{{ req.round ? '第 ' + req.round + ' 轮' : '未提测' }}</small>
      </span>
      <span>{{ req.due || '未定截止日' }}
        <small v-if="signals[0]" :class="req.overdue || req.rejected ? 'dv-late' : 'dv-stage'">
          {{ signalLabels[signals[0].kind] }}{{ signals.length > 1 ? ' 等 ' + signals.length + ' 项' : '' }}
        </small>
        <small v-else-if="req.soon" class="dv-stage">需求或任务三日内到期</small>
        <small v-else-if="req.overdue || req.rejected" class="dv-late">{{ [req.overdue && '已延期', req.rejected && '已退回'].filter(Boolean).join(' · ') }}</small>
      </span>
      <span class="dv-stage">{{ expanded ? '收起' : '详情' }}</span>
    </button>
    <div v-if="expanded" class="dv-detail dv-stack">
      <div class="dv-line"><strong>{{ req.code || req.id }}</strong>
        <span>需求负责人　{{ req.owner || '待定' }}</span>
        <small v-if="req.updated">更新于 {{ req.updated.slice(0,16).replace('T',' ') }}</small>
      </div>
      <section v-if="signals.length" class="dv-signals" aria-label="跟进建议">
        <strong>跟进建议</strong>
        <div v-for="(s, i) in signals" :key="i" class="dv-entry">
          <b>{{ signalLabels[s.kind] }}</b>
          <span>{{ s.detail }}</span>
          <span class="dv-stage">{{ signalOwner(s) }}</span>
          <span>{{ s.action }}</span>
        </div>
      </section>
      <section v-if="receipt" class="dv-entry" aria-label="本轮交接回执">
        <div class="dv-line">
          <strong>本轮交接</strong>
          <span>{{ receipt.sender || '交接人未知' }}<span v-if="origin">（{{ origin }}）</span> → {{ ROLE_META[receipt.role].name }}</span>
          <small>{{ when(receipt.sentAt) }}</small>
        </div>
        <div v-for="p in receipt.people" :key="p.actor" class="dv-line">
          <span>{{ p.actor }}</span>
          <span v-if="p.acceptedAt">已接手 · {{ when(p.acceptedAt) }}</span>
          <span v-else class="dv-stage">待接手</span>
        </div>
        <small v-if="!receipt.people.length">未明确负责人，请联系交接人核对分工。</small>
      </section>
      <div class="dv-columns">
        <section>
          <h3>分工与交付</h3>
          <p v-if="!req.tasks.length">暂无拆分任务</p>
          <div v-for="t in req.tasks" :key="t.id" class="dv-entry">
            <strong>{{ TASK_KIND_LABEL[t.kind] }} · {{ t.title }}</strong>
            <p>{{ t.owner || '未指派' }} · {{ TASK_STATUS_LABEL[t.status] }}
              <span v-if="t.end" :class="{ 'dv-late': t.overdue }"> · {{ t.end }}{{ t.overdue ? ' 已延期' : '' }}</span>
              <span v-if="t.remote"> · 禅道任务 #{{ t.remote }}</span>
            </p>
          </div>
        </section>
        <section>
          <h3>测试与协作 Bug</h3>
          <p>本轮 {{ req.cases.total }} 条用例，{{ req.cases.passed }} 通过，{{ req.cases.failed }} 失败，{{ req.cases.total - req.cases.failed - req.cases.passed }} 未执行</p>
          <p v-if="!req.bugs.length">暂无协作 Bug</p>
          <div v-for="b in req.bugs" :key="b.id" class="dv-entry">
            <strong>{{ bugLabels[b.status] }} · 严重度 {{ b.severity }} · {{ b.title }}</strong>
            <p v-if="b.task">关联任务　{{ req.tasks.find(t => t.id === b.task)?.title || b.task }}</p>
          </div>
        </section>
      </div>
    </div>
  </article>
</template>
