import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { Requirement } from './domain'

export interface WorkflowStep {
  id: string
  label: string
  enabled: boolean
  condition: string
  mode: 'auto' | 'fixed'
  skills: string[]
}

export interface WorkflowConfig {
  revision: string
  custom: boolean
  stage: string
  steps: WorkflowStep[]
}

function invalid(): never {
  throw new Error('默认流程数据异常，请重新读取。')
}
function row(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) invalid()
  return value as Record<string, unknown>
}

export function decodeWorkflow(value: unknown): WorkflowConfig {
  const { revision, custom, stage, steps } = row(value)
  if (typeof revision !== 'string' || !revision.trim() || typeof custom !== 'boolean' ||
      typeof stage !== 'string' || !stage.trim() || !Array.isArray(steps)) invalid()
  const decoded = steps.map((step): WorkflowStep => {
    const { id, label, enabled, condition, mode, skills } = row(step)
    if (typeof id !== 'string' || !id.trim() || typeof label !== 'string' || !label.trim() ||
        typeof enabled !== 'boolean' || typeof condition !== 'string' || (mode !== 'auto' && mode !== 'fixed') ||
        !Array.isArray(skills) || skills.length > 8 || (mode === 'auto' && skills.length > 0) ||
        skills.some(s => typeof s !== 'string' || !s.trim()) ||
        new Set(skills).size !== skills.length) invalid()
    return { id, label, enabled, condition, mode, skills: [...skills] }
  })
  if (!decoded.some(s => s.enabled && !s.condition) || new Set(decoded.map(s => s.id)).size !== decoded.length) invalid()
  return { revision, custom, stage, steps: decoded }
}

export function workflowSettings(steps: WorkflowStep[]) {
  return steps.map(({ id, enabled, mode, skills }) => ({
    id, enabled, mode, skills: mode === 'fixed' ? [...skills] : []
  }))
}

export function saveWorkflow(transport: WorkspaceTransport, req: Pick<Requirement, 'id' | 'updatedAt'>,
  current: WorkflowConfig, steps: WorkflowStep[] | null) {
  return workspaceRequest(transport, 'requirements-workflow-save', {
    id: req.id, expected_updated_at: req.updatedAt, revision: current.revision,
    ...(steps ? { steps: workflowSettings(steps) } : { reset: true })
  }, value => {
    const result = decodeWorkflow(value)
    if (result.stage !== current.stage) invalid()
    return result
  })
}
