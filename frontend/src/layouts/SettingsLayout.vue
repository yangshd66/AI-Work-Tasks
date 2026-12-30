<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { IconTable } from '../shared/composables/useIcons'
import { useShellStore, SETTINGS_GROUPS, SETTINGS_SECTIONS, type SettingsSection } from '../app/shellStore'

/* The settings center (after Antumi): its own full-height layout, no main menu. Left column = search
 * box + grouped section nav; right column = the section body, rendered by the legacy shell into
 * ``#settings-body`` (it keeps every existing capability: connections test / save, agents detect /
 * toggle / login, Skills, archive restore, app update). The「← 返回」button restores the page and
 * selection the user came from through the shell's ``navigate()`` (unsaved-changes guard included). */
const props = defineProps<{ icons: IconTable }>()
const shell = useShellStore()
const query = ref('')
const input = ref<HTMLInputElement | null>(null)

const DESCRIPTIONS: Record<SettingsSection, string> = {
  appearance: '选择界面配色与明暗方案。选择会立即生效，并记住在本机。',
  general: '工作台的通用偏好。',
  shortcuts: '键盘快捷键。',
  workspace: '本机代码目录、开发软件与 AI 工具优先级。',
  connections: '禅道、GitLab 等连接。设置一次，所有项目和任务都会沿用。',
  agents: '检测本机已安装的 AI 编程工具，确认后逐个启用。',
  accounts: '已登录的工具可以直接在会话里使用；这里补充多账号与额度记录。',
  skills: '管理当前角色的 Skills 规范。',
  archive: '归档只收起本机副本，禅道任务与每日工时记录保持不变。',
  about: '本机工作台的基本信息与软件更新。'
}

const path = (n: string) => props.icons[n] || ''
const sectionLabel = computed(() => shell.settingsTitle)
const subtitle = computed(() => DESCRIPTIONS[shell.settingsSection] || '')

/* Search matches a section's label, its group title or its description (case-insensitive substring). */
const groupTitleOf = (id: SettingsSection) => SETTINGS_GROUPS.find(g => g.items.some(i => i.id === id))?.title || ''
const labelOf = (id: SettingsSection) => SETTINGS_SECTIONS.find(s => s.id === id)?.label || ''
const matches = (id: SettingsSection, q: string) => [labelOf(id), groupTitleOf(id), DESCRIPTIONS[id]].join(' ').toLowerCase().includes(q)
const results = computed(() => {
  const q = query.value.trim().toLowerCase()
  return q ? SETTINGS_SECTIONS.filter(s => matches(s.id, q)) : []
})
const groups = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return SETTINGS_GROUPS
  return SETTINGS_GROUPS.map(g => ({ title: g.title, items: g.items.filter(s => matches(s.id, q)) })).filter(g => g.items.length)
})
function onKey(e: KeyboardEvent) {
  if (e.key === 'Enter' && results.value[0]) pick(results.value[0].id)
  if (e.key === 'Escape') { query.value = ''; (e.target as HTMLElement | null)?.blur() }
}
/* The section buttons carry data-action so the legacy dispatcher runs the unsaved-changes guard
 * before switching; when the button is not in the DOM (search result filtered it out) fall back to
 * the store directly. */
function pick(id: SettingsSection) {
  query.value = ''
  const b = document.querySelector<HTMLElement>(`#settings-nav [data-action="settings-section"][data-id="${id}"]`)
  if (b) b.click()
  else shell.enterSettings(id)
}
/* Cmd/Ctrl+F (and ⌘,) inside the settings center focuses the search box; bound only while mounted. */
function globalKey(e: KeyboardEvent) {
  if (shell.page !== 'settings' || !(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey) return
  if (e.key === 'f' || e.key === 'F' || e.key === ',') { e.preventDefault(); input.value?.focus() }
}
onMounted(() => document.addEventListener('keydown', globalKey))
onUnmounted(() => document.removeEventListener('keydown', globalKey))
</script>
<template>
  <div class="settings-shell">
    <aside class="settings-side">
      <button type="button" class="settings-back" data-action="settings-back" title="返回（Esc）">
        <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('back')" /></svg><span>返回</span></button>
      <h1 class="settings-brand">设置</h1>
      <label class="settings-search">
        <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('search')" /></svg>
        <input ref="input" v-model="query" type="search" data-vue="1" placeholder="搜索设置" aria-label="搜索设置" @keydown="onKey">
        <kbd v-if="!query">⌘F</kbd>
      </label>
      <nav id="settings-nav" class="settings-nav" aria-label="设置分组">
        <div v-for="g in groups" :key="g.title" class="settings-group">
          <p class="settings-group-title">{{ g.title }}</p>
          <button v-for="s in g.items" :key="s.id" type="button" class="settings-nav-item" data-action="settings-section" :data-id="s.id"
            :aria-current="shell.settingsSection === s.id ? 'page' : undefined">
            <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(s.icon)" /></svg><span>{{ s.label }}</span></button>
        </div>
        <p v-if="!groups.length" class="settings-group-title">没有匹配的设置项。</p>
      </nav>
    </aside>
    <section class="settings-content">
      <div class="settings-inner">
        <header class="settings-section-header"><h2>{{ sectionLabel }}</h2><p v-if="subtitle">{{ subtitle }}</p></header>
        <div id="settings-body" class="settings-body"></div>
      </div>
    </section>
  </div>
</template>
