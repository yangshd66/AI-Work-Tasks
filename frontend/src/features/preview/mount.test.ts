/* @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia } from 'pinia'
import MainLayout from '../../layouts/MainLayout.vue'
import PreviewApp from './PreviewApp.vue'
import { usePreviewStore } from './store'
import { useShellStore } from '../../app/shellStore'

/* Role preview, mounted for real on jsdom: the layout's bottom-left role menu, the per-role
 * navigation, the「角色预览 · 示例数据」strip and the product-manager pages behind it. The bound
 * role in the shell snapshot never changes while a preview is on. */

let app: ReturnType<typeof createApp> | null = null
const hosts: HTMLElement[] = []
afterEach(() => { app?.unmount(); app = null; hosts.forEach(el => el.remove()); hosts.length = 0 })

function mountLayout(role: 'dev' | 'product' | 'admin' = 'dev') {
  const el = document.createElement('div'); document.body.appendChild(el); hosts.push(el)
  const pinia = createPinia()
  app = createApp({ render: () => h(MainLayout, { icons: {} }) }); app.use(pinia); app.mount(el)
  const shell = useShellStore()
  shell.replace({ app: 'tasks', role, setup: { ready: true }, connections: { zentao_ready: true, gitlab_ready: true } } as never)
  shell.page = 'tasks'; shell.pageKey = 'k1'
  return el
}
function mountPreview() {
  const el = document.createElement('div'); document.body.appendChild(el); hosts.push(el)
  app = createApp({ render: () => h(PreviewApp, { icons: {} }) }); app.use(createPinia()); app.mount(el)
  return el
}
const text = (el: HTMLElement) => el.textContent || ''
const navLabels = (el: HTMLElement) => [...el.querySelectorAll('aside nav .nav span')].map(s => s.textContent?.trim())

describe('role preview · layout', () => {
  it('the bottom-left role chip opens a menu and the bound role stays locked', async () => {
    const el = mountLayout('dev')
    await nextTick()
    const who = el.querySelector<HTMLButtonElement>('button.who')!
    expect(who.title).toContain('当前角色：研发')
    expect(text(who)).toContain('点击预览')
    who.click(); await nextTick()
    const items = [...el.querySelectorAll('.role-menu button[role=menuitem]')]
    // Role names come from the strong; the「当前绑定」pill now sits inside that strong, so strip it.
    expect(items.map(b => b.querySelector('strong')?.textContent?.replace('当前绑定', ''))).toEqual(['产品经理', 'UI 设计', '研发', '测试'])
    expect(items[2]?.querySelector('strong em')?.textContent).toBe('当前绑定')
    expect(text(el)).not.toContain('退出预览')
  })
  it('entering a preview swaps the menu, shows the strip, and leaving restores the real nav', async () => {
    const el = mountLayout('dev')
    await nextTick()
    expect(navLabels(el)).toEqual(['工作台', '我的任务', '需求协作', 'Bug', '项目', '会话'])
    const preview = usePreviewStore()
    preview.enter('product')
    await nextTick()
    expect(navLabels(el)).toEqual(['工作台', '我的需求', '需求池', '项目', '会话'])
    expect(text(el)).toContain('角色预览 · 示例数据')
    expect(text(el.querySelector('button.who')!)).toContain('预览：产品经理')
    // The shell still reports the bound role.
    expect(useShellStore().role).toBe('dev')
    expect(useShellStore().roleName).toBe('研发')
    preview.switchTo('qa'); await nextTick()
    expect(navLabels(el)).toEqual(['工作台', '我的测试任务', '会话'])
    preview.exit(); await nextTick()
    expect(navLabels(el)).toEqual(['工作台', '我的任务', '需求协作', 'Bug', '项目', '会话'])
    expect(text(el)).not.toContain('角色预览 · 示例数据')
  })
})

