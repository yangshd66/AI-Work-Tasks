<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Pagination from '../../../shared/components/Pagination.vue'
import { ROLE_META } from '../../roles'
import type { AssistStep } from '../assist'
import type { Requirement } from '../domain'
import { experiences, search, type Experience, type Lesson, type View } from '../experience'
import { useRequirementStore } from '../store'
import styles from '../experience.css?inline'

const props = defineProps<{ req: Requirement; step?: AssistStep; disabled: boolean }>()
const emit = defineEmits<{ insert: [text: string] }>()
const store = useRequirementStore()
const open = ref(false)
const records = ref<Experience[]>([])
const query = ref('')
const view = ref<View>('active')
const limit = ref(8)
const editor = ref<Lesson>()
const original = ref<Experience>()
const preview = ref(false)
const message = ref('')
const error = ref('')
const pending = ref(false)
const blocked = computed(() => !props.req.teamRevision ? '共享需求后即可查看和分享团队经验。'
  : !store.sync.online ? '团队目录离线，请先同步再查看经验。' : '')
const locked = computed(() => props.disabled || pending.value || !!blocked.value)
const rows = computed(() => search(records.value, view.value, query.value, props.step?.label))
const ready = computed(() => {
  const draft = editor.value
  return draft && draft.title.trim() && draft.content.trim() && draft.title.length <= 80 &&
    draft.content.length <= 2000 && draft.step.length <= 60
})
const scopeLabel = (item: Lesson) => item.scope === 'product' ? '本产品' : '全团队'
const style = document.createElement('style')
style.textContent = styles
onMounted(() => document.head.append(style))
let ticket = 0
onBeforeUnmount(() => { ++ticket; style.remove() })
watch([view, query, () => props.step?.id], () => { limit.value = 8 })

function closeEditor() {
  original.value = editor.value = undefined
  preview.value = false
  error.value = ''
}
watch([() => props.req.id, () => store.actor, () => store.role, () => store.sync.directory], () => {
  ++ticket
  pending.value = open.value = false
  records.value = []
  query.value = message.value = ''
  view.value = 'active'
  closeEditor()
}, { flush: 'sync' })
watch([() => props.req.teamRevision, () => props.req.updatedAt, blocked], () => {
  ++ticket
  records.value = []
  preview.value = pending.value = false
  if (open.value && !blocked.value) void request('list')
}, { flush: 'sync' })

async function request(action: 'list' | 'save' | 'archive', item?: Experience) {
  if (pending.value || blocked.value || (action !== 'list' && locked.value)) return
  const draft = editor.value
  if (action === 'save' && (!draft || !ready.value || !preview.value)) return
  if (action === 'archive' && (!item?.mine || !window.confirm(
    (item.archived ? '恢复后将在' + scopeLabel(item) + '中重新可见' : '下架后其他成员将无法再查看，已引用的内容会保留')
      + '。确认' + (item.archived ? '恢复' : '下架') + '「' + item.title + '」？'))) return
  const current = ++ticket
  pending.value = true
  if (action === 'list') records.value = []
  error.value = message.value = ''
  try {
    const api = experiences(store.assistTransport, props.req)
    const next = await (action === 'save' && draft ? api.save(draft, original.value)
      : action === 'archive' && item ? api.archive(item) : api.list())
    if (current !== ticket) return
    records.value = next
    if (action !== 'list') {
      message.value = action === 'save' ? (original.value ? '已更新经验。' : '已分享经验。')
        : item?.archived ? '已恢复经验。' : '已下架，可在「我已下架」中恢复。'
      closeEditor()
      query.value = ''
      view.value = action === 'archive' && !item?.archived ? 'archived' : 'mine'
    }
  } catch (e) {
    if (current === ticket) {
      error.value = (e as Error).message || '团队经验暂不可用，请稍后重试。'
      preview.value = false
    }
  } finally {
    if (current === ticket) pending.value = false
  }
}
function toggle() {
  open.value = !open.value
  if (open.value && !editor.value) void request('list')
}
function edit(item?: Experience) {
  if (locked.value || (item && (!item.mine || item.archived))) return
  message.value = error.value = ''
  original.value = item
  editor.value = item ? { title: item.title, content: item.content, scope: item.scope, step: item.step }
    : { title: '', content: '', scope: 'product', step: props.step?.label || '' }
}
function review() {
  const draft = editor.value
  if (locked.value || !draft || !ready.value) return
  editor.value = { title: draft.title.trim(), content: draft.content.trim(), step: draft.step.trim(), scope: draft.scope }
  error.value = ''
  preview.value = true
}
function insert(item: Experience) {
  if (locked.value || item.archived || !props.step) return
  const text = '团队经验 · ' + item.title + '\n' + item.content
  if (props.step.input.includes(text)) { error.value = '本步已引用这条经验。'; return }
  if (props.step.input.length + text.length + 2 > 12000) { error.value = '本步输入超出 12000 字，请精简后再引用。'; return }
  error.value = ''
  emit('insert', text)
}
</script>

