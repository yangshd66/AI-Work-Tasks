<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRequirementStore } from '../store'
import { carryDrafts, generate, plan, turnOf } from '../assist'
import type { Requirement } from '../domain'
import type { WorkflowConfig } from '../workflow'
import WorkflowEditor from './WorkflowEditor.vue'
import TeamExperience from './TeamExperience.vue'

const props = defineProps<{ req: Requirement; brief: string }>()
const emit = defineEmits<{ brief: [text: string]; submitNote: [text: string] }>()
const store = useRequirementStore()
const open = ref(false)
const pending = ref(false)
const message = ref('')
const session = computed(() => {
  const last = store.assistDrafts.get(props.req.id)
  if (last && last.stage === props.req.stage && last.turn === turnOf(props.req)) return last
  return undefined
})
const step = computed(() => session.value?.steps[session.value.active])
const result = computed(() => (step.value?.output || step.value?.input || '').trim())
const stale = computed(() => !!session.value && session.value.revision !== props.req.updatedAt)
const locked = computed(() => pending.value || store.busy)
const role = computed(() => ({ product:'产品', ui:'设计', dev:'研发', qa:'测试' })[store.role])
const skillNames = computed(() => step.value?.selected.map(id => session.value?.skills.find(s => s.id === id)?.name).join(' → '))
let ticket = 0
onBeforeUnmount(() => { ticket++ })
onMounted(() => {
  // A recommendation opens the editable plan. It never generates or submits anything.
  if (store.consumeAssistant(props.req.id)) toggle()
})
watch(() => props.req.updatedAt, () => {
  if (pending.value) message.value = '需求已更新，本次生成结果已丢弃，请重新读取。'
  pending.value = false
  ticket++
})

async function load(reset = false, saved?: WorkflowConfig) {
  if (locked.value || (reset && !window.confirm('按最新需求重新生成步骤？本次未提交的步骤草稿会被替换。'))) return
  const request = ++ticket
  pending.value = true
  message.value = ''
  try {
    const data = await plan(store.assistTransport, props.req)
    if (request === ticket) {
      if (saved && session.value) {
        carryDrafts(session.value, data)
        message.value = '已更新本阶段的默认流程，已保留启用步骤的草稿。'
      }
      store.assistDrafts.set(props.req.id, data)
      if (reset) emit('brief', '')
    }
  } catch (e) {
    if (request === ticket) {
      if (saved && session.value) session.value.workflow = saved
      message.value = (saved ? '设置已保存，刷新流程失败。' : '') + ((e as Error).message || '读取助手失败，请重试。')
    }
  } finally {
    if (request === ticket) pending.value = false
  }
}
function insert(text: string) {
  const current = step.value
  if (!current || locked.value || stale.value || !text.trim()) return
  const next = [current.input.trim(), text.trim()].filter(Boolean).join('\n\n')
  if (next.length > 12000) { message.value = '引用后超过 12000 字，请先精简本步输入。'; return }
  current.input = next
  message.value = '经验已加入输入。请核对内容，已有结果不会自动更新。'
}
function toggle() {
  open.value = !open.value
  if (open.value && !session.value && !pending.value) void load()
}
function choose(index: number) {
  if (!session.value || locked.value) return
  session.value.active = index
  message.value = ''
}
async function run() {
  const s = step.value
  if (!s || locked.value || stale.value || !s.input.trim() || !session.value?.model) return
  if (s.output && !window.confirm('本次生成成功后将替换当前步骤的结果，继续吗？')) return
  const request = ++ticket
  pending.value = true
  message.value = ''
  try {
    const text = await generate(store.assistTransport, props.req, s)
    if (request === ticket) s.output = text
  } catch (e) {
    if (request === ticket) message.value = (e as Error).message || '生成失败，草稿已保留。'
  } finally {
    if (request === ticket) pending.value = false
  }
}
function carry() {
  const current = session.value
  if (!current || !step.value || !result.value || locked.value) return
  const next = current.steps[current.active + 1]
  if (!next) return
  const input = next.draft + '\n\n上一步 · ' + step.value.label + '\n' + result.value
  if (input.length > 12000) { message.value = '合并后超过 12000 字，请精简本步结果。'; return }
  if ((next.input !== next.draft || next.output) && !window.confirm('下一步已有草稿，是否用这次交接内容重新开始下一步？')) return
  next.input = input
  next.from = step.value.label
  next.output = ''
  choose(current.active + 1)
}
function prepare() {
  if (!result.value || result.value.length > 4000 || locked.value || stale.value) return
  emit('brief', result.value)
  open.value = false
}
</script>