describe('role preview · product manager pages', () => {
  it('dashboard numbers open the filtered list; a new requirement can be created, edited and saved', async () => {
    const el = mountPreview()
    const s = usePreviewStore()
    s.enter('product'); await nextTick()
    expect(text(el)).toContain('待评审需求')
    const review = [...el.querySelectorAll<HTMLButtonElement>('button.bucket')].find(b => text(b).includes('待评审需求'))!
    expect(text(review)).toContain('1')
    review.click(); await nextTick()
    expect(s.page).toBe('mine')
    expect(s.filters.bucket).toBe('review')
    expect(el.querySelectorAll('tbody tr').length).toBe(1)
    expect(text(el)).toContain('告警列表支持按级别筛选')
    // Create → edit page → save as draft → appears in the list.
    const create = [...el.querySelectorAll<HTMLButtonElement>('button')].find(b => text(b).trim() === '新建需求')!
    create.click(); await nextTick()
    expect(s.page).toBe('edit')
    const title = el.querySelector<HTMLInputElement>('input[placeholder^="例：告警列表"]')!
    title.value = '拓扑图支持全屏展示'; title.dispatchEvent(new Event('input', { bubbles: true })); await nextTick()
    const save = [...el.querySelectorAll<HTMLButtonElement>('button')].find(b => text(b).trim() === '保存草稿')!
    save.click(); await nextTick(); await new Promise(r => setTimeout(r, 500)); await nextTick()
    expect(s.requirements[0]?.title).toBe('拓扑图支持全屏展示')
    expect(s.requirements[0]?.stage).toBe('draft')
    // Saving hands the user over to the requirement's detail page; the draft copy is cleared.
    expect(s.page).toBe('requirement')
    expect(s.drafts[s.requirements[0]!.id]).toBeUndefined()
    // Detail shows five tabs and the product manager's next step.
    s.open('requirement', { kind: 'requirement', id: s.requirements[0]!.id }); await nextTick()
    expect([...el.querySelectorAll('nav.tabs button')].map(b => b.textContent?.trim())).toEqual(['需求详情', 'UI 设计', '研发任务', '测试验收', '流转记录'])
    expect(text(el)).toContain('提交评审')
  })
  it('AI drafts are editable and adopted per section without touching the original until adopted', async () => {
    const el = mountPreview()
    const s = usePreviewStore()
    s.enter('product'); await nextTick()
    s.open('edit', { kind: 'edit', id: 'r1' }); await nextTick()
    const before = s.requirements.find(r => r.id === 'r1')!.doc.goal
    const btn = [...el.querySelectorAll<HTMLButtonElement>('.ai-panel button.chip')].find(b => text(b).includes('整理需求'))!
    btn.click(); await new Promise(r => setTimeout(r, 600)); await nextTick()
    expect(s.ai.running).toBe(false)
    expect(s.ai.text).toContain('需求背景')
    // Sections the requirement already fills are echoed as-is (never overwritten); empty ones get a draft.
    expect(s.ai.text).toContain(before)
    // Clear the goal in the editor, regenerate, and adopt only that section.
    const goalTab = [...el.querySelectorAll<HTMLButtonElement>('.doc-toc button')].find(b => text(b).includes('业务目标'))!
    goalTab.click(); await nextTick()
    const textarea = el.querySelector<HTMLTextAreaElement>('.doc-split textarea')!
    textarea.value = ''; textarea.dispatchEvent(new Event('input', { bubbles: true })); await nextTick()
    btn.click(); await new Promise(r => setTimeout(r, 600)); await nextTick()
    const adopt = [...el.querySelectorAll<HTMLButtonElement>('.ai-panel button.adopt')].find(b => text(b).includes('业务目标'))!
    adopt.click(); await new Promise(r => setTimeout(r, 400)); await nextTick()
    // Only the editor's local document changed; the stored requirement is untouched until save.
    expect(s.requirements.find(r => r.id === 'r1')!.doc.goal).toBe(before)
    expect(s.drafts.r1?.doc?.goal).toContain('关键路径耗时')
  })
})
