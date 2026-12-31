import { describe, expect, it } from 'vitest'
import { applyTransition, bucketOf, editAfterHandoff, missingForSubmit, nextCode, suggestSplit, tasksReady, transitionsFor, type Requirement, type SplitTask } from './domain'
import { demoRequirements, demoTasks } from '../preview/demo'

const seed = (i = 0): Requirement => { const r = demoRequirements()[i]; if (!r) throw new Error('demo seed missing'); return r }
const req = (patch: Partial<Requirement> = {}): Requirement => ({ ...seed(0), ...patch })

describe('requirement transitions', () => {
  it('lets the product manager skip UI only when the requirement needs no design', () => {
    expect(transitionsFor('handoff', 'product', { needsUi: false }).map(t => [t.action, t.to])).toEqual([['无需设计，直接进入研发', 'dev']])
    expect(transitionsFor('handoff', 'product', { needsUi: true }).map(t => t.to)).toEqual(['ui'])
  })
  it('only the owning role sees forward actions; rejections require a note', () => {
    expect(transitionsFor('ui', 'ui', { needsUi: true })).toEqual([
      { action: '提交设计', to: 'dev', kind: 'forward' },
      { action: '退回产品补充', to: 'handoff', kind: 'reject', needsNote: true }
    ])
    expect(transitionsFor('dev', 'dev', { needsUi: true }).map(t => t.to)).toEqual(['qa', 'ui'])
    expect(transitionsFor('dev', 'dev', { needsUi: false }).map(t => t.to)).toEqual(['qa', 'handoff'])
    expect(transitionsFor('ui', 'dev', { needsUi: true })).toEqual([])
    expect(transitionsFor('qa', 'qa', { needsUi: true }).find(t => t.kind === 'reject')?.needsNote).toBe(true)
    expect(transitionsFor('acceptance', 'product', { needsUi: false }).map(t => t.to)).toEqual(['release', 'dev', 'qa'])
    expect(transitionsFor('acceptance', 'product', { needsUi: true }).map(t => t.to)).toEqual(['release', 'ui', 'dev', 'qa'])
  })
  it('records the flow and reopens downstream tasks on rejection without completing the requirement', () => {
    const before = req({ stage: 'qa' })
    const tasks: SplitTask[] = demoTasks().filter(t => t.reqId === 'r3').map(t => ({ ...t, status: 'done' }))
    const { req: after, tasks: next } = applyTransition(before, tasks, { action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' }, { role: 'qa', actor: '周琪', time: '2026-12-30T10:00:00', note: '弱网下停留等待态' })
    expect(after.stage).toBe('dev')
    expect(after.rejected).toBe(true)
    expect(after.logs[0]).toMatchObject({ from: 'qa', to: 'dev', role: 'qa', note: '弱网下停留等待态' })
    expect(next.find(t => t.id === 'r3-fe')?.status).toBe('reopened')
    expect(next.find(t => t.id === 'r3-qa')?.status).toBe('reopened')
    expect(next.find(t => t.id === 'r3-ui')?.status).toBe('done')
    // One finished task never completes the requirement.
    expect(after.stage).not.toBe('done')
  })
  it('completes the requirement only through the publish transition, which closes the open tasks', () => {
    const tasks = demoTasks().filter(t => t.reqId === 'r2')
    const { req: after, tasks: next } = applyTransition(req({ stage: 'release' }), tasks, { action: '确认已发布', to: 'done', kind: 'forward' }, { role: 'product', actor: '林晓', time: 't', note: '' })
    expect(after.stage).toBe('done')
    expect(next.every(t => t.status === 'done')).toBe(true)
  })
  it('tasksReady reports the open mandatory kind for a stage', () => {
    const tasks = demoTasks().filter(t => t.reqId === 'r2')
    expect(tasksReady(tasks, 'dev')).toEqual({ ok: false, missing: '前端研发、后端研发任务尚未完成' })
    expect(tasksReady(tasks, 'qa')).toEqual({ ok: true, missing: '' })
    expect(tasksReady([], 'ui')).toEqual({ ok: true, missing: '' })
  })
})

describe('requirement document rules', () => {
  it('blocks submit / handoff on missing basics and sections', () => {
    const empty = req({ title: '', productId: '', owner: '', doc: { background: '', goal: '', scenarios: '', features: '', pages: '', rules: '', exceptions: '', acceptance: '', attachments: '' } })
    expect(missingForSubmit(empty, 'review')).toEqual(['需求名称', '所属产品', '负责人'])
    expect(missingForSubmit(empty, 'handoff')).toContain('验收条件')
    expect(missingForSubmit(empty, 'handoff')).not.toContain('附件及关联文档（Figma 链接）')
    const minimal = { ...seed(0), doc: { ...empty.doc, features: '功能', acceptance: '条件' } }
    expect(missingForSubmit(minimal, 'handoff')).toEqual([])
    expect(missingForSubmit({ ...empty, needsUi: false }, 'handoff')).not.toContain('附件及关联文档（Figma 链接）')
    expect(missingForSubmit(seed(0), 'handoff')).toEqual([])
  })
  it('keeps the previous version when edited after handoff and leaves drafts unversioned', () => {
    const handed = req({ stage: 'dev' })
    const edited = editAfterHandoff(handed, { ...handed.doc, acceptance: '新的验收条件' }, '林晓', '2026-12-30T11:00:00')
    expect(edited.version).toBe(2)
    const rev = edited.revisions?.[0]
    expect(rev?.version).toBe(1)
    expect(rev?.doc.acceptance).toBe(handed.doc.acceptance)
    expect(edited.logs[0]?.note).toContain('v2')
    expect(editAfterHandoff(handed, handed.doc, '林晓', 't')).toBe(handed)
  })
  it('buckets requirements for the dashboard and ignores archived / done ones', () => {
    expect(bucketOf(req({ stage: 'draft' }), '2026-12-30')).toBe('incomplete')
    expect(bucketOf(req({ stage: 'review' }), '2026-12-30')).toBe('review')
    expect(bucketOf(req({ stage: 'dev', rejected: true }), '2026-12-30')).toBe('rejected')
    expect(bucketOf(req({ stage: 'dev', due: '2026-12-30' }), '2026-12-30')).toBe('due')
    expect(bucketOf(req({ stage: 'dev', due: '2026-12-31' }), '2026-12-30')).toBe('')
    expect(bucketOf(req({ stage: 'dev', archived: true }), '2026-12-30')).toBe('')
    expect(bucketOf(req({ stage: 'done', due: '2026-12-01' }), '2026-12-30')).toBe('')
  })
  it('suggests a split that honours needsUi and dependencies', () => {
    const withUi = suggestSplit(req({ needsUi: true }))
    expect(withUi.map(t => t.kind)).toEqual(['ui', 'frontend', 'backend', 'test'])
    expect(withUi.find(t => t.kind === 'frontend')?.dependsOn).toEqual(['ui'])
    expect(withUi.find(t => t.kind === 'test')?.dependsOn).toEqual(['fe', 'be'])
    const noUi = suggestSplit(req({ needsUi: false }))
    expect(noUi.map(t => t.kind)).toEqual(['frontend', 'backend', 'test'])
    expect(noUi[0]?.dependsOn).toEqual([])
  })
  it('numbers new requirements after the highest existing code', () => {
    expect(nextCode([{ code: 'REQ-001' }, { code: 'REQ-007' }])).toBe('REQ-008')
    expect(nextCode([])).toBe('REQ-001')
  })
})