<template>
  <section class="role-assist" data-vue="1">
    <div class="between">
      <button class="link" type="button" :aria-expanded="open" @click="toggle">
        {{ open ? '收起' : '打开' }}{{ role }}流程助手
      </button>
      <small class="muted">{{ session && step ? (session.active + 1) + ' / ' + session.steps.length + '　' + step.label : '分步处理 · 可组合多个 Skill' }}</small>
    </div>
    <div v-if="open" class="assist-body">
      <p v-if="message" role="alert" class="warning">{{ message }}</p>
      <p v-if="!session && pending" role="status">正在读取需求与当前角色的技能…</p>
      <button v-if="!session && !pending" type="button" class="quiet" @click="load()">重新读取</button>
      <template v-if="session && step">
        <WorkflowEditor v-if="session.workflow" :session="session" :req="req" :disabled="locked || stale"
          :transport="store.assistTransport" @saved="load(false, $event)" />
        <div class="assist-steps">
          <button v-for="(s, i) in session.steps" :key="s.id" type="button" class="chip" :class="{active: i === session.active}"
            :aria-current="i === session.active ? 'step' : undefined" :disabled="locked" @click="choose(i)">
            {{ i + 1 }}　{{ s.label }}
          </button>
        </div>
        <div class="between">
          <span>{{ step.purpose }}</span>
          <button type="button" class="link" :disabled="locked" @click="load(true)">重新读取需求</button>
        </div>
        <p v-if="stale" class="warning">需求有更新，旧草稿仅供参考。请重新读取后再生成或交接。</p>
        <p v-if="session.warning" class="warning">{{ session.warning }}</p>
        <details v-if="session.skills.length">
          <summary>本步技能　{{ skillNames || '未选择，可展开添加' }}</summary>
          <div class="assist-skills">
            <label v-for="s in session.skills" :key="s.id" class="check">
              <input v-model="step.selected" :value="s.id" type="checkbox" data-vue="1"
                :disabled="locked || (!step.selected.includes(s.id) && step.selected.length >= 8)" />
              <span>{{ s.name }}<small class="muted">{{ s.description }}</small></span>
            </label>
          </div>
          <small class="muted">按勾选顺序使用，最多 8 项。取消再勾选可排到最后。</small>
        </details>
        <small v-if="step.reason" class="muted">
          {{ JSON.stringify(step.recommended) === JSON.stringify(step.selected) ? step.reason : '本步已手动调整' }}
          <button v-if="step.recommended && JSON.stringify(step.recommended) !== JSON.stringify(step.selected)"
            type="button" class="link" :disabled="locked" @click="step.selected = [...step.recommended]">恢复本步配置</button>
        </small>
        <TeamExperience :req="req" :step="step" :disabled="locked || stale" @insert="insert" />
        <label>本步输入{{ step.from ? ' · 已带入「' + step.from + '」结果' : '' }}
          <textarea v-model="step.input" rows="5" maxlength="12000" data-vue="1" :disabled="pending" />
        </label>
        <div class="between">
          <small class="muted">{{ session.model ? '点击生成，仅将本步输入和所选技能发送给 ' + session.model + '。' : '可手工整理。使用 AI 请先在设置中启用并登录 Codex。' }}</small>
          <button type="button" class="quiet" :disabled="locked || stale || !session.model || !step.input.trim() || step.input.length > 12000" @click="run">
            {{ pending ? '正在处理…' : '生成本步草稿' }}
          </button>
        </div>
        <label>本步结果
          <textarea v-model="step.output" rows="4" data-vue="1" placeholder="可手工填写或修改 AI 草稿。留空则沿用本步输入。" :disabled="pending" />
        </label>
        <small class="muted">步骤草稿仅在本次工作台会话保留。核对结果后，可传给下一步或选为正式交接说明。</small>
        <div class="row-actions">
          <button v-if="store.role === 'dev'" type="button" class="quiet" :disabled="locked || stale || !result || result.length > 2000" @click="emit('submitNote', result)">填入提测说明</button>
          <button type="button" class="quiet" :disabled="locked || stale || !result || result.length > 4000" @click="prepare">确认用作交接说明</button>
          <button v-if="session.active + 1 < session.steps.length" type="button" class="primary" :disabled="locked || stale || !result" @click="carry">传给下一步</button>
        </div>
        <small v-if="result.length > 4000" class="warning">交接说明最多 4000 字，请精简本步结果。</small>
      </template>
    </div>
    <div v-if="brief" class="assist-share">
      <div class="between"><strong>下次流转将附上这段说明</strong>
        <button type="button" class="link" :disabled="store.busy" @click="emit('brief', '')">取消附带</button></div>
      <p class="handoff-text">{{ brief }}</p>
    </div>
  </section>
</template>
