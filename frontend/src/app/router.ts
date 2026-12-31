import { createRouter, createWebHashHistory, type RouterHistory } from 'vue-router'
import type { PageKey } from './shellStore'
import { REQUIREMENT_PAGES, isRequirementPage } from '../features/roles'

/** Hash routing for the local workbench. The Python server serves one ``/workspace`` page for every
 * screen, so the hash is the only part of the URL the client owns; ``createWebHashHistory`` keeps
 * the existing deep links working verbatim: ``#tasks/new``, ``#tasks/<key>``, ``#profiles/<id>``,
 * ``#sessions/<id>``, ``#settings/<section>``. ``week`` / ``scope`` stay query parameters
 * (``?week=…#tasks``) exactly as before.
 *
 * The routes carry no page components on purpose: each business page is still mounted by its own
 * ``features/<x>/mount`` (shared Pinia, shared transport) into the layout's content slot. The router
 * is the single source of truth for *where the user is* — navigation, back / forward and deep links
 * all go through it — and the root app reacts to ``route`` changes. */
/** ``score`` (能力评分明细) is a workbench sub page reached from the dashboard's score card; it has
 * no nav entry of its own but must be a real route so the card click, a refresh on ``#score`` and
 * Back / Forward all resolve to it instead of falling through to the catch-all redirect. */
export type AppRouteName = PageKey

export const WORK_PAGES: { name: AppRouteName; path: string; label: string }[] = [
  { name: 'home', path: '/', label: '工作台' },
  { name: 'delivery', path: '/delivery', label: '交付看板' },
  { name: 'mine', path: '/mine', label: '我的需求' },
  { name: 'pool', path: '/pool', label: '需求池' },
  { name: 'designs', path: '/designs', label: '我的设计任务' },
  { name: 'tests', path: '/tests', label: '我的测试任务' },
  { name: 'collaboration', path: '/collaboration', label: '需求协作' },
  { name: 'tasks', path: '/tasks', label: '我的任务' },
  { name: 'bugs', path: '/bugs', label: 'Bug' },
  { name: 'profiles', path: '/profiles', label: '项目' },
  { name: 'sessions', path: '/sessions', label: '会话' },
  { name: 'settings', path: '/settings', label: '设置' },
  { name: 'reports', path: '/reports', label: '日报周报' },
  { name: 'score', path: '/score', label: '能力评分' }
]

const PassThrough = { render: () => null }

export function createAppRouter(history?: RouterHistory) {
  return createRouter({
    history: history || createWebHashHistory(),
    routes: [
      { name: 'home', path: '/', component: PassThrough },
      { name: 'delivery', path: '/delivery', component: PassThrough },
      ...REQUIREMENT_PAGES.map(name => ({ name, path: '/' + name + '/:id?', component: PassThrough })),
      { name: 'tasks', path: '/tasks', component: PassThrough },
      // ``new`` and ``<key>`` are the same route: the page decides which one the param means.
      { name: 'task', path: '/tasks/:key', component: PassThrough },
      { name: 'bugs', path: '/bugs', component: PassThrough },
      { name: 'profiles', path: '/profiles', component: PassThrough },
      { name: 'profile', path: '/profiles/:id', component: PassThrough },
      { name: 'sessions', path: '/sessions', component: PassThrough },
      { name: 'session', path: '/sessions/:id', component: PassThrough },
      { name: 'settings', path: '/settings', component: PassThrough },
      { name: 'settings-section', path: '/settings/:section', component: PassThrough },
      { name: 'reports', path: '/reports', component: PassThrough },
      { name: 'score', path: '/score', component: PassThrough },
      { path: '/:pathMatch(.*)*', redirect: '/' }
    ]
  })
}

export type AppRouter = ReturnType<typeof createAppRouter>

/** The page a route belongs to (``task`` → ``tasks``, ``settings-section`` → ``settings``). */
export function pageOf(name: unknown): AppRouteName {
  const n = String(name || '')
  if (n === 'task') return 'tasks'
  if (n === 'profile') return 'profiles'
  if (n === 'session') return 'sessions'
  if (n === 'settings-section') return 'settings'
  return (WORK_PAGES.find(p => p.name === n)?.name) || 'home'
}

/** The selection inside a page (task key / session id / profile id / settings section), or ''. */
export function keyOf(route: { name: unknown; params: Record<string, string | string[]> }): string {
  const p = route.params
  const raw = p.key ?? p.id ?? p.section
  return Array.isArray(raw) ? raw[0] || '' : raw || ''
}

/** Route location for a page + selection, in the exact deep-link shape the shell already parses. */
export function locationFor(page: AppRouteName | 'task' | 'profile' | 'session' | 'settings-section', key = ''): { name: string; params?: Record<string, string> } {
  if (page === 'tasks' && key) return { name: 'task', params: { key } }
  if (page === 'profiles' && key) return { name: 'profile', params: { id: key } }
  if (page === 'sessions' && key) return { name: 'session', params: { id: key } }
  if (isRequirementPage(page)) return { name: page, params: { id: key } }
  if (page === 'settings') return key ? { name: 'settings-section', params: { section: key } } : { name: 'settings' }
  return { name: page }
}

/** Inverse of ``locationFor``: the page + selection a route denotes. */
export function routeTarget(route: { name: unknown; params: Record<string, string | string[]> }): { page: PageKey; key: string } {
  return { page: pageOf(route.name) as PageKey, key: keyOf(route) }
}
