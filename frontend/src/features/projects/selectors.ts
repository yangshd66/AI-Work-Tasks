import { inWeekView, scopeOf, type ProjectCardView, type ProjectDefaults, type ProjectListInput,
  type ProjectListView, type ProjectProfile, type ProjectTask, type SubProjectView } from './types'

/* Pure derivation of the project list from the workspace snapshot. Mirrors the legacy
 * projectList()/projectCard()/timelineMarkup() in workspace-projects.js so the Vue view can
 * replace that markup without changing what the user sees. */

export const SIDE_NAMES: Record<string, string> = { frontend: '前端', backend: '后端' }

const projectById = (profiles: ProjectProfile[], id?: string | null) =>
  id ? profiles.find(p => p.id === id) : undefined
const projectTasks = (tasks: ProjectTask[], id: string) =>
  tasks.filter(t => !t.archived && t.profile_id === id)
export const mainProjects = (profiles: ProjectProfile[]) => profiles.filter(p => !p.parent_id)
export const subProjects = (profiles: ProjectProfile[], id: string) =>
  profiles.filter(p => p.parent_id === id)
const period = (p: ProjectProfile) => [p.start || '未定', p.end || '未定'].join(' 至 ')

/** Sub projects fall back to their main project before personal defaults. */
export function inherited(profiles: ProjectProfile[], defaults: ProjectDefaults, toolOrder: string[], p: ProjectProfile = {} as ProjectProfile) {
  const out: Record<string, unknown> = { ...defaults }
  const chain = [projectById(profiles, p.parent_id) || {}, p]
  for (const item of chain) for (const [key, value] of Object.entries(item)) if (value) out[key] = value
  if (!out.tool) out.tool = toolOrder[0] || ''
  return { tool: String(out.tool || ''), stack: String(out.stack || ''), model: String(out.model || '') }
}

const sidesOf = (p: ProjectProfile) => p.sides?.length ? p.sides : ['frontend']
const toTs = (s?: string) => s ? new Date(s + 'T00:00:00').getTime() : NaN
const dayOf = (ts: number) => {
  const d = new Date(ts)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** [min, max] day across a product and its nodes; falls back to today when nothing is dated. */
function timelineSpan(parent: ProjectProfile, subs: ProjectProfile[]): [number, number] {
  const spans = [parent, ...subs].map(s => [toTs(s.start), toTs(s.end)]).flat().filter(Number.isFinite)
  if (!spans.length) spans.push(Date.now())
  const min = Math.min(...spans)
  return [min, Math.max(...spans, min + 24 * 3600 * 1000)]
}

function timeline(parent: ProjectProfile, subs: ProjectProfile[], tasks: ProjectTask[], [min, max]: [number, number]): SubProjectView[] {
  const pct = (ts: number) => Number.isFinite(ts) ? Math.max(0, Math.min(100, (ts - min) / (max - min) * 100)) : null
  return subs.map(s => {
    const rows = projectTasks(tasks, s.id)
    const l = pct(toTs(s.start)), r = pct(toTs(s.end))
    return {
      profile: s, taskCount: rows.length, done: s.status === 'done',
      left: l ?? 0, width: (r ?? 100) - (l ?? 0)
    }
  })
}

export function projectCard(input: ProjectListInput, p: ProjectProfile): ProjectCardView {
  const { profiles, tasks, defaults, toolOrder, week } = input
  const rows = projectTasks(tasks, p.id)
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
  const span = timelineSpan(p, all)
  return {
    profile: p, archived, taskCount: rows.length,
    weekOpen: rows.filter(t => inWeekView(t, week) && scopeOf(t) === 'open').length,
    config: inherited(profiles, defaults, toolOrder, p), missing, period: period(p),
    sideNames: sidesOf(p).map(s => SIDE_NAMES[s] || s), repos,
    subProjects: timeline(p, all, tasks, span), allSubCount: all.length,
    doneSubCount: all.filter(s => s.status === 'done').length,
    axis: [dayOf(span[0]), dayOf(span[1])]
  }
}

const matches = (p: ProjectProfile, needle: string) =>
  [p.project, p.release, p.stack].join(' ').toLowerCase().includes(needle)

export function buildProjectList(input: ProjectListInput, query = ''): ProjectListView {
  const needle = query.trim().toLowerCase()
  const { profiles, tasks } = input
  const mains = mainProjects(profiles)
  const hit = (p: ProjectProfile) => matches(p, needle) || subProjects(profiles, p.id).some(s => matches(s, needle))
  const card = (p: ProjectProfile) => {
    const view = projectCard(input, p)
    if (needle) view.subProjects = view.subProjects.filter(s => matches(s.profile, needle))
    return view
  }
  const unmatched = new Map<string, ProjectTask>()
  for (const t of tasks) {
    if (!t.profile_id && !t.archived && t.project) unmatched.set(String(t.project_id || t.project), t)
  }
  return {
    active: mains.filter(p => p.status !== 'archived').filter(hit).map(card),
    archived: mains.filter(p => p.status === 'archived').filter(hit).map(card),
    unbound: [...unmatched.values()]
      .filter(t => [t.project].join(' ').toLowerCase().includes(needle))
      .map(t => ({ key: t.key, project: String(t.project || ''), projectId: String(t.project_id || '') }))
  }
}
