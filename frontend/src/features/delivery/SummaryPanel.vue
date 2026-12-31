<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { decodeSession, type AssistSession } from '../requirements/assist'
import WorkflowEditor from '../requirements/components/WorkflowEditor.vue'
import type { DeliveryRuntime, Requirement } from './api'
import { overviewBrief, overviewMetrics } from './overviewBrief'

const props = defineProps<{ rows: Requirement[]; today: string; summarize: DeliveryRuntime['summarize']; transport: DeliveryRuntime['transport'] }>()
const report = computed(() => overviewBrief(props.rows, props.today))
const ai = ref(''), warning = ref(''), copied = ref(''), busy = ref(false)
let request = 0
function clear() {
  ++request
  ai.value = warning.value = copied.value = ''
}
watch([() => props.rows, () => props.today], clear, { flush: 'sync' })
const session = ref<AssistSession>()
const token = ref(''), loading = ref(false), unavailable = ref(false)
const save: DeliveryRuntime['transport'] = (_, body) => props.transport('delivery-workflow-save', { ...body, role:'admin' })
const order = computed(() => session.value?.steps.map(s => s.label).join(' → '))
const skills = computed(() => {
  const selected = new Set(session.value?.steps.flatMap(s => s.selected))
  return session.value?.skills.filter(s => selected.has(s.id)).map(s => s.name).join('、') || '无'
})
let loadId = 0
async function reload() {
  const id = ++loadId
  loading.value = true
  clear()
  try {
    const data = await props.transport('delivery-workflow-plan', { role:'admin' })
    const plan = decodeSession(data, '', 'delivery', '')
    if (!plan.workflow || !data || typeof data !== 'object' || !('token' in data) || typeof data.token !== 'string') throw Error()
    if (id === loadId) {
      session.value = plan
      token.value = data.token
      unavailable.value = false
    }
  } catch {
    if (id === loadId) {
      session.value = undefined
      token.value = ''
      unavailable.value = true
    }
  } finally {
    if (id === loadId) loading.value = false
  }
}
onMounted(reload)
onBeforeUnmount(() => { loadId++; clear() })
async function generate() {
  if (busy.value || loading.value || !props.rows.length) return
  clear()
  const ticket = request
  busy.value = true
  try {
    const result = await props.summarize(JSON.stringify(overviewMetrics(props.rows)), token.value)
    if (!result.trim()) throw new Error()
    if (ticket === request) ai.value = result
  } catch {
    if (ticket === request) warning.value = 'AI 汇总未完成。请检查本机 Codex 安装和登录状态，或直接复制本地简报。'
  } finally {
    busy.value = false
  }
}
async function copy(value: string) {
  const ticket = request
  try {
    await navigator.clipboard.writeText(value)
    if (ticket === request) copied.value = '已复制'
  } catch {
    if (ticket === request) copied.value = '请选中文本手动复制。'
  }
}
</script>

<template>
  <section class="dv-box dv-stack" aria-label="交付简报">
    <div class="dv-line"><h3>本地简报</h3><button type="button" @click="copy(report)">复制简报</button></div>
    <pre>{{ report }}</pre>
    <div v-if="session" class="role-assist dv-stack">
      <strong>{{ order }}</strong>
      <small>本次使用的技能　{{ skills }}</small>
      <small v-if="session.warning" class="warning">{{ session.warning }}</small>
      <WorkflowEditor :req="{id:'delivery', updatedAt:token}" :session="session" :transport="save"
        :disabled="busy || loading" @saved="reload" />
    </div>
    <small v-if="unavailable">简报流程暂不可用，将仅按基础统计汇总。</small>
    <button v-if="unavailable || warning" type="button" class="link" :disabled="loading || busy" @click="reload">重新读取流程</button>
    <div class="dv-line">
      <button class="primary" type="button" :disabled="busy || loading" @click="generate">{{ busy ? '正在汇总…' : '生成 AI 汇总' }}</button>
      <small>点击后只向本机 Codex 发送当前筛选的统计数字和所选技能指令，不附带需求原文、项目名、人员或跟进明细。</small>
    </div>
    <p v-if="warning" role="alert">{{ warning }}</p>
    <template v-if="ai">
      <div class="dv-line"><h3>AI 汇总 · 请核对</h3><button type="button" @click="copy(ai)">复制 AI 汇总</button></div>
      <pre>{{ ai }}</pre>
    </template>
    <small v-if="copied" role="status">{{ copied }}</small>
  </section>
</template>
