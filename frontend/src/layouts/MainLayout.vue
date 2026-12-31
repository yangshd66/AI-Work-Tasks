<script setup lang="ts">
import { computed, ref } from 'vue'
import type { IconTable } from '../shared/composables/useIcons'
import { useShellStore, PAGE_NAMES, type PageKey } from '../app/shellStore'
import { EMPLOYEE_ROLES, ROLE_META } from '../features/roles'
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
 * their children.
 *
 * 8.0 role preview: the bottom-left role chip is a menu. Picking an employee role emits
 * ``preview-enter`` (the shell mounts the preview on #content and stops rendering its own pages);
 * while active the nav shows that role's pages, the chip shows「预览中」and the strip above the
 * header offers switching / resetting / exiting. The bound role never changes. */
const props = defineProps<{ icons: IconTable }>()
const shell = useShellStore()

/* Admin console keeps its own menu; the personal workbench groups 工作台 / 工作空间 like Antumi. */
const adminNav: { id: string; icon: string; label: string }[] = [
  { id: 'overview', icon: 'tasks', label: PAGE_NAMES.overview }, { id: 'competence', icon: 'chart', label: PAGE_NAMES.competence },
  { id: 'profiles', icon: 'folder', label: PAGE_NAMES.profiles }, { id: 'company', icon: 'link', label: PAGE_NAMES.company }
]
const isAdmin = computed(() => shell.isAdmin)
const roleLabel = computed(() => shell.roleName || '未选择')
const ROLE_ICONS: Record<string, string> = { product: 'notes', ui: 'pen', dev: 'code', qa: 'test', admin: 'settings' }
const roleIcon = computed(() => ROLE_ICONS[shell.role] || 'code')
const pageTitle = computed(() => {
  if (shell.previewActive) return shell.page === 'settings' ? shell.settingsTitle : (shell.workNav.find(p => p.key === shell.page)?.label || ROLE_META[shell.previewRole].name + '工作台')
  return shell.page === 'settings' ? shell.settingsTitle : PAGE_NAMES[shell.page as PageKey] || '工作台'
})
const contentClass = computed(() => (shell.page === 'tasks' ? 'split' : shell.page === 'sessions' ? 'chat-host' : 'scroll'))
const settingsDot = computed(() => {
  const c = shell.snapshot.connections
  return !!c && !shell.isAdmin && (!c.zentao_ready || !c.gitlab_ready)
})
const path = (name: string) => props.icons[name] || ''
const navLabel = (key: string) => (shell.previewActive ? (shell.workNav.find(p => p.key === key)?.label || key) : PAGE_NAMES[key as PageKey] || key)
/* Page key → icon name. The icon table names the Bug page ``bug`` (singular) and the chat page
 * ``terminal``; preview roles carry their own icon on each page entry. */
const navIcon = (key: string) => {
  if (shell.previewActive) return shell.workNav.find(p => p.key === key)?.icon || 'home'
  return key === 'bugs' ? 'bug' : key === 'sessions' ? 'terminal' : key === 'profiles' ? 'folder' : key
}
const roleMenu = ref(false)
/* The shell owns mounting the preview on #content; the layout only announces the user's choice. */
const announce = (detail: Record<string, unknown>) => document.dispatchEvent(new CustomEvent('aiw:preview', { detail }))
function pickRole(r: string) { roleMenu.value = false; announce({ role: r }) }
</script>
<template>
  <div class="shell" :class="{ folded: shell.folded, 'preview-on': shell.previewActive }">
    <aside>
      <div class="brand"><svg class="art" aria-hidden="true"><use href="#mark" /></svg>
        <span>{{ shell.snapshot.app === 'manage' ? 'AI Work Manage' : 'AI Work Tasks' }}<small>{{ shell.snapshot.app === 'manage' ? '管理端' : '工作台' }}</small></span></div>
      <nav v-if="isAdmin && !shell.previewActive">
        <small>管理视角</small>
        <button v-for="item in adminNav" :key="item.id" type="button" class="nav" :class="{ active: shell.page === item.id }"
          data-action="nav" :data-id="item.id" :aria-current="shell.page === item.id ? 'page' : undefined" :title="item.label">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(item.icon)" /></svg><span>{{ item.label }}</span></button>
      </nav>
      <nav v-else>
        <small>工作台</small>
        <button v-for="item in shell.workNav.filter(x => x.group === 'work')" :key="item.key" type="button" class="nav" :class="{ active: shell.page === item.key || (shell.previewActive && item.key === 'mine' && ['requirement', 'edit', 'split'].includes(shell.page)) }"
          data-action="nav" :data-id="item.key" :aria-current="shell.page === item.key ? 'page' : undefined" :title="navLabel(item.key)">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(navIcon(item.key))" /></svg><span>{{ navLabel(item.key) }}</span>
          <b v-if="!shell.previewActive && item.key === 'tasks'" id="task-count">{{ shell.openTasks || '' }}</b></button>
        <small>工作空间</small>
        <button v-for="item in shell.workNav.filter(x => x.group === 'space')" :key="item.key" type="button" class="nav" :class="{ active: shell.page === item.key }"
          data-action="nav" :data-id="item.key" :aria-current="shell.page === item.key ? 'page' : undefined" :title="navLabel(item.key)">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(navIcon(item.key))" /></svg><span>{{ navLabel(item.key) }}</span><b v-if="item.key === 'sessions'" id="chat-count"></b></button>
      </nav>
      <div class="bottom">
        <button type="button" class="nav" :class="{ active: shell.page === 'settings' }" data-action="nav" data-id="settings"
          :aria-current="shell.page === 'settings' ? 'page' : undefined" :title="PAGE_NAMES.settings">
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('settings')" /></svg><span>设置</span><b v-if="settingsDot" class="dot" title="有核心配置未完成"></b></button>
        <div class="who-menu">
          <button type="button" class="who" :class="[shell.role, { previewing: shell.previewActive }]" :title="shell.previewActive ? `正在预览：${ROLE_META[shell.previewRole].name}（点击切换或退出）` : `当前角色：${roleLabel}（已在本机锁定）· 点击预览其他角色`"
            :aria-expanded="roleMenu" aria-haspopup="menu" @click="roleMenu = !roleMenu">
            <i><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(shell.previewActive ? ROLE_META[shell.previewRole].icon : roleIcon)" /></svg></i>
            <span><strong>{{ shell.previewActive ? '预览：' + ROLE_META[shell.previewRole].name : roleLabel }}</strong><small>{{ isAdmin ? '管理员视角' : shell.previewActive ? '示例数据' : '角色已锁定 · 点击预览' }}</small></span>
            <svg class="icon chev" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('switch')" /></svg>
          </button>
          <div v-if="roleMenu" class="role-menu" role="menu" @click.stop>
            <small>{{ shell.previewActive ? '切换预览角色' : '预览其他角色的工作台' }}</small>
            <button v-for="r in EMPLOYEE_ROLES" :key="r" type="button" role="menuitem" :class="{ current: shell.previewActive && shell.previewRole === r, bound: shell.role === r }" @click="pickRole(r)">
              <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path(ROLE_META[r].icon)" /></svg>
              <span><strong>{{ ROLE_META[r].name }}</strong><small>{{ ROLE_META[r].tagline }}</small></span>
              <em v-if="shell.role === r">当前绑定</em>
            </button>
            <button v-if="shell.previewActive" type="button" role="menuitem" class="danger" @click="roleMenu = false; announce({ exit: true })">退出预览，恢复原页面</button>
            <p class="muted">预览使用独立的示例数据，不会操作真实禅道 / GitLab / 工时 / 权限，实际绑定角色不变。管理员端不提供预览。</p>
          </div>
        </div>
      </div>
    </aside>
    <main>
      <div v-if="shell.previewActive" class="preview-strip" role="status">
        <span class="pv-tag"><svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path :d="path('ai')" /></svg>角色预览 · 示例数据</span>
        <label>切换角色
          <select data-vue="1" :value="shell.previewRole" @change="announce({ role: ($event.target as HTMLSelectElement).value })">
            <option v-for="r in EMPLOYEE_ROLES" :key="r" :value="r">{{ ROLE_META[r].name }}</option>
          </select></label>
        <span class="muted">菜单与页面随角色变化；预览不写入真实数据，实际绑定角色不变。</span>
        <span class="row-actions">
          <button type="button" class="quiet" @click="announce({ reset: true })">重置示例数据</button>
          <button type="button" class="primary" @click="announce({ exit: true })">退出预览</button>
        </span>
      </div>
      <header class="page-head">
        <div class="page-title"><h1>{{ pageTitle }}</h1><p id="week-caption" class="week-caption"></p></div>
        <div class="actions" id="page-actions"></div>
      </header>
      <div id="content" :class="contentClass"></div>
    </main>
    <StatusBar :icons="icons" />
  </div>
</template>
