<script setup lang="ts">
/* Composer: auto-growing textarea with per-conversation drafts, image attach (paste / drop /
 * picker), ``@`` file mentions (workspace picker), ``/`` commands, agent · model · mode chips,
 * Enter to send / Shift+Enter for a newline, correct IME handling (``isComposing``), stop button
 * while streaming. The textarea is never re-created while typing: state updates only patch chips. */
import { computed, nextTick, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import AgentLogo from '../../../shared/components/AgentLogo.vue'
import ChatModelPicker from './ChatModelPicker.vue'
import { useChatStore } from '../store'
import { commandOf, mentionAt, providerOf } from '../selectors'
import type { ChatImageDraft } from '../types'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const el = ref<HTMLTextAreaElement | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const dragOver = ref(false)
const mentionIndex = ref(0)
const MAX_IMAGES = 4
const MAX_IMAGE_BYTES = 3 * 1024 * 1024

const draft = computed(() => store.draft)
const running = computed(() => !!store.pending || store.current?.status === 'running')
const pickerLocked = computed(() => running.value || store.sending || !!store.opening)
watch([pickerLocked, () => store.current?.id, () => store.freshKey], () => {
  if (store.popover === 'model') store.popover = ''
})
const provider = computed(() => providerOf(store.providers, draft.value.agent))
const disabled = computed(() => !draft.value.agent || !provider.value?.usable)
const modelText = computed(() => {
  if (!draft.value.agent) return '选择模型'
  const model = provider.value?.models.find(m => m.id === draft.value.model && (!m.account || m.account === draft.value.account))
  return model?.name || draft.value.model || 'Auto'
})
const agentText = computed(() => provider.value?.name || '选择智能体')
const canSend = computed(() => !disabled.value && !pickerLocked.value && (draft.value.text.trim().length > 0 || draft.value.images.length > 0))

/* --- files (@) ------------------------------------------------------------------------------- */
const fileItems = computed(() => {
  const q = (store.mention?.query || '').toLowerCase()
  const items = store.files?.items || []
  const filtered = q ? items.filter(i => i.path.toLowerCase().includes(q)) : items
  return filtered.slice(0, 12)
})
watch(fileItems, list => { if (mentionIndex.value >= list.length) mentionIndex.value = Math.max(0, list.length - 1) })

/* --- editing ------------------------------------------------------------------------------------ */
function grow() {
  const t = el.value
  if (!t) return
  t.style.height = 'auto'
  t.style.height = Math.min(t.scrollHeight, 200) + 'px'
}
function onInput() {
  draft.value.text = el.value?.value ?? ''
  store.caret = el.value?.selectionStart ?? 0
  grow()
  trackMention()
}
function onKeydown(event: KeyboardEvent) {
  // While an IME composition is in progress Enter confirms the candidate, not the message.
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Tab' && !event.shiftKey && command.value?.name === 'archify' && !draft.value.text.endsWith(' ')) {
    event.preventDefault()
    runCommand()
    return
  }
  if (store.mention) {
    if (event.key === 'ArrowDown') { mentionIndex.value = (mentionIndex.value + 1) % Math.max(1, fileItems.value.length); event.preventDefault(); return }
    if (event.key === 'ArrowUp') { mentionIndex.value = (mentionIndex.value - 1 + fileItems.value.length) % Math.max(1, fileItems.value.length); event.preventDefault(); return }
    if (event.key === 'Enter' || event.key === 'Tab') { const item = fileItems.value[mentionIndex.value]; if (item) { pickFile(item.path); event.preventDefault(); return } }
    if (event.key === 'Escape') { store.mention = null; return }
  }
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void submit()
  }
}
function trackMention() {
  const text = el.value?.value ?? ''
  const caret = el.value?.selectionStart ?? 0
  const hit = mentionAt(text, caret)
  store.mention = hit
  if (hit && hit.query !== store.filesQuery) {
    store.filesQuery = hit.query
    if (!store.files || store.files.cwd !== draft.value.cwd) void store.loadFiles(draft.value.cwd)
  }
}
function pickFile(path: string) {
  const t = el.value
  if (!t || !store.mention) return
  const before = t.value.slice(0, store.mention.start)
  const after = t.value.slice(t.selectionStart)
  t.value = before + '@' + path + ' ' + after
  draft.value.text = t.value
  store.mention = null
  const pos = (before + '@' + path + ' ').length
  nextTick(() => { t.focus(); t.setSelectionRange(pos, pos); grow() })
}

