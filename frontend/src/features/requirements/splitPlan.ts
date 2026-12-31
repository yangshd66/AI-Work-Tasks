import { suggestSplit, TASK_KIND_LABEL, type Requirement, type SplitTask, type TaskKind } from './domain'

const phase: Record<TaskKind, number> = { ui: 0, frontend: 1, backend: 1, test: 2 }
export const mayDepend = (task: SplitTask, other: SplitTask) =>
  task.id !== other.id && phase[other.kind] <= phase[task.kind]

/** Fill missing kinds or add one extra task. Never replace a manually edited task or its links. */
export function extendPlan(req: Requirement, current: SplitTask[], extra?: TaskKind): SplitTask[] {
  const result = [...current]
  const doc = req.doc
  const notes = { ui: doc.pages, frontend: doc.pages, backend: doc.rules, test: doc.acceptance }
  for (const template of suggestSplit(req)) {
    const kind = template.kind
    if (extra ? kind !== extra : result.some(t => t.kind === kind)) continue
    const prefix = req.id + '-' + template.id
    let id = prefix
    for (let i = 2; result.some(t => t.id === id); i++) id = prefix + '-' + i
    result.push({
      ...template, id, title: template.title.slice(0, 200),
      note: (notes[kind] || doc.features || '').trim().slice(0, 2000),
      acceptance: doc.acceptance.trim().slice(0, 2000),
      dependsOn: result.filter(t => phase[t.kind] === phase[kind] - 1).map(t => t.id)
    })
  }
  return result.sort((a, b) => phase[a.kind] - phase[b.kind])
}

export function missingStages(tasks: SplitTask[], needsUi: boolean) {
  return [
    needsUi && !tasks.some(t => t.kind === 'ui') && 'UI 设计',
    !tasks.some(t => phase[t.kind] === 1) && '研发',
    !tasks.some(t => t.kind === 'test') && '测试'
  ].filter(Boolean).join('、')
}

export function planErrors(req: Requirement, tasks: SplitTask[], live: boolean): string[] {
  const errors: string[] = []
  const byId = new Map(tasks.map(t => [t.id, t]))
  if (byId.size !== tasks.length) errors.push('任务编号重复。')
  for (const [i, task] of tasks.entries()) {
    const issues = []
    if (!task.title.trim()) issues.push('请填写任务名称')
    if (!task.owner.trim()) issues.push('请填写负责人')
    else if (live && !/^[A-Za-z0-9_][A-Za-z0-9_.+@-]{0,99}$/.test(task.owner.trim())) issues.push('请使用禅道登录账号')
    if (!Number.isInteger(task.estimate) || task.estimate < 0 || task.estimate > 1000) issues.push('请输入 0 到 1000 之间的整数工时')
    const end = task.end || req.due
    if (task.start && end && task.start > end) issues.push('开始日期晚于截止日期')
    if (task.dependsOn.some(id => {
      const parent = byId.get(id)
      return !parent || !mayDepend(task, parent)
    })) issues.push('请移除失效、自身或后续阶段的依赖')
    if (issues.length) errors.push('第 ' + (i + 1) + ' 项' + TASK_KIND_LABEL[task.kind] + '，' + issues.join('，') + '。')
  }
  const visiting = new Set<string>()
  const checked = new Set<string>()
  function cyclic(id: string): boolean {
    if (checked.has(id)) return false
    if (visiting.has(id)) return true
    visiting.add(id)
    if (byId.get(id)?.dependsOn.some(cyclic)) return true
    visiting.delete(id)
    checked.add(id)
    return false
  }
  if (tasks.some(t => cyclic(t.id))) errors.push('任务之间存在循环依赖，请调整前置任务。')
  return errors
}
