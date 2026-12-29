<script setup lang="ts">
import { computed } from 'vue'
import type { ChatSessionSummary } from '../../chat/types'

/** The most recent AI conversations (``state.chats.recent``); clicking one opens the chat page. */
const props = defineProps<{ sessions: ChatSessionSummary[]; running: number }>()
const rows = computed(() => (props.sessions || []).slice(0, 5))
const when = (s: ChatSessionSummary) => String(s.updated || s.created || '').slice(5, 16).replace('T', ' ')
</script>
<template>
  <ul v-if="rows.length" class="recent-chats">
    <li v-for="s in rows" :key="s.id">
      <button type="button" class="recent-chat" data-action="dashboard-chat" :data-id="s.id" :title="s.title || s.task_name || ''">
        <span class="recent-chat-title clip">{{ s.title || s.task_name || '（未命名会话）' }}</span>
        <span v-if="s.task_name" class="recent-chat-task clip">{{ s.task_name }}</span>
        <small>{{ when(s) }}</small>
        <span v-if="s.status === 'running'" class="tag doing">回复中</span>
      </button>
    </li>
  </ul>
  <p v-else class="empty-line">{{ running ? '有会话正在回复。' : '还没有 AI 会话。从任务进入会话，或到「会话」页新建。' }}</p>
</template>