/* --- commands (/) ------------------------------------------------------------------------------ */
const command = computed(() => commandOf(draft.value.text))
function runCommand() {
  const c = command.value
  if (!c) return
  if (c.name === 'plan') store.setMode('plan')
  else if (c.name === 'agent') store.setMode('agent')
  else if (c.name === 'clear') store.startNew()
  else if (c.insert) {
    draft.value.text = c.insert
    nextTick(() => { el.value?.focus(); el.value?.setSelectionRange(c.insert.length, c.insert.length) })
    return
  }
  else return
  draft.value.text = ''
  if (el.value) el.value.value = ''
  grow()
}

/* --- images ------------------------------------------------------------------------------------- */
async function addImages(list: FileList | File[]) {
  for (const file of Array.from(list)) {
    if (!/^image\/(png|jpe?g|gif|webp)$/.test(file.type)) continue
    if (file.size > MAX_IMAGE_BYTES) { store.runtime?.notify(`${file.name} 超过 3MB，已跳过。`, true); continue }
    if (draft.value.images.length >= MAX_IMAGES) { store.runtime?.notify(`最多附加 ${MAX_IMAGES} 张图片。`, true); break }
    const data = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result || '').split(',')[1] || '')
      reader.onerror = () => reject(reader.error)
      reader.readAsDataURL(file)
    })
    const img: ChatImageDraft = { name: file.name, data, preview: `data:${file.type};base64,${data}` }
    draft.value.images = [...draft.value.images, img]
  }
  if (fileInput.value) fileInput.value.value = ''
}
function onPaste(event: ClipboardEvent) {
  const files = Array.from(event.clipboardData?.files || []).filter(f => f.type.startsWith('image/'))
  if (files.length) { event.preventDefault(); void addImages(files) }
}
function onDrop(event: DragEvent) {
  dragOver.value = false
  const files = Array.from(event.dataTransfer?.files || []).filter(f => f.type.startsWith('image/'))
  if (files.length) { event.preventDefault(); void addImages(files) }
}

/* --- send / stop ---------------------------------------------------------------------------------- */
async function submit() {
  if (!canSend.value) return
  try {
    await store.send(draft.value.text, draft.value.images.map(i => ({ data: i.data, name: i.name })))
    if (el.value) { el.value.value = ''; grow() }
    nextTick(() => el.value?.focus())
  } catch (e) {
    store.runtime?.notify((e as Error).message || '发送失败。', true)
    el.value?.focus()
  }
}
function retry() {
  const last = [...(store.current?.messages || [])].reverse().find(m => m.role === 'assistant' && m.error)
  if (last) void store.regenerate(last.id)
}
async function openContext() {
  const picked = await store.runtime?.openContext({ cwd: draft.value.cwd, task_key: draft.value.task_key, task_name: draft.value.task_name })
  if (picked) store.setWorkspace(picked.cwd, picked.task_key, picked.task_name)
}

/* Keep the DOM in sync when the draft is replaced from outside (send / new / open). */
watch(() => store.current?.id + ':' + store.freshKey, async () => { await nextTick(); if (el.value) { el.value.value = draft.value.text; grow() } })
watch(() => draft.value.text, value => { if (el.value && el.value.value !== value) { el.value.value = value; grow() } })
defineExpose({ focus: () => el.value?.focus() })
void props
</script>

