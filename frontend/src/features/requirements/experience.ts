import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import { EMPLOYEE_ROLES, ROLE_META, type EmployeeRole } from '../roles'
import type { Requirement } from './domain'

export interface Lesson {
  title: string
  content: string
  step: string
  scope: 'product' | 'team'
}
export interface Experience extends Lesson {
  id: string
  revision: string
  source: string
  author: string
  role: EmployeeRole
  updated_at: string
  created_at: string
  archived: boolean
  mine: boolean
}
export type View = 'active' | 'mine' | 'archived'

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function valid(value: unknown): value is Experience {
  return isRecord(value) && (value.scope === 'product' || value.scope === 'team') &&
    typeof value.archived === 'boolean' && typeof value.mine === 'boolean' &&
    EMPLOYEE_ROLES.some(role => role === value.role) && typeof value.step === 'string' &&
    ['id', 'revision', 'source', 'title', 'content', 'author', 'created_at', 'updated_at']
      .every(k => typeof value[k] === 'string' && value[k])
}

function decode(value: unknown): Experience[] {
  if (!isRecord(value) || !Array.isArray(value.items) || !value.items.every(valid)
    || new Set(value.items.map(item => item.id)).size !== value.items.length)
    throw Error('经验记录不完整，请重新读取。')
  return value.items
}

export function experiences(transport: WorkspaceTransport, req: Requirement) {
  const request = (action: 'list' | 'save' | 'archive', body: Record<string, unknown>) =>
    workspaceRequest(transport, 'requirements-experience-' + action, {
      id: req.id, expected_updated_at: req.updatedAt, ...body
    }, decode)
  const ref = (item: Experience) => ({ experience_id: item.id, expected_revision: item.revision })
  return {
    list: () => request('list', {}),
    save: ({ title, content, step, scope }: Lesson, original?: Experience) =>
      request('save', { title, content, step, scope, confirm: true, ...(original && ref(original)) }),
    archive: (item: Experience) =>
      request('archive', { ...ref(item), archived: !item.archived, confirm: true })
  }
}

export function search(items: Experience[], view: View, query: string, step?: string) {
  const words = query.trim().toLowerCase().split(/\s+/)
  return items.filter(row => {
    if (view === 'archived' ? !row.archived || !row.mine : row.archived || (view === 'mine' && !row.mine)) return false
    const text = [row.title, row.content, row.step, row.author, row.source, ROLE_META[row.role].name,
      row.scope === 'team' ? '全团队' : '本产品'].join(' ').toLowerCase()
    return words.every(word => text.includes(word))
  }).sort((a, b) => Number(b.step === step) - Number(a.step === step) || b.updated_at.localeCompare(a.updated_at))
}
