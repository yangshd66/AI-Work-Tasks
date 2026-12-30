import { createRouter, createWebHashHistory, type RouterHistory } from 'vue-router'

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
export type AppRouteName = 'home' | 'tasks' | 'bugs' | 'profiles' | 'sessions' | 'settings' | 'reports'

export const WORK_PAGES: { name: AppRouteName; path: string; label: string }[] = [
  { name: 'home', path: '/', label: '工作台' },
  { name: 'tasks', path: '/tasks', label: '我的任务' },
  { name: 'bugs', path: '/bugs', label: 'Bug' },
  { name: 'profiles', path: '/profiles', label: '项目' },
  { name: 'sessions', path: '/sessions', label: '会话' },
  { name: 'settings', path: '/settings', label: '设置' },
  { name: 'reports', path: '/reports', label: '日报周报' }
]

const PassThrough = { render: () => null }

export function createAppRouter(history?: RouterHistory) {
  return createRouter({
    history: history || createWebHashHistory(),
    routes: [
      { name: 'home', path: '/', component: PassThrough },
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
