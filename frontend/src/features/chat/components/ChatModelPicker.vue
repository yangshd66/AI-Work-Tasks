<script setup lang="ts">
/* Agent / model / account picker for the composer. One popover: a row of agent icons (brand marks
 * only, as in Antumi — the name lives in the tooltip), the model list of the selected agent (with
 * search), and — for ``custom`` — the bound accounts. Only agents the user has installed, enabled
 * and signed in are listed; the others are hidden rather than greyed out so the row stays short. */
import { computed, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import AgentLogo from '../../../shared/components/AgentLogo.vue'
import { useChatStore } from '../store'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const tab = ref(store.draft.agent || '')
const search = ref('')
// Hidden, not disabled: an agent without a configured account must not appear at all (8.0 rule).
const list = computed(() => store.providers.filter(p => p.usable))
const current = computed(() => list.value.find(p => p.id === tab.value) || list.value[0])
const models = computed(() => (current.value?.models || []).filter(m => !search.value || m.name.toLowerCase().includes(search.value.toLowerCase()) || m.id.toLowerCase().includes(search.value.toLowerCase())))
const accounts = computed(() => current.value?.accounts || [])
const customModels = computed(() => models.value.filter(m => !store.draft.account || !m.account || m.account === store.draft.account))

watch(() => store.draft.agent, id => { tab.value = id || tab.value })
watch(() => store.popover, open => { if (open === 'model') search.value = '' })
// Keep the highlighted tab on a listed agent even if the draft points at a hidden one.
watch(list, rows => { if (rows.length && !rows.some(p => p.id === tab.value)) tab.value = rows[0]!.id }, { immediate: true })

function pickModel(model: string, account?: string) {
  store.setModel(model, account)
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
    <p v-else class="chat-pop-empty">还没有可用的智能体。<a href="#" @click.prevent="store.runtime?.openSettings('agents')">打开设置</a></p>
  </div>
</template>
