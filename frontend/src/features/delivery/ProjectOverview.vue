<script setup lang="ts">
import { ref, watch } from 'vue'
import { STAGE_LABEL } from '../requirements/domain'
import { signalLabels } from './api'
import { signalOwner, trace, type projectProgress } from './selectors'

const props = defineProps<{ groups: ReturnType<typeof projectProgress>; busy: boolean; project: string }>()
const emit = defineEmits<{ select: [key: string]; locate: [id: string] }>()
const showAll = ref(false)
watch(() => props.groups, () => { showAll.value = false })
</script>

<template>
  <details open class="dv-box dv-overview">
    <summary>项目总览 · {{ groups.length }} 组 <small>按当前筛选统计，同一需求只计一次</small></summary>
    <div class="dv-projects">
      <div v-for="g in (showAll ? groups : groups.slice(0, 5))" :key="g.key" class="dv-project">
        <button type="button" class="dv-project-select" :disabled="busy" :aria-pressed="project === g.key"
          @click="emit('select', project === g.key ? '' : g.key)">
          <span><strong>{{ g.label }}</strong>
            <small>{{ g.stages.length ? '当前环节　' + g.stages.join(' · ') : (g.incomplete ? '未获取角色进度' : '全部已发布') }}</small>
          </span>
          <span>已发布 {{ g.released }} / {{ g.counts.需求总数 }}
            <small>任务完成 {{ g.counts.任务完成 }} / {{ g.counts.任务总数 }}</small>
          </span>
          <span :class="{ 'dv-late': g.counts.延期需求 }">延期 {{ g.counts.延期需求 }} · 临期 {{ g.counts.三日内到期需求 }}
            <small>未关闭 Bug {{ g.counts.待修复缺陷 + g.counts.待回归缺陷 }} · 待验收 {{ g.counts.待验收需求 }}</small>
          </span>
          <span class="dv-stage">{{ project === g.key ? '取消筛选' : '只看该组' }}</span>
        </button>
        <div v-if="g.target && g.signal" class="dv-follow">
          <span><b>{{ g.follow }} 项需跟进</b>　{{ g.breakdown.length > 1 ? g.breakdown.join(' · ') : signalLabels[g.signal.kind] }}
            <small class="dv-first-title" :title="g.target.title">{{ g.follow > 1 ? '优先看 ' : '' }}{{ trace(g.target) }} · {{ g.target.title }}</small>
          </span>
          <span>{{ STAGE_LABEL[g.target.stage] }} · {{ g.signal.detail }}<small>跟进人　{{ signalOwner(g.signal) }}</small></span>
          <button type="button" class="quiet dv-locate" :disabled="busy"
            :aria-label="'定位 ' + trace(g.target) + ' 的跟进建议'" @click="emit('locate', g.target.id)">定位详情</button>
        </div>
        <small v-if="g.incomplete">部分需求缺少跟进数据，请展开核对。</small>
      </div>
    </div>
    <button v-if="groups.length > 5" class="quiet" type="button" :aria-expanded="showAll" @click="showAll = !showAll">
      {{ showAll ? '收起其余项目' : '查看全部 ' + groups.length + ' 组' }}
    </button>
  </details>
</template>
