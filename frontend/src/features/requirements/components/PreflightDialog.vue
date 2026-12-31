<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRequirementStore } from '../store'
import { STAGE_LABEL, type Requirement, type TransitionOption } from '../domain'
import { checkQuality, LEVELS, preflight, review, type Check, type PreflightInput } from '../preflight'
import styles from '../preflight.css?inline'

const props = defineProps<{
  req: Requirement
  option: TransitionOption
  note?: string
  deliverable?: string
  taskId?: string
  brief?: string
  hold?: string
  saved?: boolean
}>()
const emit = defineEmits<{ close: []; accept: [] }>()
const store = useRequirementStore()
const input = computed<PreflightInput>(() => ({
  id: props.req.id, role: store.role, expected_updated_at: props.req.updatedAt, to: props.option.to,
  task_id: props.taskId || '', note: props.note || '', deliverable: props.deliverable || '', brief: props.brief || ''
}))
const panel = ref<HTMLElement>()
const report = ref<Awaited<ReturnType<typeof preflight>>>()
const busy = ref<'' | 'rules' | 'ai' | 'quality'>('')
const failure = ref('')
const extra = ref<Check[]>([])
const context = ref('')
const suggestion = ref('')
const blocked = computed(() => report.value?.checks.some(c => c.level === 'block') || !!props.hold)
const disabled = computed(() => store.busy || store.loading || !!busy.value)
const confirmLabel = computed(() => {
  if (props.option.kind === 'skip') return '确认进入研发'
  switch (props.option.to) {
    case 'done': return '确认发布完成'
    case 'acceptance': return '确认提交验收'
    case 'handoff': return '确认评审通过'
    default: return '确认并' + props.option.action
  }
})
const summary = computed(() => {
  const rows = report.value?.checks || []
  const blockers = rows.filter(c => c.level === 'block').length
  const warnings = rows.filter(c => c.level === 'warn' || c.level === 'unknown').length
  return [['需处理', blockers], ['待核对', warnings], ['通过', rows.length - blockers - warnings]]
    .filter(([, count]) => count).map(([label, count]) => label + ' ' + count).join('　')
})
let disposed = false
const previousFocus = document.activeElement
const style = document.createElement('style')
function dismiss() {
  if (disposed) return
  disposed = true
  emit('close')
}
function accept() {
  if (disposed || disabled.value || !report.value || blocked.value) return
  disposed = true
  emit('accept')
}
async function load(action: 'rules' | 'quality' | 'ai') {
  if (disposed || disabled.value) return
  const r = report.value
  if (action === 'ai' && (!r?.model || !r.preview.trim() || !window.confirm(
      '将预览中的规则摘要和你填写的补充材料发送给「' + r.model + '」。请确认已脱敏，继续复核？'))) return
  failure.value = ''
  busy.value = action
  try {
    if (action === 'rules') {
      report.value = undefined
      suggestion.value = ''
      extra.value = []
      const result = await preflight(store.assistTransport, input.value, props.req.stage)
      if (!disposed) report.value = result
    } else if (action === 'quality' && r?.quality) {
      extra.value = []
      const checks = await checkQuality(store.assistTransport, input.value, r.token)
      if (!disposed) extra.value = checks
    } else if (action === 'ai' && r) {
      suggestion.value = ''
      const text = await review(store.assistTransport, input.value, r.token, context.value.trim())
      if (!disposed) suggestion.value = text
    }
  } catch (error) {
    if (!disposed) {
      failure.value = (error as Error).message || '暂时无法完成检查，请重试。'
      // A stale response invalidates the local proposal. An unavailable optional service does not.
      if (/已变化|已更新|重新检查/.test(failure.value)) report.value = undefined
    }
  } finally {
    busy.value = ''
  }
}
function trap(event: KeyboardEvent) {
  const entries = Array.from(panel.value?.querySelectorAll<HTMLElement>('button:enabled, summary, textarea:enabled') || [])
    .filter(el => el.getClientRects().length)
  const first = entries[0], last = entries[entries.length - 1]
  if (first && last && (event.target === panel.value || event.target === (event.shiftKey ? first : last))) {
    event.preventDefault()
    const target = event.shiftKey ? last : first
    target.focus()
  }
}
// Never confirm a different draft or carry an older result into the next requirement.
watch([input, () => props.req, () => store.actor, () => store.detail, () => props.hold], dismiss)
watch(context, () => { suggestion.value = '' })
onMounted(() => {
  style.textContent = styles
  document.head.append(style)
  panel.value?.focus()
  void load('rules')
})
onBeforeUnmount(() => {
  disposed = true
  style.remove()
  if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus({ preventScroll: true })
})
</script>

