<script setup lang="ts">
/* The chat screen: sidebar + main column (header, blocked card, messages, composer). The main
 * column is hidden entirely while the sidebar is collapsed by ⌘B so the thread gets the full width. */
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import ChatSidebar from './ChatSidebar.vue'
import ChatHeader from './ChatHeader.vue'
import ChatMessages from './ChatMessages.vue'
import ChatComposer from './ChatComposer.vue'
import { useChatStore } from '../store'
import { providerOf } from '../selectors'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const blocked = computed(() => {
  const id = store.current?.agent || store.draft.agent
  if (!id) return { reason: '请先选择一个可用的智能体。', login: false, name: '' }
  const p = providerOf(store.providers, id)
  if (p?.usable) return null
  const canLogin = !!p && ['codex', 'claude', 'cursor'].includes(p.id) && p.state === 'login'
  return { reason: p?.reason || '这个智能体暂不可用。', login: canLogin, name: p?.name || id }
})
const active = computed(() => !!store.current || store.composing)
</script>

<template>
  <div class="chat-layout" :style="{ '--chat-side': store.collapsed ? '0px' : store.width + 'px' }">
    <ChatSidebar :icons="icons" />
    <section class="chat-main">
      <template v-if="active">
        <ChatHeader :icons="icons" />
        <div v-if="blocked" class="chat-blocked">
          <p>{{ blocked.reason }}</p>
          <div class="actions">
            <button v-if="blocked.login" type="button" class="primary" data-action="agent-login-start" :data-agent="store.current?.agent || store.draft.agent"><BaseIcon :path="icons.key || ''" />去登录 {{ blocked.name }}</button>
            <button type="button" :class="blocked.login ? '' : 'primary'" data-action="nav" data-id="settings" data-section="agents"><BaseIcon :path="icons.settings || ''" />打开外部智能体设置</button>
          </div>
        </div>
        <ChatMessages :icons="icons" />
        <div id="chat-composer-slot"><ChatComposer :icons="icons" /></div>
      </template>
      <div v-else class="chat-guide compact">
        <h3>开始聊天</h3>
        <p class="chat-guide-hint">从左侧选一个子项目或任务开始，或点「新会话」。</p>
        <div class="chat-guide-actions"><button type="button" class="primary" @click="store.startNew()"><BaseIcon :path="icons.plus || ''" />新会话</button></div>
      </div>
    </section>
  </div>
</template>
