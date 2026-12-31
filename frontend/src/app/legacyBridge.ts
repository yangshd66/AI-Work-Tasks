/** Entry of the Vue 3 bundle the legacy shell loads as ``AIWFrontend``.
 *
 *  6.0: ``mountApp`` mounts the Vue root (shared Pinia + hash router + ``MainLayout`` / ``SettingsLayout``)
 *  on ``#app``; the legacy shell keeps the transport, CSRF and dialogs and mounts each business page
 *  into the layout's ``#content`` through the feature mounts below. One Pinia instance for all of them.
 *
 *  The business screens, each mounted by the shell through its ``mountX``:
 *  - the dashboard (工作台): ``mountDashboard`` loads the task board + Bugs itself and shares the
 *    ZenTao sync state with the task / Bug pages and the status bar;
 *  - the task list (我的任务): ``mountTasks`` renders list + detail, the shell keeps the edit dialogs;
 *  - the Bug list (Bug): ``mountBugs`` with the same shared sync state;
 *  - the project list (产品 / 项目 page): the shell mounts it on ``#content`` through
 *    ``mountProjects`` and keeps feeding it the workspace snapshot;
 *  - accounts + usage (设置 → 账号 and the status-bar account segment): both mount from the same
 *    ``accounts-state`` payload through ``mountAccounts`` / ``mountUsageStrip``, so the page and
 *    the bar always show the same numbers;
 *  - the chat screen (工作空间 → 会话): ``mountChat`` owns the sidebar tree, the streaming thread
 *    (SSE with a polling fallback), Markdown rendering and the composer; the shell only routes
 *    navigation, the CSRF token and the legacy dialogs into it.
 *  The ZenTao work-index feature stays as the typed client + selectors the shell consumes. */
export { mountApp, locationFor, routeTarget, type AppMount } from './main'
export type { AppRouter } from './router'
export { mountProjects, type ProjectsMount } from '../features/projects/mount'
export type { ProjectsSnapshot } from '../features/projects/store'
/* Repository resolution (product → sub project → task, both sides) for the legacy task dialog. */
export { effectiveRepos, repoLabel, taskRepo } from '../features/projects/repos'
export { mountAccounts, mountUsageStrip, type AccountsMount } from '../features/accounts/mount'
export type { AccountsState } from '../features/accounts/store'
export { mountChat, type ChatMount } from '../features/chat/mount'
export type { ChatRuntime } from '../features/chat/store'
export { mountDashboard, type DashboardMount } from '../features/dashboard/mount'
export type { DashboardSeed } from '../features/dashboard/store'
export { mountTasks, type TasksMount } from '../features/tasks/mount'
export { mountBugs, type BugsMount } from '../features/bugs/mount'
export { mountDevPanel, mountReports, type DevPanelMount, type ReportsMount, type DevelopHandler } from '../features/development/mount'
export { developmentApi } from '../features/development/api'
export type { DevRecord, WorkSummary, HourSuggestion, Report, ReportDraft } from '../features/development/types'
export { mountSyncStatus, type SyncStatusMount } from '../features/work-index/mount'
export { fetchWorkIndex } from '../features/work-index/api'
export { buildWorkIndexView } from '../features/work-index/selectors'
/* 8.0 role preview: the bottom-left role menu mounts this on #content; the shell stops rendering
 * its own pages until the user exits the preview. */
export { mountPreview, type PreviewMount } from '../features/preview/mount'
export type { PreviewPending } from '../features/preview/store'
export { isEmployeeRole, isRequirementPage, usesRequirementPage } from '../features/roles'
export { mountRequirements } from '../features/requirements/mount'
export { mountHome as mountInbox } from '../features/inbox/live'
export { mountDelivery } from '../features/delivery/mount'
