import { inWeekView, scopeOf, type ProjectCardView, type ProjectDefaults, type ProjectListInput,
  type ProjectListView, type ProjectProfile, type ProjectTask, type SubProjectView } from './types'
import { taskNumber } from './personal'

/* Pure derivation of the project list from the workspace snapshot.
 *
 * Two audiences:
 * - 研发 (dev / test): only the projects that relate to **their own unfinished tasks** — a main
 *   project (禅道产品) is listed when it or one of its sub projects (禅道项目 / 执行) has at least one
 *   open task of theirs, carried over from earlier weeks included. A main project's task count is
 *   the de-duplicated union of its own tasks and those of its sub projects. Sub projects without
 *   such tasks are hidden.
 * - 管理员: every bound product and node, so the tree can be maintained.
 *
 * Mirrors the legacy projectList()/projectCard() in workspace-projects.js. */

export const SIDE_NAMES: Record<string, string> = { frontend: '前端', backend: '后端' }

const projectById = (profiles: ProjectProfile[], id?: string | null) =>
  id ? profiles.find(p => p.id === id) : undefined
const projectTasks = (tasks: ProjectTask[], id: string) =>
  tasks.filter(t => !t.archived && t.profile_id === id)
const openTasks = (tasks: ProjectTask[]) => tasks.filter(t => scopeOf(t) === 'open')
export const mainProjects = (profiles: ProjectProfile[]) => profiles.filter(p => !p.parent_id)
export const subProjects = (profiles: ProjectProfile[], id: string) =>
  profiles.filter(p => p.parent_id === id)
const period = (p: ProjectProfile) => [p.start || '未定', p.end || '未定'].join(' 至 ')
const unique = (rows: ProjectTask[]) => {
  const seen = new Set<string>()
  return rows.filter(t => {
    if (seen.has(t.key)) return false
    seen.add(t.key)
    return true
  })
}

/** Sub projects fall back to their main project before personal defaults. */
export function inherited(profiles: ProjectProfile[], defaults: ProjectDefaults, toolOrder: string[], p: ProjectProfile = {} as ProjectProfile) {
  const out: Record<string, unknown> = { ...defaults }
  const chain = [projectById(profiles, p.parent_id) || {}, p]
  for (const item of chain) for (const [key, value] of Object.entries(item)) if (value) out[key] = value
  if (!out.tool) out.tool = toolOrder[0] || ''
  return { tool: String(out.tool || ''), stack: String(out.stack || ''), model: String(out.model || '') }
}

const sidesOf = (p: ProjectProfile) => p.sides?.length ? p.sides : ['frontend']

/** Tasks of a main project plus all of its sub projects, de-duplicated by task key. */
function allTasks(profiles: ProjectProfile[], tasks: ProjectTask[], parent: ProjectProfile): ProjectTask[] {
  const ids = [parent.id, ...subProjects(profiles, parent.id).map(s => s.id)]
  return unique(tasks.filter(t => !t.archived && ids.includes(String(t.profile_id || ''))))
}

function subRows(profiles: ProjectProfile[], tasks: ProjectTask[], parent: ProjectProfile, week: string, mineOnly: boolean): SubProjectView[] {
  return subProjects(profiles, parent.id).map(s => {
    const rows = projectTasks(tasks, s.id)
    return { profile: s, taskCount: rows.length, myOpen: openTasks(rows).length, done: s.status === 'done',
      weekOpen: rows.filter(t => inWeekView(t, week) && scopeOf(t) === 'open').length }
  }).filter(s => !mineOnly || s.myOpen > 0)
}

