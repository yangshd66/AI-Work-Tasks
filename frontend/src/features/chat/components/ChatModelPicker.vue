<script setup lang="ts">
/* Agent / model / account picker for the composer. One popover: a row of agent icons (brand marks
 * only, as in Antumi — the name lives in the tooltip), the model list of the selected agent (with
 * search), and — for ``custom`` — the bound accounts. Only agents the user has installed, enabled
 * and signed in are listed; the others are hidden rather than greyed out so the row stays short. */
import { computed, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import AgentLogo from '../../../shared/components/AgentLogo.vue'
import { useChatStore } from '../store'
import type { ChatModel } from '../types'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const tab = ref(store.draft.agent || '')
const account = ref(store.draft.agent === 'custom' ? store.draft.account : '')
const search = ref('')
// Hidden, not disabled: an agent without a configured account must not appear at all (8.0 rule).
const list = computed(() => store.providers.filter(p => p.usable))
const current = computed(() => list.value.find(p => p.id === tab.value) || list.value[0])
const accounts = computed(() => current.value?.id === 'custom' ? current.value.accounts || [] : [])
// The server normally puts the custom account on each model and returns accounts: [].
// Only filter when there is a separate list that lets the user change accounts.
const selectedAccount = computed(() => accounts.value.find(a => a.id === account.value)?.id || accounts.value.find(a => a.active)?.id || accounts.value[0]?.id || '')
const models = computed(() => {
  const provider = current.value
  if (!provider) return []
  // A signed-in CLI can run with its own default before it has cached a catalog.
  const catalog: ChatModel[] = provider.models.length || provider.id === 'custom' ? provider.models : [{ id: '', name: 'Auto' }]
  const query = search.value.toLowerCase().trim()
  return catalog.filter(m =>
    (!selectedAccount.value || !m.account || m.account === selectedAccount.value) &&
    (!query || m.name.toLowerCase().includes(query) || m.id.toLowerCase().includes(query)))
})

watch(() => store.draft.agent, id => { tab.value = id || tab.value })
watch(tab, () => { search.value = '' })
// Keep the highlighted tab on a listed agent even if the draft points at a hidden one.
watch(list, rows => { if (rows.length && !rows.some(p => p.id === tab.value)) tab.value = rows[0]!.id }, { immediate: true })

function isCurrent(model: ChatModel) {
  return current.value?.id === store.draft.agent && model.id === store.draft.model &&
    (model.account || selectedAccount.value) === store.draft.account
}

function pickModel(model: ChatModel) {
  const provider = current.value
  if (!provider || !models.value.includes(model) || store.sending || store.pending || store.current?.status === 'running' || store.opening) return
  // Browsing tabs and accounts must not modify the draft until a model is picked.
  if (provider.id !== store.draft.agent) store.setAgent(provider.id)
  store.setModel(model.id, provider.id === 'custom' ? model.account || selectedAccount.value : undefined)
  store.popover = ''
}
</script>

<template>
  <div class="chat-pop chat-pop-agent" role="dialog" aria-label="选择智能体与模型">
    <header><strong>模型</strong><small v-if="current?.id === 'custom'">切换智能体会开始新的对话线程</small></header>
    <div v-if="list.length > 1" class="chat-pop-tabs">
      <button v-for="p in list" :key="p.id" type="button" class="chat-pop-tab" :class="{ active: p.id === current?.id }" :title="p.name"
        :aria-label="p.name" @click="tab = p.id"><AgentLogo :agent="p.id" :icons="icons" /></button>
    </div>
    <template v-if="current">
      <div class="chat-pop-search"><BaseIcon :path="icons.search || ''" /><input v-model="search" data-vue="1" placeholder="搜索模型" aria-label="搜索模型"></div>
      <div class="chat-pop-list">
        <button v-for="m in models" :key="JSON.stringify([current.id, m.id, m.account])" type="button" class="chat-pop-row" :class="{ current: isCurrent(m) }" @click="pickModel(m)">
          <span class="chat-pop-row-main"><strong>{{ m.name }}</strong><small v-if="m.note || m.id">{{ m.note || m.id }}</small></span>
          <BaseIcon v-if="isCurrent(m)" :path="icons.check || ''" class="chat-pop-check" />
        </button>
        <p v-if="!models.length" class="chat-pop-empty">没有匹配的模型。</p>
      </div>
      <template v-if="current.id === 'custom' && accounts.length > 1">
        <div class="chat-pop-sub">账号</div>
        <div class="chat-pop-list">
          <button v-for="a in accounts" :key="a.id" type="button" class="chat-pop-row" :class="{ current: a.id === selectedAccount }" @click="account = a.id">
            <span class="chat-pop-row-main"><strong>{{ a.label }}</strong><small>{{ a.email || a.model }}</small></span>
            <BaseIcon v-if="a.id === selectedAccount" :path="icons.check || ''" class="chat-pop-check" />
          </button>
        </div>
      </template>
    </template>
    <p v-else class="chat-pop-empty">还没有可用的智能体。<a href="#" @click.prevent="store.runtime?.openSettings('agents')">打开设置</a></p>
  </div>
</template>
