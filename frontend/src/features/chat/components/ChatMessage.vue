<script setup lang="ts">
/* One message. User rows are plain bubbles with attachments; assistant rows carry the agent badge,
 * Markdown body, folded tool steps, usage line and hover actions (copy / regenerate). The streaming
 * placeholder (``pending``) shows the live text, a caret and the startup phase instead of dots. */
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import AgentLogo from '../../../shared/components/AgentLogo.vue'
import MarkdownBody from './MarkdownBody.vue'
import ChatToolSteps from './ChatToolSteps.vue'
import ChatUsage from './ChatUsage.vue'
import type { ChatMessage, ChatPending, ChatProvider, ChatStep } from '../types'
import { agentLabel, modelLabel } from '../selectors'

const props = defineProps<{
  message: ChatMessage
  pending?: ChatPending | null
  icons: Record<string, string>
  providers: ChatProvider[]
  sessionId: string
  canRegenerate: boolean
}>()
const emit = defineEmits<{ regenerate: [id: string]; copy: [text: string, done: () => void] }>()
const copied = ref(false)
const isUser = computed(() => props.message.role === 'user')
const isSystem = computed(() => props.message.role === 'system')
const live = computed(() => !!props.pending && !isUser.value)
const agentId = computed(() => (live.value ? props.pending?.agent || props.message.agent || '' : props.message.agent || ''))
const provider = computed(() => props.providers.find(p => p.id === agentId.value))
const agentName = computed(() => agentLabel(provider.value, agentId.value))
const modelName = computed(() => modelLabel(provider.value, live.value ? props.pending?.model || '' : props.message.model || ''))
const text = computed(() => (live.value ? props.pending?.text || '' : props.message.text))
const steps = computed<ChatStep[]>(() => (live.value ? props.pending?.steps || [] : props.message.steps || []))
const showSteps = computed(() => steps.value.length > 0 && !(steps.value.length === 1 && !steps.value[0]?.title))
const error = computed(() => (live.value ? props.pending?.error || '' : props.message.error || ''))
const phase = computed(() => (live.value ? props.pending?.phase || '' : ''))
const phaseHint = computed(() => (live.value ? props.pending?.phase_hint || '' : ''))
const stopped = computed(() => (live.value ? props.pending?.state === 'interrupted' : props.message.stopped))
/* What the agent is doing while no text has arrived yet: the latest running step, else the phase. */
const workingText = computed(() => {
  const running = [...steps.value].reverse().find(s => s.status === 'running')
  if (running?.title) return running.title
  if (phase.value === 'thinking') return '思考中…'
  return `等待 ${agentName.value} 回复…`
})
const time = computed(() => (props.message.time || '').slice(11, 16))
const imageUrl = (file: string) => `/api/workspace/chat-image?${new URLSearchParams({ sid: props.sessionId, name: file })}`

async function copy() {
  const value = text.value
  emit('copy', value, () => { copied.value = true; setTimeout(() => { copied.value = false }, 1500) })
}
</script>

<template>
  <div v-if="isSystem" class="chat-msg system">
    <div class="chat-system-note"><BaseIcon :path="icons.info || ''" /><span>{{ message.text }}</span></div>
  </div>
  <div v-else-if="isUser" class="chat-msg user" :data-id="message.id">
    <div class="chat-bubble user">
      <p v-if="message.text" class="chat-text">{{ message.text }}</p>
      <div v-if="message.images?.length" class="chat-shots">
        <a v-for="img in message.images" :key="img.file" class="chat-shot" :href="imageUrl(img.file)" target="_blank" rel="noopener" :title="img.name || '附图'">
          <img :src="imageUrl(img.file)" :alt="img.name || '附图'" loading="lazy"></a>
      </div>
    </div>
    <small v-if="time" class="chat-stamp">{{ time }}</small>
  </div>
  <div v-else class="chat-msg agent" :class="{ pending: live, error: !!error }" :data-id="message.id">
    <!-- While the agent works, a light sweeps around its own logo (after Antumi) instead of three
         anonymous dots: you always see *which* agent is busy. -->
    <span class="chat-avatar" :class="{ working: live }"><AgentLogo :agent="agentId" :icons="icons" tint /></span>
    <div class="chat-msg-main">
      <div class="chat-msg-head">
        <strong>{{ agentName }}</strong>
        <span v-if="modelName">{{ modelName }}</span>
        <span v-if="stopped" class="chat-badge stopped">已停止</span>
        <span v-else-if="error" class="chat-badge error">异常</span>
        <span v-else-if="live" class="chat-badge live"><i></i>{{ phase === 'starting' ? '启动中' : '生成中' }}</span>
        <span class="chat-msg-actions">
          <button v-if="text && !live" type="button" class="mini" :aria-label="copied ? '已复制' : '复制'" :title="copied ? '已复制' : '复制'" @click="copy"><BaseIcon :path="copied ? (icons.check || '') : (icons.copy || '')" /></button>
          <button v-if="canRegenerate && !live" type="button" class="mini" aria-label="重新生成" title="重新生成" @click="emit('regenerate', message.id)"><BaseIcon :path="icons.refresh || ''" /></button>
        </span>
      </div>
      <div class="chat-bubble agent">
        <MarkdownBody v-if="text" :source="text" :copy-icon="icons.copy || ''" :check-icon="icons.check || ''" />
        <span v-else-if="live && phase === 'starting'" class="chat-phase">
          <span class="chat-phase-text">正在启动 {{ agentName }}…<small v-if="phaseHint">{{ phaseHint }}</small></span>
        </span>
        <!-- No text yet but the agent is already running a step: say what it is doing. -->
        <span v-else-if="live" class="chat-phase" aria-label="等待回复">
          <span class="chat-phase-text">{{ workingText }}<small v-if="phaseHint">{{ phaseHint }}</small></span>
        </span>
        <p v-else-if="!error" class="chat-msg-note">（没有返回文本）</p>
        <span v-if="live && text" class="chat-caret" aria-hidden="true"></span>
        <p v-if="error" class="chat-msg-error">{{ error }}</p>
      </div>
      <ChatToolSteps v-if="showSteps" :steps="steps" :live="live" :chevron="icons.chevron || ''" :folder="icons.folder || ''" :terminal="icons.terminal || ''"
        :edit="icons.edit || ''" :search="icons.search || ''" :brain="icons.brain || ''" />
      <div class="chat-msg-foot">
        <ChatUsage v-if="live" :usage="pending?.usage" :duration-ms="pending?.duration_ms" :runtime="pending?.runtime" :fallback="pending?.fallback" />
        <ChatUsage v-else :usage="message.usage" :timing="message.timing" :duration-ms="message.duration_ms" :runtime="message.runtime" :fallback="message.fallback" />
        <small v-if="time && !live">{{ time }}</small>
      </div>
    </div>
  </div>
</template>
