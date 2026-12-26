'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = fs.readFileSync(require.resolve('../ai_work_tasks/workspace-projects.js'), 'utf8');

async function create(accept, response, tasks = [], story = '501') {
  const events = [];
  const state = {week: '2026-12-21', connections: {zentao_account: 'alice'},
    profiles: [{id:'sub', project:'模拟项目', zentao_id:'42'}]};
  const form = {name:'模拟任务', assignedTo:'bob', type:'test', pri:'2', estimate:'4',
    module:'7', story_id:'123', zentao_story_id:story, acceptance:'local'};
  const context = vm.createContext({
    state, $: () => form, formData: f => f,
    confirm: prompt => { events.push(['confirm', prompt]); return accept; },
    post: async (name, body) => { events.push([name, body]); return response; },
    closeModal: () => events.push(['close']),
    load: async () => ({...state, tasks}),
    navigate: async page => events.push(['navigate', page]),
    openTask: async key => events.push(['open', key]),
    notice: (message, error) => events.push(['notice', message, error]),
  });
  vm.runInContext(source, context);
  await context.projectAction('zentao-create', '42');
  return events;
}

test('cancel shows the destination and does not post', async () => {
  const events = await create(false);
  assert.equal(events.length, 1);
  for (const value of ['模拟项目', '#42', '执行：未绑定', '模拟任务', '#501', 'bob', '测试', '4 小时']) {
    assert.ok(events[0][1].includes(value));
  }
  assert.ok(!events[0][1].includes('123'));
});

test('only the confirmed remote story and imported task are used', async () => {
  for (const story of ['501', '']) {
    const events = await create(true, {id:'8', confirmed:true, keys:['zt-8']}, [{key:'zt-8'}], story);
    assert.deepEqual(events.map(e => e[0]), ['confirm','zentao-create','close','navigate','open','notice']);
    const body = events[1][1];
    assert.equal(body.confirmed, true);
    assert.equal(body.zentao_story_id, story);
    assert.equal(body.story_id, undefined);
    assert.equal(body.assignedTo, 'bob');
    assert.equal(events[4][1], 'zt-8');
  }
});

test('bound execution is shown and unconfirmed execution readback cannot proceed', async () => {
  const events = [];
  const state = {week: '2026-12-21', connections: {zentao_account: 'alice'},
    profiles: [{id:'sub', project:'模拟项目', zentao_id:'42', zentao_execution_id:'88'}]};
  const form = {name:'模拟任务', assignedTo:'bob', type:'test', pri:'2', estimate:'4',
    module:'7', story_id:'123', zentao_story_id:'501', acceptance:'local'};
  const context = vm.createContext({
    state, $: () => form, formData: f => f,
    confirm: prompt => { events.push(['confirm', prompt]); return true; },
    post: async (name, body) => { events.push([name, body]); return {id:'8', confirmed:true, keys:['zt-8'],
      project_id:'42', execution_id:'91'}; },
    closeModal: () => events.push(['close']),
    load: async () => ({...state, tasks:[{key:'zt-8'}]}),
    navigate: async page => events.push(['navigate', page]),
    openTask: async key => events.push(['open', key]),
    notice: (message, error) => events.push(['notice', message, error]),
  });
  vm.runInContext(source, context);
  await context.projectAction('zentao-create', '42');
  assert.ok(events[0][1].includes('执行：#88'));
  assert.equal(events[1][1].zentao_execution_id, '88');
  assert.ok(!events.some(([name]) => name==='open' || name==='navigate' || name==='close'));
  assert.equal(events.at(-1)[0], 'notice');
  assert.equal(events.at(-1)[2], true);
});

test('unconfirmed, inconsistent or missing readback cannot open a task or report success', async () => {
  for (const reply of [{id:'8', confirmed:false, warning:'回读未确认'}, {id:'8', confirmed:true, keys:[]},
    {id:'8', confirmed:true, keys:['zt-8']}]) {
    const events = await create(true, reply);
    assert.ok(!events.some(([name]) => name==='open' || name==='navigate'));
    assert.equal(events.at(-1)[0], 'notice');
    assert.equal(events.at(-1)[2], true);
  }
});