<template>
  <div class="modal-mask" data-vue="1" @click.self="dismiss">
    <section class="dialog req-check" ref="panel" role="dialog" aria-modal="true" aria-label="交付检查"
      tabindex="-1" @keydown.esc.stop.prevent="dismiss" @keydown.tab="trap">
      <header>
        <h2>交付检查</h2>
        <button type="button" class="link" :disabled="disabled" @click="load('rules')">重新检查</button>
      </header>
      <div class="between">
        <strong>{{ STAGE_LABEL[req.stage] }} → {{ STAGE_LABEL[option.to] }}</strong>
        <span v-if="report" class="muted" role="status">{{ summary }}</span>
      </div>
      <div class="check-body">
        <small v-if="saved" class="muted">已保存修改，确认后才会流转。</small>
        <small v-else-if="taskId" class="muted">按本次提交预检。确认后将先完成当前任务，再交接。</small>
        <p v-if="busy === 'rules'" role="status">正在核对当前需求和分工…</p>
        <template v-if="report">
          <ul class="check-list" aria-label="当前记录">
            <li v-for="row of report.checks" :key="row.key">
              <span :data-level="row.level">{{ LEVELS[row.level] }}</span>
              <div><strong>{{ row.label }}</strong><p>{{ row.detail }}</p></div>
            </li>
          </ul>
          <p class="warning" v-if="hold && !report.checks.some(c => c.level === 'block')">{{ hold }}</p>
          <template v-if="report.quality">
            <div class="between">
              <button type="button" class="link" :disabled="disabled" @click="load('quality')">
                {{ busy === 'quality' ? '正在读取禅道…' : '核对禅道测试与 Bug' }}
              </button>
              <small class="muted">仅读取可见数据，结果不发送给 AI</small>
            </div>
            <ul v-if="extra.length" class="check-list" aria-label="禅道补充信息">
              <li v-for="row of extra" :key="row.key">
                <span :data-level="row.level">{{ LEVELS[row.level] }}</span>
                <div><strong>{{ row.label }}</strong><p>{{ row.detail }}</p></div>
              </li>
            </ul>
          </template>
          <details v-if="report.model && report.preview.trim()">
            <summary>AI 复核 · {{ report.model }}</summary>
            <div class="ai-input">
              <small class="muted">仅发送下方规则摘要与自填材料。建议供人工核对，不自动提交。</small>
              <pre>{{ report.preview }}</pre>
              <label>补充核对材料（可选）
                <textarea v-model="context" data-vue="1" rows="3" maxlength="4000" :disabled="disabled"
                  placeholder="可粘贴验收条件或设计说明，请先移除账号、密钥和内部链接。"></textarea>
              </label>
              <button type="button" class="quiet" :disabled="disabled" @click="load('ai')">
                {{ busy === 'ai' ? '正在复核…' : '发送给 AI 复核' }}
              </button>
              <pre v-if="suggestion" role="status">{{ suggestion }}</pre>
            </div>
          </details>
          <small v-else class="muted">AI 复核暂不可用，可根据检查结果人工核对。</small>
        </template>
      </div>
      <p v-if="failure" class="warning" role="alert">{{ failure }}</p>
      <div class="between">
        <button type="button" class="quiet" @click="dismiss">返回修改</button>
        <button type="button" class="primary" :disabled="disabled || !report || blocked" @click="accept">
          {{ confirmLabel }}
        </button>
      </div>
    </section>
  </div>
</template>
