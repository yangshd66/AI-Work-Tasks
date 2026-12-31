import { workspaceRequest, type WorkspaceTransport } from '../../api/workspaceClient'
import type { Requirement } from './domain'
import { decodeWorkflow, type WorkflowConfig } from './workflow'

export interface AssistStep {
  id: string; label: string; purpose: string; draft: string; selected: string[]
  input: string; output: string; from: string; reason?: string; recommended?: string[]
}
export interface AssistSession {
  revision: string; stage: string; turn: string; active: number; model: string; warning: string
  skills: { id: string; name: string; description: string }[]
  steps: AssistStep[]
  workflow?: WorkflowConfig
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
  return workspaceRequest(transport, 'requirements-assist-plan', identity(req),
    value => decodeSession(value, req.updatedAt, req.stage, turnOf(req)))
}

export function decodeSession(value: unknown, revision: string, stage: string, turn: string): AssistSession {
  const data = row(value)
  const skills = rows(data.skills).map(s => ({ id: str(s.id), name: str(s.name), description: str(s.description) }))
  const steps = rows(data.steps).map(s => {
    const draft = str(s.draft)
    const selected = Array.isArray(s.selected)
      ? [...new Set(s.selected.map(str).filter(id => id && skills.some(item => item.id === id)))].slice(0, 8) : []
    return { id: str(s.id), label: str(s.label), purpose: str(s.purpose), draft, selected,
      input: draft, output: '', from: '', reason: str(s.reason), recommended: [...selected] }
  })
  if (!steps.length || steps.some(s => !s.id || !s.label) || new Set(steps.map(s => s.id)).size !== steps.length)
    throw Error('当前阶段没有可用步骤。')
  const workflow = data.workflow == null ? undefined : decodeWorkflow(data.workflow)
  if (workflow && workflow.stage !== stage) throw Error('流程与当前阶段不一致，请刷新。')
  return { revision, stage, turn, active: 0, model: str(data.model),
    warning: str(data.warning), skills, steps, workflow }
}

// Work on another requirement may have changed the defaults. Preserve this requirement's
// unsent text by stable step id while applying the new sequence and skill selections.
export function carryDrafts(previous: AssistSession, next: AssistSession) {
  if (previous.stage !== next.stage || previous.turn !== next.turn || previous.revision !== next.revision) return
  const selected = previous.steps[previous.active]?.id
  for (const target of next.steps) {
    const old = previous.steps.find(s => s.id === target.id)
    if (old) Object.assign(target, { input: old.input, output: old.output, from: old.from })
  }
  next.active = Math.max(0, next.steps.findIndex(s => s.id === selected))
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
