/** Entry of the Vue 3 bundle the legacy shell loads as ``AIWFrontend``.
 *
 *  The project list (产品 / 项目 page) is the first screen rendered by Vue: the shell mounts it
 *  on ``#content`` through ``mountProjects`` and keeps feeding it the workspace snapshot. The
 *  ZenTao work-index feature stays as the typed client + selectors the shell consumes. */
export { mountProjects, type ProjectsMount } from '../features/projects/mount'
export type { ProjectsSnapshot } from '../features/projects/store'
export { fetchWorkIndex } from '../features/work-index/api'
export { buildWorkIndexView } from '../features/work-index/selectors'
