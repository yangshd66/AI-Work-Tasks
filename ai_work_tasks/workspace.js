'use strict';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const h = (text = '') => String(text ?? '').replace(/[&<>"']/g, c =>
  ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]);
const app = $('#app');
const modal = $('#modal');
const roles = {
  product: ['产品', '整理需求文档\n定义页面和验收条件', '整理需求', 'notes'],
  ui: ['UI', '梳理页面交互\n关联 Figma 设计稿', '生成设计提示', 'pen'],
  dev: ['研发', '配置代码仓库\n让 AI 协助开发和自测', 'AI 开发', 'code'],
  qa: ['测试', '生成测试用例\n执行验收并反馈问题', '生成用例', 'test'],
  admin: ['管理员', '维护公司连接与项目周期\n查看整体进度', '进入管理', 'settings'],
};
const stages = {product:'需求', ui:'设计', dev:'研发', qa:'测试', release:'待发布', done:'已发布'};
const statusNames = {wait:'未开始', doing:'进行中', pause:'已暂停', done:'已完成', closed:'已关闭', cancel:'已取消'};
const tools = {codex:'Codex 桌面端', cli:'Codex CLI', cursor:'Cursor', copy:'仅复制提示词'};
const pages = {home:'工作台', tasks:'我的任务', archive:'已归档', profiles:'项目', defaults:'个人配置', skills:'Skills 仓库', settings:'连接设置', company:'公司设置', overview:'项目总览', users:'用户管理', account:'账号安全'};
const icons = {
  home:'M3 11 12 3l9 8M5 10v10h5v-6h4v6h5V10',
  plus:'M12 5v14M5 12h14', close:'M6 6l12 12M18 6 6 18', check:'m5 12 4 4L19 6',
  arrow:'M4 12h16m-6-6 6 6-6 6', back:'M20 12H4m6-6-6 6 6 6',
  chevron:'m9 6 6 6-6 6', switch:'m7 9 5-5 5 5m0 6-5 5-5-5',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  tasks:'M4 5a2 2 0 0 1 2-2h12q2 0 2 2v14q0 2-2 2H6q-2 0-2-2ZM7 9l1.5 1.5L11 7m2 2h4M7 15h10',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
  folder:'M3 7V5q0-1 1-1h5l2 3h9q1 0 1 1v10q0 2-2 2H5q-2 0-2-2ZM3 10h18',
  archive:'M3 4h18v5H3zM5 9v10q0 1 1 1h12q1 0 1-1V9m-9 4h4',
  books:'M4 4h4v16H4zM11 4v16M14 5l4-1 3 15-4 1z',
  settings:'M4 6h10m4 0h2M4 12h3m4 0h9M4 18h8m4 0h4M18 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM11 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM16 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z',
  sync:'M20 10a8 8 0 0 0-14-4L4 9m0-5v5h5m-5 5a8 8 0 0 0 14 4l2-3m-5 0h5v5',
  enter:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  laptop:'M4 5h16v12H4ZM2 20h20', link:'M9 15l6-6m-3-3 2-2a4.24 4.24 0 0 1 6 6l-3 3m-5 5-2 2a4.24 4.24 0 0 1-6-6l3-3',
  eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  eyeOff:'M3 3l18 18M10.6 5.3A10 10 0 0 1 12 5c6 0 10 7 10 7a17 17 0 0 1-3.2 3.9M6.6 6.6C3.8 8.6 2 12 2 12s4 7 10 7a9.7 9.7 0 0 0 4.3-1M9.9 9.9a3 3 0 0 0 4.2 4.2',
  ai:'M10 3c1 6 2 8 8 9-6 1-7 3-8 9-1-6-2-8-8-9 6-1 7-3 8-9Zm8 0v5m-2.5-2.5h5M19 16v4m-2-2h4',
  code:'m7 7-5 5 5 5m10-10 5 5-5 5m-3-14-4 18',
  notes:'M5 3h10l4 4v14H5ZM8 11h8m-8 4h5M14 3v5h5',
  pen:'m4 16 12-12q1-1 2 0l2 2q1 1 0 2L8 20l-5 1ZM14 6l4 4',
  test:'M8 5H5v16h14V5h-3M9 3h6v4H9zM8 14l3 3 5-6',
  trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
  external:'M14 4h6v6m0-6-9 9M10 5H4v15h15v-6',
  branch:'M6 4v12m12-6v1q0 6-10 7M8 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM21 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  file:'m17 8-8 8a2 2 0 0 1-3-3l9-9a4 4 0 0 1 6 6L11 20a6 6 0 0 1-9-8l9-9',
  copy:'M9 8h11v13H9ZM5 16H3V3h11v2', box:'M3 7l9-5 9 5v10l-9 5-9-5Zm0 0 9 5 9-5m-9 5v10',
};
const adminArt = `<svg class="art" aria-hidden="true" viewBox="0 0 148 114">
  <g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
    <circle cx="74" cy="57" r="40" fill="var(--soft)" stroke="none"/>
    <circle cx="74" cy="57" r="33" fill="white"/>
    <circle cx="74" cy="57" r="33" stroke-dasharray="3 4"/>
    <circle cx="74" cy="57" r="5" fill="currentColor" stroke="none"/>
    <path d="M74 34v12M74 68v12M51 57h12M85 57h12"/>
    <path d="M59 42l8 8M81 64l8 8M89 42l-8 8M67 64l-8 8" opacity=".55"/>
    <rect x="98" y="70" width="26" height="30" rx="4" fill="white"/>
    <path d="M103 78h16M103 84h16M103 90h10" opacity=".7"/>
    <path d="m96 96-4 10 9-3Z" fill="currentColor" stroke="none"/>
  </g>
</svg>`;
function icon(name) {
  return `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[name]}"/></svg>`;
}
const art = name => name === 'admin' ? adminArt : `<svg class="art" aria-hidden="true"><use href="#${name}"/></svg>`;
const brand = `<div class="brand">${art('mark')}AI Work</div>`;
function button(action, text, symbol='', style='', attrs='') {
  return `<button type="button" class="${style}" data-action="${action}" ${attrs}>${symbol ? icon(symbol) : ''}${h(text)}</button>`;
}
const mini = (action, text, symbol, attrs='') => button(action, '', symbol, 'mini', `title="${h(text)}" aria-label="${h(text)}" ${attrs}`);
const data = (id) => `data-id="${h(id)}"`;
const options = (items, value) => Object.entries(items).map(([id, text]) =>
  `<option value="${h(id)}" ${id === value ? 'selected' : ''}>${h(text)}</option>`).join('');
const input = (name, label, value, placeholder='', attrs='') =>
  `<label>${label}<input name="${name}" value="${h(value)}" placeholder="${h(placeholder)}" ${attrs}></label>`;
// Password field with a show/hide toggle. The toggle is a <span> (not a button) so it never submits the form.
const passwordInput = (name, label, placeholder='', attrs='') =>
  `<label>${label}<span class="pw-field"><input name="${name}" type="password" placeholder="${h(placeholder)}" ${attrs}>
    <span class="pw-eye" data-pw-toggle="${name}" role="button" tabindex="0" aria-label="显示密码" aria-pressed="false" title="显示/隐藏密码">${icon('eye')}</span></span></label>`;
const area = (name, label, value, placeholder, rows=3, max=8000) =>
  `<label>${label}<textarea name="${name}" rows="${rows}" maxlength="${max}" placeholder="${h(placeholder)}">${h(value)}</textarea></label>`;
const select = (name, label, items, selected) =>
  `<label>${label}<select name="${name}">${options(items, selected)}</select></label>`;
function external(url, label) {
  if (!/^https?:\/\/[^\s]+$/i.test(url || '')) return '';
  return `<a class="external" href="${h(url)}" target="_blank" rel="noreferrer noopener">${h(label)}${icon('external')}</a>`;
}
const search = placeholder => `<label class="search">${icon('search')}<input type="search" id="search" value="${h(query)}" aria-label="${placeholder}" placeholder="${placeholder}"></label>`;

