import { PERSONAL_SCOPES, type PersonalScope, type ProjectTask } from './types'

/** The workspace owns identity and membership. A partially upgraded payload must never
 * promote unclassified rows into the developer's active list. */
export function isPersonal(seed: { role: string; tasks: ProjectTask[]; personalView?: boolean }) {
  return seed.role === 'dev' && (seed.tasks.length ? seed.tasks.some(t => !!t.personal_scope) : !!seed.personalView)
}

export function personalGroups<T extends ProjectTask>(tasks: T[]) {
  const groups: Record<PersonalScope, T[]> = { active: [], paused: [], history: [], pending: [] }
  const seen = new Set<string>()
  for (const task of tasks) {
    const scope = task.personal_scope
    if (!scope || !Object.prototype.hasOwnProperty.call(PERSONAL_SCOPES, scope)
      || task.archived || !task.key || seen.has(task.key)) continue
    seen.add(task.key)
    groups[scope].push(task)
  }
  return groups
}

export const taskNumber = (t: ProjectTask) => t.key.startsWith('zt-') ? '#' + t.key.slice(3) : '本机 ' + t.key.replace(/^local-/, '')
