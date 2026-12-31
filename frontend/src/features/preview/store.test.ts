import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { usePreviewStore } from './store'

/* The acceptance walkthrough of 8.0: a bound developer opens the product-manager preview, creates
 * a requirement, lets the simulated AI organise it, splits tasks, hands it through UI → dev → QA
 * (rejected once) → regression → acceptance, checks the flow log and exits. All in memory, never
 * touching the real role binding. */
describe('role preview store', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('runs the full cross-role demo flow with one shared dataset', () => {
    const s = usePreviewStore()
    expect(s.active).toBe(false)
    s.enter('product', { page: 'tasks', key: 'local-1', scroll: 120 })
    expect(s.active).toBe(true)
    expect(s.role).toBe('product')
    expect(s.pending).toEqual({ page: 'tasks', key: 'local-1', scroll: 120 })

    // Create a requirement in Gridview / 智算一体化 V1.6 and organise it with the simulated AI.
    const req = s.create()
    expect(req.code).toBe('REQ-004')
    s.save(req, { ...req.doc, background: '告警太多', acceptance: '1. 只显示致命告警' }, { title: '告警列表支持按级别筛选', productId: 'gridview', projectId: 'v16', needsUi: true })
    const saved = s.requirements.find(r => r.id === req.id)!
    expect([saved.title, saved.stage, saved.productId, saved.projectId]).toEqual(['告警列表支持按级别筛选', 'draft', 'gridview', 'v16'])

    s.runAi('organize', saved)
    expect(s.ai.running).toBe(true)

    // Split into UI / frontend / backend / test.
    s.applySplit(saved, [
      { id: 'x-ui', reqId: saved.id, kind: 'ui', title: 'UI', note: '', owner: '陈默', estimate: 16, start: '', end: '', dependsOn: [], acceptance: '', status: 'pending', deliverables: [] },
      { id: 'x-fe', reqId: saved.id, kind: 'frontend', title: '前端', note: '', owner: '赵一', estimate: 16, start: '', end: '', dependsOn: ['x-ui'], acceptance: '', status: 'pending', deliverables: [] },
      { id: 'x-be', reqId: saved.id, kind: 'backend', title: '后端', note: '', owner: '孙敏', estimate: 12, start: '', end: '', dependsOn: [], acceptance: '', status: 'pending', deliverables: [] },
      { id: 'x-qa', reqId: saved.id, kind: 'test', title: '测试', note: '', owner: '周琪', estimate: 8, start: '', end: '', dependsOn: ['x-fe', 'x-be'], acceptance: '', status: 'pending', deliverables: [] }
    ])
    expect(s.tasksOf(saved.id).map(t => t.kind)).toEqual(['ui', 'frontend', 'backend', 'test'])

    // Product: draft → review → handoff → UI.
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '提交评审', to: 'review', kind: 'forward' })).toBe(true)
    expect(s.act({ action: '评审通过，进入交接', to: 'handoff', kind: 'forward' })).toBe(true)
    expect(s.act({ action: '交接 UI 设计', to: 'ui', kind: 'forward' })).toBe(true)
    expect(s.requirement?.stage).toBe('ui')

    // UI role: submit the design → dev. The same dataset is visible from the other role.
    s.switchTo('ui')
    expect(s.designTasks.map(t => t.id)).toContain('x-ui')
    s.open('design', { kind: 'design', id: 'x-ui' })
    s.setTaskStatus(s.tasks.find(t => t.id === 'x-ui')!, 'done', 'https://www.figma.com/design/demo/alarm-filter')
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '提交设计', to: 'dev', kind: 'forward' }, '', 'Figma v1.0')).toBe(true)

    // Developer: finish both tasks and hand over to QA.
    s.switchTo('dev')
    s.setTaskStatus(s.tasks.find(t => t.id === 'x-fe')!, 'done', 'MR !310')
    s.setTaskStatus(s.tasks.find(t => t.id === 'x-be')!, 'done', 'MR !92')
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '提交测试', to: 'qa', kind: 'forward' })).toBe(true)

    // QA: finds a problem, files a Bug and sends it back (note required).
    s.switchTo('qa')
    s.open('test', { kind: 'test', id: 'x-qa' })
    s.addBug(saved.id, 'x-fe', '筛选后列表未刷新', 2)
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' })).toBe(false)
    expect(s.act({ action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' }, '筛选后列表未刷新')).toBe(true)
    expect(s.requirement?.rejected).toBe(true)
    expect(s.tasks.find(t => t.id === 'x-fe')?.status).toBe('reopened')

    // Developer fixes and resubmits; QA regression passes. Marking the Bug fixed completes the
    // reopened dev tasks of that requirement (the fix is the work), so only 提测 is left to press.
    s.switchTo('dev')
    s.resolveBug(s.bugs[0]!)
    expect(s.bugs[0]?.status).toBe('resolved')
    expect(s.tasks.find(t => t.id === 'x-fe')?.status).toBe('done')
    expect(s.tasks.find(t => t.id === 'x-be')?.status).toBe('done')
    expect(s.requirements.find(r => r.id === saved.id)!.logs[0]?.note).toContain('修复 ')
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '提交测试', to: 'qa', kind: 'forward' })).toBe(true)
    s.switchTo('qa')
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '测试通过', to: 'acceptance', kind: 'forward' }, '', '回归 4/4 通过')).toBe(true)

    // Product accepts; the flow log tells the whole story in order (stage moves; task-level
    // notes such as「前端 → 完成」are recorded on the same timeline as well).
    s.switchTo('product')
    s.open('requirement', { kind: 'requirement', id: saved.id })
    expect(s.act({ action: '验收通过', to: 'release', kind: 'forward' })).toBe(true)
    const log = s.requirement!.logs.filter(l => l.from !== l.to).map(l => `${l.role}:${l.from}>${l.to}`).reverse()
    expect(log).toEqual(['product:draft>review', 'product:review>handoff', 'product:handoff>ui', 'ui:ui>dev', 'dev:dev>qa', 'qa:qa>dev', 'dev:dev>qa', 'qa:qa>acceptance', 'product:acceptance>release'])
    expect(s.requirement!.logs.some(l => l.note.includes('前端 → 完成'))).toBe(true)
    expect(s.requirement!.logs.some(l => l.note.includes('退回研发') || l.note === '筛选后列表未刷新')).toBe(true)
    expect(s.requirement!.stage).toBe('release')

    // Exit restores the pending page untouched; the demo data is gone until the next entry.
    expect(s.exit()).toEqual({ page: 'tasks', key: 'local-1', scroll: 120 })
    expect(s.active).toBe(false)
    s.enter('qa')
    expect(s.requirements.find(r => r.id === saved.id)).toBeUndefined()
    expect(s.requirements.length).toBe(3)
  })

  it('runs a backend-only requirement straight to development and resets the demo data', () => {
    const s = usePreviewStore()
    s.enter('product')
    const r2 = s.requirements.find(r => r.id === 'r2')!
    expect(r2.needsUi).toBe(false)
    s.open('requirement', { kind: 'requirement', id: 'r2' })
    // Already in development: the product manager may only send it back (with a reason).
    expect(s.optionsFor(r2, 'product').map(t => t.to)).toEqual(['dev'])
    expect(s.optionsFor(r2, 'dev')).toMatchObject([
      { action: '提交测试', to: 'qa' },
      { action: '退回产品补充', to: 'handoff', needsNote: true, kind: 'reject' }
    ])
    s.archive(r2, true)
    expect(s.mine.find(r => r.id === 'r2')).toBeUndefined()
    s.reset()
    expect(s.requirements.find(r => r.id === 'r2')?.archived).toBeUndefined()
    expect(s.notice?.text).toContain('重置')
  })
})
