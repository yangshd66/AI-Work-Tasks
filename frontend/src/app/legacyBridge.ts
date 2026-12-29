/** Entry of the Vue 3 bundle the legacy shell loads as ``AIWFrontend``.
 *
 *  Two screens are rendered by Vue:
 *  - the project list (产品 / 项目 page): the shell mounts it on ``#content`` through
 *    ``mountProjects`` and keeps feeding it the workspace snapshot;
 *  - accounts + usage (设置 → 账号 and the status-bar account segment): both mount from the same
 *    ``accounts-state`` payload through ``mountAccounts`` / ``mountUsageStrip``, so the page and
 *    the bar always show the same numbers.
 *  The ZenTao work-index feature stays as the typed client + selectors the shell consumes. */
export { mountProjects, type ProjectsMount } from '../features/projects/mount'
export type { ProjectsSnapshot } from '../features/projects/store'
export { mountAccounts, mountUsageStrip, type AccountsMount } from '../features/accounts/mount'
export type { AccountsState } from '../features/accounts/store'
export { fetchWorkIndex } from '../features/work-index/api'
export { buildWorkIndexView } from '../features/work-index/selectors'