<template>
  <section class="team-experience" data-vue="1" aria-label="团队经验">
    <small v-if="blocked" class="muted">{{ blocked }}</small>
    <template v-else>
      <button type="button" class="link" :aria-expanded="open" @click="toggle">{{ open ? '收起团队经验' : '团队经验' }}</button>
      <div v-if="open" class="te-panel">
        <p v-if="pending" role="status">正在同步团队经验…</p>
        <p v-else-if="error" role="alert" class="warning">{{ error }}</p>
        <p v-else-if="message" role="status" class="muted">{{ message }}</p>
        <template v-if="editor">
          <strong>{{ preview ? '核对即将分享的经验' : original ? '编辑经验' : '分享经验' }}</strong>
          <small class="muted">团队目录内保存作者账号、角色和来源需求编号。请去除姓名、联系方式、链接、密钥及业务数据。</small>
          <template v-if="preview">
            <small>分享范围　{{ scopeLabel(editor) }} · {{ editor.step || '通用' }} · 需求 {{ original?.source || req.code || req.id }}</small>
            <strong>{{ editor.title }}</strong>
            <p class="te-content">{{ editor.content }}</p>
            <div class="te-row">
              <button type="button" class="quiet" :disabled="pending" @click="preview = false">返回修改</button>
              <button type="button" class="primary" :disabled="locked" @click="request('save')">已脱敏，确认分享</button>
            </div>
          </template>
          <template v-else>
            <label>标题<input v-model="editor.title" data-vue="1" maxlength="80" :disabled="pending" placeholder="一句话概括适用场景和做法" /></label>
            <div class="te-row">
              <label>分享范围<select v-model="editor.scope" data-vue="1" :disabled="pending">
                <option value="product">本产品</option><option value="team">全团队</option>
              </select></label>
              <label>适用步骤<input v-model="editor.step" data-vue="1" maxlength="60" placeholder="留空表示通用" :disabled="pending" /></label>
            </div>
            <label>经验内容
              <textarea v-model="editor.content" data-vue="1" maxlength="2000" rows="5" :disabled="pending"
                placeholder="说明遇到的问题、验证有效的做法和适用条件" />
            </label>
            <div class="te-row">
              <button v-if="!original && step?.output.trim() && !editor.content" type="button" class="link"
                :disabled="locked" @click="editor.content = step.output.trim()">带入本步结果</button>
              <small :class="editor.content.length > 2000 ? 'warning' : 'muted'">{{ editor.content.length }} / 2000 字</small>
              <button type="button" class="quiet" :disabled="pending" @click="closeEditor">取消</button>
              <button type="button" class="primary" :disabled="locked || !ready" @click="review">预览分享</button>
            </div>
          </template>
        </template>
        <template v-else>
          <div class="te-row">
            <input v-model="query" type="search" data-vue="1" aria-label="搜索团队经验" placeholder="搜索标题、正文、角色或步骤" />
            <select v-model="view" data-vue="1" aria-label="筛选团队经验">
              <option value="active">可用经验</option><option value="mine">我分享的</option><option value="archived">我已下架</option>
            </select>
            <button type="button" class="link" :disabled="pending" @click="request('list')">刷新</button>
            <button type="button" class="quiet" :disabled="locked" @click="edit()">分享经验</button>
          </div>
          <small v-if="step && view !== 'archived'" class="muted">优先显示本步经验。引用只追加到本步输入，点击生成后才会发送给模型。</small>
          <p v-if="!pending && !error && !rows.length" class="muted">{{ query ? '未找到匹配的经验。' : '此分类暂无经验。' }}</p>
          <details v-for="row in rows.slice(0, limit)" :key="row.id + row.revision">
            <summary>{{ row.title }}　<small class="muted">{{ ROLE_META[row.role].short }} · {{ row.step || '通用' }} · {{ scopeLabel(row) }}</small></summary>
            <small class="muted">{{ row.author }} · 需求 {{ row.source }} · {{ row.updated_at.slice(0, 10) }}</small>
            <p class="te-content">{{ row.content }}</p>
            <div class="te-row">
              <button v-if="step && !row.archived" type="button" class="quiet" :disabled="locked" @click="insert(row)">引用到本步</button>
              <button v-if="row.mine && !row.archived" type="button" class="link" :disabled="locked" @click="edit(row)">编辑经验</button>
              <button v-if="row.mine" type="button" class="link" :disabled="locked" @click="request('archive', row)">{{ row.archived ? '恢复' : '下架' }}</button>
            </div>
          </details>
          <Pagination :shown="limit" :total="rows.length" label="经验" @more="limit += 8" />
        </template>
      </div>
    </template>
  </section>
</template>
