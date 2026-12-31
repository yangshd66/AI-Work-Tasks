/* @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import { decodeInbox, type InboxItem } from './api'
import { mountInbox } from './mount'

const work: InboxItem = { id:'todo',kind:'todo',title:'权限列表',reason:'待修复',detail:'根据退回原因修复',key:'r',
  action:'打开助手',target:'requirement',assistant:true,priority:0,due:'2026-12-30',time:'',unread:false }
const message: InboxItem = { ...work,id:'m1',kind:'message',reason:'设计更新',time:'2026-12-31T11:23:44',unread:true }
const reminders: InboxItem[] = [message, { ...message,id:'m2',title:'新需求' }, { ...message,id:'m3',unread:false,title:'历史消息' }]
const inbox = {
  items:[work,...reminders], token:'actor1', online:true, team_enabled:true, synced_at:'2026-12-31T12:00:00',
  today:'2026-12-31', warnings:[] as string[]
}
function delay() {
  let send!: (v:unknown) => void
  const promise = new Promise(resolve => { send = resolve })
  return { promise, send }
}
async function settle() { await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
let view: ReturnType<typeof mountInbox> | undefined
afterEach(() => { view?.unmount(); view = undefined; document.body.replaceChildren() })

function setup(initial: unknown = inbox) {
  const root = document.createElement('div')
  document.body.append(root)
  const transport = vi.fn<WorkspaceTransport>().mockResolvedValue(initial)
  const open = vi.fn(async (_: InboxItem) => {})
  const sync = vi.fn(async () => {})
  const unread = vi.fn()
  view = mountInbox(root,{transport,open,sync,unread})
  function button(label: string) {
    const target = [...root.querySelectorAll('button')].find(b => b.textContent?.trim().startsWith(label))
    if (!target) throw Error('找不到按钮 ' + label)
    return target
  }
  async function click(label: string) { button(label).click(); await settle() }
  return {root,transport,open,sync,unread,button,click,view}
}

describe('个人工作台', () => {
  it('验证完整的本地快照，拒绝不支持的导航目标和重复标识', () => {
    for (const payload of [undefined,{}, {...inbox,items:[work,work]}, {...inbox,token:''},
      {...inbox,items:[{...work,target:'link'}]}, {...inbox,items:[{...work,key:''}]}])
      expect(() => decodeInbox(payload)).toThrow('不完整')
    expect(decodeInbox(inbox).items).toEqual(inbox.items)
  })

  it('首屏按类显示下一步、截止日和来源，打开助手与工时都交给工作台', async () => {
    const hours: InboxItem = {...work,kind:'confirm',target:'hours',id:'h',key:'zt-1',time:'2026-12-28',reason:'核对工时'}
    const { root, transport, click, open, unread, sync } = setup({ ...inbox, items:[...inbox.items,hours],
      source_health:{bugs:{status:'partial',at:inbox.synced_at,last_success:'',count:4}} })
    await settle()
    expect(transport).toHaveBeenCalledWith('requirements-inbox', {})
    expect(unread).toHaveBeenLastCalledWith(2)
    expect(root.textContent).toContain('2026-12-30 已逾期')
    expect(root.textContent).not.toContain('指派 Bug')
    await click('同步详情')
    expect(root.textContent).toContain('指派 Bug')
    expect(root.textContent).toContain('部分读取 · 本次 4 条')
    await click('待修复')
    expect(open).toHaveBeenCalledWith(work)
    await click('待我确认')
    expect(root.textContent).toContain('工时日 2026-12-28')
    await click('核对工时')
    expect(open).toHaveBeenLastCalledWith(hours)
    expect(sync).not.toHaveBeenCalled()
  })

  it('只标记快照内的未读消息，单击打开前先保存标记，支持侧栏直达和未读过滤', async () => {
    const { root, view, transport, click, open, unread } = setup()
    view.showMessages()
    await settle()
    expect(root.textContent).toContain('2026-12-31 11:23')
    await click('仅看未读')
    expect(root.textContent).not.toContain('历史消息')
    const next = { ...inbox, items:inbox.items.map(i => i.id === 'm1' ? { ...i,unread:false } : i) }
    transport.mockResolvedValueOnce(next)
    await click('设计更新')
    expect(transport).toHaveBeenLastCalledWith('requirements-inbox-read',{ids:['m1'],token:'actor1'})
    expect(open).toHaveBeenCalledWith(message)
    expect(unread).toHaveBeenLastCalledWith(1)
    transport.mockResolvedValueOnce({ ...inbox,items:inbox.items.map(i => ({...i,unread:false})) })
    await click('全部标为已读')
    expect(transport).toHaveBeenLastCalledWith('requirements-inbox-read',{ids:['m2'],token:'actor1'})
    expect(unread).toHaveBeenLastCalledWith(0)
    expect(root.textContent).toContain('没有未读消息')
    expect(open).toHaveBeenCalledTimes(1)
  })

  it('单条标记错误可重试，消息不因失败而消失，账号变化不会打开旧工作项', async () => {
    const { view, click, transport, root, open } = setup()
    await settle()
    view.showMessages()
    await settle()
    transport.mockRejectedValueOnce(Error('private error'))
    await click('标为已读')
    expect(root.textContent).toContain('未能标记已读')
    expect(root.textContent).not.toContain('private error')
    expect(root.textContent).toContain('2 条未读')
    transport.mockResolvedValueOnce({...inbox,token:'new',items:[]})
    await click('设计更新')
    expect(open).not.toHaveBeenCalled()
    expect(root.textContent).not.toContain('权限列表')
    expect(root.textContent).toContain('暂无待处理')
  })

  it('同步错误保留记录，离线可读，恢复时只手动同步一次，忽略重复点击与同步中的刷新', async () => {
    const retry: InboxItem = { ...work,id:'risk',kind:'risk',target:'sync',key:'',reason:'同步异常' }
    const { view, root, click, button, sync, transport } = setup({ ...inbox,online:false,items:[retry],warnings:['指派任务未完整同步'] })
    await settle()
    expect(root.textContent).toContain('团队目录离线')
    expect(root.textContent).toContain('指派任务未完整同步')
    sync.mockRejectedValueOnce(Error('host'))
    await click('同步异常')
    expect(root.textContent).toContain('同步失败')
    expect(root.textContent).toContain('权限列表')
    sync.mockImplementationOnce(async () => { await view.refresh() })
    transport.mockResolvedValueOnce(inbox)
    button('同步工作').click()
    button('同步工作').click()
    await settle()
    expect(sync).toHaveBeenCalledTimes(2)
    expect(transport).toHaveBeenCalledTimes(2)
    expect(root.textContent).not.toContain('团队目录离线')
  })

  it('加载更多，旧刷新、卸载后的请求均不可覆盖新状态；仅替换有效结果', async () => {
    const old = delay(), late = delay()
    const {view,transport,unread,root,click} = setup(old.promise)
    const batch = Array.from({length:6},(_,i) => ({ ...work,id:String(i) }))
    transport.mockResolvedValueOnce({...inbox,items:batch})
    await view.refresh()
    old.send(inbox)
    await settle()
    expect(unread).toHaveBeenCalledTimes(1)
    expect(root.querySelectorAll('.wi-row')).toHaveLength(4)
    await click('显示更多')
    expect(root.querySelectorAll('.wi-row')).toHaveLength(6)
    transport.mockResolvedValueOnce(null)
    await view.refresh()
    await nextTick()
    expect(root.textContent).toContain('仍显示上次动态')
    expect(root.querySelectorAll('.wi-row')).toHaveLength(6)
    transport.mockResolvedValueOnce(late.promise)
    const request = view.refresh()
    view.unmount()
    late.send(inbox)
    await request
    expect(unread).toHaveBeenCalledTimes(1)
    expect(document.head.querySelector('style')).toBeNull()
  })
})

it('only sends visible IDs on request and ignores expired AI suggestions', async () => {
  const second: InboxItem = {...work, key:'other', id:'other', kind:'confirm', title:'交付'}
  const data = { ...inbox, items:[work,...reminders,second] }
  const { click, open, transport, view, root } = setup(data)
  await settle()
  expect(transport).toHaveBeenCalledTimes(1)
  transport.mockResolvedValueOnce({ id:'other', reason:'先确认设计' })
  await click('AI 帮我排优先级')
  expect(transport).toHaveBeenLastCalledWith('requirements-inbox-advice', { token:'actor1', ids:['todo','other'] })
  expect(open).not.toHaveBeenCalled()
  await click('先处理')
  expect(open).toHaveBeenCalledWith(second)
  const stale = delay()
  transport.mockReturnValueOnce(stale.promise)
  await click('重新排序')
  transport.mockResolvedValueOnce({ ...data, token:'actor2' })
  await view.refresh()
  stale.send({ id:'other', reason:'过期建议' })
  await settle()
  expect(root.textContent).not.toContain('过期建议')
  transport.mockResolvedValueOnce({ id:'unknown', reason:'无效建议' })
  await click('AI 帮我排优先级')
  expect(root.textContent).toContain('未能获取 AI 建议')
  expect(root.textContent).not.toContain('无效建议')
})

describe('8.12 今日安排', () => {
  const handoff: InboxItem = { ...work, id:'receipt', kind:'confirm', assistant:false, reason:'待接手', action:'查看交接' }
  const bug: InboxItem = { ...work, id:'bug', key:'111', title:'列表缺失', target:'bug', reason:'禅道 Bug', assistant:false }
  const hours: InboxItem = { ...work, id:'hours', key:'zt-1', time:'2026-12-27', title:'本周工时', target:'hours',
    kind:'confirm', reason:'工时待提交', assistant:false }
  const daily = { ...inbox, role:'dev', items:[work, hours, handoff, bug, ...reminders], plan:[
    { id:handoff.id, flags:['handoff','urgent'], due:work.due, why:'已逾期 1 天' },
    { id:bug.id, flags:['urgent','today'], due:inbox.today, why:'需处理质量问题 · 今天到期' },
    { id:hours.id, flags:[], due:'', why:'待本人确认' }
  ] }

  it('只使用当前快照内的行动入口，拒绝未知角色、重复项、消息和错误标记', () => {
    const entry = daily.plan[0]!
    for (const plan of [[entry, entry], [{ ...entry, id:'m1' }], [{ ...entry, id:'bogus' }],
      [{ ...entry, flags:['all'] }], [{ ...entry, flags:['wrong'] }], [{ ...entry, due:4 }], [null]]) {
      expect(() => decodeInbox({ ...daily, plan })).toThrow('不完整')
    }
    expect(() => decodeInbox({ ...daily, role:'admin' })).toThrow('不完整')
    const data = decodeInbox({ ...daily, plan:[{ ...entry, item:work }] })
    expect(data.plan?.rows[0]?.item).toBe(handoff)
  })

  it('首屏按计划排序，一个需求只显示一次，筛选和查看交接不写入已读或接手', async () => {
    const { root, click, open, transport, view } = setup(daily)
    const visible = () => [...root.querySelectorAll('.wi-row')].map(b => b.textContent)
    await settle()
    expect(visible()).toEqual([expect.stringContaining('待接手'), expect.stringContaining('列表缺失'),
      expect.stringContaining('工时日 2026-12-27')])
    expect(root.querySelector('.wi-first')?.textContent).toContain('已逾期 1 天')
    await click('待我接手')
    expect(visible()).toHaveLength(1)
    await click('待接手')
    expect(open).toHaveBeenLastCalledWith(handoff)
    await click('今天到期')
    await click('禅道 Bug')
    expect(open).toHaveBeenLastCalledWith(bug)
    await click('等待协作')
    expect(root.textContent).toContain('当前分类没有待办')
    await click('全部')
    await click('工时待提交')
    expect(open).toHaveBeenLastCalledWith(hours)
    expect(transport).toHaveBeenCalledTimes(1)
    await click('待我接手')
    transport.mockResolvedValueOnce({ ...daily, token:'another', items:[bug], plan:[daily.plan[1]] })
    await view.refresh()
    await nextTick()
    expect(visible()).toEqual([expect.stringContaining('列表缺失')])
    expect(root.textContent).not.toContain('权限列表')
  })

  it('仅在点击后给当前筛选排序，切换筛选后不应用旧结果，保留无计划的旧版工作台', async () => {
    const { transport, click, root, view, open } = setup(daily)
    await settle()
    await click('优先处理')
    const late = delay()
    transport.mockReturnValueOnce(late.promise)
    await click('AI 帮我排优先级')
    expect(transport).toHaveBeenLastCalledWith('requirements-inbox-advice', {
      token:'actor1', ids:['receipt','bug'], plan_filter:'urgent'
    })
    await click('待我接手')
    late.send({ id:'receipt', reason:'过期建议' })
    await settle()
    expect(root.textContent).not.toContain('过期建议')
    expect(open).not.toHaveBeenCalled()
    await click('全部')
    transport.mockResolvedValueOnce({ id:'receipt', reason:'核对本人分工' })
    await click('AI 帮我排优先级')
    await click('先处理')
    expect(open).toHaveBeenLastCalledWith(handoff)
    transport.mockResolvedValueOnce(inbox)
    await view.refresh()
    await nextTick()
    expect(root.querySelector('.wi-plan-filters')).toBeNull()
    expect(root.textContent).toContain('今日待办')
    expect(root.textContent).not.toContain('核对本人分工')
  })
})
