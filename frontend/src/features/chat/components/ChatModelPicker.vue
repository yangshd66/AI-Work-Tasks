<script setup lang="ts">
/* Agent / model / account picker for the composer. One popover with three columns of choice:
 * the agent tabs, the model list of the selected agent (with search), and — for ``custom`` — the
 * bound accounts. Unusable agents stay visible with their reason so the user knows what to fix. */
import { computed, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useChatStore } from '../store'
import type { ChatProvider } from '../types'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const tab = ref(store.draft.agent || '')
const search = ref('')
const list = computed(() => store.providers)
const current = computed(() => list.value.find(p => p.id === tab.value) || list.value[0])
const models = computed(() => (current.value?.models || []).filter(m => !search.value || m.name.toLowerCase().includes(search.value.toLowerCase()) || m.id.toLowerCase().includes(search.value.toLowerCase())))
const accounts = computed(() => current.value?.accounts || [])
const customModels = computed(() => models.value.filter(m => !store.draft.account || !m.account || m.account === store.draft.account))
const usableCount = computed(() => list.value.filter(p => p.usable).length)

watch(() => store.draft.agent, id => { tab.value = id || tab.value })
watch(() => store.popover, open => { if (open === 'model') search.value = '' })

function iconOf(id: string) {
  return (id === 'codex' ? props.icons.ai : id === 'claude' ? props.icons.terminal : id === 'cursor' ? props.icons.code : id === 'custom' ? props.icons.key : props.icons.ai) || ''
}
function pick(p: ChatProvider) {
  if (!p.usable) return
  store.setAgent(p.id)
  if (p.id !== 'custom') { store.popover = ''; return }
}
function pickModel(model: string, account?: string) {
  store.setModel(model, account)
  store.popover = ''
}
</script>

<template>
  <div class="chat-pop chat-pop-agent" role="dialog" aria-label="选择智能体与模型">
    <header><strong>智能体与模型</strong><small>{{ usableCount }} 个可用 · 切换智能体会开始新的对话线程</small></header>
    <div class="chat-pop-tabs">
      <button v-for="p in list" :key="p.id" type="button" class="chat-pop-tab" :class="{ active: p.id === current?.id, disabled: !p.usable }" :title="p.usable ? p.name : p.reason"
        :aria-label="p.name" @click="tab = p.id"><BaseIcon :path="iconOf(p.id)" /></button>
    </div>
    <template v-if="current">
      <p v-if="!current.usable" class="chat-pop-empty">{{ current.reason || '这个智能体暂不可用。' }}<br><a href="#" @click.prevent="store.runtime?.openSettings('agents')">打开设置</a></p>
      <template v-else>
        <div class="chat-pop-search"><BaseIcon :path="icons.search || ''" /><input v-model="search" data-vue="1" placeholder="搜索模型" aria-label="搜索模型"></div>
        <div class="chat-pop-list">
          <button v-for="m in customModels" :key="m.id + (m.account || '')" type="button" class="chat-pop-row" :class="{ current: m.id === store.draft.model && (!m.account || m.account === store.draft.account) }" @click="pickModel(m.id, m.account)">
            <span class="chat-pop-row-main"><strong>{{ m.name }}</strong><small v-if="m.note || m.id">{{ m.note || m.id }}</small></span>
            <BaseIcon v-if="m.id === store.draft.model" :path="icons.check || ''" class="chat-pop-check" />
          </button>
          <p v-if="!customModels.length" class="chat-pop-empty">没有匹配的模型。</p>
        </div>
        <template v-if="current.id === 'custom' && accounts.length > 1">
          <div class="chat-pop-sub">账号</div>
          <div class="chat-pop-list">
            <button v-for="a in accounts" :key="a.id" type="button" class="chat-pop-row" :class="{ current: a.id === store.draft.account }" @click="store.draft.account = a.id">
              <span class="chat-pop-row-main"><strong>{{ a.label }}</strong><small>{{ a.email || a.model }}</small></span>
              <BaseIcon v-if="a.id === store.draft.account" :path="icons.check || ''" class="chat-pop-check" />
            </button>
          </div>
        </template>
      </template>
    </template>
  </div>
</template>
