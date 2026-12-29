<script setup lang="ts">
/* The scrolling thread. Saved messages render through keyed ``ChatMessage`` rows so only the
 * streaming row re-renders on each frame; the「回到底部」button appears when the user scrolled up
 * and never forces the scroll position. */
import { computed, nextTick, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import ChatMessage from './ChatMessage.vue'
import { useChatStore } from '../store'
import type { ChatMessage as ChatMessageRow } from '../types'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const box = ref<HTMLElement | null>(null)
const atBottom = ref(true)
const hint = ref(false)

const rows = computed<ChatMessageRow[]>(() => store.current?.messages || [])
const hasPending = computed(() => !!store.pending)
const pendingRow: ChatMessageRow = { id: '', role: 'assistant', text: '', agent: '', model: '' }
const lastAssistant = computed(() => {
  for (let i = rows.value.length - 1; i >= 0; i--) if (rows.value[i]!.role === 'assistant') return rows.value[i]!.id
  return ''
})

function copy(text: string, done: () => void) {
  void navigator.clipboard?.writeText(text).catch(() => undefined).finally(done)
}
function isBottom() {
  const el = box.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 96
}
function onScroll() {
  atBottom.value = isBottom()
  hint.value = !atBottom.value && !!store.pending
}
function toBottom(behavior: ScrollBehavior = 'smooth') {
  const el = box.value
  if (!el) return
  // ``scrollTo(options)`` is missing in a few embedded / test WebViews; fall back to the property.
  if (typeof el.scrollTo === 'function') el.scrollTo({ top: el.scrollHeight, behavior })
  else el.scrollTop = el.scrollHeight
}
/* Follow the stream only while the user is already at the bottom. */
watch(() => [store.pending?.text, rows.value.length, store.pending?.steps?.length], async () => {
  if (atBottom.value) { await nextTick(); toBottom('auto') }
  else hint.value = true
})
watch(() => store.current?.id, async () => { atBottom.value = true; hint.value = false; await nextTick(); toBottom('auto') })
void props
</script>

<template>
  <div class="chat-body" ref="box" @scroll.passive="onScroll">
    <div class="chat-thread">
      <div class="chat-thread-inner">
        <ChatMessage v-for="(m, i) in rows" :key="m.id || i" :message="m" :icons="icons" :providers="store.providers" :session-id="store.current?.id || ''"
          :can-regenerate="m.id === lastAssistant && !hasPending" @regenerate="store.regenerate($event)" @copy="copy" />
        <ChatMessage v-if="hasPending && store.pending" :key="'pending'" :message="pendingRow" :pending="store.pending" :icons="icons" :providers="store.providers"
          :session-id="store.current?.id || ''" :can-regenerate="false" @copy="copy" />
        <div v-if="!rows.length && !hasPending" class="chat-guide compact">
          <h3>有什么可以帮你的？</h3>
          <p v-if="store.current?.task_name" class="chat-guide-task"><BaseIcon :path="icons.tasks || ''" />{{ store.current.task_name }}</p>
          <p v-else-if="store.current?.workspace" class="chat-guide-task"><BaseIcon :path="icons.folder || ''" />{{ store.current.workspace }}</p>
          <p class="chat-guide-hint">支持 Markdown 回复、代码高亮与复制；输入 <kbd>@</kbd> 引用工作区文件，<kbd>/</kbd> 选命令。</p>
        </div>
      </div>
    </div>
    <Transition name="chat-fade">
      <button v-if="hint" type="button" class="chat-scroll-hint" @click="toBottom()"><BaseIcon :path="icons.arrowDown || ''" />回到底部<template v-if="store.pending"> · 生成中</template></button>
    </Transition>
  </div>
</template>
