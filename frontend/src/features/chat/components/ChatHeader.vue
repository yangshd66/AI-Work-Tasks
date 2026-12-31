<script setup lang="ts">
/* Conversation header: title, agent · model · workspace · branch · task link, live state, and the
 * rename / pin / delete actions. Writes go through the store (rename / pin / delete); the task
 * link and the settings entry delegate to the shell. */
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import AgentLogo from '../../../shared/components/AgentLogo.vue'
import { useChatStore } from '../store'
import { agentLabel, modelLabel } from '../selectors'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const renaming = ref(false)
const title = ref('')
const running = computed(() => !!store.pending || store.current?.status === 'running')
const session = computed(() => store.current)
const agentName = computed(() => agentLabel(store.provider, store.draft.agent))
const modelName = computed(() => modelLabel(store.provider, store.draft.model))
const where = computed(() => (store.draft.cwd || '').split('/').filter(Boolean).pop() || session.value?.workspace || '')
const heading = computed(() => session.value?.title || (store.draft.resume_thread ? '继续开发' : store.composing ? '新会话' : '会话'))
const streamText = computed(() => ({ streaming: '流式连接', polling: '轮询', reconnecting: '重连中', offline: '已断开', idle: '' })[store.streamState] || '')

function startRename() {
  if (!session.value) return
  title.value = session.value.title || ''
  renaming.value = true
}
async function saveRename() {
  const value = title.value.trim()
  renaming.value = false
  if (!value || !session.value || value === session.value.title) return
  try { await store.rename(session.value.id, value.slice(0, 60)) } catch (e) { store.runtime?.notify((e as Error).message, true) }
}
async function remove() {
  if (!session.value) return
  if (!confirm(`删除会话「${session.value.title || '新会话'}」？此操作不可恢复。`)) return
  try { await store.remove(session.value.id) } catch (e) { store.runtime?.notify((e as Error).message, true) }
}
</script>

<template>
  <header class="chat-head">
    <div class="chat-head-main">
      <template v-if="renaming && session">
        <input class="chat-rename-input" v-model="title" maxlength="60" aria-label="会话标题" @keydown.enter.prevent="saveRename" @keydown.esc="renaming = false" @blur="saveRename" ref="renameInput">
      </template>
      <h2 v-else :title="heading">{{ heading }}</h2>
      <p class="chat-meta">
        <span class="chat-meta-item"><AgentLogo :agent="store.draft.agent" :icons="icons" />{{ agentName || '选择智能体' }}</span>
        <span v-if="modelName" class="chat-meta-item">{{ modelName }}</span>
        <span v-if="where" class="chat-meta-item clip" :title="store.draft.cwd"><BaseIcon :path="icons.folder || ''" />{{ where }}</span>
        <span v-if="session?.branch" class="chat-meta-item" :title="'当前分支：' + session.branch"><BaseIcon :path="icons.branch || ''" />{{ session.branch }}</span>
        <button v-if="store.draft.task_key" type="button" class="chat-task-link" :title="'打开任务：' + (store.draft.task_name || store.draft.task_key)" @click="store.runtime?.openTask(store.draft.task_key)"><BaseIcon :path="icons.tasks || ''" /><span class="chat-task-name">{{ store.draft.task_name || store.draft.task_key }}</span></button>
        <span class="chat-state" :class="running ? 'running' : 'idle'"><i></i>{{ running ? (store.pending?.phase === 'starting' ? '启动中' : '执行中') : '空闲' }}</span>
        <span v-if="streamText && running" class="chat-stream-state" :title="store.streamState === 'polling' ? '浏览器不支持流式读取，已降级为轮询' : ''">{{ streamText }}</span>
      </p>
    </div>
    <div class="chat-head-actions">
      <button v-if="session" type="button" class="mini" :aria-label="session.pinned ? '取消置顶' : '置顶'" :title="session.pinned ? '取消置顶' : '置顶'" :class="{ on: session.pinned }" @click="store.togglePin(session.id)"><BaseIcon :path="icons.pin || ''" /></button>
      <button v-if="session" type="button" class="mini" aria-label="重命名会话" title="重命名" @click="startRename"><BaseIcon :path="icons.edit || ''" /></button>
      <button v-if="session" type="button" class="mini" aria-label="删除会话" title="删除" @click="remove"><BaseIcon :path="icons.trash || ''" /></button>
      <button type="button" class="mini" aria-label="外部智能体设置" title="外部智能体设置" @click="store.runtime?.openSettings('agents')"><BaseIcon :path="icons.settings || ''" /></button>
    </div>
  </header>
</template>