<template>
  <div class="composer" :class="{ 'drag-over': dragOver, running }" @dragover.prevent="dragOver = true" @dragleave="dragOver = false" @drop="onDrop">
    <div v-if="draft.images.length" class="composer-images">
      <span v-for="(img, i) in draft.images" :key="i" class="chat-attach"><img :src="img.preview" :alt="img.name"><button type="button" class="mini" aria-label="移除图片" @click="draft.images = draft.images.filter((_, j) => j !== i)"><BaseIcon :path="icons.close || ''" /></button></span>
    </div>
    <div v-if="store.mention" class="composer-suggest">
      <div class="chat-suggest-head"><span>引用文件</span><small>{{ store.files?.cwd || draft.cwd }}</small></div>
      <div class="chat-suggest-list">
        <button v-for="(item, i) in fileItems" :key="item.path" type="button" class="chat-suggest-row" :class="{ active: i === mentionIndex }" @mousedown.prevent="pickFile(item.path)">
          <BaseIcon :path="item.dir ? icons.folder || '' : icons.file || ''" /><span>{{ item.path }}</span>
        </button>
        <p v-if="!fileItems.length" class="chat-suggest-note">{{ store.files ? '没有匹配的文件。' : '正在读取工作区…' }}</p>
      </div>
    </div>
    <div v-else-if="command" class="composer-suggest">
      <div class="chat-suggest-head"><span>命令</span></div>
      <button type="button" class="chat-suggest-row active" @mousedown.prevent="runCommand"><BaseIcon :path="icons.terminal || ''" /><span>{{ command.label }}</span><small>{{ command.hint }}</small></button>
    </div>
    <textarea ref="el" id="chat-input" rows="1" maxlength="20000" :placeholder="disabled ? '请先选择一个可用的智能体' : '给 Agent 发消息，Enter 发送，Shift+Enter 换行，/ 选命令，@ 引用文件'" aria-label="给 Agent 发消息"
      @input="onInput" @keydown="onKeydown" @click="trackMention" @paste="onPaste"></textarea>
    <div class="composer-bar">
      <span class="composer-left">
        <button type="button" class="mini" aria-label="添加图片" title="添加图片（PNG / JPG / GIF / WEBP，单张 ≤ 3MB）" @click="fileInput?.click()"><BaseIcon :path="icons.plus || ''" /></button>
        <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple hidden @change="fileInput?.files && addImages(fileInput.files)">
        <button type="button" class="composer-chip agent-chip" :disabled="pickerLocked" :class="{ active: store.popover === 'model' }" :aria-expanded="store.popover === 'model'" :title="'智能体：' + agentText + (pickerLocked ? '' : '（点击切换）')" :aria-label="'智能体：' + agentText" @click="store.popover = store.popover === 'model' ? '' : 'model'">
          <AgentLogo :agent="store.draft.agent" :icons="icons" /></button>
        <button type="button" class="composer-chip model" :disabled="pickerLocked" :aria-expanded="store.popover === 'model'" title="切换模型" @click="store.popover = store.popover === 'model' ? '' : 'model'">
          <span>{{ modelText }}</span><BaseIcon :path="icons.arrowDown || ''" /></button>
        <button type="button" class="composer-chip" :title="'工作区：' + (draft.cwd || '未指定') + '（点击修改）'" @click="openContext"><BaseIcon :path="icons.folder || ''" /><span>{{ (draft.cwd || '').split('/').filter(Boolean).pop() || '选择工作区' }}</span></button>
      </span>
      <span class="composer-right">
        <button type="button" class="composer-chip mode" :title="'切换模式（当前 ' + (draft.mode === 'plan' ? 'Plan' : 'Agent') + '）'" @click="store.setMode(draft.mode === 'plan' ? 'agent' : 'plan')">{{ draft.mode === 'plan' ? 'Plan 模式' : 'Agent 模式' }}</button>
        <button v-if="store.current?.messages?.some(m => m.role === 'assistant' && m.error) && !running" type="button" class="mini" aria-label="重试" title="重试上一条失败的消息" @click="retry"><BaseIcon :path="icons.refresh || ''" /></button>
        <span class="composer-send">
          <button v-if="running" type="button" class="primary chat-send stop" :disabled="store.stopping" aria-label="停止" @click="store.stop()"><BaseIcon :path="icons.stop || ''" /><span>{{ store.stopping ? '停止中' : '停止' }}</span></button>
          <button v-else type="button" class="primary chat-send" :disabled="!canSend" :title="disabled ? (provider?.reason || '请先选择一个可用的智能体') : '发送（Enter）'" aria-label="发送" @click="submit"><BaseIcon :path="icons.arrowUp || ''" /><span>发送</span></button>
        </span>
      </span>
    </div>
    <ChatModelPicker v-if="store.popover === 'model'" :icons="icons" />
  </div>
</template>
