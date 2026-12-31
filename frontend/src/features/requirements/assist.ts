import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { Requirement } from './domain'

export interface AssistStep {
  id: string; label: string; purpose: string; draft: string; selected: string[]
  input: string; output: string; from: string
}
export interface AssistSession {
  revision: string; stage: string; turn: string; active: number; model: string; warning: string
  skills: { id: string; name: string; description: string }[]
  steps: AssistStep[]
}

function row(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw Error('助手记录不可用，请刷新重试。')
  return value as Record<string, unknown>
}
function rows(value: unknown) {
  if (!Array.isArray(value)) throw Error('无法读取当前角色的步骤或技能。')
  return value.map(row)
}
const str = (v: unknown) => typeof v === 'string' ? v : ''
const identity = (req: Requirement) => ({ id: req.id, expected_updated_at: req.updatedAt })
export const turnOf = (req: Requirement) => req.logs.find(l => l.from !== l.to)?.time || req.createdAt

export function plan(transport: WorkspaceTransport, req: Requirement): Promise<AssistSession> {
  return workspaceRequest(transport, 'requirements-assist-plan', identity(req), value => {
    const data = row(value)
    const skills = rows(data.skills).map(s => ({ id: str(s.id), name: str(s.name), description: str(s.description) }))
    const steps = rows(data.steps).map(s => {
      const draft = str(s.draft)
      const selected = Array.isArray(s.selected)
        ? [...new Set(s.selected.map(str).filter(id => id && skills.some(item => item.id === id)))].slice(0, 8) : []
      return { id: str(s.id), label: str(s.label), purpose: str(s.purpose), draft, selected,
        input: draft, output: '', from: '' }
    })
    if (!steps.length || steps.some(s => !s.id || !s.label) || new Set(steps.map(s => s.id)).size !== steps.length)
      throw Error('当前阶段没有可用步骤。')
    return { revision: req.updatedAt, stage: req.stage, turn: turnOf(req), active: 0, model: str(data.model),
      warning: str(data.warning), skills, steps }
  })
}

export function generate(transport: WorkspaceTransport, req: Requirement, step: AssistStep) {
  return workspaceRequest(transport, 'requirements-assist-run', {
    ...identity(req), input: step.input.trim(), step: step.id, selected: [...step.selected]
  }, value => {
    const output = str(row(value).text).trim()
    if (!output) throw Error('模型没有返回结果，请检查模型配置。')
    return output
  })
}