export function projectCard(input: ProjectListInput, p: ProjectProfile, mineOnly = false): ProjectCardView {
  const { profiles, tasks, defaults, toolOrder, week } = input
  const own = projectTasks(tasks, p.id)
  const rows = p.parent_id ? own : allTasks(profiles, tasks, p)
  const archived = p.status === 'archived'
  const missing = Array.isArray(p.missing) ? p.missing : []
  const blocks = (p.repositories || []).filter(r => r.path || r.local_path || r.url)
  const backend = (p.backend || {}) as ProjectProfile
  const stackText = [p.stack || '', backend.stack ? '后端 ' + backend.stack : ''].filter(Boolean).join(' · ') || '未指定技术栈'
  const repos = blocks.length
    ? blocks.map(r => ({
        name: r.name || '仓库', side: r.side || '', incomplete: !r.local_path,
        tip: [r.side ? (SIDE_NAMES[r.side] || r.side) : '', r.branch ? '分支 ' + r.branch : '', r.url || r.local_path || r.path || '']
          .filter(Boolean).join(' · ') || (r.name || '仓库')
      }))
    : [{ name: stackText, side: '', incomplete: false, tip: stackText }]
  const all = subProjects(profiles, p.id)
  const subs = subRows(profiles, tasks, p, week, mineOnly)
  return {
    profile: p, archived,
    taskCount: rows.length,
    myOpen: openTasks(rows).length,
    weekOpen: rows.filter(t => inWeekView(t, week) && scopeOf(t) === 'open').length,
    config: inherited(profiles, defaults, toolOrder, p), missing, period: period(p),
    sideNames: sidesOf(p).map(s => SIDE_NAMES[s] || s), repos,
    subProjects: subs, allSubCount: all.length,
    doneSubCount: all.filter(s => s.status === 'done').length
  }
}

const matches = (p: ProjectProfile, needle: string) =>
  [p.project, p.release, p.stack].join(' ').toLowerCase().includes(needle)

/** Start from one de-duplicated personal group. Only a confirmed profile ID may reveal a
 * product and its child. Never infer a binding from the title or copy a repository. */
export function personalProjectList(input: ProjectListInput, query = ''): ProjectListView {
  const needle = query.trim().toLowerCase()
  const byId = new Map(input.profiles.map(p => [p.id, p]))
  const visible = new Set<string>()
  const tasks: ProjectTask[] = []
  const unbound: ProjectListView['unbound'] = []
  for (const t of input.tasks) {
    const node = t.profile_id && t.personal_scope !== 'pending' ? byId.get(t.profile_id) : undefined
    const root = node?.parent_id ? byId.get(node.parent_id) : node
    if (!node || !root || root.parent_id || node.status === 'archived' || root.status === 'archived') {
      const title = [taskNumber(t), t.name || '未命名任务', t.project].filter(Boolean).join(' · ')
      if (title.toLowerCase().includes(needle)) unbound.push({ key: t.key, title, project: String(t.project || ''), projectId: String(t.project_id || '') })
      continue
    }
    visible.add(node.id)
    visible.add(root.id)
    tasks.push(t)
  }
  const profiles = [...byId.values()].filter(p => visible.has(p.id))
  const active = mainProjects(profiles)
    .filter(p => !needle || matches(p, needle) || subProjects(profiles, p.id).some(s => matches(s, needle)))
    .map(p => projectCard({ ...input, profiles, tasks }, p))
  return { active, archived: [], unbound }
}

export function buildProjectList(input: ProjectListInput, query = '', mineOnly = false): ProjectListView {
  const needle = query.trim().toLowerCase()
  const { profiles, tasks } = input
  const mains = mainProjects(profiles)
  const hit = (p: ProjectProfile) => matches(p, needle) || subProjects(profiles, p.id).some(s => matches(s, needle))
  const relevant = (p: ProjectProfile) => !mineOnly || openTasks(allTasks(profiles, tasks, p)).length > 0
  const card = (p: ProjectProfile) => {
    const view = projectCard(input, p, mineOnly)
    if (needle) view.subProjects = view.subProjects.filter(s => matches(s.profile, needle))
    return view
  }
  const unmatched = new Map<string, ProjectTask>()
  for (const t of tasks) {
    if (!t.profile_id && !t.archived && t.project && (!mineOnly || scopeOf(t) === 'open')) unmatched.set(String(t.project_id || t.project), t)
  }
  return {
    active: mains.filter(p => p.status !== 'archived').filter(relevant).filter(hit).map(card),
    archived: mineOnly ? [] : mains.filter(p => p.status === 'archived').filter(hit).map(card),
    unbound: [...unmatched.values()]
      .filter(t => [t.project].join(' ').toLowerCase().includes(needle))
      .map(t => ({ key: t.key, project: String(t.project || ''), projectId: String(t.project_id || '') }))
  }
}
