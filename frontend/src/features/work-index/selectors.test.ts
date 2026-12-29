import { describe, expect, it } from 'vitest'
import { buildWorkIndexView, completionOf, statusLabel } from './selectors'
import type { WorkIndexResponse, WorkItem } from './types'
const fixture: WorkIndexResponse = {
  items: [
    {key:'task:1',id:'1',kind:'task',title:'open',status:'wait',completion:'open'},
    {key:'bug:1',id:'1',kind:'bug',title:'bug',status:'active',completion:'open'},
    {key:'task:2',id:'2',kind:'task',status:'done',completion:'done'},
    {key:'task:3',id:'3',kind:'task',status:'closed',completion:'cancelled'}
  ],
  groups: [
    {id:'1',name:'A',projects:[{id:'p1',execution_id:'',name:'P',item_keys:['task:1','bug:1','task:2','task:3']}]},
    {id:'2',name:'B',projects:[{id:'p1',execution_id:'',name:'P',item_keys:['task:1','missing']}]}
  ],warnings:[]
}
describe('work index view', () => {
  it('shows only unfinished items by default and counts each identity once', () => {
    const view=buildWorkIndexView(fixture,'open')
    expect(view.counts).toEqual({open:2,done:1,cancelled:1,all:4})
    expect(view.taskCount).toBe(1)
    expect(view.bugCount).toBe(1)
    expect(view.groups.map(g=>g.count)).toEqual([2,1])
  })
  it('keeps completed and cancelled separate, preserves references', () => {
    expect(buildWorkIndexView(fixture,'done').groups[0]?.projects[0]?.rows.map(r=>r.id)).toEqual(['2'])
    expect(buildWorkIndexView(fixture,'cancelled').taskCount).toBe(1)
    expect(statusLabel(fixture.items[3] as WorkItem)).toBe('已取消')
    expect(completionOf({key:'task:1',id:'1',kind:'task',status:'done',closed:true})).toBe('done')
  })
  it('supports missing result without guessing work', () => {
    expect(buildWorkIndexView(null,'all').groups).toEqual([])
  })
})
