/* Repository resolution for a task: product → sub project → task, for both sides.
 *
 * Rules (mirrors ``backend_repos`` on the server and extends it to the frontend side):
 * - A main project (禅道产品) owns the repository blocks: ``repositories[]`` with a ``side`` each. The
 *   older flat shape (``local_path`` + ``gitlab`` for the frontend, ``backend.repos[]`` for the backend)
 *   is read only when a project has no blocks yet.
 * - A sub project (禅道项目 / 执行) never re-registers the product's repositories. It may only pick a
 *   ``branch`` per inherited repository (matched by GitLab path, else by position) and may register
 *   extra repositories that only it ships (appended after the inherited ones).
 * - A task may carry ``repo_index`` (which repository of the side) and a ``branch`` override.
 * - Rows without a checkout and without a link are placeholders and are skipped, so ``repo_index``
 *   always counts usable repositories only.
 *
 * Names are never used for matching — only ids / GitLab paths / positions — so two repositories that
 * happen to share a name can not be confused. */

export interface RepoBlock {
  id?: string
  name?: string
  side?: 'frontend' | 'backend' | string
  path?: string
  local_path?: string
  url?: string
  gitlab?: string
  branch?: string
  [key: string]: unknown
}

export interface RepoProfile {
  id: string
  parent_id?: string | null
  project?: string
  local_path?: string
  gitlab?: string
  branch?: string
  repositories?: RepoBlock[]
  backend?: { repos?: RepoBlock[]; [key: string]: unknown }
  [key: string]: unknown
}

export interface EffectiveRepo extends RepoBlock {
  /** Where the row came from, for the picker's optgroups. */
  origin: 'product' | 'sub' | 'task'
}

const usable = (r: RepoBlock | null | undefined): r is RepoBlock =>
  !!r && !!(r.local_path || r.path || r.url || r.gitlab)

/** Repository blocks of one side (blocks first, then the legacy shapes). */
export function blocksOf(profile: RepoProfile | null | undefined, side: 'frontend' | 'backend'): RepoBlock[] {
  if (!profile) return []
  const blocks = (profile.repositories || []).filter(r => usable(r) && (r.side || 'frontend') === side)
  if (blocks.length) return blocks
  if (side === 'backend') return (profile.backend?.repos || []).filter(usable)
  return usable({ local_path: profile.local_path, gitlab: profile.gitlab } as RepoBlock)
    ? [{ name: profile.project || '前端仓库', local_path: profile.local_path, gitlab: profile.gitlab, branch: profile.branch }]
    : []
}

/** Product-level rows for ``profile``: its own blocks when it is a main project, else the parent's. */
export function productRows(profile: RepoProfile, profiles: RepoProfile[], side: 'frontend' | 'backend'): RepoBlock[] {
  if (!profile.parent_id) return blocksOf(profile, side)
  const parent = profiles.find(p => p.id === profile.parent_id)
  return parent ? blocksOf(parent, side) : []
}

/** Raw rows a sub project registered for one side (branch-only legacy rows included; not filtered). */
function rawOwnRows(profile: RepoProfile, side: 'frontend' | 'backend'): RepoBlock[] {
  const blocks = (profile.repositories || []).filter(r => r && (r.side || 'frontend') === side)
  if (blocks.length) return blocks
  return side === 'backend' ? (profile.backend?.repos || []).filter(r => !!r) : []
}

/** Sub-project overrides: ``branch`` per inherited row, plus repositories the sub project ships itself. */
export function subRows(profile: RepoProfile, profiles: RepoProfile[], side: 'frontend' | 'backend'): { base: RepoBlock; branch: string }[] {
  const rows = productRows(profile, profiles, side)
  const own = rawOwnRows(profile, side)
  if (!profile.parent_id) return rows.map(base => ({ base, branch: base.branch || '' }))
  // Match by GitLab path when both carry one; otherwise by position (how pre-block rows were paired).
  const byPath = new Map<string, RepoBlock>()
  for (const r of own) if (r.path || r.gitlab) byPath.set(String(r.path || r.gitlab), r)
  return rows.map((base, i) => {
    const mine = (base.path || base.gitlab) ? byPath.get(String(base.path || base.gitlab)) : own[i]
    return { base, branch: String(mine?.branch || base.branch || '') }
  })
}

/** The list a task on ``profile`` may pick from for ``side``, in order.
 *  ``origin`` says who the row belongs to: ``product`` for the repositories the product bound (the sub
 *  project may have picked another branch on them, still the product's row), ``sub`` for repositories
 *  only the sub project ships. */
export function effectiveRepos(profile: RepoProfile, profiles: RepoProfile[], side: 'frontend' | 'backend'): EffectiveRepo[] {
  // Inherited rows are the product's (a branch override does not make them the sub project's own).
  const inherited = subRows(profile, profiles, side).map(({ base, branch }) => ({ ...base, branch, origin: 'product' as const }))
  if (!profile.parent_id) return inherited
  // Extra repositories only this sub project ships: usable own rows that are not one of the inherited ones.
  const inheritedKeys = new Set(inherited.map(r => String(r.path || r.gitlab || r.local_path)))
  const own = rawOwnRows(profile, side).filter(usable).filter(r => !inheritedKeys.has(String(r.path || r.gitlab || r.local_path)))
  return [...inherited, ...own.map(r => ({ ...r, origin: 'sub' as const }))]
}

/** Label for a picker row: name, else the checkout folder, else「仓库 N」. */
export function repoLabel(r: RepoBlock, index: number): string {
  const name = String(r.name || '').trim()
  if (name) return name
  const local = String(r.local_path || '').split('/').filter(Boolean).pop()
  return local || `仓库 ${index + 1}`
}

/** What a task gets when it does not override anything. */
export function taskRepo(profile: RepoProfile, profiles: RepoProfile[], side: 'frontend' | 'backend', task: { repo_index?: number | string; branch?: string } = {}): EffectiveRepo | null {
  const rows = effectiveRepos(profile, profiles, side)
  const index = Number(task.repo_index ?? 0)
  const row = rows[Number.isInteger(index) && index >= 0 && index < rows.length ? index : 0]
  if (!row) return null
  const branch = String(task.branch || '').trim()
  return branch ? { ...row, branch, origin: 'task' } : row
}
