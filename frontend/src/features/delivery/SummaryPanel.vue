<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { DeliveryRuntime, Requirement } from './api'
import { brief, metrics } from './selectors'

const props = defineProps<{ rows: Requirement[]; today: string; summarize: DeliveryRuntime['summarize'] }>()
const report = computed(() => brief(props.rows, props.today))
const ai = ref(''), warning = ref(''), copied = ref(''), busy = ref(false)
let request = 0
function clear() {
  ++request
  ai.value = warning.value = copied.value = ''
}
watch(() => props.rows, clear, { flush: 'sync' })
onBeforeUnmount(clear)
async function generate() {
  if (busy.value || !props.rows.length) return
  clear()
  const ticket = request
  busy.value = true
  try {
    const result = await props.summarize(JSON.stringify(metrics(props.rows)))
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
    <div class="dv-line">
      <button class="primary" type="button" :disabled="busy" @click="generate">{{ busy ? '正在汇总…' : '生成 AI 汇总' }}</button>
      <small>点击后仅将当前筛选的统计数量发送给本机 Codex。项目名称、人员、正文和链接留在本机。</small>
    </div>
    <p v-if="warning" role="alert">{{ warning }}</p>
    <template v-if="ai">
      <div class="dv-line"><h3>AI 汇总 · 请核对</h3><button type="button" @click="copy(ai)">复制 AI 汇总</button></div>
      <pre>{{ ai }}</pre>
    </template>
    <small v-if="copied" role="status">{{ copied }}</small>
  </section>
</template>
