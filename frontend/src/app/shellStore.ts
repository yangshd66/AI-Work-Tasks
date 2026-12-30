import { computed, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { usePreviewStore } from '../features/preview/store'
import { ROLE_META, ROLE_PAGES, SHARED_PAGES, type RolePage } from '../features/roles'

/** Global shell state the Vue root application owns in 6.0. The legacy ``workspace.js`` hands over
 * its snapshot (role, setup gate, connections, usage, nav badge) and the current page; the layout,
 * the status bar and the settings center read from here instead of re-parsing the DOM. */

export type Role = 'product' | 'ui' | 'dev' | 'qa' | 'admin' | ''
export type PageKey = 'home' | 'tasks' | 'bugs' | 'profiles' | 'sessions' | 'settings' | 'reports' | 'score'

export interface ShellConnections {
  zentao_ready?: boolean
  gitlab_ready?: boolean
  tool_order?: string[]
  git_roots?: string[]
  git_root?: string
  [key: string]: unknown
}

export interface ShellSnapshot {
  app?: 'tasks' | 'manage'
  role?: Role
  today?: string
  week?: string
  setup?: { ready?: boolean; [key: string]: unknown }
  connections?: ShellConnections
  usage?: { today?: number; week?: number; month?: number; [key: string]: unknown }
  tasks?: { key: string; archived?: boolean; status?: string; [key: string]: unknown }[]
  sync?: { at?: string; ok?: boolean; steps?: Record<string, { ok?: boolean; message?: string }>; [key: string]: unknown } | null
  agents_brief?: { updates?: number; [key: string]: unknown }
  app_update?: { enabled?: boolean; automatic?: boolean; available?: boolean; [key: string]: unknown }
  directory?: string
  [key: string]: unknown
}

export const ROLE_NAMES: Record<Exclude<Role, ''>, string> = { product: '产品', ui: 'UI', dev: '研发', qa: '测试', admin: '管理员' }
export const PAGE_NAMES: Record<PageKey | 'overview' | 'competence' | 'company' | 'archive', string> = {
  home: '工作台', tasks: '我的任务', bugs: 'Bug', profiles: '项目', sessions: '会话', settings: '设置', reports: '日报周报',
  score: '能力评分',
  overview: '工作流', competence: '能力视图', company: '公司设置', archive: '已归档'
}

export const NAV_FOLD_KEY = 'aiw.nav.folded'

/* Settings center: the sections a role may open, grouped the way the left nav shows them. The legacy
 * ``settingsTitle`` keys stay the route names so existing deep links (#settings/agents) keep working. */
export type SettingsSection = 'appearance' | 'general' | 'shortcuts' | 'workspace' | 'connections' | 'agents' | 'accounts' | 'skills' | 'archive' | 'about'
export const SETTINGS_GROUPS: { title: string; items: { id: SettingsSection; label: string; icon: string }[] }[] = [
  { title: '个性化', items: [{ id: 'appearance', label: '外观', icon: 'pen' }, { id: 'general', label: '通用设置', icon: 'settings' }, { id: 'shortcuts', label: '快捷键', icon: 'code' }] },
  { title: '工作区', items: [{ id: 'workspace', label: '本机工作区', icon: 'laptop' }, { id: 'connections', label: '连接配置', icon: 'link' }] },
  { title: '智能体', items: [{ id: 'agents', label: '外部智能体', icon: 'ai' }, { id: 'accounts', label: '账号与用量', icon: 'account' }, { id: 'skills', label: 'Skills 仓库', icon: 'books' }] },
  { title: '数据管理', items: [{ id: 'archive', label: '已归档任务', icon: 'archive' }] },
  { title: '其他', items: [{ id: 'about', label: '关于与更新', icon: 'notes' }] }
]
export const SETTINGS_SECTIONS = SETTINGS_GROUPS.flatMap(g => g.items)

/** Where「返回」in the settings layout goes: the page / selection the user came from. */
export interface ReturnTarget { page: PageKey; key?: string }

export const useShellStore = defineStore('shell', () => {
  const snapshot = shallowRef<ShellSnapshot>({})
  const page = ref<PageKey>('home')
  /** Selected task / session / project inside the current page (route param). */
  const pageKey = ref('')
  const settingsSection = ref<SettingsSection>('appearance')
  const returnTo = ref<ReturnTarget>({ page: 'home' })
  const folded = ref(readFolded())
  /** The legacy shell is talking to ZenTao (manual sync button or the post-login job). */
  const syncing = ref(false)
  /** Open tasks for the sidebar badge (week-scoped, computed by the shell which owns TaskScope). */
  const openTasks = ref(0)

  function readFolded(): boolean {
    try { return typeof localStorage !== 'undefined' && localStorage.getItem(NAV_FOLD_KEY) === '1' } catch { return false }
  }
  function replace(next: ShellSnapshot) { snapshot.value = next }
  function patch(next: Partial<ShellSnapshot>) { snapshot.value = { ...snapshot.value, ...next } }
  function setFolded(next: boolean) {
    folded.value = next
    try { localStorage.setItem(NAV_FOLD_KEY, next ? '1' : '0') } catch { /* session-only */ }
  }
  /** Entering settings remembers where to return to; leaving restores it. */
  function enterSettings(section: SettingsSection) {
    if (page.value !== 'settings') returnTo.value = { page: page.value, key: pageKey.value }
    settingsSection.value = section
    page.value = 'settings'
  }

  const role = computed<Role>(() => snapshot.value.role || '')
  const isAdmin = computed(() => role.value === 'admin')
  const ready = computed(() => !!snapshot.value.setup?.ready)
  const zentaoReady = computed(() => !!snapshot.value.connections?.zentao_ready)
  const usage = computed(() => ({
    today: Number(snapshot.value.usage?.today) || 0,
    week: Number(snapshot.value.usage?.week) || 0,
    month: Number(snapshot.value.usage?.month) || 0
  }))
  const roleName = computed(() => (role.value ? ROLE_NAMES[role.value] : ''))
  const settingsTitle = computed(() => SETTINGS_SECTIONS.find(s => s.id === settingsSection.value)?.label || '设置')

  /* 8.0 role preview: while active the layout swaps its menu for the previewed role's menu and
   * shows the「角色预览 · 示例数据」strip. The bound role (``role``) is untouched. */
  const preview = usePreviewStore()
  const previewActive = computed(() => preview.active)
  const previewRole = computed(() => preview.role)
  const previewMeta = computed(() => ROLE_META[preview.role])
  /** Menu entries to show right now: the previewed role's pages, or the real workbench nav. */
  const workNav = computed<RolePage[]>(() => preview.active
    ? [...ROLE_PAGES[preview.role], ...SHARED_PAGES]
    : [{ key: 'home', label: PAGE_NAMES.home, icon: 'home', group: 'work' }, { key: 'tasks', label: PAGE_NAMES.tasks, icon: 'tasks', group: 'work' }, { key: 'bugs', label: PAGE_NAMES.bugs, icon: 'bug', group: 'work' }, { key: 'profiles', label: PAGE_NAMES.profiles, icon: 'folder', group: 'work' }, { key: 'sessions', label: PAGE_NAMES.sessions, icon: 'terminal', group: 'space' }])

  return {
    snapshot, page, pageKey, settingsSection, returnTo, folded, syncing, openTasks,
    role, isAdmin, ready, zentaoReady, usage, roleName, settingsTitle,
    previewActive, previewRole, previewMeta, workNav,
    replace, patch, setFolded, enterSettings
  }
})

export type ShellStore = ReturnType<typeof useShellStore>
