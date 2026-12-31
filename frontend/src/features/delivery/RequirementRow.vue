<script setup lang="ts">
import { computed } from 'vue'
import { STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL } from '../requirements/domain'
import { bugLabels, type Requirement } from './api'
import { completed, openBugs, productLabel, projectLabel, trace } from './selectors'

const props = defineProps<{ req: Requirement; expanded: boolean }>()
const emit = defineEmits<{ toggle: [] }>()
const nextOwners = computed(() => {
  const r = props.req
  const waiting = r.tasks.filter(t => t.status !== 'done' && (
    (r.stage === 'dev' && (t.kind === 'frontend' || t.kind === 'backend')) ||
    (r.stage === 'ui' && t.kind === 'ui') || (r.stage === 'qa' && t.kind === 'test')
  ))
  return [...new Set(waiting.map(t => t.owner).filter(Boolean))].join('、')
})
</script>

<template>
  <article class="dv-item">
    <button type="button" class="dv-row" :aria-expanded="expanded" @click="emit('toggle')">
      <span class="dv-title">
        <small>{{ productLabel(req) }} / {{ projectLabel(req) }} · {{ trace(req) }}</small>
        <strong>{{ req.title || '未命名需求' }}</strong>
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
        <small v-if="req.soon" class="dv-stage">需求或任务三日内到期</small>
        <small v-if="req.overdue || req.rejected" class="dv-late">{{ [req.overdue && '已延期', req.rejected && '已退回'].filter(Boolean).join(' · ') }}</small>
      </span>
      <span class="dv-stage">{{ expanded ? '收起' : '详情' }}</span>
    </button>
    <div v-if="expanded" class="dv-detail dv-stack">
      <div class="dv-line"><strong>{{ req.code || req.id }}</strong>
        <span>需求负责人　{{ req.owner || '待定' }}</span>
        <small v-if="req.updated">更新于 {{ req.updated.slice(0,16).replace('T',' ') }}</small>
      </div>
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
          <p>{{ req.cases.total }} 条用例，{{ req.cases.passed }} 通过，{{ req.cases.failed }} 失败，{{ req.cases.total - req.cases.failed - req.cases.passed }} 未执行</p>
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
