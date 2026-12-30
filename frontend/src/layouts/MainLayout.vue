<script setup lang="ts">
import { computed } from 'vue'
import type { IconTable } from '../shared/composables/useIcons'
import { useShellStore, PAGE_NAMES, type PageKey } from '../app/shellStore'
import StatusBar from './StatusBar.vue'

/* The workbench frame: brand, main navigation, the page header and the bottom status bar. It reuses
 * the legacy class names (``.shell`` / ``aside`` / ``nav`` / ``.page-head`` / ``.statusbar``) so the
 * existing ``workspace.css`` tokens, folded (⌘B) rules and narrow-window tweaks keep applying.
 * Buttons keep ``data-action="nav"`` so the legacy dispatcher still runs the unsaved-changes guard
 * (``leave()``) and then drives the router through ``navigate()``.
 *
 * ``#page-actions`` and ``#content`` are deliberately left empty: the legacy shell fills the header
 * actions per page (it owns the dialogs behind them) and mounts each business page into the content
 * slot through its own ``features/<x>/mount``. One DOM region, one renderer — Vue never patches
 * their children. */
const props = defineProps<{ icons: IconTable }>()
const shell = useShellStore()

/* Admin console keeps its own menu; the personal workbench groups 工作台 / 工作空间 like Antumi. */
const adminNav: { id: string; icon: string; label: string }[] = [
  { id: 'overview', icon: 'tasks', label: PAGE_NAMES.overview }, { id: 'competence', icon: 'chart', label: PAGE_NAMES.competence },
  { id: 'profiles', icon: 'folder', label: PAGE_NAMES.profiles }, { id: 'company', icon: 'link', label: PAGE_NAMES.company }
]
const workNav: { id: PageKey; icon: string; badge?: 'tasks' }[] = [
  { id: 'home', icon: 'home' }, { id: 'tasks', icon: 'tasks', badge: 'tasks' }, { id: 'bugs', icon: 'bug' }, { id: 'profiles', icon: 'folder' }
]
const isAdmin = computed(() => shell.isAdmin)
const roleLabel = computed(() => shell.roleName || '未选择')
const ROLE_ICONS: Record<string, string> = { product: 'notes', ui: 'pen', dev: 'code', qa: 'test', admin: 'settings' }
const roleIcon = computed(() => ROLE_ICONS[shell.role] || 'code')
const pageTitle = computed(() => (shell.page === 'settings' ? shell.settingsTitle : PAGE_NAMES[shell.page as PageKey] || '工作台'))
const contentClass = computed(() => (shell.page === 'tasks' ? 'split' : shell.page === 'sessions' ? 'chat-host' : 'scroll'))
const settingsDot = computed(() => {
  const c = shell.snapshot.connections
  return !!c && !shell.isAdmin && (!c.zentao_ready || !c.gitlab_ready)
})
const path = (name: string) => props.icons[name] || ''
</script>
<template>
  <div class="shell" :class="{ folded: shell.folded }">
    <aside>
      <div class="brand"><svg class="art" aria-hidden="true"><use href="#mark" /></svg>
        <span>{{ shell.snapshot.app === 'manage' ? 'AI Work Manage' : 'AI Work Tasks' }}<small>{{ shell.snapshot.app === 'manage' ? '管理端' : '工作台' }}</small></span></div>
      <nav v-if="isAdmin">
        <small>管理视角</small>
        <button v-for="item in adminNav" :key="item.id" type="button" class="nav" :class="{ active: shell.page === item.id }"
          data-action="nav" :data-id="item.id" :aria-current="shell.page === item.id ? 'page' : undefined" :title="item.label">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(item.icon)" /></svg><span>{{ item.label }}</span></button>
      </nav>
      <nav v-else>
        <small>工作台</small>
        <button v-for="item in workNav" :key="item.id" type="button" class="nav" :class="{ active: shell.page === item.id }"
          data-action="nav" :data-id="item.id" :aria-current="shell.page === item.id ? 'page' : undefined" :title="PAGE_NAMES[item.id]">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(item.icon)" /></svg><span>{{ PAGE_NAMES[item.id] }}</span>
          <b v-if="item.badge === 'tasks'" id="task-count">{{ shell.openTasks || '' }}</b></button>
        <small>工作空间</small>
        <button type="button" class="nav" :class="{ active: shell.page === 'sessions' }" data-action="nav" data-id="sessions"
          :aria-current="shell.page === 'sessions' ? 'page' : undefined" :title="PAGE_NAMES.sessions">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('terminal')" /></svg><span>会话</span><b id="chat-count"></b></button>
      </nav>
      <div class="bottom">
        <button type="button" class="nav" :class="{ active: shell.page === 'settings' }" data-action="nav" data-id="settings"
          :aria-current="shell.page === 'settings' ? 'page' : undefined" :title="PAGE_NAMES.settings">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('settings')" /></svg><span>设置</span><b v-if="settingsDot" class="dot" title="有核心配置未完成"></b></button>
        <button type="button" class="who" :class="shell.role" :title="`当前角色：${roleLabel}（已在本机锁定）`">
          <i><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(roleIcon)" /></svg></i>
          <span><strong>{{ roleLabel }}</strong><small>{{ isAdmin ? '管理员视角' : '角色已锁定' }}</small></span></button>
      </div>
    </aside>
    <main>
      <header class="page-head">
        <div class="page-title"><h1>{{ pageTitle }}</h1><p id="week-caption" class="week-caption"></p></div>
        <div class="actions" id="page-actions"></div>
      </header>
      <div id="content" :class="contentClass"></div>
    </main>
    <StatusBar :icons="icons" />
  </div>
</template>
