import { createApp, nextTick, type App as VueApp } from 'vue'
import RootApp from './App.vue'
import { appPinia } from './pinia'
import { createAppRouter, pageOf, keyOf, type AppRouter, type AppRouteName } from './router'
import { useShellStore, type PageKey, type SettingsSection, type ShellSnapshot } from './shellStore'
import { ICONS_KEY, type IconTable } from '../shared/composables/useIcons'
import { useSyncStore } from '../features/work-index/sync'
import { useAccountsStore, type AccountsState } from '../features/accounts/store'

/** What the legacy shell can drive on the mounted root application. The shell keeps the request
 * transport, CSRF and dialogs; this handle is the only surface it needs to keep the frame in sync
 * with its own snapshot and navigation. */
export interface AppMount {
  app: VueApp
  router: AppRouter
  /** Push the latest workspace snapshot (role, setup, connections, usage, sync meta …). */
  update: (snapshot: ShellSnapshot) => void
  /** Reflect the page / selection the shell navigated to (deep link, nav button, back / forward). */
  setPage: (page: PageKey, key?: string) => void
  /** Mirror the current settings section (the shell owns the section → body mapping). */
  setSettingsSection: (section: SettingsSection) => void
  /** Fold / unfold the main navigation (⌘B); persisted in the store. */
  setFolded: (folded: boolean) => void
  folded: () => boolean
  /** Where the settings「返回」button goes: the page / selection the user was on before settings. */
  returnTo: () => { page: PageKey; key?: string }
  /** Push the latest accounts / quota reading into the shared store (the status bar reads it). */
  accounts: (state: AccountsState | null) => void
  setSyncing: (syncing: boolean) => void
  /** Resolves after the layout painted ``#content`` / ``#page-actions`` / ``#settings-body`` for the
   * current page, so the shell can fill them synchronously (same contract as the feature mounts). */
  rendered: () => Promise<void>
  /** Push the route without running the guard (the shell already moved to another page). */
  silentPush: (location: { name: string; params?: Record<string, string> }) => Promise<void>
  /** Replace the route without running the guard (the shell already moved: in-page selection). */
  silentReplace: (location: { name: string; params?: Record<string, string> }) => Promise<void>
  /** Register the shell's veto (``guard``, asked before Back / Forward / hash changes) and its
   * follow-up (``changed``, after any navigation that went through). Returns the previous pair. */
  setRouteHooks: (guard: RouteGuard, changed: (target: { page: PageKey; key: string }, to: { fullPath: string }) => void) => void
  unmount: () => void
}

const SECTIONS: SettingsSection[] = ['appearance', 'general', 'shortcuts', 'workspace', 'connections', 'agents', 'accounts', 'skills', 'archive', 'about']

/** Decide whether a route change that the shell did not initiate may go ahead.
 *
 * The shell registers this through ``AppMount``; it runs ``leave()`` (the unsaved-changes confirm)
 * exactly once per navigation attempt. Returning ``false`` makes Vue Router abort the navigation
 * and restore the previous URL itself — no ``router.replace`` dance, no second confirm.
 * ``keyOf``/``pageOf`` give the shell the page + selection the user is heading to so it can ignore
 * a no-op (same page, same key). */
export type RouteGuard = (to: { page: PageKey; key: string }) => boolean

/** Mount the Vue root on ``#app`` (replacing the legacy「正在打开工作台…」placeholder). The shell
 * calls this once after its first ``load()``; afterwards it only pushes snapshots and page changes.
 * The router is the navigation source of truth: ``router.push`` is what nav buttons end up in,
 * ``beforeEach`` gives the shell one chance to veto an unsaved leave, and ``router.afterEach``
 * reports the resulting page back to the shell so it can mount the feature page for it. */
