<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { WorkspaceTransport } from '../../../api/workspaceClient'
import type { AssistSession } from '../assist'
import { STAGE_LABEL, type ReqStage, type Requirement } from '../domain'
import { saveWorkflow, workflowSettings, type WorkflowConfig, type WorkflowStep } from '../workflow'
import styles from '../workflow.css?inline'

const props = defineProps<{
  req: Pick<Requirement, 'id' | 'updatedAt'>
  session: AssistSession
  disabled: boolean
  transport: WorkspaceTransport
}>()
const emit = defineEmits<{ saved: [config: WorkflowConfig] }>()
const config = computed(() => props.session.workflow)
const stage = computed(() => {
  const key = config.value?.stage
  return key === 'delivery' ? '交付看板' : STAGE_LABEL[key as ReqStage] || key
})
const open = ref(false)
const pending = ref(false)
const message = ref('')
const draft = ref<WorkflowStep[]>([])
const locked = computed(() => props.disabled || pending.value)
const dirty = computed(() => JSON.stringify(workflowSettings(draft.value)) !==
  JSON.stringify(workflowSettings(config.value?.steps || [])))
const names = computed(() => new Map(props.session.skills.map(s => [s.id, s.name])))
const selections = computed(() => new Map(props.session.steps.map(s => [s.id, s.selected])))
const combination = (ids: string[] = []) => ids.map(id => names.value.get(id) || '已失效').join(' → ') || '不使用技能'
const missing = (s: WorkflowStep) => s.skills.filter(id => !names.value.has(id))
const validation = computed(() => {
  if (!draft.value.some(s => s.enabled && !s.condition)) return '请至少启用一个没有触发条件的常规步骤。'
  if (draft.value.some(s => s.mode === 'fixed' && missing(s).length)) return '请移除不可用的技能，或改为智能推荐。'
  return ''
})
let ticket = 0
const style = document.createElement('style')
onMounted(() => { style.textContent = styles; document.head.append(style) })
onBeforeUnmount(() => { ticket++; style.remove() })

function discard() {
  draft.value = (config.value?.steps || []).map(s => ({ ...s, skills: [...s.skills] }))
  message.value = ''
}
watch([() => props.req.id, () => props.req.updatedAt, config], () => {
  ticket++
  pending.value = false
  open.value = false
  discard()
}, { immediate: true, flush: 'sync' })

function move(i: number, offset: number) {
  const step = draft.value[i]
  if (!step || !draft.value[i + offset] || locked.value) return
  draft.value.splice(i, 1)
  draft.value.splice(i + offset, 0, step)
}
function pin(step: WorkflowStep) {
  step.mode = 'fixed'
  step.skills = [...(selections.value.get(step.id) || [])]
}
async function save(reset = false) {
  if (locked.value || !config.value || (!reset && (!dirty.value || validation.value))) return
  if (reset) {
    if (!window.confirm('恢复本阶段的系统流程和技能推荐？已保存的个人配置和未保存的流程调整将被替换。')) return
  } else {
    const removed = props.session.steps.filter(s => (s.output || s.input !== s.draft) &&
      draft.value.some(d => d.id === s.id && !d.enabled))
    if (removed.length && !window.confirm('停用后将清除此处的步骤草稿，继续吗？\n' + removed.map(s => s.label).join('、'))) return
  }
  const request = ++ticket
  pending.value = true
  message.value = ''
  try {
    const result = await saveWorkflow(props.transport, props.req, config.value, reset ? null : draft.value)
    if (request !== ticket) return
    open.value = false
    emit('saved', result)
  } catch (e) {
    if (request === ticket) message.value = (e as Error).message || '未能保存流程，调整已保留。'
  } finally {
    if (request === ticket) pending.value = false
  }
}
</script>

<template>
  <section v-if="config" class="workflow-editor" data-vue="1">
    <div class="between">
      <button type="button" class="link" :aria-expanded="open" :disabled="pending" @click="open = !open">
        {{ open ? '收起默认流程' : '默认流程' }}
      </button>
      <small class="muted">{{ stage }} · {{ dirty ? '有未保存的调整' : config.custom ? '个人配置' : '系统推荐' }}</small>
    </div>
    <div v-if="open" class="workflow-body">
      <small class="muted">仅调整本账号在「{{ stage }}」阶段的助手。保存后重排步骤、更新技能选择，保留启用步骤的草稿。业务流程和验收要求保持不变。</small>
      <div v-for="(step, i) in draft" :key="step.id" class="workflow-row">
        <div class="between">
          <label class="check">
            <input v-model="step.enabled" type="checkbox" data-vue="1" :disabled="locked" :aria-label="'启用' + step.label" />
            <strong>{{ i + 1 }}　{{ step.label }}</strong>
            <small v-if="!step.enabled" class="muted">已停用</small>
          </label>
          <div class="row-actions">
            <select v-model="step.mode" :aria-label="step.label + '的技能模式'" data-vue="1" :disabled="locked">
              <option value="auto">智能推荐</option>
              <option value="fixed">固定组合</option>
            </select>
            <button type="button" class="mini" :aria-label="'上移' + step.label" title="上移" :disabled="locked || i === 0" @click="move(i, -1)">↑</button>
            <button type="button" class="mini" :aria-label="'下移' + step.label" title="下移" :disabled="locked || i + 1 === draft.length" @click="move(i, 1)">↓</button>
          </div>
        </div>
        <small v-if="step.condition" class="muted">按需触发 · {{ step.condition }}</small>
        <div v-if="selections.has(step.id)" class="between">
          <small class="muted">当前选择　{{ combination(selections.get(step.id)) }}</small>
          <button type="button" class="link" :disabled="locked" :aria-label="'固定' + step.label + '的当前选择'"
            @click="pin(step)">固定本步当前选择</button>
        </div>
        <template v-if="step.mode === 'fixed'">
          <button v-for="id in missing(step)" :key="id" type="button" class="link" :disabled="locked"
            @click="step.skills = step.skills.filter(s => s !== id)">移除已失效技能「{{ id }}」</button>
          <details v-if="session.skills.length">
            <summary>编辑组合　{{ combination(step.skills) }}</summary>
            <div class="assist-skills">
              <label v-for="skill in session.skills" :key="skill.id" class="check">
                <input v-model="step.skills" type="checkbox" data-vue="1" :value="skill.id"
                  :disabled="locked || (step.skills.length >= 8 && !step.skills.includes(skill.id))" />
                <span>{{ skill.name }}<small class="muted">{{ skill.description }}</small></span>
              </label>
            </div>
            <small class="muted">按勾选顺序使用，最多 8 项。留空表示跳过所有技能。</small>
          </details>
          <small v-else class="muted">当前没有可选技能，固定空组合时将跳过所有技能。</small>
        </template>
      </div>
      <p v-if="validation || message" role="alert" class="warning">{{ validation || message }}</p>
      <div class="row-actions">
        <button type="button" class="primary" :disabled="locked || !dirty || !!validation" @click="save()">{{ pending ? '正在保存…' : '保存默认流程' }}</button>
        <button type="button" class="quiet" :disabled="locked || !dirty" @click="discard">撤销修改</button>
        <button v-if="config.custom" type="button" class="link" :disabled="locked" @click="save(true)">恢复系统默认</button>
      </div>
    </div>
  </section>
</template>
