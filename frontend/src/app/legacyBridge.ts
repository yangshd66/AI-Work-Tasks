/** Entry of the Vue 3 bundle the legacy shell loads as ``AIWFrontend``.
 *
 *  The standalone「禅道工作」page is gone: its grouping now feeds the project tree
 *  (product → execution) directly from the backend. What stays is the base every later
 *  page migration builds on — the typed API client, the shared visual components and the
 *  work-index feature module (types / selectors / store). The bundle exposes the feature
 *  client so the shell never decodes upstream payloads itself.
 */
export { fetchWorkIndex } from '../features/work-index/api'
export { buildWorkIndexView } from '../features/work-index/selectors'