export function mountApp(el: Element, icons: IconTable, snapshot: ShellSnapshot): AppMount {
  const app = createApp(RootApp, { icons })
  const pinia = appPinia()
  app.use(pinia)
  app.provide(ICONS_KEY, icons)
  const router = createAppRouter()
  app.use(router)
  app.mount(el)
  const shell = useShellStore()
  const sync = useSyncStore()
  const accounts = useAccountsStore(pinia)
  shell.replace(snapshot)
  if (snapshot.sync) sync.seed(snapshot.sync as never)

  const syncingHandler = (e: Event) => { shell.syncing = !!(e as CustomEvent<{ syncing?: boolean }>).detail?.syncing }
  document.addEventListener('aiw:syncing', syncingHandler)

  /* Navigation ownership. ``shellNavigating`` is true while the shell drives ``router.push`` /
   * ``replace`` itself (its own ``navigate()`` already asked ``leave()``); the guard then lets the
   * change through without a second confirm. Browser Back / Forward, a typed hash and deep links
   * arrive with the flag down and must pass ``guard``. */
  let shellNavigating = false
  let guard: RouteGuard | null = null

  router.beforeEach(to => {
    if (shellNavigating) return true
    const target = routeTarget(to)
    if (!guard) return true
    return guard(target)
  })
  // Confirmed navigations (any source) are reported to the shell, which mounts the matching page.
  router.afterEach(to => { onRouteChanged?.(routeTarget(to), to) })
  /** Set by the shell through ``afterEach``; called after every navigation that was not vetoed. */
  let onRouteChanged: ((target: { page: PageKey; key: string }, to: { fullPath: string }) => void) | null = null

  /** Run ``push`` / ``replace`` with the guard bypassed (the shell already confirmed). */
  async function silent(method: 'push' | 'replace', location: { name: string; params?: Record<string, string> }) {
    shellNavigating = true
    try {
      await router[method](location)
    } catch {
      /* NavigationFailure (same route / redirected) is not an error for the shell. */
    } finally { shellNavigating = false }
  }

  return {
    app,
    router,
    update: next => {
      shell.replace(next)
      // The dashboard / task / Bug pages and the status bar share this sync meta.
      if (next.sync) sync.seed(next.sync as never)
    },
    setPage: (page, key = '') => {
      // Entering settings from another page remembers where「返回」should go (same rule as the store's
      // ``enterSettings``); leaving settings restores nothing — the store keeps the last target.
      if (page === 'settings' && shell.page !== 'settings') { shell.returnTo = { page: shell.page, key: shell.pageKey } }
      shell.page = page
      shell.pageKey = key
      if (page === 'settings' && key && SECTIONS.includes(key as SettingsSection)) shell.settingsSection = key as SettingsSection
    },
    setSettingsSection: section => { shell.settingsSection = section },
    setFolded: value => shell.setFolded(value),
    folded: () => shell.folded,
    returnTo: () => ({ ...shell.returnTo }),
    setSyncing: value => { shell.syncing = value },
    accounts: next => { accounts.replace(next) },
    rendered: () => nextTick().then(() => undefined),
    /** Shell-issued route writes: skip the unsaved-changes guard (``navigate()`` already ran it). */
    silentPush: location => silent('push', location),
    silentReplace: location => silent('replace', location),
    /** Register the shell's veto + follow-up. ``guard`` is asked before a user-driven change
     * (Back / Forward / hash); ``changed`` runs after any change that went through. */
    setRouteHooks: (guardFn: RouteGuard, changed: (target: { page: PageKey; key: string }, to: { fullPath: string }) => void) => {
      guard = guardFn
      onRouteChanged = changed
    },
    unmount: () => {
      document.removeEventListener('aiw:syncing', syncingHandler)
      app.unmount()
    }
  }
}

/** Route location for a page + selection, in the exact deep-link shape the shell already parses. */
export function locationFor(page: AppRouteName | 'task' | 'profile' | 'session' | 'settings-section', key = ''): { name: string; params?: Record<string, string> } {
  if (page === 'tasks' && key) return { name: 'task', params: { key } }
  if (page === 'profiles' && key) return { name: 'profile', params: { id: key } }
  if (page === 'sessions' && key) return { name: 'session', params: { id: key } }
  if (page === 'settings') return key ? { name: 'settings-section', params: { section: key } } : { name: 'settings' }
  return { name: page }
}

/** Inverse of ``locationFor``: the page + selection a route denotes. */
export function routeTarget(route: { name: unknown; params: Record<string, string | string[]> }): { page: PageKey; key: string } {
  return { page: pageOf(route.name) as PageKey, key: keyOf(route) }
}