let state, task, library, selectedRole, preview, page='tasks', tab='', query='', filter='', project='', scope='';
let generation=0, dirty=false, busy=false, syncing=false, pollTimer, noticeTimer, modalDirty=false;
let rowLimit=80, searchTimer;
const themes = [['mint','薄荷'],['violet','霓虹'],['aurora','极光']];
const themeNow = () => themes.some(([id]) => id === document.documentElement.dataset.theme) ? document.documentElement.dataset.theme : 'mint';
function applyTheme(id) {
  if (!themes.some(([key]) => key === id)) return;
  if (id === 'mint') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = id;
  try { localStorage.setItem('aiwork.theme', id); } catch (error) {}
  $$('[data-action=theme]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === id)));
}
try { applyTheme(localStorage.getItem('aiwork.theme')); } catch (error) {}
/* 智能流程：草稿生成与审核只发生在当前页面会话内，改动内容后必须重新审核 */
let draftState = { generated:false, reviewed:false, text:'' };
const flowSteps = [
  ['sync','自动同步','从禅道拉取任务与工时'],
  ['ai','生成草稿','汇总今日工时与任务进展'],
  ['review','人工审核','逐行确认或修改内容'],
  ['publish','飞书发布','卡片消息发送到群'],
];
const currentRole = () => state.role;
const isList = () => ['tasks','archive'].includes(page);
const isMine = stage => stage === currentRole() || (stage === 'release' && currentRole() === 'qa');
const ref = () => ({key:task?.key || '', revision:task?.revision || ''});
const formData = form => Object.fromEntries(new FormData(form));
const workURL = '/api/workspace/';
let board = null, overview = null;
async function loadBoard() {
  board = await post('pipeline-state');
  return board;
}
async function loadOverview() {
  overview = await post('admin-overview');
  return overview;
}
async function request(url, payload) {
  const config = payload === undefined ? {} : {
    method:'POST', body:payload instanceof File ? payload : JSON.stringify(payload),
    headers:{'X-Notebook-Token':state.token, 'Content-Type':payload instanceof File ? 'application/octet-stream' : 'application/json'},
  };
  const response = await fetch(url, config);
  if (response.status === 401) {
    // Session expired or role not permitted: back to the login screen.
    location.href = '/workspace';
    await new Promise(() => {});
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '操作未完成，请重试。');
  return result;
}
const post = (action, body={}) => request(workURL + action, {role:currentRole(), ...body});
const load = () => request('/api/workspace?summary=1');
function notice(text, error=false) {
  clearTimeout(noticeTimer);
  const node = $('#notice');
  if (modal.open && error) {
    $('.warning', modal).textContent = text;
    return;
  }
  node.hidden = !text;
  node.textContent = text;
  node.className = error ? 'error' : '';
  noticeTimer = setTimeout(() => { node.hidden = true; }, error ? 9000 : 3200);
}
function pop(title, body, actions, type='', wide=false) {
  modal.className = wide ? 'wide' : '';
  modal.dataset.type = type;
  modal.innerHTML = `<header><h2 id="dialog-title">${h(title)}</h2>${mini('close','关闭','close')}</header>
    <form id="dialog-body">${body}</form><footer><div class="warning" role="alert"></div><div class="actions">${actions}</div></footer>`;
  modalDirty = false;
  if (!modal.open) modal.showModal();
}
function closeModal(force=false) {
  if (!force && modal.dataset.type==='import' && syncing) return;
  if (!force && modalDirty && !confirm('放弃未保存的输入？')) return;
  modal.close();
  delete modal.dataset.type;
  modal.innerHTML = '';
  modalDirty = false;
  preview = null;
}
function markDirty(value=true) {
  dirty = value;
  const label = $('#save-state');
  if (label) label.textContent = value ? '有未保存的修改' : '已保存在本机';
}
function leave() {
  return !dirty || confirm('有未保存的修改，确认放弃并离开？');
}
function rolePicker() {
  selectedRole = currentRole();
  app.innerHTML = `<div class="onboarding">
    <header>${brand}<span class="local">${icon('laptop')}本地工作区</span></header>
    <main>
      <h1>选择你的工作角色</h1>
      <p>执行角色按阶段推进任务；管理员负责项目、周期和公司配置，不参与具体开发。</p>
      <div class="choices">${Object.entries(roles).filter(([id]) => id !== 'admin').map(([id, [name, sub]]) =>
        `<button type="button" data-role="${id}" class="choice ${id}" aria-pressed="${id === selectedRole}">
          <i>${icon('check')}</i>${art(id)}<strong>${name}</strong><span>${sub}</span>
        </button>`).join('')}</div>
      <div class="admin-zone ${selectedRole === 'admin' ? 'picked' : ''}">
        <button type="button" data-role="admin" class="choice admin" aria-pressed="${selectedRole === 'admin'}">
          <i>${icon('check')}</i>${art('admin')}<strong>管理员</strong>
          <span>${roles.admin[1]}</span>
        </button>
        <div class="admin-note">
          <h3>管理视角包含</h3>
          <ul><li>项目总览：周期、进度、逾期与工时预算</li>
          <li>项目与需求：建立项目、维护需求池</li>
          <li>公司设置：禅道 / GitLab 地址与凭据</li></ul>
          <small>不包含：个人任务、每日工时、开发配置</small>
        </div>
      </div>
      <div class="actions">${currentRole() ? button('cancel-role','取消','','quiet') : ''}
        <button type="button" class="primary enter" data-action="choose-role" ${selectedRole ? '' : 'disabled'}>进入工作台 ${icon('arrow')}</button>
      </div>
    </main>
  </div>`;
}

function shell() {
  const role = currentRole();
  if (!role || page === 'roles') return rolePicker();
  const active = state.tasks.filter(t => !t.archived).length;
  const nav = (key, symbol, extra='') => `<button type="button" data-action="nav" ${data(key)}
    class="nav ${page === key ? 'active' : ''}">${icon(symbol)}${pages[key]}${extra}</button>`;
  const list = isList();
  const headerActions = {
    home:button('sync',syncing?'同步中…':'同步禅道','sync','',syncing?'disabled':'') + button('nav','进入我的任务','tasks','primary',data('tasks')),
    tasks: button('import','导入任务','enter','quiet') + button('sync',syncing?'同步中…':'同步禅道','sync','',syncing?'disabled':'') + button('new','新建任务','plus','primary'),
    archive:button('nav','我的任务','back','',data('tasks')),
    profiles:button('profile','新建项目','plus','primary'),
    defaults:button('defaults-save','保存个人配置','check','primary'),
    skills:button('directory','仓库目录','folder') + button('skill','新建 Skill','plus','primary'),
    settings:button('connections-save',currentRole() === 'admin' ? '保存设置' : '保存凭据','check','primary'),
    company:button('connections-save','保存公司设置','check','primary'),
    overview:button('admin-import','从禅道导入','enter','quiet') + button('admin-refresh','刷新总览','sync','quiet'),
    users:button('admin-users-refresh','刷新','sync','quiet'),
    account:'',
  };
  app.innerHTML = `<div class="shell"><aside>${brand}
    ${role === 'admin' ? `<nav>
      <small>管理视角</small>
      ${nav('overview','tasks')}
      ${nav('profiles','folder')}
      ${nav('users','settings')}
      ${nav('company','link')}
      ${nav('home','home')}
      <small>个人</small>
      ${nav('account','pen')}
    </nav>` : `<nav>
      <small>工作台</small>
      ${nav('home','home')}
      ${nav('tasks','tasks',`<b id="task-count">${active || ''}</b>`)}
      ${nav('profiles','folder')}
      <a class="nav" href="/daily/tasks?from=workspace">${icon('clock')}每日工时</a>
      ${nav('archive','archive')}
      <small>工作空间</small>
      ${nav('defaults','code') + nav('skills','books')}
    </nav>`}
    <div class="bottom">${nav('settings','settings')}
      <div class="theme-picker" role="group" aria-label="主题">${themes.map(([id, name]) =>
        `<button type="button" class="theme-dot ${id}" data-action="theme" ${data(id)} title="${name}主题" aria-label="${name}主题" aria-pressed="${themeNow() === id}"><i></i></button>`).join('')}</div>
      <button type="button" class="text install-app" data-install-app hidden title="安装到桌面 / 手机，像 App 一样使用">${icon('laptop')}</button>
      ${state.user ? `<div class="who ${role}" title="${h(state.user.account)}">
        <i>${icon(roles[role][3])}</i><span><strong>${h(state.user.name)}</strong><small>${roles[role][0]} · ${h(state.user.account)}</small></span>
        <button type="button" class="text logout" data-action="logout" title="退出登录">${icon('switch')}</button>
      </div>` : `<button type="button" class="who ${role}" data-action="nav" ${data('roles')} title="切换角色">
        <i>${icon(roles[role][3])}</i><span><strong>${roles[role][0]}</strong><small>切换角色</small></span>${icon('switch')}
      </button>`}
    </div>
  </aside>
  <main><header class="page-head"><h1>${pages[page]}</h1><div class="actions">${headerActions[page] || ''}</div></header>
  <div id="content" class="${list ? 'split' : 'scroll'}"></div></main></div>`;
}
function resetFilters() {
  query = filter = scope = project = '';
  rowLimit=80;
}
async function navigate(next, key='', creating=false) {
  clearTimeout(searchTimer);
  generation++;
  // Login mode: roles are bound to the account; the role picker is disabled.
  if (state.user && (next === 'roles' || !next)) {
    next = state.role === 'admin' ? 'overview' : 'tasks';
  }
  if (page !== next) resetFilters();
  page = next;
  task = null;
  markDirty(false);
  shell();
  if (!currentRole() || page === 'roles') return;
  if (creating) return;
  if (page === 'home') {
    $('#content').innerHTML = `<div class="page">${skeletonCards}</div>`;
    await loadBoard().then(showHome).catch(error => {
      console.error(error);
      if (page === 'home') $('#content').innerHTML = blank('看板读取失败', error.message, button('retry','重新读取','sync'));
    });
    return;
  }
  if (isList()) {
    $('#content').innerHTML = `<section class="list">${listControls()}<div id="rows">${skeleton(6)}</div></section><section id="detail">${skeleton(5)}</section>`;
    return showList(key);
  }
  if (page === 'company') return showCompany();
  if (page === 'users') return showUsers();
  if (page === 'overview') {
    $('#content').innerHTML = `<div class="page">${skeletonCards}</div>`;
    await loadOverview().then(showOverview).catch(error => {
      if (page === 'overview') $('#content').innerHTML = blank('总览读取失败', error.message, button('admin-refresh','重新读取','sync'));
    });
    return;
  }
  if (page === 'defaults') return showDefaults();
  if (page === 'profiles') return showProfiles();
  if (page === 'settings') return showSettings();
  if (page === 'account') return showAccount();
  if (page === 'skills') {
    $('#content').innerHTML = `<div class="page">${skeletonCards}</div>`;
    await readLibrary();
    if (page === 'skills') showSkills();
  }
}
function stageTag(stage) {
  return `<span class="tag ${stage}">${stages[stage]}</span>`;
}
function greeting() {
  const hour = new Date().getHours();
  return hour < 6 ? '夜深了' : hour < 12 ? '上午好' : hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好';
}
function dateLabel(day) {
  const d = new Date(day + 'T00:00:00');
  return `${d.getMonth() + 1}月${d.getDate()}日 周${'日一二三四五六'[d.getDay()]}`;
}
function shiftDay(day, offset) {
  const d = new Date(day + 'T00:00:00');
  d.setDate(d.getDate() + offset);
  return d.toISOString().slice(0, 10);
}
/* 近 7 天工时柱状图：全部为零时给出空态，而不是画一条看不见的线 */
function weekBars(hours, days) {
  const values = days.map(d => hours[d] || 0);
  if (!values.some(Boolean)) {
    return `<div class="chart-empty"><strong>本周还没有工时记录</strong><span>填写每日工时后，这里会显示每天投入的小时数。</span>
      <a class="nav" href="/daily/tasks?from=workspace">${icon('clock')}去填写工时</a></div>`;
  }
  const width = 620, height = 196, top = 24, bottom = 28, left = 34, right = 8;
  const peak = Math.max(...values), max = Math.max(Math.ceil(peak / 2) * 2, 4);
  const plotH = height - top - bottom, slot = (width - left - right) / days.length, barW = Math.min(36, slot * 0.5);
  const y = value => top + plotH - value / max * plotH;
  const grid = [0, max / 2, max].map(t =>
    `<line class="grid" x1="${left}" x2="${width - right}" y1="${y(t)}" y2="${y(t)}"/><text class="tick" x="${left - 8}" y="${y(t) + 4}" text-anchor="end">${t}h</text>`).join('');
  const bars = days.map((day, i) => {
    const value = values[i], x = left + i * slot + (slot - barW) / 2, weekday = new Date(day + 'T00:00:00').getDay();
    const today = day === state.today;
    return `<g class="bar${weekday === 0 || weekday === 6 ? ' weekend' : ''}${today ? ' today' : ''}">
      <rect x="${x.toFixed(1)}" y="${(y(value) - 2).toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(top + plotH - y(value) + 2, 4).toFixed(1)}" rx="5" fill="url(#bar-fill)"/>
      ${value ? `<text class="value" x="${(x + barW / 2).toFixed(1)}" y="${(y(value) - 8).toFixed(1)}" text-anchor="middle">${value}</text>` : ''}
      <text class="tick" x="${(x + barW / 2).toFixed(1)}" y="${height - 8}" text-anchor="middle">${today ? '今天' : '周' + '日一二三四五六'[weekday]}</text></g>`;
  }).join('');
  return `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="近 7 天工时柱状图">
    <defs><linearGradient id="bar-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--accent)"/><stop offset="1" stop-color="var(--accent-2)"/></linearGradient></defs>
    ${grid}${bars}</svg>`;
}
const stageColors = {product:'var(--role-product)', ui:'var(--role-ui)', dev:'var(--role-dev)', qa:'var(--role-qa)', release:'#e0993a', done:'#6c7bd9'};
function stageDonut(rows) {
  const counts = {};
  for (const row of rows) counts[row.stage] = (counts[row.stage] || 0) + 1;
  const total = rows.length, radius = 46, circle = 2 * Math.PI * radius;
  let offset = 0;
  const arcs = Object.keys(stages).map(stage => {
    const share = total ? (counts[stage] || 0) / total : 0;
    const arc = share ? `<circle r="${radius}" cx="64" cy="64" fill="none" stroke="${stageColors[stage]}" stroke-width="12" stroke-linecap="butt"
      stroke-dasharray="${Math.max(share * circle - 2, 0.5).toFixed(2)} ${(circle - share * circle + 2).toFixed(2)}" stroke-dashoffset="${(-offset * circle).toFixed(2)}" transform="rotate(-90 64 64)"/>` : '';
    offset += share;
    return arc;
  }).join('');
  return `<div class="donut-wrap"><svg class="donut" viewBox="0 0 128 128" role="img" aria-label="任务阶段分布">
      <circle r="${radius}" cx="64" cy="64" fill="none" stroke="var(--line)" stroke-width="12"/>${arcs}
      <text class="donut-total" x="64" y="63" text-anchor="middle">${total}</text><text class="donut-label" x="64" y="80" text-anchor="middle">项任务</text></svg>
    <ul class="legend">${Object.keys(stages).map(stage => `<li><i style="background:${stageColors[stage]}"></i><span>${stages[stage]}</span>
      <b>${counts[stage] || 0}</b><small>${total ? Math.round((counts[stage] || 0) / total * 100) : 0}%</small></li>`).join('')}</ul></div>`;
}
function todoList(rows) {
  const mine = rows.filter(row => isMine(row.stage) && !['done','closed','cancel'].includes(row.status)).slice(0, 6);
  if (!mine.length) return '<p class="empty-line">当前阶段没有待你处理的任务。</p>';
  return `<ul class="todo-list">${mine.map(row => `<li><button type="button" class="todo-row" data-action="nav" data-id="tasks" data-key="${h(row.key)}">
    ${stageTag(row.stage)}<span class="clip">${h(row.name)}</span><small>${h(statusNames[row.status] || '未开始')}</small></button></li>`).join('')}</ul>`;
}
function flowDone(history) {
  const done = new Set(history.filter(item => item.time.slice(0, 10) === state.today).map(item => item.step));
  if (draftState.generated) done.add('ai');
  if (draftState.reviewed) done.add('review');
  return done;
}
function stepper(done) {
  const now = flowSteps.find(([id]) => !done.has(id));
  return `<ol class="stepper">${flowSteps.map(([id, name, desc], i) => `
    <li class="${done.has(id) ? 'done' : now && now[0] === id ? 'now' : ''}"><i>${done.has(id) ? icon('check') : i + 1}</i>
      <div><strong>${name}</strong><small>${desc}</small></div></li>`).join('')}</ol>`;
}
function flowTimeline(history) {
  const names = {sync:'同步禅道', ai:'生成草稿', review:'人工审核', publish:'飞书发布'};
  if (!history.length) return '<p class="empty-line">今天还没有流程记录。同步禅道或生成草稿后，这里会显示动态。</p>';
  return `<ul class="timeline">${history.map(item => `<li class="step-${['sync','ai','review','publish'].includes(item.step) ? item.step : 'sync'}">
    <strong>${names[item.step] || '流程'}</strong><small>${h(item.time.slice(5, 16).replace('T', ' '))}</small><div>${h(item.text)}</div></li>`).join('')}</ul>`;
}
function showHome() {
  const rows = board.tasks.rows, hours = board.tasks.hours;
  const days = Array.from({length: 7}, (_, i) => shiftDay(state.today, i - 6));
  const sum = list => Math.round(list.reduce((total, d) => total + (hours[d] || 0), 0) * 10) / 10;
  const weekHours = sum(days), lastWeek = sum(days.map(d => shiftDay(d, -7))), todayHours = hours[state.today] || 0;
  const trend = !lastWeek ? (weekHours ? '上周无记录' : '') : Math.abs(weekHours - lastWeek) < 0.05 ? '与上周持平'
    : `较上周${weekHours > lastWeek ? '+' : '-'}${Math.round(Math.abs(weekHours - lastWeek) / lastWeek * 100)}%`;
  const counts = board.counts || {}, history = board.history;
  const month = state.today.slice(0, 7);
  const metrics = [
    ['tasks','进行中任务', counts.active ?? rows.length, `${rows.filter(r => isMine(r.stage)).length} 项在${roles[currentRole()][0]}阶段`, 'tasks'],
    ['hours','本周工时', weekHours ? weekHours + 'h' : '0h', `今天 ${todayHours}h · ${trend}`, 'clock'],
    ['wait','待发布任务', rows.filter(r => r.stage === 'release').length, `${counts.review || 0} 项待审核`, 'box'],
    ['done','已发布任务', counts.released ?? 0, `本月发布 ${history.filter(h => h.step === 'publish' && h.time.startsWith(month)).length} 次`, 'check'],
  ];
  const done = flowDone(history), canPublish = board.webhook;
  $('#content').innerHTML = `<div class="page home-page">
    <section class="hero"><div><p class="eyebrow">${dateLabel(state.today)} · ${roles[currentRole()][0]}视角</p>
      <h2>${greeting()}，今天有 ${rows.filter(r => isMine(r.stage)).length} 项任务等你推进</h2>
      <p>${canPublish ? '飞书已连接，审核通过的内容可以直接发布到群。' : '尚未配置飞书，发布前请先在连接设置里填写机器人地址。'}</p></div>
      <div class="actions">${button('draft','生成今日草稿','ai','primary')}${button('nav','我的任务','tasks','quiet',data('tasks'))}</div></section>
    <section class="metrics-grid">${metrics.map(([cls, label, value, note, symbol]) => `<div class="metric ${cls}">
      <span class="chip-icon">${icon(symbol)}</span><div><small>${label}</small><strong>${h(String(value))}</strong><p>${h(note)}</p></div></div>`).join('')}</section>
    <div class="home-grid">
      <section class="tile"><div class="between"><h3>工时趋势 · 近 7 天</h3><small>合计 ${weekHours} 小时</small></div>${weekBars(hours, days)}</section>
      <section class="tile"><div class="between"><h3>阶段分布</h3><small>${rows.length} 项任务</small></div>${stageDonut(rows)}</section>
    </div>
    <section class="tile"><div class="between"><h3>智能流程</h3><span class="flow-state ${canPublish ? 'enabled' : ''}">${canPublish ? '飞书已连接' : '飞书未配置'}</span></div>
      ${stepper(done)}
      <div class="flow-workbench">
        <div class="stack small-gap">
          <label>日报草稿（审核后发布）
            <textarea id="publish-lines" rows="7" maxlength="8000" placeholder="点击「生成今日草稿」，系统会按今天的工时和任务进展整理出草稿；也可以直接手动输入，每行一条。">${h(draftState.text)}</textarea></label>
          <label class="review-box"><input type="checkbox" id="review-check">我已逐行审核以上内容，确认可以发布到飞书</label>
          <div class="inline">
            <button type="button" id="publish-btn" class="primary" data-action="publish-feishu" disabled>发布到飞书</button>
            ${button('draft','重新生成草稿','ai','quiet')}
            ${canPublish ? '' : button('nav','配置飞书 Webhook','settings','',data('settings'))}
          </div>
          <p class="hint">草稿由本机数据整理生成，不经过外部模型；发布记录保留在本机。</p>
        </div>
        <div><h3>今日动态</h3>${flowTimeline(history.filter(item => item.time.slice(0, 10) === state.today).slice(0, 8))}</div>
      </div></section>
    <section class="tile"><div class="between"><h3>待我处理</h3>${button('nav','查看全部','tasks','text',data('tasks'))}</div>${todoList(rows)}</section>
  </div>`;
}
function filtered() {
  const needle = query.toLowerCase().trim();
  return state.tasks.filter(t => t.archived === (page === 'archive') &&
    (!scope || (scope === 'mine' ? isMine(t.stage) : t.week === state.week)) &&
    (!filter || t.stage === filter) && (!project || t.project === project) &&
    [t.name, t.project, t.release, t.week ? '#' + t.id : '本机'].join(' ').toLowerCase().includes(needle));
}
function listControls() {
  const projects = [...new Set(state.tasks.filter(t=>t.project && t.archived === (page === 'archive')).map(t=>t.project))];
  if (!projects.includes(project)) project = '';
  return `<div class="filters">${search('搜索任务、项目或编号')}
    <div class="inline">
      <select aria-label="按阶段筛选" id="filter">${options({'':'全部阶段', ...stages}, filter)}</select>
      <select aria-label="按项目筛选" id="project">${options({'':'全部项目', ...Object.fromEntries(projects.map(p=>[p,p]))}, project)}</select>
    </div>
    <div class="scopes">${[['','全部'], ['mine','待我处理'], ['week','本周禅道']].map(([id,label]) =>
      button('scope',label,'',id === scope ? 'current':'',data(id))).join('')}</div></div>`;
}
function refreshList() {
  if (!$('#rows')) return;
  const rows = filtered();
  const badge = $('#task-count');
  if (badge) badge.textContent = state.tasks.filter(t => !t.archived).length || '';
  const node = $('#rows');
  const position = node.scrollTop;
  const shown = rows.slice(0,rowLimit);
  node.innerHTML = shown.map(t => `<button class="row ${t.key === task?.key ? 'selected' : ''}" type="button" data-action="detail" ${data(t.key)}>
    <div class="meta"><span>${t.week ? '#' + h(t.id) : '本机任务'}</span>${stageTag(t.stage)}</div>
    <strong>${h(t.name)}</strong>
    <div class="meta"><span class="clip">${h(t.project || '未分配项目')}</span>${t.deadline && !t.deadline.startsWith('0000') ? `<span>${h(t.deadline.slice(5))} 截止</span>`:''}</div>
    </button>`).join('') || '<div class="nothing">没有符合条件的任务</div>';
  if (rows.length > shown.length) node.insertAdjacentHTML('beforeend',button('more',`继续加载（剩余 ${rows.length-shown.length} 项）`,'','text'));
  node.scrollTop = position;
}
function applyFilters() {
  clearTimeout(searchTimer);
  rowLimit=80;
  refreshList();
  searchTimer=setTimeout(async ()=>{
    if (!$('#rows') || dirty || busy || modal.open || (task && !task.key)) return;
    const rows=filtered();
    if (rows.slice(0,rowLimit).some(row=>row.key===task?.key)) return;
    if (!rows.length) {
      generation++;
      task=null;
      $('#detail').innerHTML=blank('没有匹配的任务','请调整左侧的搜索条件。',button('reset','清空筛选'));
    } else {
      try { await openTask(rows[0].key); }
      catch (error) { notice(error.message,true); }
    }
  },180);
}
function blank(title, sub, buttons='', role=currentRole()) {
  return `<div class="blank ${role}">${art(role)}<h2>${h(title)}</h2><p>${h(sub)}</p><div class="actions">${buttons}</div></div>`;
}
function welcome() {
  if (page === 'archive') return blank('还没有归档任务','归档只收起本机任务，随时可以恢复。', button('nav','返回我的任务','back','',data('tasks')));
  const ready = state.connections.zentao_ready;
  return blank(ready ? '同步本周的禅道任务' : '从一项任务开始',
    ready ? '读取指派给你的任务和工时，保留已补充的本机资料。' : '连接禅道，获取指派给你的任务。也可以先建一项本机任务。',
    button(ready?'sync':'nav',ready?'同步禅道':'连接禅道',ready?'sync':'link','primary',ready?'':data('settings')) + button('new','新建本机任务','plus'));
}
async function showList(key) {
  const any = state.tasks.some(t => t.archived === (page === 'archive'));
  if (!any) {
    $('#content').innerHTML = welcome();
    return;
  }
  $('#content').innerHTML = `<section class="list">${listControls()}<div id="rows"></div></section><section id="detail"></section>`;
  refreshList();
  const first = filtered().find(t => t.key === key) || filtered()[0];
  if (first) await openTask(first.key);
  else $('#detail').innerHTML = blank('没有匹配的任务','请调整左侧的搜索条件。',button('reset','清空筛选'));
}
async function openTask(key,profile_id='',story_id='') {
  const version = ++generation;
  markDirty(false);
  task = null;
  tab = '';
  if (!$('#detail')) $('#content').innerHTML = `<section id="detail" class="full">${skeleton(5)}</section>`;
  else $('#detail').innerHTML = skeleton(5);
  const result = key ? await post('detail',{key}) : {task:{
    key:'', name:'', stage:currentRole(), profile_id, story_id, inherit_skills:true, skills:state.defaults.skills || {}, resources:[], routes:[], attachments:[], cases:[], history:[],
  }};
  if (version !== generation) return;
  task = result.task;
  refreshList();
  renderTask();
  if (!key) $('[name=name]').focus();
  if (key) $('.row.selected')?.scrollIntoView({block:'nearest'});
}

function pipeline(stage) {
  const keys = Object.keys(stages);
  const owners = {product:'产品', ui:'UI', dev:'研发', qa:'测试', release:'测试', done:'已完成'};
  return `<div class="pipeline">${keys.map((key, i) => `<span class="${key === stage ? 'now' : i < keys.indexOf(stage) ? 'past' : ''}">
    <i>${i < keys.indexOf(stage) ? icon('check') : i+1}</i><b>${stages[key]}</b>${key === stage ? '<em>当前</em>' : `<small>${owners[key]}</small>`}</span>`).join('')}</div>`;
}
function resourceRow(label='', value='') {
  return `<div class="resource inline"><input class="res-name" aria-label="资料名称" placeholder="资料名称" list="labels" maxlength="60" value="${h(label)}">
    <textarea class="res-value" rows="1" maxlength="3000" aria-label="资料内容" placeholder="粘贴链接或资料说明">${h(value)}</textarea>
    <span class="open-link">${external(value,'打开')}</span>${mini('remove-row','移除资料','close')}</div>`;
}
function resources(t) {
  const base = [...t.resources];
  for (const label of ['需求文档', 'Figma', '接口文档']) {
    if (!base.some(r=>r.label === label) && base.length < 24) base.push({label});
  }
  return `<section class="stack small-gap">
    <div class="between"><h3>关联资料</h3>${button('resource','添加资料','plus','text')}</div>
    <datalist id="labels">${['需求文档','Figma','接口文档','飞书文档','原型','知识库'].map(text=>`<option>${text}</option>`).join('')}</datalist>
    <div class="stack small-gap" id="resources">${base.map(r => resourceRow(r.label, r.value)).join('')}</div></section>
    <section class="stack small-gap"><div class="between"><h3>本机附件</h3>
      <input hidden id="files" type="file" multiple>${button('upload','添加附件','file','text')}</div>
      ${t.attachments.map(file=>`<div class="inline file"><a download href="${workURL}attachment?${h(new URLSearchParams({key:t.key,id:file.id}))}">${h(file.name)}</a>
        <small>${Math.ceil(file.size / 1024)} KB</small>${mini('remove-file','移除附件','trash',data(file.id))}</div>`).join('') ||
       '<p>单个文件最大 50 MB。添加前会保存任务，AI 说明中会列出附件路径。</p>'}
    </section>`;
}
function requirement(t) {
  const links=(t.upstream_links || []).map((url,i)=>external(url,
    /^(https?:\/\/)([\w-]+\.)*figma\.com\//i.test(url)?'Figma 设计稿':`禅道资料 ${i+1}`));
  return `${t.week ? `<div class="source"><div class="between"><strong>禅道原文</strong><span>${h([statusNames[t.status] || t.status,t.assignee].filter(Boolean).join(' · '))}</span></div>
    ${t.story ? `<h3>${h(t.story)}</h3>` : ''}<div class="original">
    <p>${h(t.description || t.story_spec || '暂无描述')}</p>
    ${t.story_spec && t.description && t.story_spec !== t.description ? `<p>${h(t.story_spec)}</p>` : ''}
    ${t.story_verify ? `<h3>禅道验收条件</h3><p>${h(t.story_verify)}</p>` : ''}</div>
    ${links.length?`<div class="checks">${links.join('')}</div>`:''}</div>` : ''}
    ${area('requirement', '需求说明', t.overrides?.requirement ?? (t.story_id?'':t.requirement),'目标和使用场景',3,24000)}
    ${area('acceptance','验收条件',t.overrides?.acceptance ?? (t.story_id?'':t.acceptance),t.story_verify?'已包含禅道验收条件，可在此补充':'操作和预期结果',2)}
    <details class="materials" ${t.design || t.resources.length || t.attachments.length || currentRole()==='ui' ? 'open':''}>
    <summary>设计、文档与附件</summary><div class="stack">
    ${area('design','设计说明',t.overrides?.design ?? (t.story_id?'':t.design),'页面布局、交互和设计标注',2)}
    ${resources(t)}</div></details>`;
}
function folderField(name, label, value, placeholder) {
  return `<div class="folder-field">${input(name, label, value, placeholder, 'maxlength="2000"')}
    ${mini('folder','选择目录','folder',data(name))}</div>`;
}
function toolHint(tool) {
  return {cli:'使用本机 Codex CLI 登录。确认后按指定模型运行，研发任务允许修改项目文件。',
    codex:'在 Codex 新对话里核对任务并发送，模型需在工具中选择。',
    cursor:'打开 Cursor 项目后粘贴任务说明，模型需在工具中选择。',
    copy:'生成可复制的任务说明，由你选择使用的工具。'}[tool];
}
function skillChecks(t) {
  const ids = t.skills[currentRole()] || [];
  if (!library || library.role !== currentRole()) {
    return '<p>正在读取当前角色的 Skills。</p>';
  }
  if (library.error) return `<p class="warning">${h(library.error)}</p>`;
  const missing = ids.filter(id=>!library.skills.some(s=>s.id === id));
  return `${library.skills.map(s=>`<label class="tick" title="${h(s.description)}">
    <input type="checkbox" name="selected" value="${h(s.id)}" ${ids.includes(s.id) ? 'checked' : ''}>
    <span>${h(s.name)}</span></label>`).join('') || '<p>前往 Skills 仓库添加当前角色的规范。</p>'}
    ${missing.length ? '<p class="warning">部分规范已被移除，保存后将取消关联。</p>' : ''}`;
}
const skeleton = rows => `<div class="skeleton" aria-hidden="true">${Array.from({length:rows}, (_,i) =>
  `<div class="bone ${i===0?'title':i%3===1?'w40':'w70'}"></div>`).join('')}</div>`;
const skeletonCards = `<div class="skeleton" aria-hidden="true">${'<div class="card"></div>'.repeat(6)}</div>`;
async function readLibrary() {
  const role = currentRole();
  try {
    const result = await post('skills');
    if (role === currentRole()) library = result;
  } catch (error) {
    if (role === currentRole()) library = {role, skills:[], deleted:[], error:error.message};
  }
}
function caseRow(c={}) {
  return `<div class="case"><div class="inline"><textarea rows="2" maxlength="1500" class="case-title" aria-label="用例" placeholder="操作步骤和预期结果">${h(c.title)}</textarea>
    <select class="case-status" aria-label="执行状态">${options({pending:'待执行',pass:'通过',fail:'失败'},c.status)}</select>
    ${mini('remove-case','移除用例','close')}</div>
    <textarea rows="1" maxlength="2000" aria-label="实际结果" class="actual" placeholder="记录实际结果或复现步骤">${h(c.actual)}</textarea></div>`;
}
function verification(t) {
  const proof = t.inspection;
  return `<div id="report">${runReport(t)}</div>
    <section class="stack small-gap"><div class="between"><h3>Git 变更检查</h3>${button('inspect','检查变更','branch','text')}</div>
    ${proof ? `<div class="source"><div class="between"><strong>${h(proof.branch || '分离 HEAD')} · ${h(proof.head.slice(0,8))}</strong>
    <small>${h(proof.time.slice(0,16).replace('T',' '))}</small></div>
    <pre>${h([proof.status, proof.stat].filter(Boolean).join('\n') || '未发现代码变更')}</pre>
    <p class="${proof.issue ? 'warning':''}">${h(proof.issue || '未发现空白符问题，请另行核对功能和用例。')}</p></div>` :
    '<p>检查本地分支、文件改动和空白符问题，提测时会重新检查已绑定的仓库。</p>'}</section>
    ${area('evidence','开发与自测记录',t.evidence,'改动范围、运行命令、实际结果和未验证风险',4,10000)}
    ${input('environment','测试环境',t.environment,'环境名称、版本或地址，请勿填写密码','maxlength="1000"')}
    <div class="stack small-gap"><div class="between"><h3>验收用例</h3><div class="actions">
    ${button('from-acceptance','按验收条件拆分','','text') + button('case','添加用例','plus','text')}</div></div>
    <div id="cases" class="stack small-gap">${t.cases.map(caseRow).join('')}</div></div>
    ${area('feedback','测试反馈',t.feedback,'问题描述、影响范围与复现方式',2,6000)}`;
}
function timeline(t) {
  return `<div class="between"><p>阶段记录保存在本机。跨电脑协作时，可复制交接单给下一位同事。</p>
    ${t.key && !t.archived ? button('handoff','生成交接单','copy') : ''}</div>
    ${t.history.map(event=>`<div class="event"><div class="between"><strong>${h(roles[event.role]?.[0] || event.role)}</strong>
      <small>${h(event.time.slice(0,19).replace('T',' '))}</small></div><p>${h(event.text)}</p></div>`).join('') ||
      '<p>暂时没有流转记录。</p>'}`;
}
function footerActions(t) {
  if (t.archived) return button('restore','恢复任务','back','primary');
  let result = !t.key ? button('cancel-new','取消','','quiet') : '';
  result += button('save',t.key?'保存':'创建任务','',t.key?'':'primary');
  if (!t.key) return result;
  if (t.stage !== 'product') result += button('back','退回','','quiet');
  if (isMine(t.stage)) result += button('advance', {product:'交给 UI',ui:'交给研发',dev:'提交测试',qa:'验收通过',release:'记录发布'}[t.stage],'','primary');
  else if (t.stage !== 'done') result += button('switch-stage',`切换至${roles[t.stage]?.[0] || '测试'}`,'switch','quiet');
  return result;
}
function renderTask(keepPosition=false) {
  const t = task;
  const tabs = {requirement:'需求与设计', setup:currentRole()==='dev'?'任务设置':'AI 与规范',
    verify:currentRole()==='qa'?'测试验收':'自测与验收', history:'流转记录'};
  if (!tab) tab = currentRole() === 'qa' && t.key ? 'verify' : 'requirement';
  const detail = $('#detail');
  const top = keepPosition ? $('.form-scroll', detail)?.scrollTop : 0;
  const role = currentRole();
  const buttons = t.archived ? '' : button('preview',roles[role][2],'ai','ai-button');
  detail.innerHTML = `<div class="detail-head">
    ${pipeline(t.stage)}
    <div class="between title">
      <div><div class="byline">${t.week ? (external(t.url,'禅道 #' + t.id) || '禅道 #'+h(t.id)) : '本机任务'}<span>·</span>${h(t.project || '未分配项目')} ${h(t.release)}</div>
      <h2>${h(t.name || '新建任务')}${t.profile_id ? button('goto-project','查看项目','folder','text',data(t.profile_id)):''}</h2></div>
      <div class="actions">${buttons}${t.key && !t.archived ? mini('archive','归档任务','archive'):''}</div></div>
    <div class="tabs">${Object.entries(tabs).map(([key,name])=>button('tab',name,'',tab===key?'current':'',data(key))).join('')}</div>
    </div>
    <form id="task-form" class="form-scroll">
      <fieldset ${t.archived?'disabled':''}>
        <div data-panel="requirement" class="stack" ${tab!=='requirement'?'hidden':''}>
        ${taskIdentity(t)}
        ${requirement(t)}</div>
        <div data-panel="setup" class="stack" ${tab!=='setup'?'hidden':''}>${setup(t)}</div>
        <div data-panel="verify" class="stack" ${tab!=='verify'?'hidden':''}>${verification(t)}</div>
      </fieldset>
      <div data-panel="history" class="stack" ${tab!=='history'?'hidden':''}>${timeline(t)}</div>
    </form>
    <footer><small id="save-state">${t.archived?'已归档，仅供查看':t.key?'已保存在本机':'尚未创建'}</small>
      <div class="actions">${footerActions(t)}</div></footer>`;
  updateContext();
  $('.form-scroll').scrollTop = top || 0;
  if (!library || library.role !== role) {
    readLibrary().then(()=>{
      if (task === t && $('#checks')) $('#checks').innerHTML = skillChecks(t);
    });
  }
}
function switchTab(id) {
  tab = id;
  $$('.tabs button').forEach(b=>b.classList.toggle('current', b.dataset.id === id));
  $$('[data-panel]').forEach(div=>div.hidden = div.dataset.panel !== id);
  $('.form-scroll').scrollTop = 0;
}
function taskData() {
  const form = $('#task-form');
  const values = formData(form);
  const selected = !library || library.error ? task.skills[currentRole()] || [] : new FormData(form).getAll('selected');
  const resources = $$('.resource', form).map(row=>({label:$('.res-name',row).value,value:$('.res-value',row).value}));
  const cases = $$('.case',form).map(row=>({title:$('.case-title',row).value,status:$('.case-status',row).value,actual:$('.actual',row).value}));
  const inheritedSkills=task.inherit_skills && !$('#checks').dataset.changed;
  return {...values,...ref(),project:task.profile_id?'':task.project || '', inherit_skills:!!inheritedSkills, selected,resources,cases};
}
function acceptTask(result, keepPosition=true) {
  const first = !task.key;
  task = {...result.task, weeks:state.tasks.find(t=>t.key===result.task.key)?.weeks};
  markDirty(false);
  state.tasks = [task, ...state.tasks.filter(t => t.key !== task.key)];
  if (first) resetFilters();
  if (!$('#rows')) {
    $('#content').innerHTML = `<section class="list">${listControls()}<div id="rows"></div></section><section id="detail"></section>`;
  } else $('.filters').outerHTML = listControls();
  refreshList();
  renderTask(keepPosition);
  if (result.warning) notice(result.warning,true);
}
async function saveIfNeeded(force=false) {
  if (task.key && !dirty && !force) return;
  if (!task.week && !$('[name=name]').value.trim()) {
    switchTab('requirement');
    $('#identity').hidden=false;
    $('[name=name]').focus();
    throw new Error('请填写任务名称。');
  }
  const result = await post('save',taskData());
  acceptTask(result);
  if (force && !result.warning) notice('任务已保存。');
}
async function mutate(action, extra={}) {
  const result = await post(action,{...ref(), ...extra});
  acceptTask(result);
  return result;
}
function transition(back) {
  const keys = Object.keys(stages);
  const i = keys.indexOf(task.stage);
  const target = keys[i+1];
  const choices = Object.fromEntries(keys.slice(0,i).reverse().map(key => [key, stages[key]]));
  const text = task.stage === 'release' ? '填写实际发布版本或记录' : '写明交接内容或审核结论';
  pop(back ? '退回任务' : `${stages[task.stage]} → ${stages[target]}`,
    `<strong>${h(task.name)}</strong>${back ? select('target','退回阶段',choices,keys[i-1]) : ''}
    ${area('note',back?'退回原因':'审核记录', '', back?'填写待补充或修正的内容':text, 3,1500)}
    <p>${back?'退回后用例会重置为待执行。':''}只更新本机阶段，不修改禅道状态或执行发布。</p>`,
    button('close','取消')+button('transition',back?'确认退回':'确认通过','check','primary',data(back?'':target)),'transition');
}

function showSkills() {
  const role = currentRole();
  $('#content').innerHTML = `<div class="page">
    <div class="between"><div><h2>${roles[role][0]}规范</h2>
    <p class="${library.error?'warning':''}">${h(library.error || (library.shared?'共享目录':'个人目录') + ' · ' + library.directory)}</p></div>
    ${button('refresh-skills','刷新','sync','quiet')}</div>
    <div class="between">${search('搜索名称、用途或正文')}
      <div class="scopes">${button('skill-scope','使用中','',scope?'':'current')+button('skill-scope',`已移除 ${library.deleted.length}`,'',scope?'current':'',data('removed'))}</div></div>
    <div id="cards" class="cards"></div></div>`;
  cards();
}
function cards() {
  const items = scope ? library.deleted : library.skills;
  const rows = items.filter(item=>[item.name,item.description,item.content].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
  $('#cards').innerHTML = rows.map(item => {
    const actions = scope ? button('skill-restore','恢复','back','',data(item.id)) :
      button('skill','编辑','pen','',data(item.id))+mini('skill-delete','移除','trash',data(item.id));
    return `<article class="tile ${currentRole()}"><div class="between"><i>${icon('notes')}</i>
      <small>${item.builtin?'内置模板':'团队规范'}</small></div>
      <h3>${h(item.name)}</h3><p>${h(item.description)}</p><pre>${h(item.content.slice(0,220))}</pre>
      <div class="actions">${actions}</div></article>`;
  }).join('') || (query || scope ? '<p>没有匹配的记录。</p>' :
    blank('暂无规范','可以添加一份团队共同维护的 Skill。',button('skill','新建 Skill','plus','primary')));
}
function showCompany() {
  const c = state.connections;
  const service = (key, title, field, label, known) => `<section class="settings stack">
    <div class="between"><h2>${title}</h2>${button('test','测试连接','link','',data(key))}</div>
    <div class="grid">${input(key+'_url',key==='zentao'?'站点地址（全员固定）':'站点根地址（全员固定）',c[key+'_url'],'https://…')}
      ${input(key+'_account','登录账号',c[key+'_account'],'填写账号','autocomplete="off"')}</div>
    ${key==='zentao' ? '<p class="hint">可粘贴「我的地盘」的 /my 地址，保存时会自动去掉页面路径。</p>' : ''}
    ${input(field,label,'',known?'已配置，留空保留凭据':'保存在本机系统凭据库','type="password" autocomplete="new-password"')}
    ${c[key+'_stored'] ? `<label class="tick"><input name="clear_${key}" type="checkbox">移除已保存的系统凭据</label>`:''}
    </section>`;
  $('#content').innerHTML = `<form id="settings" class="page settings-page">
    <section class="settings stack"><h2>公司固定连接</h2>
      <p>这里维护全公司共用的站点地址与账号。普通角色在「连接设置」里只能查看地址、更新自己的凭据，改不了地址。</p></section>
    ${service('zentao','禅道','zentao_password','登录密码',c.has_password)}
    ${service('gitlab','GitLab','gitlab_token','只读 API Token',c.has_token)}
    <section class="settings stack"><h2>代码与提交身份（全员默认）</h2>
    ${folderField('git_root','代码根目录',c.git_root,'多个仓库所在的父目录，可选')}
    <div class="grid">${input('git_name','提交者姓名',c.git_name,'默认使用仓库配置')+input('git_email','提交者邮箱',c.git_email,'默认使用仓库配置')}</div></section>
    <section class="settings stack"><h2>飞书发布</h2>
    ${input('feishu_webhook','飞书自定义机器人 Webhook','','https://open.feishu.cn/open-apis/bot/v2/hook/…','autocomplete="off"')}
    <p class="hint">在飞书群「设置 → 群机器人 → 添加自定义机器人」获取。仅保存在本机，发布前仍需人工确认。</p></section>
    <div class="between"><small>本机数据 · ${h(state.directory)}</small>${button('connections-save','保存公司设置','check','primary')}</div></form>`;
}
function showOverview() {
  if (!overview) return;
  const today = overview.today;
  const projects = overview.projects, tasks = overview.tasks, flow = overview.flow || [];
  const stageOrder = Object.keys(stages);
  const flowDots = counts => stageOrder.map(stage =>
    `<span class="ov-dot ${stage}" title="${stages[stage]} ${counts[stage] || 0}">${counts[stage] || 0}</span>`).join('');
  const laneCell = (lane, stage) => {
    const cards = lane[stage] || [];
    if (!cards.length) return `<td class="lane-cell" data-stage="${stage}"></td>`;
    return `<td class="lane-cell" data-stage="${stage}">${cards.map(card => `
      <button type="button" class="lane-card ${stage}" data-action="flow-open" ${data(card.key)}
        title="${h(card.name)} · ${stages[stage]}${card.deadline ? ' · 截止 ' + card.deadline : ''}">
        <span class="lane-name">${h(card.name)}</span>
        <small>${card.deadline ? '截 ' + h(card.deadline.slice(5)) : card.age !== null && card.age !== undefined ? h(card.age) + ' 天未动' : ''}</small>
      </button>`).join('')}</td>`;
  };
  const swimlane = row => `<div class="swim-row">
      <div class="swim-head"><strong>${h(row.name)}</strong>
        <small>${row.overdue ? '<b class="ov-flag">已逾期</b>' : row.end ? '至 ' + h(row.end) : '周期未定'}</small>
        ${row.stuck ? `<span class="stuck-tag" title="卡点：${h(row.stuck.name)}（${stages[row.stuck.stage] || row.stuck.stage}${row.stuck.age !== null && row.stuck.age !== undefined && row.stuck.age !== undefined ? ' · ' + row.stuck.age + ' 天' : ''}${row.stuck.deadline ? ' · 截止 ' + h(row.stuck.deadline) : ''}）">卡点 ${h(row.stuck.name)}</span>` : ''}
      </div>
      <div class="swim-lanes">${stageOrder.map(stage => `
        <div class="swim-cell" data-stage="${stage}">
          ${(row.lanes[stage] || []).map(card => `
            <button type="button" class="lane-card ${stage} ${row.stuck && row.stuck.key === card.key ? 'stuck' : ''}" data-action="flow-open" ${data(card.key)}
              title="${h(card.name)} · ${stages[stage]}${card.deadline ? ' · 截止 ' + card.deadline : ''}">
              <span class="lane-name">${h(card.name)}</span>
              <small>${card.deadline && card.deadline < today ? '<b class="late">已过期</b>' : card.deadline ? '截 ' + h(card.deadline.slice(5)) : card.age !== null && card.age !== undefined ? h(card.age) + ' 天未动' : ''}</small>
            </button>`).join('') || '<span class="lane-empty">·</span>'}
        </div>`).join('')}</div>
    </div>`;
  $('#content').innerHTML = `<div class="page project-page">
    <section class="settings stack small-gap"><div class="between"><h2>项目周期总览</h2>
      <small>${h(today)} · ${projects.length} 个项目</small></div>
      ${projects.length ? `<div class="ov-table" role="table">${projects.map(p => `
        <div class="ov-row ${p.overdue ? 'overdue' : ''}" role="row">
          <div class="ov-name"><strong>${h(p.name)}</strong><small>${h(p.release || '未设版本')}${p.zentao_id ? ` · 禅道 #${h(p.zentao_id)}` : ''}</small></div>
          <div class="ov-period"><small>${h(p.start || '未定')} → ${h(p.end || '未定')}</small>
            ${p.overdue ? '<span class="tag qa">已逾期</span>' : p.end ? `<small>${p.deadline !== null && p.deadline !== undefined && p.end >= today ? '剩 ' + p.deadline + ' 天' : ''}</small>` : ''}
          </div>
          <div class="ov-progress"><div class="stage-track"><i style="width:${p.progress}%;background:var(--accent)"></i></div>
            <small>${p.progress}%</small></div>
          <div class="ov-stages">${flowDots(p.stages)}</div>
          <div class="ov-meta"><small>${p.done}/${p.tasks} 完成 · 累计 ${p.hours}h${p.budget ? `<br>${Math.round(p.hours / p.budget * 100)}% 预算（${p.budget}h）` : ''}</small></div>
          <span class="ov-actions"><button type="button" class="text" data-action="admin-assign" ${data(p.id)} ${p.zentao_id ? '' : 'disabled title="仅禅道导入的项目可分配"'}>分配任务</button>
          <button type="button" class="text" data-action="admin-schedule" ${data(p.id)} data-revision="${h(p.revision || '')}">调整周期</button></span>
        </div>`).join('')}</div>`
      : '<p class="empty-line">还没有项目。可从禅道导入，或在「项目」页手动建立。</p>'}</section>
    ${flow.length ? `<section class="settings stack small-gap"><div class="between"><h2>流程泳道 · 谁卡住了</h2>
      <small>任务 3 天未动或截止日已过即标记卡点</small></div>
      <div class="swim-heads">${stageOrder.map(stage => `<span class="swim-col-name" data-stage="${stage}">${stages[stage]}</span>`).join('')}</div>
      ${flow.map(swimlane).join('')}</section>` : ''}
    <section class="settings stack small-gap"><div class="between"><h2>任务流转 · 近期更新</h2><small>${tasks.length} 项</small></div>
      ${tasks.length ? tasks.slice(0, 24).map(t => `<div class="between project-line">
        <div><strong>${h(t.name)}</strong><small>${h(t.project || '未关联项目')} · ${h(t.updated?.slice(0,10) || '')}</small></div>
        ${stageTag(t.stage)}</div>`).join('') : '<p>暂无任务。</p>'}</section></div>`;
}
async function showUsers() {
  const container = $('#content');
  container.innerHTML = `<div class="page">${skeletonCards}</div>`;
  let result;
  try {
    const response = await fetch('/api/auth/users', {
      method:'POST', headers:{'Content-Type':'application/json', 'X-Notebook-Token':state.token},
      body: JSON.stringify({action:'list'}),
    });
    result = await response.json();
    if (!response.ok) throw new Error(result.error || '读取失败。');
  } catch (error) {
    container.innerHTML = blank('用户列表读取失败', error.message, button('admin-users-refresh','重试','sync'));
    return;
  }
  const roleNames = {product:'产品', ui:'设计', dev:'研发', qa:'测试', admin:'管理员'};
  const rows = result.users || [];
  container.innerHTML = `<div class="page">
    <section class="settings stack small-gap"><div class="between"><h2>用户管理</h2><small>${rows.length} 个账号</small></div>
      <p class="hint">同事可自行注册执行角色账号；管理员只能由现有管理员在这里提升。停用后该账号立即无法登录。</p>
      ${rows.length ? `<div class="ov-table">${rows.map(u => `
        <div class="ov-row ${u.disabled ? 'overdue' : ''}">
          <div class="ov-name"><strong>${h(u.name)}</strong><small>@${h(u.account)}</small></div>
          <div class="ov-period"><span class="tag ${u.role === 'admin' ? 'qa' : u.role}">${roleNames[u.role] || u.role}</span>
            ${u.disabled ? '<span class="tag qa">已停用</span>' : ''}</div>
          <div class="ov-meta"><small>注册于 ${h((u.created || '').slice(0,10))}</small></div>
          <span class="ov-actions">
            ${u.id === state.user?.id ? '<small>当前账号</small>' : `
              <select data-user-role ${data(u.id)} aria-label="调整角色">${Object.entries(roleNames).map(([id,name]) =>
                `<option value="${id}" ${id === u.role ? 'selected' : ''}>${name}</option>`).join('')}</select>
              <button type="button" class="text" data-action="admin-user-reset" ${data(u.id)} title="重置该账号的密码">重置密码</button>
              <button type="button" class="text" data-action="admin-user-toggle" ${data(u.id)}>${u.disabled ? '启用' : '停用'}</button>`}
          </span>
        </div>`).join('')}</div>` : '<p class="empty-line">还没有其他账号。</p>'}
    </section></div>`;
  $$('[data-user-role]').forEach(select => select.addEventListener('change', async () => {
    try {
      const response = await fetch('/api/auth/users', {
        method:'POST', headers:{'Content-Type':'application/json', 'X-Notebook-Token':state.token},
        body: JSON.stringify({action:'role', id:select.dataset.id, role:select.value}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '更新失败。');
      notice(`已调整为${roleNames[select.value]}。`);
      showUsers();
    } catch (error) { notice(error.message, true); }
  }));
}
function importProject() {
  const c = overview.connections || {};
  pop('从禅道导入项目',
    (!c.zentao_url ? '<p class="hint">尚未配置禅道地址。请先到「公司设置」填写站点与账号。</p>' : '') +
    input('project','禅道项目编号','','在禅道项目页地址里取数字，例如 project-view-7.html 中的 7','inputmode="numeric" maxlength="9"') +
    '<p class="hint">将读取项目名称与起止时间写入总览；任务清单稍后用于流程分配。不会改动禅道数据。</p>',
    button('close','取消') + button('admin-import-save','导入项目','enter','primary'),'profile',true);
  $('#dialog-body input[name=project]')?.focus();
}
function assignTask(id) {
  const row = (overview.flow || []).find(item => item.id === id);
  const project = overview.projects.find(item => item.id === id);
  if (!row || !project) return;
  const pending = (row.upstream || []).filter(t => !t.assigned);
  const stages = {product:'产品', ui:'设计', dev:'研发', qa:'测试'};
  const list = pending.length ? pending.map(t => `
      <label class="tick assign-row"><input type="radio" name="task_id" value="${h(t.id)}" ${t === pending[0] ? 'checked' : ''}>
        <span class="assign-main"><strong>${h(t.name)}</strong>
        <small>#${h(t.id)} · ${h(t.assignee || '未指派')} · ${h(statusNames[t.status] || t.status || '未知状态')}${t.estimate ? ' · 预估 ' + h(t.estimate) + 'h' : ''}${t.deadline && t.deadline !== '0000-00-00' ? ' · 截止 ' + h(t.deadline) : ''}</small></span></label>`).join('')
    : '<p class="empty-line">上游任务都已分配。重新导入项目可同步最新清单。</p>';
  pop(`分配禅道任务 · ${project.name}`,
    (pending.length ? select('stage','承接角色',stages,'dev') : '') +
    `<div class="assign-list">${list}</div>
    <p class="hint">分配会在对应角色的本机工作台创建任务卡，禅道上的指派人保持不变；对方接手后可正常流转。</p>`,
    pending.length ? button('close','取消') + button('admin-assign-save','分配','enter','primary',data(id)) : button('close','知道了'),'profile',true);
}
function editSchedule(id) {
  const p = overview.projects.find(item => item.id === id);
  if (!p) return;
  const used = p.hours ? Math.min(Math.round(p.hours / (p.budget || Infinity) * 100), 999) : 0;
  pop('调整项目周期', input('project_name','项目',p.name,'','disabled') +
    `<div class="grid">${input('start','开始日期',p.start,'','type="date"')+input('end','结束日期（含）',p.end,'','type="date"')}</div>
    ${input('budget','预算总工时（人时）',p.budget ?? '','例如 320；填写后总览会显示投入占比','inputmode="decimal"')}
    ${p.budget ? `<div class="stage-track"><i style="width:${used}%;background:${used > 100 ? 'var(--danger)' : 'var(--accent)'}"></i></div><p class="hint">已投入 ${p.hours}h / 预算 ${p.budget}h（${used}%）</p>` : ''}
    <p class="hint">周期与预算只用于本工作台的总览与预警，不会改动禅道。</p>`,
    button('close','取消') + button('admin-schedule-save','保存周期','check','primary',data(id)),'profile',true);
}
function showSettings() {
  const c = state.connections;
  const service = (key, title, field, label, known) => `<section class="settings stack">
    <div class="between"><h2>${title}</h2>${button('test','测试已保存的连接','link','',data(key))}</div>
    <div class="grid">${input(key+'_url',key==='zentao'?'站点地址':'站点根地址（可带端口）',c[key+'_url'],'https://…')}
      ${input(key+'_account','登录账号',c[key+'_account'],'填写账号','autocomplete="off"')}</div>
    ${key==='zentao' ? '<p class="hint">可粘贴「我的地盘」的 /my 地址，保存时会自动去掉页面路径。</p>' : ''}
    ${input(field,label,'',known?'已配置，留空保留凭据':'保存在本机系统凭据库','type="password" autocomplete="new-password"')}
    ${c[key+'_stored'] ? `<label class="tick"><input name="clear_${key}" type="checkbox">移除已保存的系统凭据</label>`:''}
    </section>`;
  $('#content').innerHTML = `<form id="settings" class="page settings-page">
    <p>先保存，再测试连接。密码和 Token 存放在系统凭据库，已有环境变量和外部配置仍然可用。</p>
    ${service('zentao','禅道','zentao_password','登录密码',c.has_password)}
    ${service('gitlab','GitLab','gitlab_token','只读 API Token',c.has_token)}
    <section class="settings stack"><h2>飞书发布</h2>
    ${input('feishu_webhook','飞书自定义机器人 Webhook','','https://open.feishu.cn/open-apis/bot/v2/hook/…','autocomplete="off"')}
    <p class="hint">在飞书群「设置 → 群机器人 → 添加自定义机器人」获取。仅保存在本机，发布前仍需人工确认。</p></section>
    <section class="settings stack"><h2>本机 Git</h2>
    ${folderField('git_root','代码根目录',c.git_root,'多个仓库所在的父目录，可选')}
    <div class="grid">${input('git_name','提交者姓名',c.git_name,'默认使用仓库配置')+input('git_email','提交者邮箱',c.git_email,'默认使用仓库配置')}</div></section>
    <div class="between"><small>本机数据 · ${h(state.directory)}</small>${button('connections-save','保存设置','check','primary')}</div></form>
  ${passwordSection()}`;
}
// Password change card, shared by the personal settings page and the admin "account" page.
function passwordSection() {
  if (!state.user) return '';
  return `<section class="settings stack pw-change"><h2>修改密码</h2>
    <p class="hint">修改后其他设备上的登录会自动退出，当前设备保持登录。</p>
    <form id="pw-form" class="stack">
      ${passwordInput('old', '原密码', '当前使用的密码', 'required autocomplete="current-password"')}
      <div class="grid">${passwordInput('new', '新密码', '至少 8 位', 'required minlength="8" maxlength="128" autocomplete="new-password"')}
      ${passwordInput('again', '确认新密码', '再输入一次', 'required minlength="8" maxlength="128" autocomplete="new-password"')}</div>
      <div class="between"><small id="pw-strength" aria-live="polite"></small>${button('pw-save','更新密码','check','primary')}</div>
    </form></section>`;
}
function showAccount() {
  $('#content').innerHTML = `<div class="page settings-page">
    <section class="settings stack"><h2>账号信息</h2>
      <div class="grid"><label>账号<input value="${h(state.user.account)}" disabled></label>
      <label>角色<input value="${state.role === 'admin' ? '管理员' : (roles[state.role] || [state.role])[0]}" disabled></label></div>
      <p class="hint">账号与角色由管理员维护。如需调整，请联系公司管理员。</p></section>
    ${passwordSection()}</div>`;
}
function editSkill(id) {
  const s = library.skills.find(s=>s.id===id) || {};
  pop(id?'编辑 Skill':'新建 Skill',
    input('name','名称',s.name,'规范名称','maxlength="80"') +
    input('description','用途',s.description,'说明适用场景','maxlength="512"') +
    area('content','规范正文 · Markdown',s.content,'写明执行步骤、约束和验证方式',12,50000) +
    `<p>${library.shared?'保存将直接更新共享目录中的文档，请先核对。':'此文档将保存到个人 Skills 目录。'}</p>`,
    button('close','取消') + button('skill-save','保存 Skill','check','primary',data(id || '')),'skill',true);
}
async function changeSkill(action,id) {
  const item = (action === 'skill-restore'?library.deleted:library.skills).find(s=>s.id===id);
  if (action === 'skill-delete' && !confirm(`从${library.shared?'共享':'个人'}目录移除「${item.name}」？使用它的任务需重新选择规范，可在已移除列表恢复。`)) return;
  const body = modal.open ? formData($('#dialog-body')) : {};
  library = await post(action,{id, version:item?.version, ...body});
  if (modal.open) closeModal(true);
  scope = query = '';
  showSkills();
  notice(action==='skills-directory'?'已切换目录，原有文件保持不变。':'Skills 仓库已更新。');
}
async function branches(form) {
  const base=inherited(form.elements.profile_id && projectById(form.elements.profile_id.value));
  const repo=form.elements.repo?.value || '';
  const params=new URLSearchParams({repo,local_path:form.elements.local_path.value || (repo?'':base.local_path || '')});
  if (!params.get('repo') && !params.get('local_path')) throw new Error('请先选择本地代码目录或工时关联仓库。');
  const result = await request('/api/work-tasks/repos?' + params);
  $('#branches',form).innerHTML = result.versions.map(v=>`<option value="${h(v)}"></option>`).join('');
  if (!form.elements.branch.value) form.elements.branch.value = result.current;
  if (!form.elements.gitlab.value) form.elements.gitlab.value = result.project_url;
  form.elements.branch.focus();
  if (modal.open) modalDirty = true;
  else markDirty();
}
function syncDialog() {
  const ready = state.connections.zentao_ready;
  pop('导入任务',ready ? area('links','禅道任务 ID 或详情链接','','每行一条，最多 20 条',6,6000) +
    '<p>任务将加入本周清单，并与每日工时共用开发资料。</p>' :
    '<p>先在连接设置中保存禅道地址、账号和凭据。也可以接收同事从 AI Work 复制的交接单。</p>',
    button('receive','接收交接单','notes') + (ready ? button('sync-links','导入禅道任务','enter','primary') :
      button('connect','连接禅道','link','primary')),'import');
}
function handoff() {
  // Explicit allowlist. Never serialize the task, machine settings or attachments.
  const data = {
    format:'ai-work/1', name:task.name, project:task.project, zentao:task.url || '',
    requirement:task.requirement || task.story_spec || task.description || '',
    acceptance:task.acceptance || task.story_verify || '', design:task.design,
    evidence:task.evidence, feedback:task.feedback, resources:[...task.resources],
  };
  for (const link of task.upstream_links || []) {
    if (!data.resources.some(r=>r.value===link)) {
      data.resources.push({label:/^https?:\/\/(www\.)?figma\.com\//i.test(link)?'Figma':'禅道资料',value:link});
    }
  }
  pop('核对交接单',
    `<p>只复制下方内容。请检查正文和链接中是否有敏感信息。本机附件需单独交接，代码目录、凭据设置和执行工具不会自动带出。</p>
    <textarea id="prompt" readonly rows="15" aria-label="交接单">${h(JSON.stringify(data,null,2))}</textarea>
    <p>接收方在「我的任务 → 导入任务 → 接收交接单」粘贴。双方已导入同一禅道任务时可以合并资料。</p>`,
    button('close','关闭')+button('copy','复制交接单','copy','primary'),'handoff',true);
}
async function receiveHandoff() {
  const raw=$('#dialog-body').elements.packet.value;
  let packet;
  try { packet=JSON.parse(raw); } catch { throw new Error('请粘贴完整的 AI Work 交接单。'); }
  const fields=['name','project','zentao','requirement','acceptance','design','evidence','feedback'];
  if (packet?.format!=='ai-work/1' || fields.some(k=>typeof packet[k]!=='string') || !packet.name.trim() ||
      !Array.isArray(packet.resources) || packet.resources.some(r=>typeof r?.label!=='string' || typeof r.value!=='string')) {
    throw new Error('交接单格式无效，请重新复制。');
  }
  const match=/\/task-view-([1-9]\d*)\.html$/.exec(packet.zentao);
  const found=match && state.tasks.find(t=>t.key==='zt-'+match[1] && !t.archived);
  let existing=null;
  if (found) {
    const result=await post('detail',{key:found.key});
    if (result.task.url===packet.zentao) existing=result.task;
  }
  const merged={};
  for (const key of ['requirement','acceptance','design','evidence','feedback']) {
    const original=existing?.[key] || '';
    let addition=packet[key].trim();
    if (existing && ((key==='requirement' && [existing.story_spec, existing.description].includes(addition))
      || (key==='acceptance' && existing.story_verify===addition))) addition='';
    merged[key]=original.includes(addition) ? original : [original,addition].filter(Boolean).join('\n\n');
  }
  const resources=[...(existing?.resources || [])];
  for (const {label,value} of packet.resources) {
    if (value && !existing?.upstream_links?.includes(value) && !resources.some(r=>r.label===label && r.value===value)) {
      resources.push({label,value});
    }
  }
  if (!existing && packet.zentao && /^https?:\/\//.test(packet.zentao)) resources.push({label:'原禅道任务',value:packet.zentao});
  if (resources.length>24) throw new Error('合并后超过 24 条资料，请精简交接单再试。');
  const destination=existing ? `追加到禅道 #${existing.id}「${existing.name}」` : `创建${roles[currentRole()][0]}角色的本机草稿`;
  if (!confirm(`接收「${packet.name}」并${destination}？核对后需手动保存。`)) return;
  closeModal(true);
  resetFilters();
  if (existing) {
    task=existing;
    tab='requirement';
    $('.filters').outerHTML=listControls();
    refreshList();
  } else {
    await openTask('');
    Object.assign(task,{name:packet.name,project:packet.project});
  }
  Object.assign(task,merged,{resources,overrides:{...task.overrides,...merged}});
  renderTask();
  markDirty();
  notice('交接资料已带入，请核对需求、设计和链接后保存。');
}
async function synchronize(links) {
  if (syncing) return;
  const explicit = links !== undefined;
  const id = task?.key;
  const version = generation;
  syncing = true;
  function progress() {
    $$('[data-action=sync]').forEach(b=>{
      b.disabled=syncing;
      b.innerHTML=icon('sync')+(syncing?'同步中…':'同步禅道');
    });
  }
  progress();
  try {
    const result = await post('sync',{links});
    if (explicit && modal.open) {
      if (!result.keys.length && result.warnings.length) throw new Error(result.warnings.join('\n'));
      closeModal(true);
    }
    const next = await load();
    state.tasks = next.tasks;
    state.week = next.week;
    if (page==='tasks' && version===generation && !dirty && !modal.open && !busy && (!task || (task.key && task.key===id))) {
      if (explicit) resetFilters();
      await showList(explicit ? result.keys[0] : id);
    } else if (isList()) {
      refreshList();
    } else if (page==='home' && version===generation && !busy) {
      await loadBoard();
      showHome();
    }
    notice([result.message,...result.warnings].join('\n'),!!result.warnings.length);
  } finally {
    syncing=false;
    progress();
  }
}
async function showPreview(only=false) {
  await saveIfNeeded();
  if (!only && currentRole()==='dev' && task.stage==='dev' && task.tool!=='copy' && askForDevelopment()) return;
  preview = await post('preview',ref());
  const dev = currentRole() === 'dev';
  const canLaunch = !only && task.tool!=='copy' && (!dev || task.stage==='dev');
  const message = dev && task.stage!=='dev' ? '当前阶段仅可预览和复制，进入研发阶段后可启动开发。' : toolHint(task.tool);
  const action = {cli:'确认运行',cursor:'复制并打开 Cursor',codex:'打开 Codex'};
  pop(dev?'本地 AI 开发 · 核对任务说明':'核对 AI 任务说明',
    `<div class="between"><strong>${h(tools[task.tool])} · ${h(task.model || '默认模型')}</strong>${stageTag(task.stage)}</div>
      <p>${h(message)} 请检查资料和所用工具的数据范围。</p>
      <textarea id="prompt" rows="16" aria-label="AI 任务说明" readonly>${h(preview.prompt)}</textarea>`,
    button('copy','复制全文','copy')+(canLaunch ? button('launch',action[task.tool],'ai','primary') : ''),'preview',true);
}
async function copyPrompt() {
  const text = $('#prompt');
  try { await navigator.clipboard.writeText(text.value); }
  catch {
    text.focus();
    text.select();
    if (!document.execCommand('copy')) throw new Error('已选中任务说明，请手动复制。');
  }
}
function runReport(t) {
  const run = state.runs.find(r=>r.task===t.key);
  if (!run) return '';
  const stateText = {running:'运行中',finished:'已完成',error:'运行失败',stopped:'已停止'};
  return `<section class="source stack small-gap"><div class="between"><strong>Codex CLI · ${roles[run.role][0]} · ${stateText[run.state]}</strong>
    ${run.state==='running' ? button('stop','停止运行','','',data(run.id)) : ''}</div>
    ${run.result ? `<pre>${h(run.result)}</pre>` : ''}
    ${run.state==='finished' ? button('use-result','将结果填入'+({dev:'自测记录',qa:'待执行用例',product:'需求说明',ui:'设计说明'})[run.role],'enter','text') : ''}
    <small>结果仅保留至本次退出或再次运行。请审核后保存。</small></section>`;
}
function scheduleRuns() {
  clearTimeout(pollTimer);
  if (!state.runs.some(r=>r.state==='running')) return;
  pollTimer = setTimeout(async ()=>{
    try { await updateRuns(); }
    catch (error) { notice(error.message,true); scheduleRuns(); }
  }, 2200);
}
async function updateRuns() {
  const result = await post('runs');
  state.runs=result.runs;
  if (task && $('#report')) $('#report').innerHTML=runReport(task);
  scheduleRuns();
}
function appendCases(lines) {
  const existing = new Set($$('.case-title').map(row=>row.value.trim()));
  const rows = [...new Set(lines.map(line=>line.trim()).filter(line=>line && !existing.has(line)))];
  if (!rows.length) throw new Error('没有可添加的新用例。');
  if ($$('.case').length + rows.length > 80 || rows.some(line=>line.length>1500)) throw new Error('最多 80 条用例，每条 1500 字，请拆分后添加。');
  $('#cases').insertAdjacentHTML('beforeend',rows.map(title=>caseRow({title})).join(''));
  markDirty();
  $('.case:last-child .case-title').focus();
}
function useResult() {
  const job = state.runs.find(r=>r.task===task.key && r.state==='finished');
  if (!job) return;
  if (job.role==='qa') return appendCases(job.result.split('\n'));
  const name = {product:'requirement',ui:'design',dev:'evidence'}[job.role];
  const field = $('#task-form').elements[name];
  const value = [field.value,job.result].filter(Boolean).join('\n\n');
  if (value.length > field.maxLength) throw new Error('内容超出字段长度，请从报告中复制必要部分。');
  field.value=value;
  switchTab(name==='evidence'?'verify':'requirement');
  field.focus();
  markDirty();
}

async function chooseRole(role) {
  await post('role',{role});
  library = null;
  const key = task?.key;
  state = await load();
  if (state.runs.length) await updateRuns();
  await navigate(role === 'admin' ? 'overview' : 'tasks', key);
}
async function taskAction(action,id,b) {
  switch (action) {
    case 'new': if (leave()) await openTask(''); break;
    case 'cancel-new': if (leave()) await navigate('tasks'); break;
    case 'detail': if ((!task || id!==task.key || dirty) && leave()) await openTask(id); break;
    case 'tab': switchTab(id); break;
    case 'goto-project':
      if (leave()) { await navigate('profiles'); showProject(id); }
      break;
    case 'reset-skills':
      task.inherit_skills=true;
      delete $('#checks').dataset.changed;
      $('#checks').innerHTML=skillChecks({skills:state.defaults.skills || {}});
      markDirty();
      break;
    case 'save': await saveIfNeeded(true); break;
    case 'preview-only': closeModal(true); await showPreview(true); break;
    case 'complete-context': {
      const changes=formData($('#dialog-body'));
      if (Object.values(changes).some(v=>!v.trim())) throw new Error('请补齐信息，或选择仅查看说明。');
      const result=await post('save',{...taskData(),...changes});
      closeModal(true);
      acceptTask(result);
      await showPreview();
      break;
    }
    case 'resource':
      if ($$('.resource').length >= 24) throw new Error('每项任务最多 24 条资料。');
      $('#resources').insertAdjacentHTML('beforeend',resourceRow());
      $('.resource:last-child .res-name').focus();
      markDirty();
      break;
    case 'remove-row':
      b.closest('.resource').remove();
      markDirty();
      break;
    case 'upload': $('#files').click(); break;
    case 'remove-file': {
      const file = task.attachments.find(f=>f.id===id);
      if (!confirm(`从本任务${task.week?'的所有周记录':''}移除「${file.name}」？文件将保留在本机清理备份中。`)) return;
      await saveIfNeeded();
      await mutate('attachment-remove',{id});
      break;
    }
    case 'repos': {
      const result = await request('/api/work-tasks/repos');
      if (!result.repos.length) throw new Error(result.warnings.join('\n'));
      $('#repos').innerHTML=result.repos.map(r=>`<option value="${h(r)}"></option>`).join('');
      $('[name=repo]').focus();
      break;
    }
    case 'inspect':
      await saveIfNeeded();
      await mutate('inspect');
      notice(task.inspection.issue?'发现空白符问题，请核对。':'已读取 Git 变更。',!!task.inspection.issue);
      break;
    case 'from-acceptance': appendCases([task.story_verify || '',...$('[name=acceptance]').value.split('\n')]); break;
    case 'case':
      if ($$('.case').length>=80) throw new Error('最多 80 条用例。');
      $('#cases').insertAdjacentHTML('beforeend',caseRow());
      $('.case:last-child .case-title').focus();
      markDirty();
      break;
    case 'remove-case': {
      const row = b.closest('.case');
      if (($('.case-title',row).value || $('.actual',row).value) && !confirm('移除这条验收用例及执行结果？保存任务后生效。')) return;
      row.remove();
      markDirty();
      break;
    }
    case 'archive':
    case 'restore':
      if (!leave() || (action==='archive' && !confirm(`归档「${task.name}」？可随时恢复，禅道与每日工时记录保持不变。`))) return;
      await post(action,ref());
      state=await load();
      await navigate(action==='restore'?'tasks':page,action==='restore'?task.key:'');
      break;
    case 'switch-stage':
      if (leave()) await chooseRole(task.stage==='release'?'qa':task.stage);
      break;
    case 'advance':
    case 'back':
      await saveIfNeeded();
      transition(action==='back');
      break;
    case 'transition': {
      const body = formData($('#dialog-body'));
      await mutate('transition',{...body,target:id || body.target});
      closeModal(true);
      switchTab('history');
      notice('已记录本机流转。');
      break;
    }
    case 'preview': await showPreview(); break;
    case 'copy':
      await copyPrompt();
      b.innerHTML=icon('check')+'已复制';
      break;
    case 'launch': {
      if (task.tool==='cursor') await copyPrompt();
      const result = await mutate('launch',{seal:preview.seal});
      closeModal(true);
      notice(result.message);
      if (task.tool==='cli') {
        switchTab('verify');
        await updateRuns();
      }
      break;
    }
    case 'stop':
      if (confirm('停止这次运行？已经生成的本地改动会保留。')) await post('stop',{id});
      await updateRuns();
      break;
    case 'use-result': useResult(); break;
    case 'draft': {
      const result = await post('pipeline-draft');
      draftState = { generated:true, reviewed:false, text:result.lines.join('\n') };
      board.history = result.history;
      showHome();
      notice(`已生成 ${result.lines.length} 行草稿，请逐行审核后再发布。`);
      break;
    }
    case 'admin-schedule': editSchedule(id); break;
    case 'admin-import': importProject(); break;
    case 'admin-assign': assignTask(id); break;
    case 'admin-assign-save': {
      const values = formData($('#dialog-body'));
      const target = overview.projects.find(item => item.id === id);
      const result = await post('admin-assign-task', {...values, profile_id: id, revision: target?.revision});
      closeModal(true);
      await loadOverview();
      showOverview();
      notice(`已分配「${result.name}」给${ {product:'产品', ui:'设计', dev:'研发', qa:'测试'}[result.stage] || result.stage }，对方工作台将出现该任务。`);
      break;
    }
    case 'flow-open':
      if (leave()) await openTask(id);
      break;
    case 'admin-import-save': {
      const values = formData($('#dialog-body'));
      const result = await post('admin-import-project', values);
      closeModal(true);
      await loadOverview();
      showOverview();
      notice(result.message || '项目已导入。');
      break;
    }
    case 'admin-schedule-save': {
      const values = formData($('#dialog-body'));
      const target = overview.projects.find(item => item.id === id);
      await post('admin-schedule', {id, ...values, revision: target?.revision});
      closeModal(true);
      await loadOverview();
      showOverview();
      notice('项目周期已更新。');
      break;
    }
    case 'admin-refresh': {
      await loadOverview();
      showOverview();
      notice('总览已刷新。');
      break;
    }
    case 'publish-feishu': {
      const lines = $('#publish-lines').value.split('\n').map(l => l.trim()).filter(Boolean);
      if (!lines.length) throw new Error('请填写要发布的内容。');
      if (!draftState.reviewed) throw new Error('请先勾选审核确认，再发布到飞书。');
      const title = `${roles[currentRole()][0]}工作日报 · ${state.today.slice(5)}`;
      notice((await post('pipeline-publish', {confirmed: true, title, lines})).message);
      await loadBoard();
      showHome();
      break;
    }
  }
}

async function dispatch(b) {
  const {action,id,role}=b.dataset;
  if (role) {
    selectedRole=role;
    $$('[data-role]').forEach(item=>item.setAttribute('aria-pressed',String(item===b)));
    $('[data-action=choose-role]').disabled=false;
    return;
  }
  switch (action) {
    case 'choose-role': await chooseRole(selectedRole); break;
    case 'cancel-role': await navigate('tasks'); break;
    case 'nav': if (leave()) await navigate(id, b.dataset.key || ''); break;
    case 'theme': applyTheme(id); break;
    case 'retry': await initialize(); break;
    case 'show-login': showLogin('login'); break;
    case 'show-signup': showLogin('signup'); break;
    case 'admin-users-refresh': showUsers(); break;
    case 'admin-user-toggle': {
      try {
        const response = await fetch('/api/auth/users', {
          method:'POST', headers:{'Content-Type':'application/json', 'X-Notebook-Token':state.token},
          body: JSON.stringify({action:b.textContent.includes('启用') ? 'enable' : 'disable', id}),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || '操作失败。');
        notice(data.user?.disabled ? '该账号已停用，立即生效。' : '该账号已启用。');
        showUsers();
      } catch (error) { notice(error.message, true); }
      break;
    }
    case 'admin-user-reset': {
      const row = b.closest('.ov-row');
      const who = row ? `${row.querySelector('.ov-name strong')?.textContent || ''}（${row.querySelector('.ov-name small')?.textContent || ''}）` : '该账号';
      pop('重置密码',
        `<p class="hint">为 <strong>${h(who)}</strong> 设置新密码。重置后该账号所有已登录设备会立即退出。</p>
         ${passwordInput('password', '新密码', '至少 8 位', 'required minlength="8" maxlength="128" autocomplete="new-password"')}
         ${passwordInput('again', '确认新密码', '再输入一次', 'required minlength="8" maxlength="128" autocomplete="new-password"')}`,
        button('close','取消') + button('admin-user-reset-save','确认重置','check','primary',data(id)), 'reset');
      break;
    }
    case 'admin-user-reset-save': {
      const values = Object.fromEntries(new FormData($('#dialog-body')).entries());
      if (values.password !== values.again) throw new Error('两次输入的密码不一致。');
      const response = await fetch('/api/auth/users', {
        method:'POST', headers:{'Content-Type':'application/json', 'X-Notebook-Token':state.token},
        body: JSON.stringify({action:'reset', id, password: values.password}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '重置失败。');
      closeModal(true);
      notice('密码已重置，对方需要使用新密码重新登录。');
      break;
    }
    case 'logout':
      await fetch('/api/auth/logout', {method:'POST', headers:{'X-Notebook-Token':state.token}}).catch(() => {});
      location.href = '/workspace';
      break;
    case 'close': closeModal(); break;
    case 'scope':
      scope=id;
      $$('.scopes button').forEach(item=>item.classList.toggle('current',item===b));
      applyFilters();
      break;
    case 'more':
      rowLimit+=80;
      refreshList();
      break;
    case 'reset': resetFilters(); await showList(); break;
    case 'import':
      if (syncing) throw new Error('禅道正在同步，请等本次同步完成后再导入。');
      if (!leave()) return;
      syncDialog();
      break;
    case 'connect':
      closeModal(true);
      await navigate('settings');
      break;
    case 'handoff':
      await saveIfNeeded();
      handoff();
      break;
    case 'receive':
      if (modalDirty && !confirm('放弃当前输入，改为接收交接单？')) return;
      pop('接收交接单',area('packet','粘贴 AI Work 交接单','','只接收可信同事提供的内容',12,400000)+
        '<p>仅填入需求、设计、验收和相关资料。匹配同一禅道任务时追加内容，否则创建本机草稿。保存前请核对。</p>',
        button('close','取消')+button('receive-preview','带入草稿','enter','primary'),'receive',true);
      break;
    case 'receive-preview': await receiveHandoff(); break;
    case 'folder': {
      const field = b.closest('.folder-field').querySelector('input');
      const result = await request('/api/work-tasks/choose-directory',{start:field.value || (id==='local_path'?state.connections.git_root:'')});
      if (result.path) {
        field.value=result.path;
        field.dispatchEvent(new Event('input',{bubbles:true}));
      }
      break;
    }
    case 'branches': await branches(b.closest('form')); break;
    case 'defaults-save':
    case 'project-list': case 'project-open': case 'project-task': case 'project-detail': case 'project-bind':
    case 'profile': case 'profile-save': case 'profile-delete':
    case 'story': case 'story-save': case 'story-delete': case 'remote-story':
      await projectAction(action,id); break;
    case 'skill-scope': scope=id || ''; showSkills(); break;
    case 'skill': editSkill(id); break;
    case 'refresh-skills': await readLibrary(); showSkills(); break;
    case 'directory':
      pop('Skills 仓库目录',
        folderField('directory','所有角色共用的根目录',library.shared?library.directory:'','留空使用个人目录') +
        '<p>选择已挂载的共享文件夹或本地仓库。按角色维护各自的 SKILL.md，切换目录不会搬移文档。共享目录里的编辑会直接影响使用者。</p>',
        button('close','取消')+button('skills-directory','保存目录','check','primary'),'directory');
      break;
    case 'skill-save':
    case 'skill-delete':
    case 'skill-restore':
    case 'skills-directory': await changeSkill(action,id); break;
    case 'test':
      if (dirty) throw new Error('连接信息已修改，请先保存设置。');
      notice((await post('connections-test',{service:id})).message);
      break;
    case 'connections-save': {
      const body = formData($('#settings'));
      for (const key of ['clear_zentao','clear_gitlab']) body[key]=!!body[key];
      const result = await post('connections-save',body);
      if (typeof body.feishu_webhook === 'string') {
        await post('pipeline-webhook',{webhook:body.feishu_webhook});
      }
      state.connections=result.settings;
      markDirty(false);
      if (page === 'company') showCompany();
      else showSettings();
      notice(result.message);
      break;
    }
    case 'pw-save': {
      const form = $('#pw-form');
      const values = Object.fromEntries(new FormData(form).entries());
      if (values.new !== values.again) throw new Error('两次输入的新密码不一致。');
      if (values.new === values.old) throw new Error('新密码不能与原密码相同。');
      const response = await fetch('/api/auth/password', {
        method:'POST', headers:{'Content-Type':'application/json', 'X-Notebook-Token':state.token},
        body: JSON.stringify({old: values.old, new: values.new}),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || '密码未更新。');
      form.reset();
      form.querySelectorAll('.pw-eye').forEach(eye => { eye.innerHTML = icon('eye'); eye.setAttribute('aria-pressed', 'false'); });
      form.querySelectorAll('input').forEach(field => { field.type = 'password'; });
      notice('密码已更新，其他设备需要重新登录。');
      break;
    }
    default: await taskAction(action,id,b);
  }
}
async function connectFirst() {
  if (leave()) {
    await navigate('settings');
    notice('请先保存禅道地址、账号和登录凭据，再回到「我的任务」同步。');
    $('[name=zentao_url]').focus();
  }
}
async function guarded(fn, b) {
  if (busy) return;
  busy=true;
  const disabled=b?.disabled;
  if (b && !b.dataset.role) b.disabled=true;
  const form = modal.open ? $('#dialog-body') : $('#task-form') || $('#settings') || $('#defaults');
  try {
    if (modal.open) $('.warning',modal).textContent='';
    const result=fn();
    if (form && document.contains(form) && !['copy','launch','tab','edit-title','resource','case','from-acceptance'].includes(b?.dataset.action)) {
      form.inert=true;
    }
    await result;
  } catch(error) {
    notice(error.message,true);
  } finally {
    if (form) form.inert=false;
    if (b) b.disabled=disabled;
    busy=false;
  }
}
async function upload(files) {
  await saveIfNeeded();
  for (const file of files) {
    if (!file.size || file.size > 50*1024*1024) throw new Error('每个附件需为非空文件，最大 50 MB。');
    const params=new URLSearchParams({...ref(),role:currentRole(),name:file.name});
    acceptTask(await request(workURL+'attachment-upload?'+params,file));
  }
  notice(`已添加 ${files.length} 个附件。`);
}
document.addEventListener('click',event=>{
  const b=event.target.closest('[data-action], [data-role]');
  if (!b || b.disabled || busy) return;
  const action=b.dataset.action;
  if (action==='sync' || action==='sync-links') {
    if (!state.connections.zentao_ready) return guarded(connectFirst,b);
    const explicit=action==='sync-links';
    if (explicit) {
      b.disabled=true;
      $('#dialog-body').inert=true;
    }
    synchronize(explicit?$('#dialog-body').elements.links.value:undefined).catch(error=>notice(error.message,true)).finally(()=>{
      if (explicit && b.isConnected) {
        b.disabled=false;
        $('#dialog-body').inert=false;
      }
    });
    return;
  }
  guarded(()=>dispatch(b), b);
});
document.addEventListener('submit',e=>e.preventDefault());
document.addEventListener('input',event=>{
  const el=event.target;
  if (el.id==='search') {
    query=el.value;
    if (isList()) applyFilters();
    else if (page==='profiles') projectList();
    else cards();
    return;
  }
  if (el.id==='filter' || el.id==='project') {
    if (el.id==='filter') filter=el.value;
    else project=el.value;
    applyFilters();
    return;
  }
  if (el.id==='files') return;
  if (el.closest('#dialog-body')) modalDirty=true;
  if (el.closest('#task-form, #settings, #defaults')) markDirty();
  if (el.closest('#checks')) $('#checks').dataset.changed='1';
  if (el.closest('#task-form') && ['tool','profile_id','story_id','stack','local_path','model','repo'].includes(el.name)) updateContext(el.name==='profile_id');
  if (el.name==='tool' && !el.closest('#task-form')) $('#tool-info',el.form).textContent=toolHint(el.value || state.defaults.tool || 'codex');
  if (el.id==='week-filter') projectRows(el.value);
  if (el.classList.contains('res-value')) $('.open-link',el.parentElement).innerHTML=external(el.value.trim(),'打开');
});
document.addEventListener('change',e=>{
  if (e.target.id==='review-check') {
    draftState.reviewed=e.target.checked;
    $('#publish-btn').disabled=!e.target.checked;
    return;
  }
  if (e.target.id==='publish-lines') {
    draftState.reviewed=false;
    $('#review-check').checked=false;
    $('#publish-btn').disabled=true;
    return;
  }
  if (e.target.id==='files' && e.target.files.length) {
    const files=[...e.target.files];
    e.target.value='';
    guarded(()=>upload(files));
  }
});
modal.addEventListener('cancel',e=>{
  e.preventDefault();
  if (!busy) closeModal();
});
window.addEventListener('beforeunload',e=>{
  if (dirty || modalDirty) {
    e.preventDefault();
    e.returnValue='';
  }
});
async function initialize() {
  try {
    const authInfo = await fetch('/api/auth/me').then(r => r.json());
    state = {token: authInfo.token};
    if (authInfo.mode === 'login' && !authInfo.account) {
      return showLogin();
    }
    state=await load();
    const destination=location.hash.slice(1);
    const fallback = state.role === 'admin' ? 'overview' : 'tasks';
    await navigate(Object.hasOwn(pages,destination) || destination==='roles' ? destination:fallback);
    if (state.runs.length) await updateRuns();
  } catch(error) {
    console.error(error.stack || error);
    const offline = !navigator.onLine || /fetch|network|load/i.test(error.message || '');
    app.innerHTML=blank(offline?'当前处于离线状态':'暂时无法打开工作台',
      offline?'无法连接服务器，请检查网络后重试。':error.message,button('retry','重新连接','sync'),'dev');
  }
}
function showLogin(mode='login') {
  const roles = [['product','产品'],['ui','设计'],['dev','研发'],['qa','测试']];
  const signup = mode === 'signup';
  app.innerHTML = `<div class="login-wrap"><form class="login-card" id="login-form">
    <div class="brand login-brand">${art('mark')}AI Work</div>
    <h1>${signup ? '注册账号' : '登录工作台'}</h1>
    <p class="login-sub">${signup ? '选择你的角色，注册后不可更改；管理员账号由公司统一开通。' : '使用公司分配或自己注册的账号登录。'}</p>
    <label>账号<input name="account" autocomplete="username" placeholder="字母或数字，3 至 32 位" maxlength="32" required></label>
    ${signup ? `<label>姓名（可选）<input name="name" placeholder="用于展示" maxlength="40"></label>` : ''}
    ${passwordInput('password', '密码', '至少 8 位', `maxlength="128" required autocomplete="${signup ? 'new-password' : 'current-password'}"`)}
    ${signup ? `<div class="login-roles" role="radiogroup" aria-label="选择角色">${roles.map(([id,name]) =>
      `<label class="login-role"><input type="radio" name="role" value="${id}" ${id === 'dev' ? 'checked' : ''}><span>${name}</span></label>`).join('')}</div>` : ''}
    <button class="primary" type="submit">${signup ? '注册并进入' : '登录'}</button>
    <p class="login-switch">${signup ? '已有账号？' : '还没有账号？'}<button type="button" class="text" data-action="${signup ? 'show-login' : 'show-signup'}">${signup ? '直接登录' : '注册一个'}</button></p>
    <p class="warning" role="alert" id="login-error"></p>
  </form></div>`;
  $('#login-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.target;
    const errorNode = $('#login-error');
    errorNode.textContent = '';
    const values = Object.fromEntries(new FormData(form));
    try {
      const response = await fetch('/api/auth/' + (signup ? 'register' : 'login'), {
        method:'POST', headers:{'Content-Type':'application/json', 'X-Notebook-Token':state.token},
        body: JSON.stringify(values),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || '操作未完成。');
      location.reload();
    } catch (error) {
      errorNode.textContent = error.message;
    }
  });
  $('#login-form [name=account]').focus();
}
// Password show/hide: delegated so it works in the login card, dialogs and the settings form.
document.addEventListener('click', event => {
  const eye = event.target.closest('[data-pw-toggle]');
  if (eye) togglePassword(eye);
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  const eye = event.target.closest?.('[data-pw-toggle]');
  if (eye) { event.preventDefault(); togglePassword(eye); }
});
function togglePassword(eye) {
  const field = document.querySelector(`input[name="${eye.dataset.pwToggle}"]`);
  if (!field) return;
  const show = field.type === 'password';
  field.type = show ? 'text' : 'password';
  eye.innerHTML = icon(show ? 'eyeOff' : 'eye');
  eye.setAttribute('aria-pressed', String(show));
  eye.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
}
initialize();
