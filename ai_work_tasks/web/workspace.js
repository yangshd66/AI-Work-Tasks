'use strict';

/* Shared week/scope rules (also used by the 工时明细 page). */
const {isFinished, shiftDay, mondayOf, label: weekLabel} = TaskScope;

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const h = (text = '') => String(text ?? '').replace(/[&<>"']/g, c =>
  ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]);
const app = $('#app');
const modal = $('#modal');
const roles = {
  product: ['产品', '整理需求文档\n定义页面和验收条件', '整理需求', 'notes'],
  ui: ['UI', '梳理页面交互\n关联 Figma 设计稿', '生成设计提示', 'pen'],
  dev: ['研发', '维护项目与任务\n记录工时和文档', 'AI 开发', 'code'],
  qa: ['测试', '生成测试用例\n执行验收并反馈问题', '生成用例', 'test'],
  admin: ['管理员', '查看项目周期与整体流转\n维护公司连接', '进入管理', 'settings'],
};
const stages = {product:'需求', ui:'设计', dev:'研发', qa:'测试', release:'待发布', done:'已发布'};
const statusNames = {wait:'未开始', doing:'进行中', pause:'已暂停', done:'已完成', closed:'已关闭', cancel:'已取消'};
const tools = {codex:'Codex 桌面端', cli:'Codex CLI', cursor:'Cursor', copy:'仅复制提示词'};
/* AI tool preference: personal config order, first wins. Projects/tasks may still override. */
function toolOrder() {
  const order = state.connections?.tool_order || [];
  return [...order.filter(t => tools[t]), ...Object.keys(tools).filter(t => !order.includes(t))];
}
function defaultTool() { return state.defaults.tool || toolOrder()[0]; }
function toolChoices(base) {
  // Ordered by preference so the first real option after "inherit" is the preferred one.
  const inherit = base ? {'':'沿用 · '+tools[base]} : {};
  return {...inherit, ...Object.fromEntries(toolOrder().map(t=>[t,tools[t]]))};
}
/* Known code roots for dropdowns: personal roots plus their immediate sub-folders (common repo layout). */
function knownPaths() {
  const roots = state.connections?.git_roots || (state.connections?.git_root ? [state.connections.git_root] : []);
  return roots;
}
/* Page titles. ``profiles`` reads differently per product: the workbench says 项目, the admin console says 产品. */
const pages = {home:'工作台', mine:'我的需求', pool:'需求池', designs:'我的设计任务', tests:'我的测试任务', collaboration:'需求协作', tasks:'我的任务', archive:'已归档', bugs:'Bug', sessions:'会话', profiles:'项目', settings:'设置', overview:'工作流', delivery:'交付看板', company:'公司设置', score:'能力评分', competence:'能力视图'};
/* 外观：五套配色（与 workspace.css 的 [data-palette] 对应）× 浅/深/跟随系统。第一项为默认的靛蓝。 */
const palettes = [
  ['indigo', '靛蓝', '冷灰与一点靛蓝'],
  ['terracotta', '赤陶', '中性灰阶与赤陶色'],
  ['nord', '极夜', '极地蓝灰与霜色'],
  ['paper', '宣纸', '暖纸色与古铜'],
  ['catppuccin', '猫爪', 'Latte 与 Mocha，淡紫'],
];
const icons = {
  plus:'M12 5v14M5 12h14', close:'M6 6l12 12M18 6 6 18', check:'m5 12 4 4L19 6',
  arrow:'M4 12h16m-6-6 6 6-6 6', back:'M20 12H4m6-6-6 6 6 6',
  'arrow-up':'M12 20V4m-6 6 6-6 6 6', 'arrow-down':'M12 4v16m-6-6 6 6 6-6',
  chevron:'m9 6 6 6-6 6', switch:'m7 9 5-5 5 5m0 6-5 5-5-5',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  tasks:'M4 5a2 2 0 0 1 2-2h12q2 0 2 2v14q0 2-2 2H6q-2 0-2-2ZM7 9l1.5 1.5L11 7m2 2h4M7 15h10',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
  chart:'M4 20V10m5 10V4m5 16v-7m5 7V8',
  folder:'M3 7V5q0-1 1-1h5l2 3h9q1 0 1 1v10q0 2-2 2H5q-2 0-2-2ZM3 10h18',
  layer:'m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5',
  archive:'M3 4h18v5H3zM5 9v10q0 1 1 1h12q1 0 1-1V9m-9 4h4',
  books:'M4 4h4v16H4zM11 4v16M14 5l4-1 3 15-4 1z',
  settings:'M4 6h10m4 0h2M4 12h3m4 0h9M4 18h8m4 0h4M18 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM11 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM16 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z',
  sync:'M20 10a8 8 0 0 0-14-4L4 9m0-5v5h5m-5 5a8 8 0 0 0 14 4l2-3m-5 0h5v5',
  enter:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  laptop:'M4 5h16v12H4ZM2 20h20', link:'M9 15l6-6m-3-3 2-2a4.24 4.24 0 0 1 6 6l-3 3m-5 5-2 2a4.24 4.24 0 0 1-6-6l3-3',
  ai:'M10 3c1 6 2 8 8 9-6 1-7 3-8 9-1-6-2-8-8-9 6-1 7-3 8-9Zm8 0v5m-2.5-2.5h5M19 16v4m-2-2h4',
  code:'m7 7-5 5 5 5m10-10 5 5-5 5m-3-14-4 18',
  notes:'M5 3h10l4 4v14H5ZM8 11h8m-8 4h5M14 3v5h5',
  pen:'m4 16 12-12q1-1 2 0l2 2q1 1 0 2L8 20l-5 1ZM14 6l4 4',
  test:'M8 5H5v16h14V5h-3M9 3h6v4H9zM8 14l3 3 5-6',
  trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7',
  edit:'M4 20h4l10-10a2.1 2.1 0 0 0-4-4L4 16v4ZM13 7l4 4',
  external:'M14 4h6v6m0-6-9 9M10 5H4v15h15v-6',
  branch:'M6 4v12m12-6v1q0 6-10 7M8 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM21 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  file:'m17 8-8 8a2 2 0 0 1-3-3l9-9a4 4 0 0 1 6 6L11 20a6 6 0 0 1-9-8l9-9',
  copy:'M9 8h11v13H9ZM5 16H3V3h11v2', box:'M3 7l9-5 9 5v10l-9 5-9-5Zm0 0 9 5 9-5m-9 5v10',
  home:'M3 11 12 3l9 8M5 10v10h5v-6h4v6h5V10',
  bug:'M8 7a4 4 0 0 1 8 0M7 10h10M7 14h10M8 18a4 4 0 0 1 8 0M4 8h3m10 0h3M4 12h3m10 0h3M5 16l2.5-1.5M19 16l-2.5-1.5',
  terminal:'m5 8 4 4-4 4m6 0h6', account:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 20a8 8 0 0 1 16 0',
  key:'M15 9a5 5 0 1 0-4.7 5L12 16l2 2h3v-3l-2-2-2-2',
  stop:'M7 7h10v10H7z', filter:'M4 6h16M7 12h10M10 18h4', image:'M4 5h16v14H4zM8 11l3 3 2-2 3 3M9 8h.01',
  more:'M5 12a2 2 0 1 0 4 0 2 2 0 0 0-4 0Zm7 0a2 2 0 1 0 4 0 2 2 0 0 0-4 0Zm7 0a2 2 0 1 0 4 0 2 2 0 0 0-4 0Z',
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
/* One code base, two products: the brand line says which one this is, so the admin console never
   reads like the personal workbench (and vice versa). A function because ``state`` loads later. */
const PRODUCT_NAME = {tasks: 'AI Work Tasks', manage: 'AI Work Manage'};
const brand = () => `<div class="brand">${art('mark')}<span>${PRODUCT_NAME[state?.app] || 'AI Work'}<small>${state?.app === 'manage' ? '管理端' : '工作台'}</small></span></div>`;
function button(action, text, symbol='', style='', attrs='') {
  return `<button type="button" class="${style}" data-action="${action}" ${attrs}>${symbol ? icon(symbol) : ''}${h(text)}</button>`;
}
/* A menu entry inside <sl-dropdown>: carries the same data-action as button(), so the global click
   dispatcher handles it identically. style='danger' turns the row red. */
function menuItem(action, text, symbol='', style='', attrs='') {
  return `<sl-menu-item type="normal" data-action="${action}"${style ? ` data-tone="${style}"` : ''} ${attrs}>${symbol ? icon(symbol) : ''}${h(text)}</sl-menu-item>`;
}
const mini = (action, text, symbol, attrs='') => button(action, '', symbol, 'mini', `data-tip="${h(text)}" aria-label="${h(text)}" ${attrs}`);
const data = (id) => `data-id="${h(id)}"`;
const options = (items, value) => Object.entries(items).map(([id, text]) =>
  `<option value="${h(id)}" ${id === value ? 'selected' : ''}>${h(text)}</option>`).join('');
const input = (name, label, value, placeholder='', attrs='') =>
  `<label>${label}<input name="${name}" value="${h(value)}" placeholder="${h(placeholder)}" ${attrs}></label>`;
const area = (name, label, value, placeholder, rows=3, max=8000) =>
  `<label>${label}<textarea name="${name}" rows="${rows}" maxlength="${max}" placeholder="${h(placeholder)}">${h(value)}</textarea></label>`;
const select = (name, label, items, selected) =>
  `<label>${label}<select name="${name}">${options(items, selected)}</select></label>`;
/* Hover card: any element with ``data-tip`` shows that text in a small floating card under the
   pointer instead of the browser's title tooltip. Text may use ``|`` to force a line break. */
let tipNode = null, tipTimer = 0;
function tipFor(el) {
  const text = el?.closest?.('[data-tip]')?.dataset.tip || '';
  return text.replace(/\|/g, '\n');
}
function showTip(el, event) {
  const text = tipFor(el);
  if (!text) return;
  clearTimeout(tipTimer);
  tipTimer = setTimeout(() => {
    tipNode ||= Object.assign(document.body.appendChild(document.createElement('div')), {className: 'hover-tip', role: 'tooltip'});
    tipNode.textContent = text;
    tipNode.hidden = false;
    const host = el.closest('[data-tip]');
    const box = host.getBoundingClientRect();
    const mine = tipNode.getBoundingClientRect();
    const left = Math.max(8, Math.min(box.left + box.width / 2 - mine.width / 2, window.innerWidth - mine.width - 8));
    const below = box.bottom + 6;
    tipNode.style.left = left + 'px';
    tipNode.style.top = (below + mine.height > window.innerHeight - 8 ? box.top - mine.height - 6 : below) + 'px';
    tipNode.classList.add('show');
  }, 120);
}
function hideTip() {
  clearTimeout(tipTimer);
  if (tipNode) { tipNode.classList.remove('show'); tipNode.hidden = true; }
}
document.addEventListener('mouseover', event => { if (tipFor(event.target)) showTip(event.target, event); else hideTip(); });
document.addEventListener('mouseout', event => { if (!event.relatedTarget || !tipFor(event.relatedTarget)) hideTip(); });
document.addEventListener('mousedown', hideTip);
window.addEventListener('scroll', hideTip, true);
/* Searchable select: a text box over a native <select>. The <select> keeps the real value (so form
   posts and ``form.elements.x.value`` are unchanged); the text box filters its options as you type.
   ``items`` is [[value, text, group?], ...]. Used wherever the list is long (projects, repositories). */
function searchSelect(name, label, items, selected, placeholder = '输入以搜索…', attrs = '') {
  // Group rows by their optional third element, keeping the order they were given in.
  const groups = [];
  for (const [value, text, group = ''] of items) {
    let bucket = groups.find(([key]) => key === group);
    if (!bucket) groups.push(bucket = [group, []]);
    bucket[1].push([value, text]);
  }
  const current = items.find(([value]) => value === selected);
  return `<label class="ss">${label}
    <span class="ss-wrap" data-ss="${h(name)}" ${attrs}>
      <input class="ss-input" type="text" autocomplete="off" role="combobox" aria-expanded="false"
        placeholder="${h(placeholder)}" value="${h(current?.[1] ?? '')}">
      ${icon('chevron')}
      <select name="${name}" class="ss-select" tabindex="-1" aria-hidden="true">${groups.map(([group, rows]) =>
        group ? `<optgroup label="${h(group)}">${options(Object.fromEntries(rows), selected)}</optgroup>`
          : options(Object.fromEntries(rows), selected)).join('')}</select>
      <ul class="ss-list" role="listbox" hidden></ul>
    </span></label>`;
}
/* Wire up every search select inside ``root``. Safe to call again after a re-render. */
function wireSearchSelects(root = document) {
  root.querySelectorAll('.ss-wrap:not([data-ss-ready])').forEach(wrap => {
    wrap.dataset.ssReady = '1';
    const input = $('.ss-input', wrap), pick = $('.ss-select', wrap), list = $('.ss-list', wrap);
    let active = -1;
    const rows = () => [...pick.options].map(o => {
      const group = o.parentElement?.tagName === 'OPTGROUP' ? o.parentElement.label + ' · ' : '';
      return [o.value, group + o.textContent, o.textContent, group];
    });
    const close = () => { list.hidden = true; wrap.classList.remove('is-open'); input.setAttribute('aria-expanded', 'false'); active = -1; };
    const show = (query = '') => {
      const words = query.toLowerCase().trim().split(/\s+/);
      const all = rows();
      const matched = (words[0] ? all.filter(([, text]) => words.every(w => text.toLowerCase().includes(w))) : all).slice(0, 80);
      list.replaceChildren(...matched.map(([value, , text, group], i) => {
        const li = document.createElement('li');
        li.id = `${wrap.dataset.ss}-${i}`; li.setAttribute('role', 'option');
        li.dataset.value = value;
        li.innerHTML = `<span>${h(text)}</span>${group ? `<small>${h(group)}</small>` : ''}`;
        li.className = value === pick.value ? 'current' : '';
        return li;
      }));
      list.hidden = !matched.length;
      wrap.classList.toggle('is-open', !list.hidden);
      input.setAttribute('aria-expanded', String(!list.hidden));
    };
    const choose = value => {
      pick.value = value;
      const option = [...pick.options].find(o => o.value === value);
      input.value = option?.textContent ?? '';
      close();
      pick.dispatchEvent(new Event('input', {bubbles: true}));
      pick.dispatchEvent(new Event('change', {bubbles: true}));
      // A picker may name an action to run after a choice (e.g. filling in the repository block).
      if (wrap.dataset.action) dispatch(wrap);
    };
    input.addEventListener('focus', () => show(''));
    input.addEventListener('input', () => show(input.value));
    input.addEventListener('blur', () => setTimeout(close, 120));
    input.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (list.hidden) show(input.value);
        const items = [...list.children];
        if (!items.length) return;
        active = event.key === 'ArrowDown' ? (active + 1) % items.length : (active - 1 + items.length) % items.length;
        items.forEach((li, i) => li.classList.toggle('active', i === active));
        items[active].scrollIntoView({block: 'nearest'});
      } else if (event.key === 'Enter' && !list.hidden) {
        event.preventDefault();
        const li = list.children[active] || list.children[0];
        if (li) choose(li.dataset.value);
      } else if (event.key === 'Escape') close();
    });
    list.addEventListener('mousedown', event => event.preventDefault());
    list.addEventListener('click', event => {
      const li = event.target.closest('li[data-value]');
      if (li) choose(li.dataset.value);
    });
    // Keep the text box in sync when something else changes the <select> (e.g. project switched).
    new MutationObserver(() => { const o = [...pick.options].find(o => o.value === pick.value); if (o && document.activeElement !== input) input.value = o.textContent; })
      .observe(pick, {attributes: true, childList: true, subtree: true});
  });
}
function external(url, label) {
  if (!/^https?:\/\/[^\s]+$/i.test(url || '')) return '';
  return `<a class="external" href="${h(url)}" target="_blank" rel="noreferrer noopener">${h(label)}${icon('external')}</a>`;
}
const search = placeholder => `<label class="search">${icon('search')}<input type="search" id="search" value="${h(query)}" aria-label="${placeholder}" placeholder="${placeholder}"></label>`;

let state, task, library, selectedRole, preview, page='home', tab='', query='', project='', scope='open', skillScope='';
/* 设置中心当前子页与外部智能体探测结果（进入「外部智能体」时按需读取）。 */
let settingsSection = 'appearance', agentsState = null, accountsState = null, archiveQuery = '';
let appUpdate = null, appUpdateChecking = false, appUpdateInstalling = false;
let expandedAgents = new Set();
/* 会话页由 Vue 渲染（frontend/src/features/chat）：流式线程、会话树、输入区都在 bundle 里。
   壳层只保留：挂载点、导航、CSRF token、登录控制台和「会话设置」弹窗。 */
let chatMount = null;
let chatPendingKey = '';   // 进入会话页时要打开的会话 id / 'new' / 'task:<key>:<name>'
let loginAgent = '', loginJob = null, loginTimer = 0, loginNotified = false;
const LOGIN_AGENTS = ['codex', 'claude', 'cursor'];
/* 工作台 / 我的任务 / Bug 三个页面由 Vue 渲染（frontend/src/features/{dashboard,tasks,bugs}）。
   壳层只保留：挂载点、导航、CSRF token、传输函数、旧版任务编辑表单与工时区、各种弹窗。 */
let dashboardMount = null, tasksMount = null, bugsMount = null;
/* 8.0 角色预览：左下角角色菜单选择某个员工角色后，壳层把 #content 交给 mountPreview，并停止渲染
   自己的页面，直到用户退出。实际绑定角色（currentRole()）不变；预览数据只在内存里。
   previewPending 记住进入前的页面 / 路由 key / 滚动位置，退出时 navigate() 回去即可恢复。 */
let previewMount = null;
let deliveryMount = null, requirementMount = null, requirementKey = '';
const usesRequirements = next => window.AIWFrontend?.usesRequirementPage?.(currentRole(), next);
let inboxMount = null;
function unmountInbox() {
  inboxMount?.unmount();
  inboxMount = null;
  $('#inbox-vue')?.remove();
}
function mountHomeInbox() {
  if (page !== 'home' || requirementKey || previewIsOn() || isAdmin()) return unmountInbox();
  if (inboxMount || !window.AIWFrontend?.mountInbox) return;
  const host = document.createElement('div');
  host.id = 'inbox-vue';
  $('#content').prepend(host);
  inboxMount = window.AIWFrontend.mountInbox(host, {
    transport:featureTransport, developer:currentRole()==='dev', open:openInboxItem, sync:syncInbox,
    paused:() => !!(syncing || dirty || modalDirty || modal.open || previewIsOn()),
    async assignments() {
      const active = inboxMount;
      if (!active || !['dev','qa'].includes(currentRole())) return;
      await post('project-sync', {background:true});
      if (active !== inboxMount) return;
      const latest = await load();
      if (active !== inboxMount) return;
      state = latest;
      syncShellSnapshot();
      dashboardMount?.update(dashboardSeed());
    },
    unread(count) { const badge = $('#inbox-count'); if (badge) badge.textContent = count ? String(count) : ''; }
  });
}
async function openInboxItem(item) {
  if (previewIsOn() || !inboxMount || !leave()) return;
  if (item.target === 'requirement') {
    const route = {dev:'collaboration',product:'mine',ui:'designs',qa:'tests'}[currentRole()];
    return navigate(route, item.key, false, item.assistant);
  }
  if (item.target === 'hours') return openDay(item.time || state.today, item.key.replace(/^zt-/, ''));
  if (item.target === 'task') return navigate('tasks', item.key);
  if (item.target === 'chat') return navigate('sessions', item.key);
  if (item.target === 'bug') {
    if (currentRole() === 'dev') { await navigate('bugs'); return bugsMount?.openDetail(item.key); }
    return openBugDetail(item.key);
  }
}
window.addEventListener('aiw:hours-updated', () => void inboxMount?.refresh());
function showRequirements(focusAssistant=false) {
  const content = $('#content');
  content.innerHTML = '<div id="requirements-vue"></div>';
  requirementMount = window.AIWFrontend.mountRequirements($('#requirements-vue'), icons, {
    role: currentRole(), actor: state.connections?.zentao_account || state.connections?.zentao_user || '',
    site: state.connections?.zentao_url || '', profiles: profileRows()
  }, {
    focusAssistant,
    async transport(action, body) {
      const result = await featureTransport(action, body);
      if (['requirements-sync', 'requirements-team-refresh', 'requirements-receipt'].includes(action)) void inboxMount?.refresh();
      return result;
    },
    async openWork(requirementId, remoteId, chat) {
      if (currentRole() !== 'dev' || !leave()) return;
      const version = generation;
      const result = await post('requirements-open-task', {id:requirementId, task_id:remoteId});
      if (generation !== version || requirementKey !== requirementId) return;
      const fresh = await load();
      if (generation !== version || requirementKey !== requirementId) return;
      if (!fresh.tasks.some(t => t.key === result.key && !t.archived)) {
        throw new Error('该任务已归档或改派，请刷新我的任务。');
      }
      state = fresh;
      if (chat) await openChatForTask(result.key);
      else await navigate('tasks', result.key);
    },
    async pickDirectory(start) {
      const picked = await request('/api/work-tasks/choose-directory', {start});
      return picked.path || '';
    },
    select(next, key) {
      if (!usesRequirements(next)) return;
      const leavingForm = /^(edit|split):/.test(requirementKey);
      page = next;
      requirementKey = key;
      appMount.setPage(page, key);
      syncRoute(!leavingForm);
      mountHomeInbox();
      content.scrollTop = 0;
    },
    navigate(next) { if (leave()) void navigate(next); }
  }, page, requirementKey);
  mountHomeInbox();
}
function unmountPreview() { if (previewMount) { try { previewMount.unmount(); } catch {} previewMount = null; } }
async function previewEnter(role) {
  if (!window.AIWFrontend?.mountPreview) return notice('前端资源缺失，无法打开角色预览。', true);
  if (!previewMount) {
    const keep = { page, key: currentRouteKey(), scroll: $('#content')?.scrollTop || 0 };
    unmountFeaturePages(); unmountProjects(); unmountChat();
    $('#content').innerHTML = '<div id="preview-vue" class="preview-host"></div>';
    previewMount = window.AIWFrontend.mountPreview($('#preview-vue'), icons);
    previewMount.enter(role, keep);
  } else previewMount.switchTo(role);
  // The URL keeps the real page; the preview is an overlay on the workbench, not a route of its own.
  syncShellSnapshot();
}
async function previewExit() {
  const back = previewMount ? previewMount.exit() : null;
  unmountPreview();
  if (back) { await navigate(back.page || 'home', back.key || ''); const c = $('#content'); if (c && back.scroll) c.scrollTop = back.scroll; }
  else await navigate(page);
}
function previewIsOn() { return !!previewMount; }
document.addEventListener('aiw:preview', event => {
  const d = event.detail || {};
  if (d.exit) return void previewExit();
  if (d.reset) { previewMount?.reset(); return; }
  if (d.role && window.AIWFrontend?.isEmployeeRole?.(d.role)) {
    if (previewIsOn()) { previewMount.switchTo(d.role); syncShellSnapshot(); }
    else if (leave()) void previewEnter(d.role);
  }
});
/* 任务页筛选状态由 Vue store 持有；壳层只记住「进入任务页时要打开哪个任务 / 哪个分类与周」。 */
let tasksPendingKey = '', dashboardPendingScope = '', dashboardPendingWeek = '';
function unmountDashboard() { if (dashboardMount) { try { dashboardMount.unmount(); } catch {} dashboardMount = null; } }
function unmountTasks() { if (tasksMount) { try { tasksMount.unmount(); } catch {} tasksMount = null; } }
function unmountBugs() { if (bugsMount) { try { bugsMount.unmount(); } catch {} bugsMount = null; } }
/* 7.0 研发记录 / 交付物 / AI 整理块（任务详情内）：每次渲染详情时重建（任务切换 → 新 store），壳层只负责
 * 把「开始 AI 开发」的上下文送进会话页：有绑定会话就打开最新一条并预填，否则按任务新建会话并预填；不自动发送。 */
let devPanelMount = null;
/* 下一次渲染任务详情时默认展开的区块（由工作台 / Bug 详情入口设置，用完即清）。 */
let devPanelOpen = '';
function unmountDevPanel() { if (devPanelMount) { try { devPanelMount.unmount(); } catch {} devPanelMount = null; } }
function mountDevPanelFor(taskKey, open = '') {
  unmountDevPanel();
  const el = $('#dev-panel-slot');
  if (!el || !window.AIWFrontend?.mountDevPanel) return;
  const section = open || devPanelOpen;
  devPanelOpen = '';
  devPanelMount = window.AIWFrontend.mountDevPanel(el, icons, featureTransport, taskKey, (_key, payload) => startAiDevelop(taskKey, payload), section);
}
async function startAiDevelop(taskKey, payload) {
  if (!leave()) return;
  const found = (state.tasks || []).find(t => t.key === taskKey);
  let existing = null;
  try {
    const fresh = await post('chat-state');
    existing = (fresh.sessions || []).filter(s => s.task_key === taskKey)
      .sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')))[0] || null;
  } catch (error) { notice(error.message, true); return; }
  if (existing) await navigate('sessions', existing.id);
  else await navigate('sessions', `task:${encodeURIComponent(taskKey)}:${encodeURIComponent(found?.name || taskKey)}`);
  // The chat mount reads the draft asynchronously; wait a tick before prefilling the composer.
  setTimeout(() => { try { chatMount?.prefill?.(payload.text); } catch {} }, 60);
}
function unmountFeaturePages() {
  unmountInbox();
  deliveryMount?.unmount();
  deliveryMount = null;
  requirementMount?.unmount();
  requirementMount = null;
  unmountDashboard(); unmountTasks(); unmountBugs(); unmountDevPanel(); unmountReports();
}
/* 旧壳层 ``post`` 带角色与 CSRF；Vue 各模块通过这个 transport 复用它，``day-state`` 转发到工时 GET。 */
function featureTransport(action, body) {
  if (action === 'day-state') return request('/api/work-tasks');
  return post(action, body);
}
function dashboardSeed() {
  return {
    personalView: currentRole() === 'dev',
    tasks: state.tasks || [], usage: state.usage || null, chats: state.chats || null, sync: state.sync || null,
    role: currentRole(), today: state.today, week: state.week, zentaoReady: !!state.connections?.zentao_ready,
  };
}
function profileRows() {
  return Object.values(state.profiles || {}).map(p => ({id: p.id, name: p.name || p.project || '', parent_id: p.parent_id || '', product_id: p.product_id || '', zentao_id: p.zentao_id || ''}));
}
function tasksSeed() {
  const personalView = currentRole() === 'dev';
  const profiles = profileRows();
  const relevant = new Set((state.tasks || []).filter(t => !t.archived).map(t => t.profile_id));
  for (const p of profiles) if (p.parent_id && relevant.has(p.id)) relevant.add(p.parent_id);
  return {
    personalView,
    tasks: state.tasks || [], profiles: personalView ? profiles.filter(p => relevant.has(p.id)) : profiles,
    role: currentRole(), today: state.today, week: state.week, zentaoReady: !!state.connections?.zentao_ready,
    sync: state.sync || null, tools: (state.defaults && state.defaults.tools) || {},
  };
}
function bugsSeed() {
  return {
    ready: !!state.connections?.zentao_ready, account: state.zentao_account || state.connections?.zentao_account || '',
    profiles: profileRows().map(p => ({id: p.id, name: p.name})), sync: state.sync || null,
  };
}
/* Bug 二级页面：读取指派给当前账号的禅道 Bug，绑定到任务 → 解决 → 记工时一条路。 */
let bugsState = null, bugsError = '', bugsLoading = false, bugsQuery = '', bugsScope = 'active';
const bugScopeSet = {
  active: b => !['closed', 'resolved'].includes(b.raw_status || '') && !b.resolution,
  resolved: b => (b.raw_status || '') === 'resolved' || (b.resolution && !['closed'].includes(b.raw_status || '')),
  closed: b => (b.raw_status || '') === 'closed',
};
/* Week being viewed (a Monday). Defaults to the current week; the picker / arrows change it. */
let viewWeek = '';
let generation=0, dirty=false, busy=false, syncing=false, pollTimer, noticeTimer, modalDirty=false;
let rowLimit=80, searchTimer;
let board = null, overview = null, scores = null, scorePeriod = 'quarter', scoreLoading = false;
// Task page "本周工时": this week's rows/logs for the open task, keyed by task so stale renders are dropped.
let weekState = null;
// Detail-page filters: whose score, and which custom range. Empty account = me.
let scoreAccount = '', scoreRange = {start: '', end: ''}, scoreDraft = null;
const currentRole = () => state.role;
const isAdmin = () => currentRole() === 'admin';
const isList = () => page === 'tasks';
const isMine = stage => stage === currentRole() || (stage === 'release' && currentRole() === 'qa');
const ref = () => ({key:task?.key || '', revision:task?.revision || ''});
const formData = form => Object.fromEntries(new FormData(form));
const workURL = '/api/workspace/';
/* 核心配置是否齐全：决定侧栏「连接设置」是否显示红点。 只有禅道和 GitLab 是核心。 */
function missingCore() {
  const s = state?.setup || {};
  const missing = [];
  if (!s.zentao) missing.push('禅道连接');
  if (!s.gitlab) missing.push('GitLab 连接');
  return missing;
}
async function loadBoard() {
  board = await post('pipeline-state');
  return board;
}
async function loadScores(period = scorePeriod, account = scoreAccount, range = scoreRange) {
  if (!state.connections.zentao_ready) return null;
  scoreLoading = true;
  try {
    const body = {period};
    if (account && account !== state.connections.zentao_user) body.account = account;
    if (period === 'custom') Object.assign(body, range);
    scores = await post('zentao-scores', body);
    scorePeriod = period; scoreAccount = account || ''; scoreRange = {...scoreRange, ...range};
    // Keep the newest non-empty roster; custom-range responses reuse the cached one.
    if (scores && !scores.error && scores.roster && scores.roster.length) scoreRoster = scores.roster;
  } finally {
    scoreLoading = false;
  }
  return scores;
}
const scoreLevels = [[85, '优秀', 'excellent'], [75, '良好', 'good'], [60, '一般', 'average'], [0, '待提升', 'poor']];
const scoreLevel = value => scoreLevels.find(([min]) => value >= min) || scoreLevels[3];
function scoreLabel(period) {
  const id = period.id || '';
  if (period.type === 'Custom') return `${period.start || id.split('~')[0]} ~ ${period.end || id.split('~')[1]}`;
  if (period.type === 'Quarter') return `${id.slice(0, 4)} 年第 ${Number(id.slice(-1))} 季度`;
  if (period.type === 'Month') return `${id.slice(0, 4)} 年 ${Number(id.slice(-2))} 月`;
  if (period.type === 'Annual') return `${id.slice(0, 4)} 年度`;
  return id;
}
// Fourth metric card on the home page (能力评分). The Vue dashboard owns the clickable card
// (``#score-card`` → ``data-action="dashboard-metric"`` with ``data-page="score"``) and leaves a
// ``#score-slot`` inside it; ``scoreMetricBody`` only fills that slot with the live score, so the
// whole card is one button and the click goes through the shell's router. Three states: loading,
// nothing found (retry inside the card), loaded. ``scoreMetric`` wraps the same body for the
// no-bundle fallback, which has no Vue card.
function scoreMetricBody() {
  if (!state.connections.zentao_ready) {
    return `<small>能力评分</small><strong>—</strong><p>${button('nav','去连接禅道','link','text',data('settings')+' data-section="connections"')}</p>`;
  }
  if (scoreLoading || !scores) {
    return `<small>能力评分</small><strong class="skeleton-text">—</strong><p><span class="spinner"></span>正在读取…</p>`;
  }
  if (scores.error) {
    return `<small>能力评分</small><strong>—</strong><p>暂未查到评分 ${button('score-refresh','再次查看','sync','text')}</p>`;
  }
  const value = scores.score ?? 0, level = scoreLevel(value);
  return `<small>能力评分 · ${h(level[1])}</small><strong>${value.toFixed(1)}</strong>
    <p>${h(scoreLabel(scores.period))} · 全公司 ${scores.rank}/${scores.total}</p>
    <span class="metric-more">查看指标明细 ${icon('chevron')}</span>`;
}
function scoreMetric() {
  const base = '<span class="chip-icon">' + icon('check') + '</span>';
  const body = scoreMetricBody();
  const cls = !state.connections.zentao_ready || scoreLoading || !scores || scores.error ? 'empty' : scoreLevel(scores.score ?? 0)[2];
  if (scores && !scores.error && !scoreLoading) {
    return `<button type="button" class="metric score ${cls}" data-action="nav" ${data('score')}
    title="${h(scoreLabel(scores.period))} · 点击查看指标明细">${base}<div>${body}</div></button>`;
  }
  return `<div class="metric score ${cls}">${base}<div>${body}</div></div>`;
}
function scorePeerList(scores, value) {
  const peers = (scores.peers || []).slice(0, 10);
  const rows = peers.map((p, i) => `<li class="${(p.score || 0) > value ? 'ahead' : ''}">
      <span class="rank">${i + 1 < (scores.peer_rank ?? 0) ? i + 1 : i + 2}</span><span class="clip">${h(p.name || '')}</span><b>${(p.score ?? 0).toFixed(1)}</b></li>`);
  rows.splice(Math.min(Math.max(0, (scores.peer_rank ?? 1) - 1), rows.length), 0,
    `<li class="me"><span class="rank">${scores.peer_rank ?? '-'}</span><span class="clip">我</span><b>${value.toFixed(1)}</b></li>`);
  return `<ol>${rows.join('')}</ol>${scores.peer_total > peers.length + 1 ? `<small class="more">共 ${scores.peer_total} 人</small>` : ''}`;
}
function scoreBreadcrumbs() {
  return `<nav class="crumbs" aria-label="面包屑"><button type="button" data-action="nav" ${data('home')}>${icon('home')}工作台</button>
    <span class="sep">/</span><span class="current">能力评分</span></nav>`;
}
// People picker + period picker + custom range.
// The form always shows the *draft* (what the user is editing); the result panel shows the
// *applied* query (what the numbers below actually are). Keeping both explicit avoids the
// "which range am I looking at?" confusion after a query.
let scoreRoster = [];   // cached roster from the scoring endpoint, survives custom-range queries
function scoreFilters() {
  const me = state.connections.zentao_user || '';
  const applied = scores && !scores.error ? scores : null;
  const current = scoreAccount || (applied && applied.account) || me;
  const currentName = (scoreRoster.find(p => p.account === current) || {}).name || (applied && applied.name) || (current === me ? '我' : current);
  const draft = scoreDraft || scoreRange;
  const periods = [['quarter','季度'],['month','月度'],['year','年度'],['custom','自定义']];
  const min = '2025-12-01', today = new Date().toISOString().slice(0, 10);
  return `<form class="score-filters" data-form="score-query" autocomplete="off">
    <label class="people"><small>人员</small>
      <input name="people" list="score-roster" value="${h(currentName)}" placeholder="输入姓名或账号搜索" ${scoreLoading ? 'disabled' : ''}>
      <datalist id="score-roster">${scoreRoster.map(p => `<option value="${h(p.name)} · ${h(p.account)}">${p.score != null ? p.score : ''}</option>`).join('')}</datalist>
      <input type="hidden" name="account" value="${h(current)}"></label>
    <div class="scopes score-tabs" role="tablist">${periods.map(([id, label]) =>
      button('score-period', label, '', id === scorePeriod ? 'current' : '', data(id) + (scoreLoading ? ' disabled' : ''))).join('')}</div>
    ${scorePeriod === 'custom' ? `<label><small>开始</small><input type="date" name="start" value="${h(draft.start || '')}" min="${min}" max="${h(draft.end || today)}" ${scoreLoading ? 'disabled' : ''}></label>
      <span class="date-sep">至</span>
      <label><small>结束</small><input type="date" name="end" value="${h(draft.end || '')}" min="${h(draft.start || min)}" max="${today}" ${scoreLoading ? 'disabled' : ''}></label>` : ''}
    ${button('score-query', scoreLoading ? '查询中…' : '查询', 'search', 'primary', scoreLoading ? 'disabled' : '')}
    ${scorePeriod === 'custom' ? `<small class="range-hint">可查范围 ${min} ~ 今天</small>` : ''}
  </form>`;
}
// Resolve what the user typed in the people box to an account. Accepts a name, an account,
// or the "name · account" string the datalist inserts.
function resolveAccount(text) {
  const raw = String(text || '').trim();
  if (!raw) return {account: '', error: ''};
  const me = state.connections.zentao_user || '';
  if (raw === '我' && me) return {account: me, error: ''};
  const lower = raw.toLowerCase();
  const hit = scoreRoster.find(p => p.account.toLowerCase() === lower)
    || scoreRoster.find(p => (p.name || '').toLowerCase() === lower)
    || scoreRoster.find(p => `${p.name} · ${p.account}`.toLowerCase() === lower);
  if (hit) return {account: hit.account, error: ''};
  const fuzzy = scoreRoster.filter(p => p.account.toLowerCase().includes(lower) || (p.name || '').toLowerCase().includes(lower));
  if (fuzzy.length === 1) return {account: fuzzy[0].account, error: ''};
  if (fuzzy.length > 1) return {account: '', error: `「${raw}」匹配到 ${fuzzy.length} 个人，请输入更完整的姓名或账号。`};
  // Roster not loaded yet (or a name we have never seen): let the backend decide and report back.
  if (!scoreRoster.length || /^[A-Za-z0-9_.@-]{1,64}$/.test(raw)) return {account: raw, error: ''};
  return {account: '', error: `没有找到「${raw}」，请从列表中选择或输入完整账号。`};
}
function showScore() {
  const applied = scores && !scores.error ? scores : null;
  const custom = applied && applied.custom;
  const loadingRow = scoreLoading ? `<div class="score-loading"><span class="spinner"></span><span>正在读取${scorePeriod === 'custom' ? '自定义时间段' : ''}数据，禅道算分可能需要一分钟…</span></div>` : '';
  const head = `${scoreBreadcrumbs()}<div class="between score-page-head"><div><p class="eyebrow">${h(applied ? scoreLabel(applied.period) : '能力评分')}</p>
    <h2>能力评分明细</h2></div></div>${scoreFilters()}`;
  // The applied-query line sits right above the numbers so it is always obvious what they describe.
  const appliedLine = applied ? `<div class="applied-query"><span class="dot"></span>当前显示：<b>${h(applied.name || '')}</b>${applied.account && applied.account !== state.connections.zentao_user ? ` <span class="tag">${h(applied.account)}</span>` : ''} · <b>${h(scoreLabel(applied.period))}</b>${custom ? ' · 参考分' : ''}</div>` : '';
  const banner = custom ? `<div class="notice custom-note"><b>自定义时间段</b> · 禅道只对月 / 季 / 年打分，这段区间的分数是按最近季度基线（μ/σ）用同一公式估算的<b>参考分</b>，没有全公司排名。</div>` : '';
  if (!state.connections.zentao_ready) {
    $('#content').innerHTML = `<div class="page score-page">${head}<section class="tile"><p class="empty-line">尚未连接禅道。${button('nav','去连接','link','text',data('settings')+' data-section="connections"')}</p></section></div>`;
    return;
  }
  // Nothing loaded yet → skeleton under the (still visible) filter bar.
  if (scoreLoading && !applied) {
    $('#content').innerHTML = `<div class="page score-page">${head}${loadingRow}<div class="skeleton"><div class="bone title"></div><div class="card"></div><div class="card"></div></div></div>`;
    return;
  }
  if (!applied) {
    $('#content').innerHTML = `<div class="page score-page">${head}<section class="tile"><p class="empty-line">${h(scores && scores.error || '暂未查到评分')}</p>
      <div class="actions">${button('score-query','再次查看','sync','primary')}</div></section></div>`;
    return;
  }
  const value = scores.score ?? 0, level = scoreLevel(value);
  // ``metrics`` may be missing (older server, odd ZenTao reply) or empty: the hero still renders,
  // the grid shows an explicit hint instead of a blank page.
  const metricRows = Array.isArray(scores.metrics) ? scores.metrics : [];
  const valid = metricRows.filter(m => m && m.weight > 0 && typeof m.score === 'number' && m.score > 0);
  const weakest = valid.length ? valid.reduce((low, m) => (100 - m.score) * m.weight > (100 - low.score) * low.weight ? m : low, valid[0]) : null;
  const metricCards = metricRows.filter(m => m && m.weight > 0).map(m => {
    const s = typeof m.score === 'number' && m.score > 0 ? m.score : null;
    const lvl = s === null ? null : scoreLevel(s);
    const z = m.z, mu = m.mu, sigma = m.sigma;
    const zText = z !== null && z !== undefined ? (z > 0 ? '+' : '') + z.toFixed(2) + 'σ' : '—';
    // Standard periods carry ZenTao's own prose; custom ranges carry structured steps instead.
    const steps = m.steps && m.steps.length
      ? m.steps.filter(x => x.value !== undefined && x.value !== null && x.value !== '').map(x => `<li>${h(String(x.value))} · ${h(x.desc || '')}</li>`).join('')
      : (m.process || '').split(/(?=\d\.\s)/).filter(x => x.trim()).slice(0, 5).map(x => `<li>${h(x.trim())}</li>`).join('');
    return `<section class="tile score-detail ${lvl ? lvl[2] : 'na'}" id="m-${h(m.field)}">
      <div class="between"><div><small>${h(m.dimension)} · 权重 ${Math.round(m.weight * 100)}%</small><h3>${h(m.name.replace(/（.*$/, ''))}</h3></div>
        <div class="score-detail-value"><strong>${s === null ? '—' : s.toFixed(1)}</strong><small>${lvl ? lvl[1] : '未计分'}</small></div></div>
      <div class="score-track">${lvl ? `<i class="${lvl[2]}" style="width:${Math.max(s, 3)}%"></i>` : ''}</div>
      <dl class="score-facts">
        <div><dt>指标值</dt><dd>${h(String(m.value ?? '—'))}</dd></div>
        <div><dt>基线 μ / σ</dt><dd>${mu ?? '—'} / ${sigma ?? '—'}</dd></div>
        <div><dt>标准化 Z</dt><dd>${zText}</dd></div>
        <div><dt>方向</dt><dd>${m.direction === 'Negative' ? '越低越好' : m.direction === 'Positive' ? '越高越好' : '—'}</dd></div>
      </dl>
      <details><summary>计算规则</summary><p>${h(m.formula)}</p></details>
      ${steps ? `<details><summary>本次计算过程</summary><ol class="score-steps">${steps}</ol></details>` : ''}
    </section>`;
  }).join('');
  const ranking = custom ? `<p class="hint">参考分 · 不参与全公司排名</p>`
    : `<p>全公司开发工程师 <b>${scores.rank}</b> / ${scores.total}</p>
       <p>同项目同事 <b>${scores.peer_rank ?? '-'}</b> / ${scores.peer_total}</p>`;
  $('#content').innerHTML = `<div class="page score-page${scoreLoading ? ' is-refreshing' : ''}">${head}${appliedLine}${scoreLoading ? loadingRow : ''}${banner}
    <div class="score-hero">
      <div class="score-ring ${level[2]}" style="--pct:${value}%"><div><strong>${value.toFixed(1)}</strong><small>${custom ? '参考' : level[1]}</small></div></div>
      <div class="score-meta">
        <p class="who">${h(scores.name || '')}${scores.account && scores.account !== state.connections.zentao_user ? ` <span class="tag">${h(scores.account)}</span>` : ''} · ${h(scoreLabel(scores.period))}</p>
        ${ranking}
        ${weakest ? `<p class="hint">最大拉分项：${h(weakest.name.replace(/（.*$/, ''))}，拉低总分 ${((100 - weakest.score) * weakest.weight).toFixed(1)} 分</p>` : ''}
        ${scores.projects && scores.projects.length ? `<p class="hint">参与项目：${h(scores.projects.join('、'))}</p>` : ''}
      </div>
      ${custom ? '' : `<div class="score-peers"><div class="between"><small>同项目同事</small><small>总分</small></div>${scorePeerList(scores, value)}</div>`}
    </div>
    <div class="score-grid">${metricCards || '<section class="tile"><p class="empty-line">禅道没有返回指标明细，仅提供总分。</p></section>'}</div>
    ${scores.total_process ? `<section class="tile"><details class="score-total"><summary>总分加权过程</summary><p>${h(scores.total_process)}</p></details></section>` : ''}
  </div>`;
}
async function request(url, payload) {
  const config = payload === undefined ? {} : {
    method:'POST', body:payload instanceof File ? payload : JSON.stringify(payload),
    headers:{'X-Notebook-Token':state.token, 'Content-Type':payload instanceof File ? 'application/octet-stream' : 'application/json'},
  };
  const response = await fetch(url, config);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '操作未完成，请重试。');
  return result;
}
const post = (action, body={}) => request(workURL + action, {role:currentRole(), ...body});
const load = async () => {
  const result = await request('/api/workspace?summary=1');
  // Keep the viewed week in sync on first load / after a reload (e.g. the week rolled over).
  if (!viewWeek || !page) viewWeek = result.week;
  // The mounted chat sidebar groups sessions by the product tree / task list: keep it current.
  queueMicrotask(refreshChatContext);
  return result;
};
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
  // ``wide`` dialogs open as a right-side drawer: many fields, needs room. Project settings is the widest.
  modal.className = wide ? 'drawer' : '';
  modal.dataset.type = type;
  modal.innerHTML = `<header><h2 id="dialog-title">${h(title)}</h2>${mini('close','关闭','close')}</header>
    <form id="dialog-body">${body}</form><footer><div class="warning" role="alert"></div><div class="actions">${actions}</div></footer>`;
  modalDirty = false;
  wireSearchSelects(modal);
  // Date inputs inside the dialog become the shared date picker (components.js); idempotent.
  if (window.AIW && window.AIW.mount) window.AIW.mount(modal);
  if (!modal.open) modal.showModal();
}
function closeModal(force=false) {
  if (!force && modal.dataset.type==='import' && syncing) return;
  if (!force && modalDirty && !confirm('放弃未保存的输入？')) return;
  // A pending「会话设置」dialog resolves as cancelled so the Vue composer never awaits forever.
  if (chatContextResolve && modal.dataset.type === 'chat-context') { chatContextResolve(null); chatContextResolve = null; chatContextCurrent = null; }
  if (modal.dataset.type === 'login') {
    clearTimeout(loginTimer);
    loginAgent = '';
    loginJob = null;
    loginNotified = false;
    modal.className = '';
  }
  modal.close();
  delete modal.dataset.type;
  modal.innerHTML = '';
  modalDirty = false;
  preview = null;
}
function markDirty(value=true) {
  dirty = value;
  // 6.0: the Vue footer owns #save-state on the task page (reads the store); legacy pages keep the label.
  if (tasksMount) tasksMount.setDirty(value);
  const label = $('#save-state');
  if (label) label.textContent = value ? '有未保存的修改' : '已保存在本机';
}
function leave() {
  if (requirementMount?.busy()) { notice('正在保存需求，请稍候。'); return false; }
  return !(dirty || weekDirtyDays().length) || confirm('有未保存的修改，确认放弃并离开？');
}
function rolePicker() {
  // The role is chosen once per data directory and then locked. Each product offers only its own
  // roles: the workbench (product / UI / dev / QA) or the admin console (admin).
  const offered = state.setup?.roles || Object.keys(roles).filter(id => id !== 'admin');
  selectedRole = offered.includes(selectedRole) ? selectedRole : (currentRole() || offered[0] || '');
  app.innerHTML = `<div class="onboarding">
    <header>${brand()}<span class="local">${icon('laptop')}本地工作区</span></header>
    <main>
      <h1>选择你的工作角色</h1>
      <p>角色决定这个工作台展示的内容。选好后会锁定在本机，之后不能再改；请先选角色，再配置禅道和 GitLab。</p>
      <div class="choices ${offered.length === 1 ? 'single' : ''}">${offered.map(id => {
        const [name, sub] = roles[id];
        return `<button type="button" data-role="${id}" class="choice ${id}" aria-pressed="${id === selectedRole}">
          <i>${icon('check')}</i>${art(id)}<strong>${name}</strong><span>${sub}</span>
        </button>`;}).join('')}</div>
      <div class="actions">
        <button type="button" class="primary enter" data-action="choose-role" ${selectedRole ? '' : 'disabled'}>下一步：配置连接 ${icon('arrow')}</button>
      </div>
    </main>
  </div>`;
}

const pad2 = n => String(n).padStart(2, '0');
const localDay = d => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
/* 近 7 天工时柱状图：全部为零时给出空态 */
function weekBars(hours, days) {
  const values = days.map(d => hours[d] || 0);
  if (!values.some(Boolean)) {
    return `<div class="chart-empty"><strong>本周还没有工时记录</strong><span>填写每日工时后，这里会显示每天投入的小时数。</span>
      <button type="button" class="nav" data-action="day-open">${icon('clock')}去填写工时</button></div>`;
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
    <defs><linearGradient id="bar-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--accent)"/><stop offset="1" stop-color="color-mix(in srgb, var(--accent) 62%, var(--surface))"/></linearGradient></defs>
    ${grid}${bars}</svg>`;
}
const stageColors = {product:'var(--role-product)', ui:'var(--role-ui)', dev:'var(--role-dev)', qa:'var(--role-qa)', release:'var(--project-orange)', done:'var(--status-done)'};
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
  const mine = rows.filter(row => !isFinished(row)).slice(0, 6);
  if (!mine.length) return `<p class="empty-line">${rows.length ? '本周任务都已完成。' : '本周还没有任务。'}</p>`;
  return `<ul class="todo-list">${mine.map(row => `<li><button type="button" class="todo-row" data-action="nav" data-id="tasks" data-key="${h(row.key)}">
    <span class="tag ${h(row.status)}">${h(statusNames[row.status] || '未开始')}</span><span class="clip">${h(row.name)}</span>${hoursCell(row)}</button></li>`).join('')}</ul>`;
}
function taskHoursList(rows) {
  const open = rows.filter(r => !isFinished(r));
  const done = rows.filter(isFinished);
  if (!rows.length) return '<p class="empty-line">本周还没有任务。</p>';
  const line = row => `<li class="hours-row ${isFinished(row) ? 'finished' : ''}"><button type="button" class="clip" data-action="nav" data-id="tasks" data-key="${h(row.key)}" title="${h(row.name)}">${h(row.name)}</button>${hoursCell(row)}</li>`;
  return `<ul class="hours-list">${open.map(line).join('')}${done.map(line).join('')}</ul>`;
}
/* 工作台：Vue 挂载（frontend/src/features/dashboard）。``scoresOnly`` 只刷新 Vue 能力评分卡里的 ``#score-slot``。 */
function showHome({scoresOnly=false}={}) {
  if (previewIsOn() || page !== 'home' || usesRequirements(page)) return;
  const content = $('#content');
  if (!content || !window.AIWFrontend?.mountDashboard) {
    if (content && !scoresOnly) content.innerHTML = blank('前端资源缺失', 'aiw-frontend.js 未加载，请重新打包或刷新页面。');
    return;
  }
  if (scoresOnly) {
    fillScoreSlot();
    return;
  }
  if (!dashboardMount) {
    content.innerHTML = '<div id="dashboard-vue"></div>';
    dashboardMount = window.AIWFrontend.mountDashboard($('#dashboard-vue'), icons, featureTransport, dashboardSeed());
  } else dashboardMount.update(dashboardSeed());
  mountHomeInbox();
  fillScoreSlot();
}
/* The Vue card carries the level class too (ring colour / excellent / good …), so mirror it on ``#score-card``. */
function fillScoreSlot() {
  const slot = $('#score-slot');
  if (!slot) return;
  slot.innerHTML = scoreMetricBody();
  const card = $('#score-card');
  if (!card) return;
  const cls = !state.connections.zentao_ready || scoreLoading || !scores || scores.error ? 'empty' : scoreLevel(scores.score ?? 0)[2];
  card.classList.remove('excellent', 'good', 'average', 'poor', 'empty', 'loading');
  card.classList.add(cls);
}
const taskScope = t => TaskScope.scopeOf(t);
const inWeekView = (t, week) => TaskScope.inWeekView(t, week);
const openTaskCount = week => currentRole()==='dev' && state.tasks.some(t=>t.personal_scope)
  ? state.tasks.filter(t=>!t.archived && t.personal_scope==='active').length : TaskScope.openCount(state.tasks, week || state.week);
const taskWeekOf = t => TaskScope.weekOf(t, state.week);
/* ---- 首次配置：禅道 + GitLab 两张卡片 ----
   角色选定后进入这里。两项都通过之前，工作台的其余功能不可用。保存出错时只标红出错的那一项，
   其他输入保持原样，不会因为一个错误把整页重置。 */
const SERVICE_META = {
  zentao: {title: '禅道', url: 'zentao_url', urlLabel: '站点地址', account: 'zentao_account',
           secret: 'zentao_password', secretLabel: '登录密码', urlHint: 'https://…',
           accountHint: '填写账号', secretHint: '登录密码', ready: 'zentao', clear: 'clear_zentao',
           stored: 'zentao_stored', note: '可粘贴「我的地盘」的 /my 地址，保存时会自动去掉页面路径。'},
  gitlab: {title: 'GitLab', url: 'gitlab_url', urlLabel: '站点根地址（可带端口）', account: 'gitlab_account',
           secret: 'gitlab_token', secretLabel: '只读 API Token', urlHint: 'https://… 或 http://主机:端口',
           accountHint: '填写账号', secretHint: '只读 Token', ready: 'gitlab', clear: 'clear_gitlab',
           stored: 'gitlab_stored', note: '用于读取仓库列表和核对合并请求，只需要只读权限。'},
};
function serviceCard(key, c, s) {
  const m = SERVICE_META[key];
  const ok = s?.[m.ready];
  return `<section class="setup-card${ok ? ' ok' : ''}" data-service="${key}">
    <div class="between"><h2>${m.title}${ok ? `<b class="ok-mark" title="已配置">${icon('check')}</b>` : '<b class="dot" title="尚未配置"></b>'}</h2>
      ${button('test', '测试已保存的连接', 'link', '', data(key))}</div>
    <div class="grid">
      <label>${m.urlLabel}<input name="${m.url}" value="${h(c[m.url] || '')}" placeholder="${m.urlHint}" autocomplete="off" spellcheck="false"></label>
      <label>登录账号<input name="${m.account}" value="${h(c[m.account] || '')}" placeholder="${m.accountHint}" autocomplete="off"></label>
    </div>
    ${key === 'zentao' ? `<p class="hint">${m.note}</p>` : ''}
    <label><span class="label-line">${m.secretLabel}<span class="req">完成配置必填</span></span><input name="${m.secret}" type="password" placeholder="${c[m.stored] ? '已配置，留空保留凭据' : m.secretHint}" autocomplete="new-password"></label>
    ${c[m.stored] ? `<label class="tick"><input name="${m.clear}" type="checkbox">移除已保存的系统凭据</label>` : ''}
    <p class="card-error" role="alert" hidden></p>
  </section>`;
}
function setupPage() {
  const c = state.connections, s = state.setup;
  const role = roles[currentRole()]?.[0] || '';
  app.innerHTML = `<div class="onboarding setup">
    <header>${brand()}<span class="local">${icon('laptop')}本地工作区 · ${h(role)}</span></header>
    <main class="setup-main">
      <h1>配置禅道与 GitLab</h1>
      <p>这两项是工作台的数据来源，配置完成前其他功能暂不可用。项目、仓库、分支等信息以后都从这两个系统读取，不需要在别处重复填写。</p>
      <form id="setup-form" class="setup-form" novalidate>
        ${serviceCard('zentao', c, s)}
        ${serviceCard('gitlab', c, s)}
        <div class="between setup-foot"><small>密码和 Token 保存在本机系统凭据库。</small>
          <button type="submit" class="primary" data-action="setup-save">保存并完成配置 ${icon('check')}</button></div>
      </form>
    </main>
  </div>`;
}
function markFieldError(form, name, message) {
  // Only the offending field is marked; every other input keeps whatever the user typed.
  const el = form.elements[name];
  if (!el) return false;
  const card = el.closest('.setup-card');
  card?.classList.add('invalid');
  el.classList.add('invalid');
  el.focus();
  const line = $('.card-error', card || form);
  if (line) { line.textContent = message; line.hidden = false; }
  return true;
}
function clearSetupErrors(form) {
  form.querySelectorAll('.invalid').forEach(el => el.classList.remove('invalid'));
  form.querySelectorAll('.card-error').forEach(el => { el.hidden = true; el.textContent = ''; });
}
async function saveSetup(b) {
  const form = $('#setup-form');
  clearSetupErrors(form);
  const body = formData(form);
  for (const key of ['clear_zentao', 'clear_gitlab']) body[key] = !!body[key];
  b.disabled = true;
  try {
    const result = await post('connections-save', body);
    state.connections = result.settings;
    state.setup = (await post('setup-state')).setup;
    if (state.setup.ready) {
      notice('配置完成，正在进入工作台。');
      await navigate('home');
      autoSyncAfterLogin();
    } else {
      // Saved, but a credential is still missing. That is progress, not an error: say what is
      // left in the words the cards use, so the user knows which box to fill next.
      const left = [];
      if (!state.setup.zentao) left.push('禅道登录密码');
      if (!state.setup.gitlab) left.push('GitLab 只读 Token');
      notice(left.length ? `地址和账号已保存。再填写${left.join('、')}即可完成配置。` : result.message);
    }
  } catch (error) {
    // Map the server's message onto the field it is about, so only that field is flagged.
    const text = error.message || '';
    const target = /禅道/.test(text) ? 'zentao' : /GitLab|令牌|Token/i.test(text) ? 'gitlab' : '';
    const field = target && (/地址|站点/.test(text) ? SERVICE_META[target].url
      : /账号|用户/.test(text) ? SERVICE_META[target].account : SERVICE_META[target].secret);
    if (!(field && markFieldError(form, field, text))) notice(text, true);
  } finally {
    b.disabled = false;
  }
}
/* ---- 底部状态栏：更新提示、今日/本周/本月工时、当前账号用量与快捷入口（结构取自 Antumi）。 ---- */
const fmtHours = value => {
  const n = Number(value) || 0;
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
};
function workdaysSoFar(today) {
  // 当月已经过去的工作日（周一至周五），用来把本月工时折算成占比参考值。
  const day = new Date(today + 'T00:00:00');
  if (isNaN(day)) return 1;
  let count = 0;
  for (let d = 1; d <= day.getDate(); d++) {
    const wd = new Date(day.getFullYear(), day.getMonth(), d).getDay();
    if (wd !== 0 && wd !== 6) count++;
  }
  return Math.max(1, count);
}
function monthPercent(today) {
  const month = Number(state.usage?.month) || 0;
  return Math.max(0, Math.min(100, Math.round(month / (workdaysSoFar(today) * 8) * 100)));
}
function statusAccount() {
  const accounts = state.accounts?.accounts || [];
  const activeMap = state.accounts?.active || {};
  // A bound row is current when the block points at its id. A virtual row (id === '',「本机登录」)
  // stands in for the tool itself, so it is current whenever that tool has no bound row in use.
  const active = accounts.filter(a => a.id && activeMap[a.agent] === a.id);
  if (active.length) return active[0];
  const used = new Set(Object.entries(activeMap).filter(([, id]) => id).map(([agent]) => agent));
  return accounts.find(a => a.virtual && !used.has(a.agent)) || null;
}
function relativeTime(value) {
  if (!value) return '';
  const at = new Date(value);
  if (isNaN(at)) return '';
  const diff = Math.max(0, (Date.now() - at.getTime()) / 1000);
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} 天前`;
  return `${at.getMonth() + 1}月${at.getDate()}日`;
}
/* 用量悬停卡片：标题 + 进度条 + 明细行，样式复用 .hover-card（data-tip 的富文本版）。 */
function usageTip(account) {
  const usage = account.usage || {};
  const pct = typeof usage.percent === 'number' ? usage.percent : null;
  const live = (account.live?.windows || []).slice().sort((x, y) => (WINDOW_ORDER[x.kind] ?? 9) - (WINDOW_ORDER[y.kind] ?? 9));
  const lines = [];
  lines.push(`${account.agent_name || account.agent || '账号'} · ${account.label || account.email || account.id || ''}`.trim());
  if (live.length) {
    for (const w of live) lines.push(`${WINDOW_LABEL[w.kind] || w.kind}已用 ${Math.round(w.used_percent)}%${w.reset_at ? ` · ${relativeReset(w.reset_at)}` : ''}`);
    if (account.live?.fetched_at) lines.push(agoText(account.live.fetched_at));
    return {pct: live[0].used_percent, lines};
  }
  if (pct !== null) lines.push(`本月已用 ${pct}%`);
  else lines.push(account.live?.reason || '本月用量未统计');
  if (usage.reset_at) lines.push(`额度重置 ${usage.reset_at}`);
  lines.push(usage.updated_at ? `更新于 ${String(usage.updated_at).slice(0, 16).replace('T', ' ')}` : '还没有记录用量');
  return {pct, lines};
}
function statusbar() {
  const usage = state.usage || {today: 0, week: 0, month: 0};
  const brief = state.agents_brief || {updates: 0};
  const updates = Number(brief.updates) || 0;
  const monthPct = monthPercent(state.today);
  const monthTip = [`本月工时占 8h × 当月已过工作日的比例`, `已记录 ${fmtHours(usage.month)}h · ${monthPct}%`, '点击查看今日工时'].join('|');
  return `<footer class="statusbar" role="status" aria-label="状态栏">
    <button type="button" class="sb-brand" data-action="nav" data-id="settings" data-section="agents" data-tip="${h(updates ? `发现 ${updates} 项外部智能体更新 · 点击打开外部智能体设置` : '外部智能体均为最新 · 点击打开外部智能体设置')}">${art('mark')}<span>${updates ? `智能体 ${updates} 项更新` : '智能体'}</span></button>
    <button type="button" id="app-update-indicator" class="sb-item" data-action="nav" data-id="settings" data-section="about" data-tip="检查 AI Work 软件更新">${updateIndicator()}</button>
    <span class="sb-sep" aria-hidden="true"></span>
    <div class="sb-items">
      <button type="button" class="sb-item" data-action="day-open" data-id="${h(state.today)}" data-tip="${h(`今日已记 ${fmtHours(usage.today)}h · 点击打开今日工时`)}"><i class="sb-dot"></i>今日 <b>${h(fmtHours(usage.today))}h</b></button>
      <button type="button" class="sb-item" data-action="nav" data-id="tasks" data-tip="${h(`本周累计 ${fmtHours(usage.week)}h · 点击打开我的任务`)}">本周 <b>${h(fmtHours(usage.week))}h</b></button>
      <span class="sb-item" data-tip="${h(monthTip)}">${meterHTML(monthPct)}本月 <b>${monthPct}%</b><small>（${h(fmtHours(usage.month))}h）</small></span>
      <span class="sb-sep" aria-hidden="true"></span>
      <div id="sb-usage" class="sb-usage"></div>
    </div>
    <span class="sb-spacer"></span>
    <div id="sb-sync" class="sb-sync-status"></div>
    <div class="sb-actions">
      ${mini('day-open','今日工时','clock',data(state.today))}
      ${mini('new','新建任务','plus')}
      <button type="button" class="mini sb-sync" data-action="sync" aria-label="${h(syncing ? '同步中…' : '同步禅道')}" data-tip="${h(syncing ? '正在同步禅道…' : '同步禅道任务')}" ${syncing?'disabled':''}>${icon('sync')}</button>
      ${mini('nav','设置','settings',data('settings'))}
    </div>
  </footer>`;
}
/* Vue mounts for accounts: the status-bar usage strip and the settings → 账号 page both read the
 * same accounts-state through one store, so they can never disagree. The legacy fallback below keeps
 * working when the bundle has not loaded (e.g. a stripped-down build). */
let usageMount = null, accountsMount = null;
function unmountUsage() { if (usageMount) { try { usageMount.unmount(); } catch {} usageMount = null; } }
function unmountAccounts() { if (accountsMount) { try { accountsMount.unmount(); } catch {} accountsMount = null; } }
function accountsPayload() {
  return accountsState ? {...accountsState, refreshing: accountsState.refreshing || ''} : null;
}
function updateAccounts(next) {
  accountsState = next;
  // 6.0: the shared Pinia store is the single source for both the Settings → 账号 page and the status
  // bar's quota strip, so push there first; the per-element mounts only matter for the no-bundle fallback.
  if (appMount) appMount.accounts(accountsPayload());
  if (accountsMount && accountsState) accountsMount.update(accountsPayload());
  if (usageMount && accountsState) usageMount.update(accountsPayload());
}
function mountUsageStrip() {
  unmountUsage();
  const el = $('#sb-usage');
  if (!el) return;
  // Prefer the fresher accounts-state read (the page's source) over the snapshot in state.accounts.
  const payload = accountsState?.accounts ? accountsPayload() : (state.accounts || null);
  if (window.AIWFrontend?.mountUsageStrip) {
    usageMount = window.AIWFrontend.mountUsageStrip(el, icons, payload);
    return;
  }
  el.outerHTML = legacyUsageStripHTML();
}
function legacyUsageStripHTML() {
  const account = statusAccount();
  const accountLabel = account ? (account.label || account.email || account.agent_name || account.agent || '当前账号') : '未绑定账号';
  const accountPct = account && typeof account.usage?.percent === 'number' ? account.usage.percent : null;
  const liveWindows = (account?.live?.windows || []).slice().sort((x, y) => (WINDOW_ORDER[x.kind] ?? 9) - (WINDOW_ORDER[y.kind] ?? 9));
  const liveHTML = liveWindows.map(w => `${h(WINDOW_LABEL[w.kind] || w.kind)}${meterHTML(w.used_percent, 'thin')}<b>${Math.round(w.used_percent)}%</b>`).join('<span class="sb-sep" aria-hidden="true"></span>');
  const liveText = liveWindows.map(w => `${WINDOW_LABEL[w.kind] || w.kind} <b>${Math.round(w.used_percent)}%</b>`).join(' · ');
  const accountUsageHTMLStatus = liveHTML || `${meterHTML(accountPct ?? 0, 'thin')}本月 <b>${accountPct === null ? '未统计' : accountPct + '%'}</b>`;
  const tip = account ? usageTip(account) : null;
  const accountTip = account
    ? [`${account.agent_name || ''} · ${accountLabel}`, liveText ? liveWindows.map(w => `${WINDOW_LABEL[w.kind] || w.kind}已用 ${Math.round(w.used_percent)}%${w.reset_at ? '，' + relativeReset(w.reset_at) : ''}`).join(' · ') : `本月 ${accountPct === null ? '未统计' : accountPct + '%'}`, tip.lines.slice(2).join(' · ') || (liveText ? '' : '点击到「设置 → 账号」记录用量')].filter(Boolean).join('|')
    : '还没有绑定账号。|绑定后底部状态栏会显示当前账号的用量。';
  return `<button type="button" id="sb-usage" class="sb-item" data-action="nav" data-id="settings" data-section="accounts" data-tip="${h(accountTip)}">
        ${icon('account')}账号 <b>${h(accountLabel)}</b> ${accountUsageHTMLStatus}</button>`;
}
/* 6.0：壳层框架（侧栏 / 页面头 / 状态栏）由 Vue 根应用渲染（frontend/src/app + layouts）。
   ``shell()`` 首次调用 ``mountApp`` 挂到 #app，之后只推送快照与当前页，再 ``rendered()`` 后填
   ``#page-actions`` / 周标题。不再 ``app.innerHTML`` 整体重建，所以 Pinia 状态、会话流与已挂载的
   Vue 页面在导航间保持；无 bundle 时回退旧 markup。 */
let appMount = null;
function shellSnapshot() {
  return {
    app: state.app, role: currentRole(), today: state.today, week: state.week, setup: state.setup,
    connections: state.connections, usage: state.usage, tasks: state.tasks, sync: state.sync,
    agents_brief: state.agents_brief, app_update: appUpdate || state.app_update, directory: state.directory,
  };
}
function headerActionsHTML() {
  if (usesRequirements(page)) return '';
  return {
    home: isAdmin() ? button('admin-refresh','刷新总览','sync','quiet') : button('sync',syncing?'同步中…':'同步禅道','sync','',syncing?'disabled':'') + button('nav','进入我的任务','tasks','primary',data('tasks')),
    tasks: button('import','导入任务','enter','quiet') + button('sync',syncing?'同步中…':'同步禅道','sync','',syncing?'disabled':'') + button('day-open','今日工时','clock','quiet',data(state.today)) + button('new','新建任务','plus','primary'),
    bugs:button('bugs-refresh',bugsLoading?'读取中…':'刷新 Bug','sync','quiet',bugsLoading?'disabled':'') + (state.connections.zentao_ready ? button('day-open','今日工时','clock','quiet',data(state.today)) : ''),
    sessions:'',
    profiles:button('profile',isAdmin()?'绑定产品':'新建产品','plus','primary'),
    settings:'',
    overview:button('admin-refresh','刷新总览','sync','quiet'),
    competence:button('competence-export','导出 CSV','notes','quiet') + button('competence-refresh','刷新数据','sync','quiet'),
    company:button('connections-save','保存公司设置','check','primary'),
  }[page] || '';
}
function syncShellProgress() {
  // Reflect the manual ``syncing`` flag on every Vue-rendered sync button (the layout owns them now).
  appMount?.setSyncing(syncing);
}
/* Push the shell's latest snapshot into the Vue root so the frame (status bar: hours, sync time,
   task badge, account usage, agent updates) refreshes without a page switch. Call this after every
   ``state = await load()`` that is not followed by ``shell()`` (background sync, Bug write-back …). */
function syncShellSnapshot() {
  if (!appMount || !state) return;
  appMount.update(shellSnapshot());
  requirementMount?.update(profileRows());
  appMount.setPage(page, currentRouteKey());
}
async function shell() {
  const role = currentRole();
  if (role && state.setup?.ready && window.AIWFrontend?.mountApp) {
    // Vue owns the frame. The content area's Vue instances are dropped before the shell re-fills it.
    unmountAccounts(); unmountUsage(); unmountSyncStrip(); unmountChat(); unmountFeaturePages(); unmountProjects();
    if (!appMount) {
      unmountProjects();
      appMount = window.AIWFrontend.mountApp(app, icons, shellSnapshot());
      // Back / Forward / typed hash: the router guard asks ``leave()`` once; a confirmed change
      // comes back through ``onRouteChanged`` to mount the target page.
      appMount.setRouteHooks(routeGuard, onRouteChanged);
    } else {
      appMount.update(shellSnapshot());
    }
    appMount.setPage(page, currentRouteKey());
    // The frame must exist before the page functions fill #content / #page-actions.
    await appMount.rendered();
    const actions = $('#page-actions');
    if (actions) actions.innerHTML = headerActionsHTML();
    const caption = $('#week-caption');
    if (caption) caption.textContent = page === 'tasks' && currentRole() !== 'dev' ? (weekLabel(viewWeek || state.week) + ((viewWeek || state.week) === state.week ? ' · 本周' : '')) : '';
    syncShellProgress();
    return;
  }
  // ---- legacy fallback (bundle missing / first-run gates): rebuild the whole frame ----
  unmountAccounts();
  unmountUsage();
  unmountSyncStrip();
  unmountChat();
  unmountFeaturePages();
  unmountProjects();
  if (!role || page === 'roles') return rolePicker();
  if (!state.setup?.ready) return setupPage();
  const active = openTaskCount(state.week);
  const nav = (key, symbol, extra='') => `<button type="button" data-action="nav" ${data(key)}
    class="nav ${page === key ? 'active' : ''}">${icon(symbol)}${pages[key]}${extra}</button>`;
  const list = isList();
  const missing = missingCore();
  const settingsDot = missing.length ? '<b class="dot" title="有核心配置未完成"></b>' : '';
  const headerActions = headerActionsHTML();
  app.innerHTML = `<div class="shell${navFolded() ? ' folded' : ''}"><aside>${brand()}
    ${isAdmin() ? `<nav>
      <small>管理视角</small>
      ${nav('delivery','home')}
      ${nav('overview','tasks')}
      ${nav('competence','chart')}
      ${nav('profiles','folder')}
      ${nav('company','link')}
    </nav>` : `<nav>
      <small>工作台</small>
      ${nav('home','home')}
      ${nav('tasks','tasks',`<b id="task-count">${active || ''}</b>`)}
      ${nav('bugs','bug')}
      ${nav('profiles','folder')}
      <small>工作空间</small>
      ${chatsNav()}
    </nav>`}
    <div class="bottom">${nav('settings','settings',settingsDot)}
      <button type="button" class="who ${role}" title="当前角色：${roles[role][0]}（已在本机锁定）">
        <i>${icon(roles[role][3])}</i><span><strong>${roles[role][0]}</strong><small>${isAdmin() ? '管理员视角' : '角色已锁定'}</small></span>
      </button>
    </div>
  </aside>
  <main><header class="page-head"><div class="page-title"><h1>${pages[page]}</h1>${page === 'tasks' && currentRole() !== 'dev' ? `<p class="week-caption">${h(weekLabel(viewWeek || state.week))}${(viewWeek || state.week) === state.week ? ' · 本周' : ''}</p>` : ''}</div><div class="actions">${headerActions}</div></header>
  <div id="content" class="${list ? 'split' : page === 'sessions' ? 'chat-host' : 'scroll'}"></div></main>
  ${statusbar()}</div>`;
  // The shell replaced the whole DOM: re-mount the Vue status-bar strips on the fresh elements.
  mountUsageStrip();
  mountSyncStrip();
}
/* 底部状态栏的「禅道同步」指示：与工作台 / 任务 / Bug 页共用同一个同步 store。 */
let syncMount = null;
function unmountSyncStrip() { if (syncMount) { try { syncMount.unmount(); } catch {} syncMount = null; } }
function mountSyncStrip() {
  unmountSyncStrip();
  const el = $('#sb-sync');
  if (!el) return;
  if (window.AIWFrontend?.mountSyncStatus) {
    syncMount = window.AIWFrontend.mountSyncStatus(el, icons, state.sync || null);
    return;
  }
  el.innerHTML = state.sync?.at ? `<span class="sync-status ok compact" title="${h(syncSummaryText())}">${icon('check')}<span class="sync-text">${h(syncTimeText())}</span></span>` : '';
}
function syncSummaryText() {
  const steps = (state.sync?.steps || {});
  return Object.values(steps).map(s => s?.message || '').filter(Boolean).join(' · ') || '禅道同步';
}
function syncTimeText() {
  const at = state.sync?.at ? new Date(state.sync.at) : null;
  if (!at || Number.isNaN(at.getTime())) return '尚未同步';
  const diff = Date.now() - at.getTime();
  if (diff < 60000) return '刚刚更新';
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前更新`;
  const hhmm = `${String(at.getHours()).padStart(2,'0')}:${String(at.getMinutes()).padStart(2,'0')}`;
  return at.toDateString() === new Date().toDateString() ? `今天 ${hhmm} 更新` : `${at.getMonth()+1}/${at.getDate()} ${hhmm} 更新`;
}
function resetFilters(keepWeek=false) {
  query = project = '';
  scope = 'open';
  if (!keepWeek) viewWeek = state.week;
  rowLimit=80;
}
/* ---- 路由（hash 模式，frontend/src/app/router.ts）------------------------------------------
   导航入口仍是 ``navigate()``：它设置壳层变量后调用 ``syncRoute`` 把 hash 对齐（#tasks/<key>、
   #sessions/<id>、#settings/<section>），由 Vue Router 记录历史。
   浏览器后退 / 前进 / 手输 hash 由 Vue Router 的 ``beforeEach`` 守卫先问一次 ``leave()``：
   用户取消时守卫返回 false，Vue Router 自己恢复原 URL，不触发 ``afterEach``，所以不会重复弹窗、
   也不会出现 URL 与页面不一致。确认离开后才由 ``afterEach`` → ``onRouteChanged`` 挂载目标页面。
   ``shellNavigating``（见 main.ts）在壳层自己写路由时跳过守卫，避免两边互相触发。 */
function routeKey(next, key) {
  if (next === 'settings') return settingsTitle[key] ? key : '';
  // Drawer launch options contain a local path and possibly an external thread id. Keep them in memory.
  if (next === 'sessions' && key?.startsWith('task:') && key.includes('?')) return '';
  return key || '';
}
/* The current selection of the page, as the URL should carry it. */
function currentRouteKey() {
  if (usesRequirements(page)) return requirementKey;
  if (page === 'settings') return settingsSection;
  if (page === 'tasks') return task?.key || tasksPendingKey || '';
  if (page === 'sessions') return chatMount?.currentKey?.() || chatPendingKey || '';
  if (page === 'profiles') return openedProject || '';
  return '';
}
function syncRoute(push) {
  if (!appMount) return;
  const location = window.AIWFrontend.locationFor(page, routeKey(page, currentRouteKey()));
  // Both writes come from ``navigate()`` (which the caller already gated with ``leave()``), so the
  // router's unsaved-changes guard is skipped; the guard only serves Back / Forward / typed hashes.
  const write = push ? appMount.silentPush(location) : appMount.silentReplace(location);
  void write.catch(() => {});
}
/* Browser Back / Forward (or a hash typed by hand) ask the guard before leaving; once the change
   went through, bring the shell in step with it. */
function routeGuard(target) {
  if (!target.page || previewIsOn()) return false;
  if (target.page === page && target.key === currentRouteKey()) return true;
  return leave();
}
async function onRouteChanged(target) {
  if (!target.page) return;
  if (target.page === page && target.key === currentRouteKey()) return;
  await navigate(target.page, target.key);
}
async function navigate(next, key='', creating=false, focusAssistant=false) {
  // 8.0 角色预览期间壳层不切换页面：侧栏按钮由 Vue 布局直接驱动预览 store（见 dispatch 'nav'）。
  if (previewIsOn() && !creating) { appMount?.setPage(next, key); return; }
  if (next === 'delivery' && !isAdmin()) next = 'home';
  if (window.AIWFrontend?.isRequirementPage?.(next) && !usesRequirements(next)) {
    next = 'home'; key = '';
  }
  requirementKey = usesRequirements(next) && next !== 'home' ? key : '';
  clearTimeout(searchTimer);
  generation++;
  const previous = page;
  // The Vue chat screen is torn down before the shell re-renders #content (it detaches its stream).
  if (page === 'sessions' && next !== 'sessions') unmountChat();
  if (page !== next) resetFilters(true);
  page = next;
  if (next === 'settings' && settingsTitle[key]) settingsSection = key;
  // The selection is recorded before the route is written so the URL already carries it.
  if (next === 'tasks') tasksPendingKey = key;
  if (next === 'sessions') chatPendingKey = key;
  if (next === 'profiles') openedProject = key;
  task = null;
  markDirty(false);
  // Leaving the page drops the open task's form; the drawer must not keep a copy of it either.
  discardTaskDrawer();
  // The Vue project list is torn down before the shell re-renders #content.
  unmountProjects();
  unmountChat();
  if (next !== 'sessions' && modal.dataset.type === 'login') closeModal(true);
  // Keep the URL in step (hash deep links: #tasks/<key>, #settings/<section> …). ``push`` when the
  // user moved to another page (so Back / Forward work), ``replace`` for an in-page selection change.
  syncRoute(!creating && previous !== next);
  await shell();
  // Before the first-run setup is complete there is nothing to navigate to.
  if (!currentRole() || page === 'roles' || !state.setup?.ready) return;
  if (creating) return;
  if (page === 'delivery' && isAdmin()) {
    const content = $('#content');
    if (!window.AIWFrontend?.mountDelivery) {
      content.textContent = '交付看板需要新版前端资源，请更新应用或重新构建前端。';
      return;
    }
    content.innerHTML = '<div id="delivery-vue"></div>';
    deliveryMount = window.AIWFrontend.mountDelivery($('#delivery-vue'), {
      transport: featureTransport,
      pickDirectory: async () => (await request('/api/work-tasks/choose-directory', {start:''})).path || '',
      summarize: async (text, token) => (await post('delivery-summary', {facts:JSON.parse(text), workflow_token:token})).text
    });
    return;
  }
  if (usesRequirements(page)) return showRequirements(focusAssistant);
  if (isList()) return showList(key);
  if (page === 'home' || page === 'overview') {
    if (isAdmin()) {
      $('#content').innerHTML = '<div class="skeleton"><div class="bone title"></div><div class="card"></div><div class="card"></div></div>';
      try { await loadOverview(); } catch (error) { notice(error.message, true); }
      if (page === 'home' || page === 'overview') showOverview();
      return;
    }
    if (page === 'overview') return navigate('home');
    // 工作台由 Vue 渲染：先挂载（自带骨架），再由模块自己读取 pipeline / Bug；能力评分仍走旧接口。
    showHome();
    if (!scoreLoading && !scores) {
      try { await loadScores(); } catch (error) { scores = {error: error.message}; }
      if (page === 'home') showHome({scoresOnly: true});
    }
    return;
  }
  if (page === 'company') return showCompany();
  if (page === 'competence') {
    // The capability view is heavy (one ZenTao request per period, up to ~90s): keep what we
    // already have and only re-read when the user explicitly refreshes or changes the period.
    $('#content').innerHTML = '<div class="skeleton"><div class="bone title"></div><div class="card"></div><div class="card"></div></div>';
    if (!competence || competence.error) await loadCompetence();
    if (page === 'competence') showCompetence();
    return;
  }
  if (page === 'score') {
    if (!state.connections.zentao_ready) return showScore();
    // Coming from another page (the home card) means "my score"; drop any filter kept from a previous visit.
    const fresh = previous !== 'score';
    if (fresh) { scoreAccount = ''; scorePeriod = 'quarter'; }
    // The home card already holds my quarterly score, so reuse it instead of asking ZenTao again.
    const cached = scores && !scores.error && scores.account === (state.connections.zentao_user || '') && !scores.custom;
    if (!cached && (fresh || scoreLoading || !scores || scores.error)) {
      showScore();
      try { await loadScores(); } catch (error) { scores = {error: error.message}; }
      if (page === 'score') showScore();
      return;
    }
    return showScore();
  }
  if (page === 'bugs') return showBugs();
  if (page === 'reports') return showReports();
  if (page === 'sessions') return showSessions(key);
  if (page === 'profiles') return key && projectById(key) ? showProject(key) : showProfiles();
  if (page === 'settings') {
    if (settingsSection === 'skills' && !library) {
      // Vue layout has no #content on this screen; the loading line goes into the section body.
      const host = $('#settings-body') || $('#content');
      if (host) host.innerHTML = loading('正在读取规范…');
      await readLibrary();
    }
    if (page === 'settings') return showSettings();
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
/* ---- 管理端 · 产品 → 节点 → 任务流转 ------------------------------------------------
   Data comes from ZenTao itself (admin-overview), not from local profiles: the admin sees every
   product, every execution under it, and each execution's tasks laid out on the same six stages
   the task page uses. ``adminProduct`` remembers which product is open. */
let adminProduct = '';
function loadOverview(product = adminProduct) {
  return post('admin-overview', {product}).then(data => { overview = data; return data; });
}
function showOverview() {
  const today = overview?.today || state.today;
  const products = overview?.products || [], flow = overview?.flow || [], selected = overview?.product;
  const stageOrder = Object.keys(stages);
  const open = selected ? products.findIndex(p => p.id === selected.id) : -1;
  const stuckTotal = flow.filter(f => f.stuck).length;
  const productRow = (p, i) => `<button type="button" class="product-row${selected?.id === p.id ? ' active' : ''}" data-action="admin-product" ${data(p.id)}
      title="${h(p.name)}${p.overdue ? ' · ' + p.overdue + ' 个节点逾期' : ''}${p.error ? ' · ' + h(p.error) : ''}">
    <span class="product-dot ${h(p.raw_status)}"></span>
    <span class="product-body"><strong>${h(p.name)}</strong><small>${p.error ? h(p.error) : `${p.executions?.length ?? 0} 个节点${p.open ? ' · ' + p.open + ' 个进行中' : ''}${p.bound_profile ? ' · 已绑定' : ''}`}</small></span>
    ${p.overdue ? '<b class="ov-flag" title="有节点逾期">' + p.overdue + '</b>' : ''}
    ${i === open ? icon('chevron') : ''}
  </button>`;
  const executionHead = f => `<div class="swim-head"><strong>${h(f.name)}</strong>
      <small>${f.status === 'closed' || f.status === 'done' ? '已结束' : f.begin || f.end ? h(f.begin || '?') + ' → ' + h(f.end || '?') : '周期未定'} · ${f.done}/${f.total} 完成 · ${f.hours}h</small>
      ${f.stuck ? `<span class="stuck-tag" title="卡点：${h(f.stuck.name)}（${stages[f.stuck.stage] || f.stuck.stage}${f.stuck.deadline && !f.stuck.deadline.startsWith('0000') ? ' · 截止 ' + f.stuck.deadline : ''}${f.stuck.owner ? ' · ' + f.stuck.owner : ''}）">卡点 ${h(f.stuck.name)}</span>` : ''}
      ${f.bound ? `<span class="tag dev" title="本工作台已绑定该节点">已绑定</span>` : ''}
      <a class="text" href="${h(f.url)}" target="_blank" rel="noopener">${icon('external')}禅道</a></div>`;
  const swimlane = f => `<div class="swim-row">
      ${executionHead(f)}
      <div class="swim-lanes">${stageOrder.map(stage => `
        <div class="swim-cell" data-stage="${stage}">
          ${(f.lanes[stage] || []).slice(0, 12).map(card => `
            <button type="button" class="lane-card ${stage} ${f.stuck && f.stuck.id === card.id ? 'stuck' : ''}" data-action="flow-task" ${data(card.id)}
              title="${h(card.name)} · ${stages[stage]}${card.assignee ? ' · ' + h(card.assignee) : ''}${card.deadline && !card.deadline.startsWith('0000') ? ' · 截止 ' + card.deadline : ''}">
              <span class="lane-name">${h(card.name)}</span>
              <small>${card.assignee ? h(card.assignee) : ''}${card.deadline && !card.deadline.startsWith('0000') && card.deadline < today ? ' · <b class="late">已过期</b>' : card.deadline && !card.deadline.startsWith('0000') ? ' · 截 ' + h(card.deadline.slice(5)) : ''}</small>
            </button>`).join('') || '<span class="lane-empty">·</span>'}
          ${(f.lanes[stage] || []).length > 12 ? `<small class="lane-more">还有 ${f.lanes[stage].length - 12} 项</small>` : ''}
        </div>`).join('')}</div>
    </div>`;
  const stageTotals = stageOrder.map(stage => flow.reduce((n, f) => n + (f.lanes[stage]?.length || 0), 0));
  $('#content').innerHTML = `<div class="page project-page admin-flow">
    ${!overview ? `<div class="skeleton"><div class="bone title"></div><div class="card"></div><div class="card"></div></div>` : `
    <div class="admin-layout">
      <aside class="product-tree"><div class="between"><h2>产品</h2><small>${today} · ${products.length} 个</small></div>
        <p class="hint">从禅道实时读取。点击产品查看其下节点的任务流转。</p>
        ${products.length ? `<div class="product-list">${products.map(productRow).join('')}</div>`
          : '<p class="empty-line">禅道里还没有产品。</p>'}
      </aside>
      <div class="admin-main">
        ${!selected ? `<section class="settings stack"><h2>选择一个产品</h2><p>左侧是禅道的全部产品。选中后这里会按节点列出任务流转，并标出卡点（截止日已过或 3 天未动）。</p></section>` : `
        <section class="settings stack small-gap"><div class="between"><div>
            <h2>${h(selected.name)} <a class="text" href="${h(selected.url)}" target="_blank" rel="noopener">${icon('external')}在禅道打开</a></h2>
            <small>${selected.executions?.length ?? 0} 个节点 · ${selected.open} 个进行中${selected.overdue ? ` · <b class="ov-flag">${selected.overdue} 个逾期</b>` : ''}${stuckTotal ? ` · <span class="stuck-tag">${stuckTotal} 个卡点</span>` : ''}</small></div>
          ${selected.bound_profile ? `<button type="button" class="quiet" data-action="project-open" ${data(selected.bound_profile)}>${icon('folder')}本机产品配置</button>` : '<small class="hint">尚未在本工作台绑定</small>'}
        </div>
        <div class="stage-summary">${stageOrder.map((stage, i) => `<span class="stage-pill ${stage}"><i>${stageTotals[i]}</i>${stages[stage]}</span>`).join('')}</div></section>
        ${flow.length ? `<div class="swim-heads">${stageOrder.map(stage => `<span class="swim-col-name" data-stage="${stage}">${stages[stage]}</span>`).join('')}</div>
          ${flow.map(swimlane).join('')}`
          : '<section class="settings stack"><p class="empty-line">该产品下还没有节点。</p></section>'}`}
      </div>
    </div>`}
  </div>`;
}
function showCompany() {
  const c = state.connections;
  $('#content').innerHTML = `<form id="settings" class="page settings-page">
    <section class="settings stack"><h2>公司固定连接</h2>
      <p>这里维护全公司共用的站点地址与账号。保存后对所有角色生效。</p></section>
    <section class="settings stack"><div class="between"><h2>禅道</h2>${button('test','测试连接','link','',data('zentao'))}</div>
      <div class="grid">${input('zentao_url','站点地址',c.zentao_url,'https://…')}
      ${input('zentao_account','登录账号',c.zentao_account,'填写账号','autocomplete="off"')}</div>
      <p class="hint">可粘贴「我的地盘」的 /my 地址，保存时会自动去掉页面路径。</p>
      ${input('zentao_password','登录密码','',c.has_password?'已配置，留空保留凭据':'保存在本机系统凭据库','type="password" autocomplete="new-password"')}
      ${c.zentao_stored ? `<label class="tick"><input name="clear_zentao" type="checkbox">移除已保存的系统凭据</label>`:''}
    </section>
    <section class="settings stack"><div class="between"><h2>GitLab</h2>${button('test','测试连接','link','',data('gitlab'))}</div>
      <div class="grid">${input('gitlab_url','站点根地址',c.gitlab_url,'https://…')}
      ${input('gitlab_account','登录账号',c.gitlab_account,'填写账号','autocomplete="off"')}</div>
      ${input('gitlab_token','只读 API Token','',c.has_token?'已配置，留空保留凭据':'保存在本机系统凭据库','type="password" autocomplete="new-password"')}
      ${c.gitlab_stored ? `<label class="tick"><input name="clear_gitlab" type="checkbox">移除已保存的系统凭据</label>`:''}
    </section>
    <section class="settings stack"><h2>代码与提交身份（全员默认）</h2>
      ${folderField('git_root','代码根目录',c.git_root,'多个仓库所在的父目录，可选')}
      <div class="grid">${input('git_name','提交者姓名',c.git_name,'默认使用仓库配置')+input('git_email','提交者邮箱',c.git_email,'默认使用仓库配置')}</div></section>
    <section class="settings stack"><h2>飞书发布</h2>
      ${input('feishu_webhook','飞书自定义机器人 Webhook',c.feishu_webhook || '','https://open.feishu.cn/open-apis/bot/v2/hook/…','autocomplete="off"')}
      <p class="hint">在飞书群「设置 → 群机器人 → 添加自定义机器人」获取。仅保存在本机，发布前仍需人工确认。</p></section>
    <div class="between"><small>本机数据 · ${h(state.directory)}</small>${button('connections-save','保存公司设置','check','primary')}</div></form>`;
}
/* ---- 能力视图 · 管理员看全公司（排名 / 按角色 / 按项目 / 趋势 / 个人明细） ---- */
/* Data comes from one ZenTao scoring request that already carries everybody, so ranking and the
   per-role / per-project breakdowns need no extra round trips. Only a person's own metric detail
   is fetched on demand (it is a second endpoint that costs 1–3s each). */
let competence = null, competenceLoading = false, competencePeriod = 'quarter';
let competenceTab = 'overview', competenceQuery = '', competenceRole = '', competenceDetail = null, competenceDetailLoading = false;
/* Filters shared by every tab (the same set ZenTao's team page offers): period type, which period
   ("current" = the one still running, month-to-date etc.), project scope and role. */
let competenceScope = 'latest', competenceProject = '', competenceProjectList = [], competenceProjectName = '';
const competenceTabs = [['overview','总览'],['roles','按角色'],['projects','按项目'],['trend','趋势'],['person','个人明细']];
const ROLE_NAMES = {Development:'研发', Product:'产品', Test:'测试', UI:'UI', Dev:'研发', QA:'测试', PM:'项目经理', TD:'技术总监', top:'高管', others:'其他'};
const roleLabel = role => ROLE_NAMES[role] || role || '未分组';
const pct = (part, whole) => whole ? Math.round(part / whole * 100) : 0;
const fmt1 = value => typeof value === 'number' && isFinite(value) ? value.toFixed(1) : '—';
/* ZenTao returns metric values as "1.2", "98%" or "/"; keep only what parses as a number. */
const num = value => {
  if (typeof value === 'number') return isFinite(value) ? value : null;
  const match = String(value ?? '').match(/^\s*(-?[\d.]+)\s*%?\s*$/);
  return match ? Number(match[1]) : null;
};
/* A closed period is scored by ZenTao; the still-running one is a locally computed reference. */
async function loadCompetence(options = {}) {
  if (competenceLoading) return competence;
  const period = options.period || competencePeriod;
  const scope = options.scope || competenceScope;
  const project = options.project !== undefined ? options.project : competenceProject;
  competenceLoading = true;
  try {
    const result = await post('zentao-competence', {period, trend: 4, project: project || undefined, current: scope === 'current' || undefined});
    competence = result && result.error ? result : Object.assign(result, {loaded: Date.now()});
    competencePeriod = period; competenceScope = scope; competenceProject = project || '';
    if (competence && !competence.error) {
      competenceDetail = null;
      // The project list (id → name) comes with every full response; keep it for the filter dropdown.
      if (Array.isArray(competence.projects)) {
        competenceProjectList = competence.projects.map(p => [String(p.id), p.name]);
        competenceProjectName = competenceProject ? (competence.projects.find(p => String(p.id) === competenceProject) || {}).name || '' : '';
      }
    }
  } catch (error) {
    competence = {error: error.message};
  } finally {
    competenceLoading = false;
  }
  return competence;
}
/* Metric keys in display order, with the Chinese names ZenTao gives them (fallback when absent). */
const METRIC_NAMES = {TaskCompletionPerUnitTime:'任务完成效率', TaskCompletionGrowthRate:'任务按时完成率', TaskOnTimeCompletionRate:'任务按时完成率',
  TaskReworkRate:'任务返工率', CodingDefectRate:'代码缺陷密度', BugNonOneTimeResolutionRate:'Bug 非一次性解决率', AIAssistedTaskRate:'AI 辅助任务率'};
function competenceMetrics(view) {
  // Prefer the union the backend merged across roles; fall back to the first person's metadata.
  if (Array.isArray(view.metrics) && view.metrics.length) {
    return view.metrics.map(m => ({key: m.key, name: m.name || METRIC_NAMES[m.key] || m.key, dimension: m.dimension || '',
      roles: m.roles || {}, scored: m.scored !== false}));
  }
  const order = view.metric_order || Object.keys(METRIC_NAMES);
  const sample = (view.people || []).find(p => p.metrics && Object.keys(p.metrics).length);
  return order.map(key => {
    const metric = sample && sample.metrics[key] || {};
    return {key, name: metric.name || METRIC_NAMES[key] || key, dimension: metric.dimension || ''};
  });
}
/* Bars for one row of metric scores: each cell is a thin track with the value printed centred. */
function metricBarCell(score, max = 100) {
  if (typeof score !== 'number' || score <= 0) return '<div class="cv-bar na"><span>—</span></div>';
  const lvl = scoreLevel(score);
  return `<div class="cv-bar ${lvl[2]}" title="${fmt1(score)}"><i style="width:${Math.max(score, 3)}%"></i><span>${fmt1(score)}</span></div>`;
}
function levelChip(score) {
  const lvl = scoreLevel(score);
  return `<span class="cv-level ${lvl[2]}">${lvl[1]}</span>`;
}
/* One compact filter bar for every tab, mirroring ZenTao's team page: period type (月/季/年),
   which period (latest closed ones + "本期" = the running one, computed to date), project scope
   and a 查询 button. Changing anything marks the bar dirty; 查询 re-reads. */
function competenceHead() {
  const view = competence && !competence.error ? competence : null;
  const period = view ? view.period : null;
  const periods = [['month','月度'],['quarter','季度'],['year','年度']];
  const closed = view && !view.custom ? period : null;
  const scopeOptions = [['current', `本期（进行中）${period && view.custom ? ' · 至 ' + (view.period.end || '').slice(5).replace('-', '/') : ''}`],
                        ['latest', closed ? scoreLabel(period) : '最近已出分周期']];
  const projectOptions = [['', '全部项目']].concat(competenceProjectList);
  return `<nav class="crumbs" aria-label="面包屑"><button type="button" data-action="nav" ${data('home')}>${icon('home')}项目总览</button>
    <span class="sep">/</span><span class="current">能力视图</span></nav>
    <div class="between score-page-head"><div><p class="eyebrow">${h(period ? scoreLabel(period) + (view && view.custom ? ' · 参考分' : '') : '能力视图')}</p>
      <h2>团队能力视图</h2></div></div>
    <form class="cv-filters" data-form="competence" onsubmit="return false">
      <label class="cv-filter"><small>周期类型</small><div class="scopes cv-seg" role="tablist">${periods.map(([id, label]) =>
        button('competence-period', label, '', id === competencePeriod ? 'current' : '', data(id) + (competenceLoading ? ' disabled' : ''))).join('')}</div></label>
      <label class="cv-filter"><small>周期</small><select class="cv-select" data-action="competence-scope" aria-label="选择周期" ${competenceLoading ? 'disabled' : ''}>${scopeOptions.map(([id, label]) =>
        `<option value="${id}" ${id === competenceScope ? 'selected' : ''}>${h(label)}</option>`).join('')}</select></label>
      <label class="cv-filter"><small>项目</small><select class="cv-select" data-action="competence-project" aria-label="选择项目" ${competenceLoading ? 'disabled' : ''}>${projectOptions.map(([id, label]) =>
        `<option value="${h(id)}" ${id === competenceProject ? 'selected' : ''}>${h(label)}</option>`).join('')}</select></label>
      <label class="cv-filter"><small>角色</small><select class="cv-select" data-action="competence-role" aria-label="选择角色"><option value="">全部角色</option>${Object.keys(view ? view.role_totals : {}).sort().map(r =>
        `<option value="${h(r)}" ${r === competenceRole ? 'selected' : ''}>${h(roleLabel(r))}</option>`).join('')}</select></label>
      ${button('competence-apply', competenceLoading ? '读取中…' : '查询', 'search', 'primary', competenceLoading ? 'disabled' : '')}
    </form>
    ${competenceLoading ? `<div class="score-loading"><span class="spinner"></span><span>正在读取${competenceScope === 'current' ? '本期实时数据（逐人读取，约 1–2 分钟）' : '全公司评分'}…</span></div>` : ''}
    ${view && view.custom ? `<p class="hint cv-partial">本期尚未结束，禅道未正式出分。以下为按 ${h(scoreLabel(view.baseline_period || view.period))} 基线计算的<b>参考分</b>（${h(view.period.start)} 至 ${h(view.period.end)}），不参与正式排名。</p>` : ''}`;
}
function competenceTotals(view) {
  const t = view.totals;
  return `<div class="cv-totals">
    <div class="cv-total"><small>全公司均分</small><strong>${fmt1(t.score)}</strong><em>${t.people} 人</em></div>
    ${[['excellent','优秀',t.excellent],['good','良好',t.good],['average','一般',t.average],['poor','待提升',t.poor]].map(([id, label, count]) =>
      `<div class="cv-total ${id}"><small>${label}</small><strong>${count}</strong><em>${pct(count, t.people)}%</em></div>`).join('')}
    <div class="cv-total ai"><small>使用 AI 辅助</small><strong>${t.ai_users}</strong><em>${pct(t.ai_users, t.people)}% 的员工</em></div>
  </div>
  <div class="cv-dist" role="img" aria-label="等级分布">${[['excellent',t.excellent],['good',t.good],['average',t.average],['poor',t.poor]].map(([id, count]) =>
    `<i class="${id}" style="width:${pct(count, t.people)}%" title="${scoreLevels.find(l => l[2] === id)[1]} ${count} 人"></i>`).join('')}</div>`;
}
function competenceOverview(view) {
  const roles = Object.entries(view.role_totals || {}).sort((a, b) => b[1].score - a[1].score);
  const dims = Object.entries(view.dimension_totals || {});
  const top = (view.people || []).slice(0, 10);
  return `<div class="cv-grid-2">
    <section class="tile cv-card"><div class="between"><h3>等级分布</h3><small>${view.totals.people} 人</small></div>${competenceTotals(view)}</section>
    <section class="tile cv-card"><div class="between"><h3>各角色均分</h3><small>按角色</small></div>
      <div class="cv-role-list">${roles.map(([role, bucket]) => `<button type="button" class="cv-role" data-action="competence-role" ${data(role)}>
        <span class="cv-role-name">${h(roleLabel(role))}<small>${bucket.count} 人</small></span>
        ${metricBarCell(bucket.score)}${levelChip(bucket.score)}</button>`).join('') || '<p class="empty-line">暂无角色数据</p>'}</div>
      <p class="hint">点击角色可查看该角色的维度对比。</p></section>
  </div>
  <section class="tile cv-card"><div class="between"><h3>维度均分</h3><small>全公司</small></div>
    <div class="cv-dims">${dims.map(([dim, slot]) => `<div class="cv-dim"><small>${h(dim)}</small>${metricBarCell(slot.score)}<em>${slot.count} 人有数据</em></div>`).join('') || '<p class="empty-line">暂无维度数据</p>'}</div></section>
  <section class="tile cv-card"><div class="between"><h3>前十名</h3>${button('competence-tab','查看全部排名','arrow','text',data('person'))}</div>
    <ol class="cv-top">${top.map(p => `<li><button type="button" data-action="competence-person" ${data(p.account)}>
      <span class="cv-rank ${p.rank <= 3 ? 'medal' : ''}">${p.rank}</span><span class="cv-avatar">${h((p.name || '?').slice(-2))}</span>
      <span class="cv-name">${h(p.name)}<small>${h(roleLabel(p.role))}${p.projects.length ? ' · ' + h(p.projects.slice(0, 2).join('、')) + (p.projects.length > 2 ? ` 等 ${p.projects.length} 个项目` : '') : ''}</small></span>
      <b class="cv-score ${scoreLevel(p.score)[2]}">${fmt1(p.score)}</b>${levelChip(p.score)}</button></li>`).join('')}</ol></section>`;
}
function competenceRoles(view) {
  const metrics = competenceMetrics(view);
  const roles = Object.entries(view.role_totals || {}).sort((a, b) => b[1].score - a[1].score);
  const dims = [...new Set(metrics.map(m => m.dimension).filter(Boolean))];
  // The role × dimension matrix ZenTao draws as red bars: mean score per metric within the role.
  const matrix = dims.map(dim => {
    const cells = metrics.filter(m => m.dimension === dim);
    return `<div class="cv-matrix-row"><div class="cv-matrix-label">${h(dim)}</div>
      ${roles.map(([role, bucket]) => {
        const scores = cells.filter(m => !m.roles || m.roles[role]).map(m => bucket.metrics[m.key]?.score).filter(s => typeof s === 'number');
        const mean = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null;
        return `<div class="cv-matrix-cell" title="${h(roleLabel(role))} · ${h(dim)}"><small>${h(roleLabel(role))} · ${bucket.count} 人</small>${metricBarCell(mean)}</div>`;
      }).join('')}</div>`;
  }).join('');
  const focus = competenceRole && view.role_totals[competenceRole] ? competenceRole : (roles[0] || [])[0] || '';
  const focusBucket = view.role_totals[focus] || {metrics: {}, count: 0, score: 0};
  // Each role has its own metric set; compare only the metrics the focused role actually scores,
  // and skip reference metrics (weight 0) which never have a score.
  const rolesMetrics = metrics.filter(m => !(m.roles && Object.keys(m.roles).length) || m.roles[focus]);
  const scoredMetrics = rolesMetrics.filter(m => m.scored !== false);
  return `<section class="tile cv-card"><div class="between"><h3>角色能力得分</h3><small>维度 × 角色 · 均分</small></div>
    <div class="cv-matrix-head"><div></div>${roles.map(([role, bucket]) => `<div><strong>${h(roleLabel(role))}</strong><small>${bucket.count} 人 · 均分 ${fmt1(bucket.score)}</small></div>`).join('')}</div>
    ${matrix || '<p class="empty-line">暂无角色数据</p>'}</section>
  <div class="cv-grid-2">
    <section class="tile cv-card"><div class="between"><h3>角色指标对比</h3>
      <select class="cv-select" data-action="competence-role" aria-label="选择角色">${roles.map(([role]) => `<option value="${h(role)}" ${role === focus ? 'selected' : ''}>${h(roleLabel(role))}</option>`).join('')}</select></div>
      <div class="cv-metric-rows">${scoredMetrics.map(m => `<div class="cv-metric-row"><small title="${h(m.name)}"><b>${h(m.name.replace(/（.*$/, ''))}</b><em>${h(m.dimension)}</em></small>
        ${roles.map(([role, bucket]) => `<div class="cv-metric-col" title="${h(roleLabel(role))}">${metricBarCell(bucket.metrics[m.key]?.score)}</div>`).join('')}</div>`).join('')}</div>
      <p class="hint">每行是一个指标，每列是一个角色；条形长度为该角色在此指标上的均分。</p></section>
    <section class="tile cv-card"><div class="between"><h3>${h(roleLabel(focus))} · 维度构成</h3><small>${focusBucket.count} 人</small></div>
      ${dims.map(dim => {
        const scores = metrics.filter(m => m.dimension === dim).map(m => focusBucket.metrics[m.key]?.score).filter(s => typeof s === 'number');
        const mean = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null;
        return `<div class="cv-dim"><small>${h(dim)}</small>${metricBarCell(mean)}</div>`;
      }).join('')}
      ${competenceRole ? `<p class="hint">${button('competence-persons','查看该角色成员','arrow','text',data(competenceRole))}</p>` : ''}</section>
  </div>`;
}
function competenceProjects(view) {
  const projects = view.projects || [];
  const people = view.people || [];
  const metrics = competenceMetrics(view);
  const dims = [...new Set(metrics.map(m => m.dimension).filter(Boolean))];
  const scoped = !!competenceProject;
  // Per project, the "项目综合能力" cards show one representative metric per dimension
  // (the same choice ZenTao makes) with the mean current value across the project's people.
  const projectMetric = (project, dim) => {
    // Prefer a scored metric shared by the most roles (e.g. 任务完成效率), never a weight-0 reference.
    const candidates = metrics.filter(m => m.dimension === dim && m.scored !== false);
    const key = (candidates.find(m => /PerUnitTime/.test(m.key)) || candidates[0] || {}).key;
    if (!key) return null;
    const members = people.filter(p => p.projects.includes(project.name));
    const values = members.map(p => num(p.metrics[key]?.value)).filter(v => v !== null);
    const scores = members.map(p => p.metrics[key]?.score).filter(v => typeof v === 'number' && v > 0);
    return {key, name: metrics.find(m => m.key === key).name, value: values.length ? values.reduce((a, b) => a + b, 0) / values.length : null,
            score: scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null, count: values.length};
  };
  const unit = key => /Rate|Growth/.test(key) && ! /PerUnitTime/.test(key) ? '%' : '';
  const nameOf = p => `<button type="button" class="cv-link" data-action="competence-project-open" ${data(String(p.id))} title="查看 ${h(p.name)} 的能力视图">${h(p.name)}</button>`;
  return `<section class="tile cv-card"><div class="between"><h3>项目综合能力</h3><small>按项目参与人员均分${scoped ? ' · 已筛选' : ''}</small></div>
    <div class="cv-project-cards">${projects.slice(0, 12).map(project => `<article class="cv-project${String(project.id) === competenceProject ? ' is-current' : ''}">
      <header><strong>${nameOf(project)}</strong><small>${project.count} 人 · 均分 <b>${fmt1(project.score)}</b></small></header>
      ${dims.map(dim => { const m = projectMetric(project, dim); if (!m) return '';
        return `<div class="cv-pm"><small>${h(m.name.replace(/（.*$/, ''))}</small><strong>${m.value === null ? '—' : (Math.round(m.value * 100) / 100) + unit(m.key)}</strong>${metricBarCell(m.score)}</div>`; }).join('')}
    </article>`).join('') || '<p class="empty-line">暂无项目数据</p>'}</div>
    <p class="hint">点击项目名称可只看该项目成员；每个维度显示该维度第一个指标的当前均值。</p></section>
  <section class="tile cv-card"><div class="between"><h3>项目排名</h3><small>${projects.length} 个项目</small></div>
    <div class="ov-table" role="table">${projects.map((p, i) => `<div class="ov-row cv-project-row${String(p.id) === competenceProject ? ' is-current' : ''}" role="row">
      <div class="ov-name"><strong>${i + 1}. ${nameOf(p)}</strong><small>${p.count} 人参与</small></div>
      <div class="ov-progress"><div class="stage-track"><i class="${scoreLevel(p.score)[2]}" style="width:${Math.max(p.score, 3)}%"></i></div><small>${fmt1(p.score)}</small></div>
      <div class="cv-project-people">${people.filter(x => x.projects.includes(p.name)).slice(0, 6).map(x => `<button type="button" class="cv-person-chip" data-action="competence-person" ${data(x.account)} title="${h(x.name)} · ${fmt1(x.score)}">${h(x.name)}</button>`).join('')}${p.count > 6 ? `<small>等 ${p.count} 人</small>` : ''}</div>
    </div>`).join('')}</div></section>`;
}
function competenceTrend(view) {
  const points = view.trend || [];
  const metrics = competenceMetrics(view);
  const dims = [...new Set(metrics.map(m => m.dimension).filter(Boolean))];
  if (points.length < 2) return `<section class="tile cv-card"><p class="empty-line">趋势至少需要两个周期，禅道目前只返回了 ${points.length} 个。</p></section>`;
  const labels = points.map(p => scoreLabel(p.period));
  // Scores cluster in 50–100; start the Y axis at 50 so a 2-point move is visible.
  const floor = 50;
  const line = (values, cls) => {
    const pts = values.map((v, i) => `${(i / (values.length - 1)) * 100},${100 - (typeof v === 'number' ? Math.max(v, floor) - floor : 0) * (100 / (100 - floor))}`).join(' ');
    return `<polyline class="${cls}" points="${pts}" vector-effect="non-scaling-stroke"/>`;
  };
  const meanSeries = points.map(p => p.totals.score);
  const dimSeries = dims.map(dim => ({dim, values: points.map(p => p.dimensions[dim]?.score ?? null)}));
  return `<section class="tile cv-card"><div class="between"><h3>总分与维度走势</h3><small>${h(labels[0])} → ${h(labels[labels.length - 1])}</small></div>
    <div class="cv-trend">
      <div class="cv-trend-chart"><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="趋势图">
        ${[60, 70, 80, 90].map(y => `<line class="grid" x1="0" x2="100" y1="${(100 - y) * 2}" y2="${(100 - y) * 2}"/>`).join('')}
        ${line(meanSeries, 'mean')}${dimSeries.map((d, i) => line(d.values, `dim d${i}`)).join('')}
      </svg><div class="cv-trend-y">${[100, 90, 80, 70, 60, 50].map(v => `<span>${v}</span>`).join('')}</div><div class="cv-trend-x">${labels.map(l => `<span>${h(l.replace(/^\d{4} 年/, ''))}</span>`).join('')}</div></div>
      <div class="cv-legend"><span class="mean">全公司均分</span>${dims.map((d, i) => `<span class="d${i}">${h(d)}</span>`).join('')}</div>
    </div></section>
  <section class="tile cv-card"><div class="between"><h3>逐期数据</h3></div>
    <div class="cv-trend-table"><div class="cv-trend-row head"><span>周期</span><span>均分</span><span>人数</span><span>优秀</span>${dims.map(d => `<span>${h(d)}</span>`).join('')}</div>
      ${points.map(p => `<div class="cv-trend-row"><span>${h(scoreLabel(p.period))}</span><b>${fmt1(p.totals.score)}</b><span>${p.totals.people}</span><span>${p.totals.excellent}</span>${dims.map(d => `<span>${fmt1(p.dimensions[d]?.score)}</span>`).join('')}</div>`).join('')}</div></section>`;
}
function competencePersons(view) {
  const people = view.people || [];
  const needle = competenceQuery.trim().toLowerCase();
  const role = competenceRole;
  const project = competenceProject ? (competence.projects || []).find(p => String(p.id) === competenceProject) : null;
  const rows = people.filter(p => (!role || p.role === role) &&
    (!needle || [p.name, p.account, p.role, ...p.projects].join(' ').toLowerCase().includes(needle)));
  const shown = rows.slice(0, 200);
  return `<section class="tile cv-card">
    <div class="between cv-list-head"><div class="cv-list-title"><h3>${project ? h(project.name) + ' · ' : ''}个人明细</h3><small>${rows.length} 人${rows.length > shown.length ? `<span class="cv-more">，显示前 ${shown.length}</span>` : ''}</small></div>
      <div class="cv-list-tools">${search('搜索姓名、账号或项目')}</div></div>
    <div class="cv-table" role="table"><div class="cv-row head" role="row"><span>#</span><span>姓名</span><span>角色</span><span>项目</span><span>总分</span><span>等级</span></div>
      ${shown.map(p => `<button type="button" class="cv-row" role="row" data-action="competence-person" ${data(p.account)}>
        <span class="cv-rank ${p.rank <= 3 ? 'medal' : ''}">${p.rank}</span><span class="cv-name"><b>${h(p.name)}</b><small>${h(p.account)}</small></span>
        <span>${h(roleLabel(p.role))}</span><span class="cv-clip" title="${h(p.projects.join('、'))}">${h(p.projects.slice(0, 2).join('、'))}${p.projects.length > 2 ? ` 等 ${p.projects.length} 个` : ''}</span>
        <b class="cv-score ${scoreLevel(p.score)[2]}">${fmt1(p.score)}</b>${levelChip(p.score)}</button>`).join('') || '<p class="empty-line">没有符合条件的人员。</p>'}</div>
  </section>`;
}
/* Per-person detail: 7 metric cards with value / μ / σ / Z / direction and the calculation prose.
   Reuses the existing zentao-scores endpoint (one request per person, cached per account). */
/* Keyed by the filter set so switching period / project never shows a stale detail. */
const competenceDetailCache = {};
async function loadCompetencePerson(account) {
  const key = `${competencePeriod}|${competenceProject}|${competenceScope}`;
  const cache = competenceDetailCache[key] ||= {};
  competenceDetailLoading = true;
  competenceDetail = cache[account] || null;
  if (page === 'competence') showCompetence();
  const person = competence.people.find(p => p.account === account);
  // The running period is not scored by ZenTao, so the per-person endpoint has nothing newer than
  // the last closed period. Show the reference metrics we already computed for the list instead.
  if (competence.custom) {
    cache[account] = {person, detail: {custom: true, metrics: Object.entries(person.metrics).map(([key, m]) => ({
      field: key, name: m.name, dimension: m.dimension, value: m.value, score: m.score, weight: m.weight, direction: m.direction,
      mu: null, sigma: null, z: null, formula: '', process: '', steps: m.steps || []}))}};
  } else {
    try {
      const result = await post('zentao-scores', {period: competencePeriod, account});
      cache[account] = {person, detail: result};
    } catch (error) {
      cache[account] = {person, detail: {error: error.message}};
    }
  }
  competenceDetailLoading = false;
  competenceDetail = cache[account];
  if (page === 'competence') showCompetence();
}
function competencePersonView() {
  const person = competenceDetail?.person, detail = competenceDetail?.detail;
  if (!person) return competencePersons(competence);
  const applied = detail && !detail.error ? detail : null;
  const head = `<div class="between cv-person-head"><div>
    <button type="button" class="text" data-action="competence-tab" ${data('person')}>${icon('back')}返回列表</button>
    <h3>${h(person.name)} <small>${h(person.account)} · ${h(roleLabel(person.role))}${competence.custom ? ' · 参考分（本期）' : ` · 第 ${person.rank} 名`}</small></h3>
    <p class="hint">${person.projects.length ? '参与项目：' + h(person.projects.join('、')) : '暂无参与项目'}</p></div>
    <div class="cv-person-score"><strong class="${scoreLevel(person.score)[2]}">${fmt1(person.score)}</strong>${levelChip(person.score)}</div></div>`;
  if (competenceDetailLoading && !applied && !(detail && detail.error)) return head + '<div class="score-loading"><span class="spinner"></span><span>正在读取该同事的指标明细…</span></div>';
  if (!applied) return head + `<p class="empty-line">${h(detail && detail.error || '暂未查到明细')}</p>`;
  const valid = applied.metrics.filter(m => m.weight > 0 && typeof m.score === 'number' && m.score > 0);
  const weakest = valid.length ? valid.reduce((low, m) => (100 - m.score) * m.weight > (100 - low.score) * low.weight ? m : low, valid[0]) : null;
  const cards = applied.metrics.filter(m => m.weight > 0).map(m => {
    const s = typeof m.score === 'number' && m.score > 0 ? m.score : null;
    const lvl = s === null ? null : scoreLevel(s);
    const z = m.z;
    const zText = z !== null && z !== undefined ? (z > 0 ? '+' : '') + Number(z).toFixed(2) + 'σ' : '—';
    const steps = m.steps && m.steps.length
      ? m.steps.filter(x => x.value !== undefined && x.value !== null && x.value !== '').map(x => `<li>${h(String(x.value))} · ${h(x.desc || '')}</li>`).join('')
      : (m.process || '').split(/(?=\d\.\s)/).filter(x => x.trim()).slice(0, 5).map(x => `<li>${h(x.trim())}</li>`).join('');
    return `<section class="tile score-detail ${lvl ? lvl[2] : 'na'}"><div class="between"><div><small>${h(m.dimension)} · 权重 ${Math.round(m.weight * 100)}%</small><h3>${h(m.name.replace(/（.*$/, ''))}</h3></div>
        <div class="score-detail-value"><strong>${s === null ? '—' : s.toFixed(1)}</strong><small>${lvl ? lvl[1] : '未计分'}</small></div></div>
      <div class="score-track">${lvl ? `<i class="${lvl[2]}" style="width:${Math.max(s, 3)}%"></i>` : ''}</div>
      <dl class="score-facts"><div><dt>指标值</dt><dd>${h(String(m.value ?? '—'))}</dd></div><div><dt>基线 μ / σ</dt><dd>${m.mu ?? '—'} / ${m.sigma ?? '—'}</dd></div>
        <div><dt>标准化 Z</dt><dd>${zText}</dd></div><div><dt>方向</dt><dd>${m.direction === 'Negative' ? '越低越好' : m.direction === 'Positive' ? '越高越好' : '—'}</dd></div></dl>
      <details><summary>计算规则</summary><p>${h(m.formula)}</p></details>
      ${steps ? `<details><summary>本次计算过程</summary><ol class="score-steps">${steps}</ol></details>` : ''}</section>`;
  }).join('');
  return head + `<div class="cv-person-meta">${weakest ? `<p class="hint">最大拉分项：${h(weakest.name.replace(/（.*$/, ''))}，拉低总分 ${((100 - weakest.score) * weakest.weight).toFixed(1)} 分</p>` : ''}
    ${!applied.custom && applied.rank ? `<p>全公司同角色 <b>${applied.rank}</b> / ${applied.total}</p><p>同项目同事 <b>${applied.peer_rank ?? '-'}</b> / ${applied.peer_total}</p>` : ''}
    ${applied.custom ? `<p>参考分 = 各指标按最近已出分周期的 μ/σ 基线折算后加权；本期结束后以禅道正式评分为准。</p>` : ''}</div>
    <div class="score-grid">${cards}</div>
    ${applied.total_process ? `<section class="tile"><details class="score-total"><summary>总分加权过程</summary><p>${h(applied.total_process)}</p></details></section>` : ''}`;
}
function showCompetence() {
  const view = competence && !competence.error ? competence : null;
  const head = competenceHead();
  if (!state.connections.zentao_ready) {
    $('#content').innerHTML = `<div class="page competence-page">${head}<section class="tile"><p class="empty-line">尚未连接禅道。${button('nav','去公司设置','link','text',data('company'))}</p></section></div>`;
    return;
  }
  if (competenceLoading && !view) {
    $('#content').innerHTML = `<div class="page competence-page">${head}<div class="skeleton"><div class="bone title"></div><div class="card"></div><div class="card"></div></div></div>`;
    return;
  }
  if (!view) {
    $('#content').innerHTML = `<div class="page competence-page">${head}<section class="tile"><p class="empty-line">${h(competence && competence.error || '暂未查到数据')}</p>
      <div class="actions">${button('competence-refresh','再次读取','sync','primary')}</div></section></div>`;
    return;
  }
  const tabs = `<div class="scopes cv-tabs" role="tablist">${competenceTabs.map(([id, label]) =>
    button('competence-tab', label, '', competenceTab === id ? 'current' : '', data(id))).join('')}</div>`;
  const body = competenceTab === 'roles' ? competenceRoles(view)
    : competenceTab === 'projects' ? competenceProjects(view)
    : competenceTab === 'trend' ? competenceTrend(view)
    : competenceTab === 'person' ? competencePersonView()
    : competenceOverview(view);
  const fresh = competence.loaded ? `更新于 ${new Date(competence.loaded).toTimeString().slice(0, 5)}` : '';
  $('#content').innerHTML = `<div class="page competence-page${competenceLoading ? ' is-refreshing' : ''}">${head}
    <div class="between cv-toolbar"><div>${tabs}<small class="cv-fresh">${h(fresh)}</small></div></div>${body}</div>`;
}
/* CSV export of the ranking table. Values are quoted; a leading = + - @ is neutralised so Excel
   does not treat a name as a formula. */
function competenceCSV() {
  const view = competence && !competence.error ? competence : null;
  if (!view) return '';
  const metrics = competenceMetrics(view);
  const cell = value => { let v = String(value ?? ''); if (/^[=+\-@]/.test(v)) v = "'" + v; return '"' + v.replace(/"/g, '""') + '"'; };
  const header = ['排名', '姓名', '账号', '角色', '总分', '等级', '参与项目数', '参与项目', ...metrics.map(m => m.name + ' 得分'), ...metrics.map(m => m.name + ' 当前值')];
  const rows = view.people.map(p => [p.rank, p.name, p.account, roleLabel(p.role), fmt1(p.score), scoreLevel(p.score)[1], p.projects.length, p.projects.join('、'),
    ...metrics.map(m => fmt1(p.metrics[m.key]?.score)), ...metrics.map(m => p.metrics[m.key]?.value ?? '')]);
  return '\ufeff' + [header, ...rows].map(row => row.map(cell).join(',')).join('\r\n');
}
function downloadCompetence() {
  if (!competence || competence.error) return notice('暂无可导出的数据。', true);
  const blob = new Blob([competenceCSV()], {type: 'text/csv;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = `能力视图-${(competence.period?.id || '').replace(/[^0-9A-Za-z-]/g, '')}.csv`;
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  notice('已导出 CSV。');
}
/* ---- Week口径：固定周一到周日（规则见 task-scope.js） ---- */
/* The week a task belongs to: ZenTao tasks carry their Monday; local tasks fall back to the
   last-updated day normalised to its Monday. */
/* Single-person view: one list of "this week's tasks", no stage filter.
   Range = tasks of the viewed week + unfinished tasks carried over from earlier weeks.
   Default scope is 进行中; finished tasks only show under 已完成. */
function filtered() {
  const needle = query.toLowerCase().trim();
  const want = scope;
  // 已删除 = 本机已归档的任务 (ZenTao-deleted tasks never reach the workbench; local hard delete is permanent).
  const personal = currentRole() === 'dev' && state.tasks.some(t => t.personal_scope);
  return state.tasks.filter(t => (personal && want !== 'removed'
    ? !t.archived && (!want || t.personal_scope === (want === 'open' ? 'active' : want))
    : (want ? taskScope(t) === want : !t.archived)) &&
    (personal || want === 'removed' || inWeekView(t, viewWeek)) &&
    (!project || t.project === project) &&
    [t.name, t.project, t.release, t.week ? '#' + t.id : '本机'].join(' ').toLowerCase().includes(needle));
}
function weekPicker() {
  // Every week from the earliest task up to next week, so empty weeks are reachable too.
  const present = [...new Set(state.tasks.filter(t => !t.archived).map(taskWeekOf).filter(Boolean))];
  const latest = shiftDay(state.week, 7);
  let cursor = present.length ? present.sort()[0] : state.week;
  const all = [];
  while (cursor <= latest) { all.push(cursor); cursor = shiftDay(cursor, 7); }
  if (!all.includes(viewWeek)) all.push(viewWeek);
  all.sort().reverse();
  return `<select id="week-select" aria-label="按周查看">${all.map(w =>
    `<option value="${h(w)}" ${w === viewWeek ? 'selected' : ''}>${h(weekLabel(w))}</option>`).join('')}</select>`;
}
function syncWeekCaption() {
  const node = $('.page-head .week-caption');
  if (node) node.textContent = weekLabel(viewWeek) + (viewWeek === state.week ? ' · 本周' : '');
}
function listControls() {
  const projects = [...new Set(state.tasks.filter(t=>t.project && !t.archived).map(t=>t.project))];
  if (!projects.includes(project)) project = '';
  // 全部 first, but 进行中 stays the default selection (scope='open').
  const personal = currentRole() === 'dev' && state.tasks.some(t => t.personal_scope);
  const scopes = personal ? [['open','进行中'],['paused','暂停'],['history','历史'],['pending','待确认']] : [['open','未完成'], ['done','已完成'], ['cancelled','已取消'], ['','全部'], ['removed','已归档']];
  return `<div class="filters">${search('搜索任务、项目或编号')}
    <div class="inline">
      <div class="week-nav" ${personal ? 'hidden' : ''}>${button('week-prev','‹','','mini','prev')}${weekPicker()}${button('week-next','›','','mini','next')}</div>
      <select aria-label="按项目筛选" id="project">${options({'':'全部项目', ...Object.fromEntries(projects.map(p=>[p,p]))}, project)}</select>
    </div>
    <div class="scopes">${scopes.map(([id,label]) =>
      button('scope',label,'',id === scope ? 'current':'',data(id))).join('')}</div></div>`;
}
/* Hours progress for the list row: consumed / estimate, plus what is left. */
function hoursCell(t) {
  const estimate = Number(t.estimate ?? t.consumed ?? 0) || 0;
  const consumed = Number(t.consumed) || 0;
  const remaining = Math.max(0, estimate - consumed);
  const percent = estimate ? Math.min(100, Math.round(consumed / estimate * 100)) : 0;
  return `<span class="hours-bar" title="预计 ${h(String(estimate))}h · 已消耗 ${consumed}h · 剩余 ${remaining}h"><i style="width:${percent}%"></i><b>${consumed}<small>/${estimate}h</small></b></span>`;
}
/* Empty-state copy that tells "nothing this week" apart from "filtered out". */
function listEmptyText() {
  if (query.trim() || project) return '没有符合条件的任务，试试清空搜索或项目筛选。';
  const any = state.tasks.filter(t => !t.archived && inWeekView(t, viewWeek));
  if (!any.length) return viewWeek === state.week ? '本周还没有任务。可以同步禅道、导入任务或新建本机任务。' : '这一周没有任务记录。';
  if (scope === 'open') return '当前没有未完成的任务。';
  if (scope === 'done') return '这一周还没有已完成的任务。';
  if (scope === 'cancelled') return '这一周没有已取消的任务。';
  return '没有符合条件的任务。';
}
/* 列表由 Vue 渲染（frontend/src/features/tasks）；壳层只负责把最新 ``state.tasks`` 推给它。 */
function refreshList() {
  const count = $('#task-count');
  if (count) count.textContent = openTaskCount(state.week) || '';
  if (tasksMount) { tasksMount.update(tasksSeed()); return; }
  // Legacy fallback (bundle missing): paint the rows the old way.
  if (!$('#rows')) return;
  const rows = filtered();
  const node = $('#rows');
  const position = node.scrollTop;
  const shown = rows.slice(0,rowLimit);
  node.innerHTML = shown.map(t => `<button class="row ${t.key === task?.key ? 'selected' : ''} ${isFinished(t) ? 'finished' : ''}${t.missing?.length ? ' incomplete' : ''}" type="button" data-action="detail" ${data(t.key)}${t.missing?.length ? ` data-tip="${h('待完善：' + t.missing.join('、'))}"` : ''}>
    <div class="meta"><span>${t.week ? '#' + h(t.id) : '本机任务'}</span><span class="status ${h(t.status)}">${h(taskScope(t) === 'cancelled' ? '已取消' : statusNames[t.status] || '未开始')}</span>${(t.labels || []).map(id => `<span class="tag task-label label-${h(id)}">${h(LABEL_INFO[id]?.name || id)}</span>`).join('')}${t.bug ? `<span class="tag bug-tag">Bug #${h(t.bug)}</span>` : ''}${t.missing?.length ? '<i class="dot" aria-label="有必填项未填写"></i>' : ''}</div>
    <strong>${h(t.name)}</strong>
    ${hoursCell(t)}${t.week ? todayBadge(t) : ''}
    <div class="meta"><span class="clip">${h(t.project || '未分配项目')}</span>${t.deadline && !t.deadline.startsWith('0000') ? `<span class="${t.deadline < state.today && !isFinished(t) ? 'late' : ''}">${h(t.deadline.slice(5))} 截止</span>`:''}</div>
    </button>`).join('') || `<div class="nothing">${h(listEmptyText())}</div>`;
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
      $('#detail').innerHTML=blank('没有匹配的任务', h(listEmptyText()), button('reset','清空筛选'));
    } else {
      try { await openTask(rows[0].key); }
      catch (error) { notice(error.message,true); }
    }
  },180);
}
/* 统一的「读取中」占位：旋转指示器 + 文案，替代纯文字提示。 */
const loading = (text = '加载中…', small = false) => `<div class="blank loading${small ? ' small' : ''}"><div class="loading-line"><span class="spinner"></span><span>${h(text)}</span></div></div>`;
function blank(title, sub, buttons='', role=currentRole()) {
  return `<div class="blank ${role}">${art(role)}<h2>${h(title)}</h2><p>${h(sub)}</p><div class="actions">${buttons}</div></div>`;
}
function welcome() {
  const ready = state.connections.zentao_ready;
  return blank(ready ? '同步本周的禅道任务' : '从一项任务开始',
    ready ? '读取指派给你的任务和工时，保留已补充的本机资料。' : '连接禅道，获取指派给你的任务。也可以先建一项本机任务。',
    button(ready?'sync':'nav',ready?'同步禅道':'连接禅道',ready?'sync':'link','primary',ready?'':data('settings')+' data-section="connections"') + button('new','新建本机任务','plus'));
}
async function showList(key) {
  const content = $('#content');
  if (!content) return;
  tasksPendingKey = key || '';
  if (window.AIWFrontend?.mountTasks) {
    if (!tasksMount) {
      content.innerHTML = '<div id="tasks-vue"></div>';
      tasksMount = window.AIWFrontend.mountTasks($('#tasks-vue'), icons, featureTransport, tasksSeed());
      if (dashboardPendingScope || dashboardPendingWeek) { tasksMount.applyFilters({scope: dashboardPendingScope, week: dashboardPendingWeek}); dashboardPendingScope = dashboardPendingWeek = ''; }
      // Open the requested task (or the first row) now that the mount exists: the shell reads the
      // detail and renders the legacy form; Vue would race its own mount if it did this itself.
      const resumeKey = tasksMount.resume(tasksPendingKey);
      tasksPendingKey = '';
      if (resumeKey) void openTask(resumeKey);
    } else {
      tasksMount.update(tasksSeed());
      const resumeKey = tasksMount.resume(tasksPendingKey);
      tasksPendingKey = '';
      if (resumeKey) void openTask(resumeKey);
    }
    // Today's hours badge on each row: loaded after the list is painted so a slow read never blocks it.
    if (state.connections.zentao_ready) {
      request('/api/work-tasks').then(d => { if ($('#day-body')) return; dayState = d; if (tasksMount) tasksMount.update(tasksSeed()); }).catch(() => {});
    }
    return;
  }
  // ---- legacy fallback (bundle missing) ----
  const target = state.tasks.find(t => t.key === key);
  if (target?.personal_scope) scope = target.personal_scope === 'active' ? 'open' : target.personal_scope;
  const any = state.tasks.some(t => !t.archived);
  if (!any) { content.innerHTML = welcome(); return; }
  content.innerHTML = `<section class="list">${listControls()}<div id="rows"></div></section><section id="detail"></section>`;
  refreshList();
  if (page === 'tasks' && state.connections.zentao_ready) {
    request('/api/work-tasks').then(d => { if ($('#day-body')) return; dayState = d; if (page === 'tasks') refreshList(); }).catch(() => {});
  }
  const first = filtered().find(t => t.key === key) || filtered()[0];
  if (first) await openTask(first.key);
  else $('#detail').innerHTML = blank('没有匹配的任务', h(listEmptyText()), button('reset','清空筛选'));
}
/* Vue 任务页选中一行 → 壳层读取 detail 并把旧版表单 / 工时区渲染进 Vue 预留的容器。 */
function onVueTaskOpen(e) {
  const key = e.detail?.key || '';
  if (page !== 'tasks' || !key) return;
  void openTask(key);
}
/* Vue Bug 页绑定成功 → 打开所绑定任务（与旧版「绑定并打开任务」一致）；解决成功 → 提示并刷新工作台。 */
function onVueBugBound(e) {
  const key = e.detail?.key || '';
  if (!key) return;
  if (!leave()) return;
  void (async () => {
    try { state = await load(); } catch { /* keep the previous snapshot */ }
    await navigate('tasks', key);
  })();
}
function onVueBugResolved(e) {
  notice(e.detail?.message || '已回写禅道。');
  void load().then(next => { state = next; syncShellSnapshot(); if (dashboardMount) dashboardMount.update(dashboardSeed()); if (tasksMount) tasksMount.update(tasksSeed()); }).catch(() => {});
}
document.addEventListener('aiw:task-open', onVueTaskOpen);
document.addEventListener('aiw:bug-bound', onVueBugBound);
document.addEventListener('aiw:bug-resolved', onVueBugResolved);
/* Bug 详情「开始 AI 分析」：与任务详情同一条路径（有绑定会话就打开并预填，否则新建会话），不自动发送。 */
function onVueBugDevelop(e) {
  const payload = e.detail || {};
  const key = String(payload.key || '');
  if (!key) return;
  void startAiDevelop(key, { text: String(payload.text || ''), full: payload.full !== false });
}
document.addEventListener('aiw:bug-develop', onVueBugDevelop);
/* Bug 详情「关联任务」链接：离开 Bug 页打开任务详情。 */
function onVueBugOpenTask(e) {
  const key = e.detail?.key || '';
  if (!key || !leave()) return;
  void navigate('tasks', key);
}
document.addEventListener('aiw:bug-open-task', onVueBugOpenTask);
/* The Vue chat screen switched conversations in-app (sidebar click, delete → new): keep
   #/sessions/<id> in step without navigating. Same-page selection → replace, never a history entry. */
function onVueChatOpen() {
  if (page !== 'sessions' || !appMount) return;
  // A replace to the address the router already shows is a harmless NavigationFailure (caught).
  syncRoute(false);
}
document.addEventListener('aiw:chat-open', onVueChatOpen);
async function openTask(key,profile_id='',story_id='') {
  const version = ++generation;
  markDirty(false);
  // The drawer may still hold the previous task's form. Drop it *before* rebuilding #detail so no
  // input (labels, conditions, configuration) of one task can survive into another task's drawer.
  discardTaskDrawer();
  task = null;
  tab = '';
  const vue = !!tasksMount;
  if (vue) {
    // Vue owns the detail pane (hero + empty state); the shell only fills the form / week / footer slots.
    tasksMount.select(key || '');
    await tasksMount.rendered();
    if (version !== generation) return;
  } else {
    if (!$('#detail')) $('#content').innerHTML = '<section id="detail" class="full"></section>';
    $('#detail').innerHTML = loading('正在读取任务…');
  }
  let result;
  try {
    const lazy = key && state.tasks.some(t => t.key === key && t.personal_stub);
    result = key ? await post('detail',lazy ? {key, load_assigned:true} : {key}) : {task:{
      key:'', name:'', stage:currentRole(), profile_id, story_id, inherit_skills:true, skills:state.defaults.skills || {}, resources:[], routes:[], attachments:[], cases:[], history:[],
    }};
    if (lazy && generation === version) {
      const fresh = await load();
      if (generation !== version) return;
      state = fresh;
      tasksMount?.update(tasksSeed());
      tasksMount?.select(key);
    }
  } catch (error) {
    if (version === generation && tasksMount) tasksMount.showDetail(key, null, error.message);
    throw error;
  }
  if (version !== generation) return;
  task = result.task;
  if (!vue) refreshList();
  else if (tasksMount) await tasksMount.showDetail(key, result.task);
  renderTask();
  // In-page selection: keep #/tasks/<key> (or #/tasks while creating) in step, replacing the entry.
  // A replace to the address the router already shows resolves as a duplicated-navigation failure
  // (caught in ``syncRoute``), so no extra "did it change" check is needed here.
  if (page === 'tasks' && appMount) syncRoute(false);
  if (!key) $('[name=name]')?.focus();
  if (key && !vue) $('.row.selected')?.scrollIntoView({block:'nearest'});
}

function pipeline(stage) {
  const keys = Object.keys(stages);
  return `<div class="pipeline">${keys.map((key, i) => `<span class="${key === stage ? 'now' : i < keys.indexOf(stage) ? 'past' : ''}">
    <i>${i < keys.indexOf(stage) ? icon('check') : i+1}</i>${stages[key]}</span>`).join('')}</div>`;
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
  const known = knownPaths();
  const list = known.length ? `<datalist id="paths-${name}">${known.map(p=>`<option value="${h(p)}">`).join('')}</datalist>` : '';
  return `<div class="folder-field">${input(name, label, value, placeholder || '下拉选择已配置的代码目录，或粘贴路径', `maxlength="2000"${known.length?' list="paths-'+name+'"':''}`)}${list}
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
    return '<p>正在读取当前角色的 Skills…</p>';
  }
  if (library.error) return `<p class="warning">${h(library.error)}</p>`;
  const missing = ids.filter(id=>!library.skills.some(s=>s.id === id));
  return `${library.skills.map(s=>`<label class="tick" title="${h(s.description)}">
    <input type="checkbox" name="selected" value="${h(s.id)}" ${ids.includes(s.id) ? 'checked' : ''}>
    <span>${h(s.name)}</span></label>`).join('') || '<p>前往 Skills 仓库添加当前角色的规范。</p>'}
    ${missing.length ? '<p class="warning">部分规范已被移除，保存后将取消关联。</p>' : ''}`;
}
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
/* Bug-fix tab: the ZenTao Bug, the four steps in order, the current step's action and every record. */
const BUG_STEP_DONE = {triage:'已定位', fix:'已修复', commit:'已提交', resolve:'已回写'};
function bugfixPanel(t) {
  const fx = t.bugfix || {bug:'', step:'triage', records:[]};
  const bug = fx.detail || {};
  const steps = t.bug_steps || [];
  const done = t.bug_step_done || 0;
  const current = steps[done] || null;
  const run = state.runs.find(r => r.task === t.key && r.kind === 'bug:' + (current?.id || ''));
  return `${bugCard(fx, bug)}
    <section class="bug-steps" aria-label="修复步骤"><ol class="bug-step-bar">${steps.map((s, i) => {
      const state = i < done ? 'done' : i === done ? 'current' : 'todo';
      return `<li class="bug-step ${state}" title="${h(s.hint)}"><i>${i < done ? '✓' : i + 1}</i><span>${h(s.name)}</span></li>`;
    }).join('')}</ol>
    ${current ? `<p class="hint bug-step-hint">${h(current.hint)}</p>` : '<p class="hint">这个 Bug 的修复步骤已全部完成。</p>'}</section>
    ${current ? currentStepCard(t, current, run) : ''}
    <section class="stack small-gap"><h3>处理记录</h3>
      ${fx.records.length ? fx.records.map(recordCard).join('') : '<p class="hint">每个步骤完成后，记录会保留在这里，并随「回写禅道」一起写进 Bug 备注；勾选记录日志时也会写入禅道任务备注。</p>'}</section>`;
}
function bugCard(fx, bug) {
  if (!fx.bug) return `<section class="stack small-gap"><h3>禅道 Bug</h3>
    <div class="inline">${input('bug','Bug 编号或详情链接','','粘贴 bug-view-123.html 链接或编号','maxlength="2000"')}
      ${button('bug-bind','读取 Bug','link','primary')}</div>
    <p class="hint">读取后会把标题、复现步骤、严重程度和处理动态带进来，后续步骤按这个 Bug 进行。</p></section>`;
  const facts = [['严重程度', bug.severity], ['优先级', bug.pri], ['状态', bug.status], ['产品', bug.product],
                 ['模块', bug.module], ['创建人', bug.opened_by], ['创建日期', bug.opened_at]].filter(([, v]) => v);
  return `<section class="bug-card stack small-gap"><div class="between">
      <h3><span class="bug-id">Bug #${h(fx.bug)}</span> ${h(bug.title || '')}</h3>
      <span class="actions">${bug.url ? `<a class="button text" href="${h(bug.url)}" target="_blank" rel="noopener">${icon('link')} 禅道</a>` : ''}
        ${button('bug-rebind','换一个 Bug','pen','text')}</span></div>
    <div class="task-facts bug-facts">${facts.map(([k, v]) => `<span class="fact"><small>${h(k)}</small>${h(v)}</span>`).join('')}</div>
    ${bug.steps ? `<details class="source" open><summary>复现步骤</summary><p>${h(bug.steps)}</p></details>` : ''}
    ${(bug.upstream_links || []).length ? `<p class="hint">相关：${bug.upstream_links.map(l => `<a href="${h(l)}" target="_blank" rel="noopener">${h(l.replace(/^https?:\/\//, '').slice(0, 48))}</a>`).join(' · ')}</p>` : ''}
    ${(bug.history || []).length ? `<details class="source"><summary>禅道处理动态 · ${bug.history.length}</summary>
      ${bug.history.map(e => `<p><small>${h(e.when)} ${h(e.who)} ${h(e.action)}</small>${e.note ? `<br>${h(e.note)}` : ''}</p>`).join('')}</details>` : ''}
    <div id="bug-rebind-row" hidden>${input('bug','新的 Bug 编号或链接','','粘贴 bug-view-123.html 链接或编号','maxlength="2000"')}
      ${button('bug-bind','读取','check','primary')}</div></section>`;
}
function currentStepCard(t, step, run) {
  const running = run?.state === 'running';
  const primary = step.ai
    ? button('bug-step', running ? `AI 正在${step.name}` : `运行 AI · ${step.name}`, 'ai', 'primary', `${data(step.id)}${running ? ' disabled' : ''}`)
    : step.id === 'commit'
      ? button('bug-step', '提交本步改动', 'check', 'primary', data('commit'))
      : button('bug-resolve', '回写禅道并标记已解决', 'external', 'primary');
  return `<section class="bug-current stack small-gap" data-step="${h(step.id)}">
    <div class="between"><strong>当前步骤 · ${h(step.name)}</strong>
      ${running ? button('stop','停止运行','','',data(run.id)) : ''}</div>
    ${step.ai ? `<div id="report">${runReport(task)}</div>` : ''}
    ${step.id === 'resolve' ? resolveForm(t) : ''}
    ${step.id === 'commit' ? commitHint(t) : ''}
    <div class="between"><span class="actions">${primary}${step.ai && run?.state === 'finished' ? button('bug-accept', `采纳为「${step.name}」记录`, 'enter') : ''}</span>
      <small>${h(step.hint)}</small></div></section>`;
}
function commitHint(t) {
  const proof = t.inspection;
  return proof ? `<div class="source"><strong>将提交自「修复代码」以来的改动</strong>
    <pre>${h([proof.status, proof.stat].filter(Boolean).join('\n') || '未发现代码变更')}</pre></div>` :
    '<p class="hint">提交前会先检查本地改动。提交信息格式：fix(bug #编号): 标题。AI 不会自己执行 Git 提交。</p>';
}
function resolveForm(t) {
  const commits = (t.bugfix?.records || []).filter(r => r.commit).map(r => r.commit);
  const taskId = t.week ? t.id : '';
  return `<div class="stack small-gap">${area('bug_comment','处理记录（写入禅道备注）','',
      '根因、改动文件、验证步骤。留空则只写提交记录。', 5, 6000)}
    <div class="grid">${input('bug_build','解决版本','trunk','如 trunk / 2.3.1','maxlength="100"')}
      ${select('bug_resolution','解决方案',{fixed:'已解决', notrepro:'无法重现', duplicate:'重复 Bug', external:'外部原因'},'fixed')}</div>
    <label class="tick"><input type="checkbox" name="bug_log_task" value="1" checked> 是否记录日志到任务中${taskId ? `（写入禅道任务 #${h(taskId)} 备注）` : '（禅道任务绑定后生效）'}</label>
    ${commits.length ? `<p class="hint">将附带提交记录：${commits.map(h).join('、')}</p>` : ''}</div>`;
}
function recordCard(r) {
  const names = {triage:'定位分析', fix:'修复代码', commit:'提交改动', resolve:'回写禅道'};
  return `<div class="event bug-record"><div class="between"><strong>${h(names[r.step] || r.step)}</strong><small>${h(r.time.slice(0,19).replace('T',' '))}</small></div>
    ${r.commit ? `<p><code>${h(r.commit)}</code></p>` : ''}${r.summary ? `<pre>${h(r.summary)}</pre>` : ''}${r.comment ? `<p>${h(r.comment)}</p>` : ''}</div>`;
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
  // Single-person flow: no hand-off buttons. Keep archive/delete/save; config lives in the drawer.
  if (t.archived) return button('restore','恢复任务','back','primary');
  let result = !t.key ? button('cancel-new','取消','','quiet') : '';
  result += button('save',t.key?'保存':'创建任务','',t.key?'':'primary');
  return result;
}
/* Hero action bar for a saved task: finish (if still open), develop, config, AI. */
function heroActions(t) {
  if (t.archived || !t.key) return '';
  const actions = [];
  if (!isFinished(t)) actions.push(button('finish', '完成', 'check', 'primary finish-hero'));
  actions.push(button('develop','开发','code'));
  if (t.personal_scope && (t.remote_story_id || t.has_requirement)) actions.push(button('task-requirement','查看需求','', '',data(t.key)));
  actions.push(button('task-chat','会话','terminal','', data(t.key)));
  actions.push(button('config','配置与资料','settings'));
  return actions.join('');
}
function deadlineLabel(t) {
  if (!t.deadline || t.deadline.startsWith('0000')) return '';
  const late = t.deadline < state.today && !isFinished(t);
  return `<span class="fact ${late ? 'late' : ''}">${h(t.deadline.slice(5))} 截止${late ? ' · 已逾期' : ''}</span>`;
}
function renderTask(keepPosition=false) {
  const t = task;
  const detail = $('#detail');
  const editing = !t.key;
  // First layer: what the task is, where it stands, and the one action that matters this week.
  const hero = `<div class="task-hero${isFinished(t) ? ' finished' : ''}">
    <div class="between title">
      <div><div class="byline">${t.week ? (external(t.url,'禅道 #' + t.id) || '禅道 #'+h(t.id)) : '本机任务'}<span>·</span>${h(t.project || '未分配项目')} ${h(t.release)}</div>
      <h2>${h(t.name || '新建任务')}${t.profile_id ? button('goto-project','查看项目','folder','text',data(t.profile_id)):''}</h2></div>
      <div class="actions">${t.key && !t.archived ? mini('archive','归档任务','archive')+mini('task-delete','删除任务','trash'):''}</div></div>
    ${editing ? '' : `<div class="task-facts">
      <span class="status ${h(t.status)}">${h(statusNames[t.status] || '未开始')}</span>
      ${(t.labels || []).map(id => `<span class="fact task-label label-${h(id)}" title="${h(LABEL_INFO[id]?.help || '')}">${h(LABEL_INFO[id]?.name || id)}</span>`).join('')}
      ${t.bugfix?.bug ? `<a class="fact bug-tag" href="${h(t.bugfix.detail?.url || '#')}" target="_blank" rel="noopener" title="${h(t.bugfix.detail?.title || '')}">Bug #${h(t.bugfix.bug)}${t.bugfix.detail?.severity ? ' · ' + h(t.bugfix.detail.severity) : ''}</a>` : ''}
      ${t.sides?.length > 1 ? `<span class="fact side-fact ${h(t.side)}">${SIDE_NAMES[t.side] || ''}${t.side === 'backend' && t.repos?.length > 1 ? ' · ' + h(t.repos[t.repo_index]?.name || '') : ''}</span>` : ''}
      ${deadlineLabel(t)}
      ${t.missing?.length ? `<span class="fact incomplete" data-tip="${h('点击「配置与资料」补齐：' + t.missing.join('、'))}"><i class="dot"></i>待完善 ${t.missing.length} 项</span>` : ''}
      ${t.week ? `<span class="fact">${hoursCell(t)}</span>` : ''}
      ${t.week && Number(t.remaining) ? `<span class="fact">剩余 <b>${h(String(t.remaining))}</b> 小时</span>` : ''}
    </div>
    <div class="task-hero-actions">${heroActions(t)}</div>`}
  </div>`;
  const form = `<div class="form-scroll" id="task-form-wrap" ${editing ? '' : 'hidden'}>${taskFormHTML(t)}</div>
    <section class="task-week" id="task-week" ${editing || !t.week ? 'hidden' : ''}>
      <div class="between"><h3>工时记录 <small class="week-caption">${h(weekLabel(task.week || state.week))}</small></h3><span class="basis" id="week-hours-hint"></span></div>
      <div id="task-week-rows" class="stack small-gap">${loading('正在读取工时…', true)}</div>
      <div class="inline week-actions">
        ${button('day-open','填写工时','','quiet',data(taskWorkDate()) + ' data-task="' + h(t.id) + '"')}
        ${button('week-save','保存草稿','','', 'id="week-save" hidden')}
        ${button('week-submit','写入禅道','check','primary','id="week-submit" hidden')}
      </div>
      <p class="warning" id="week-feedback" role="status" aria-live="polite" hidden></p>
    </section>`;
  const footer = `<footer><small id="save-state">${t.archived?'已归档，仅供查看':t.key?'已保存在本机':'尚未创建'}</small>
      <div class="actions">${footerActions(t)}</div></footer>`;
  if (tasksMount && $('#task-legacy-slot')) {
    // Vue 已渲染 hero 与 footer（保存状态 / 保存 / 取消 / 恢复）；旧版表单 / 工时区渲染进它预留的 slot
    // （Vue 不会 patch该 slot 的子节点，未保存的输入因此得以保留）。7.0：研发记录 / 交付物 / AI 整理块挂在
    // 同一 slot 的末尾（独立 Vue 子应用 ``mountDevPanel``），任务切换时由壳层 ``show()`` 重建。
    $('#task-legacy-slot').innerHTML = form + (t.key ? '<div id="dev-panel-slot"></div>' : '');
    if (t.key) mountDevPanelFor(t.key);
  } else {
    detail.innerHTML = `${hero}${form}${footer}`;
  }
  wireSearchSelects(detail);
  updateContext();
  if (editing) {
    $('[name=name]')?.focus();
    return;
  }
  // Drawer content is rendered lazily on open; the form is built once and re-used so unsaved input survives tab switches.
  if (!library || library.role !== currentRole()) readLibrary();
  loadTaskWeek();
}
function taskWorkDate() {
  const end = task?.week && shiftDay(task.week, 6);
  return end && end < state.today ? end : state.today;
}
async function refreshHours(result, taskId = '', finished = false) {
  const date = result.date;
  if (date === state.today || $('#day-body')) dayState = result;
  window.dispatchEvent(new CustomEvent('aiw:hours-updated', {detail: {date, taskId, finished}}));
  try {
    state = await load();
    syncShellSnapshot();
    if (dashboardMount) { dashboardMount.update(dashboardSeed()); void dashboardMount.refresh(true); }
    if (page === 'tasks') {
      refreshList();
      void tasksMount?.refreshHours?.();
      if (task?.week && !dirty && !weekDirtyDays().length && !$('#task-drawer')?.open) {
        const fresh = state.tasks.find(t => t.key === task.key);
        if (fresh) {
          task = {...task, status:fresh.status, consumed:fresh.consumed, remaining:fresh.remaining};
          if (tasksMount) await tasksMount.showDetail(task.key, task);
          else { renderTask(true); return; }
        }
        loadTaskWeek();
      }
    }
  } catch {
    notice('工时操作已返回，但工作台刷新失败。请刷新后核对，勿重复提交。', true);
  }
}
async function openFinishById(id, date = state.today) {
  if (dirty || weekDirtyDays().length) throw Error('请先保存任务和工时草稿。');
  const result = await AIWWorkHours.finish({id:String(id), date,
    request:(name, body) => request('/api/work-tasks/' + name, body)});
  if (!result) return;
  await refreshHours(result, String(id), true);
  notice('已核对禅道完成状态，本次耗时 ' + hourText(result.hours) + 'h。');
}
async function finishFromTask() {
  if (!task?.week) throw Error('请先关联禅道任务。');
  await openFinishById(task.id, taskWorkDate());
}
/* 8.0 「开发」：浮在当前页面上的抽屉（不再跳到工时页）。支持多个智能体，绑定后不自动关闭。 */
const devDrawer = {
  key: '', busy: false, state: null, generation: 0,
};
function devDrawerNode(id) { return document.getElementById(id); }
function devDrawerWarn(text) {
  const node = devDrawerNode('dev-drawer-warning');
  node.textContent = text || '';
  node.hidden = !text;
}
function devDrawerNote(text) {
  const node = devDrawerNode('dev-drawer-note');
  node.textContent = text || '';
}
function renderDevDrawer() {
  const st = devDrawer.state || {};
  const agents = st.agents || [];
  const select = devDrawerNode('dev-agent');
  const previous = select.value;
  select.replaceChildren(...agents.map(a => {
    const opt = document.createElement('option');
    opt.value = a.id;
    opt.textContent = a.name;
    return opt;
  }));
  if (!agents.length) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = '尚未启用任何智能体';
    select.replaceChildren(opt);
  }
  if (st.agent && !agents.some(a => a.id === st.agent)) {
    select.append(new Option(`${st.agent}（未启用）`, st.agent));
  }
  if (st.agent) select.value = st.agent;
  else if (agents.some(a => a.id === previous)) select.value = previous;
  else if (agents.length) select.value = agents[0].id;
  const bound = Boolean(st.thread);
  const pending = !bound && Boolean(st.pending);
  select.disabled = bound || pending;
  const agentId = st.agent || select.value;
  devDrawerNode('dev-unbound').hidden = bound;
  devDrawerNode('dev-bound').hidden = !bound;
  devDrawerNode('dev-bind').hidden = bound;
  devDrawerNode('dev-new').hidden = bound || pending;
  devDrawerNode('dev-launch').hidden = !bound;
  devDrawerNode('dev-unbind').hidden = !bound && !pending;
  devDrawerNode('dev-unbind').textContent = pending ? '取消等待' : '解除绑定';
  devDrawerNode('dev-refresh').hidden = !pending;
  devDrawerNode('dev-drawer-state').textContent = pending ? '等待 Codex 首条消息' : '绑定保存在本机';
  const meta = devDrawerNode('dev-bound-meta');
  if (bound) {
    const name = (agents.find(a => a.id === agentId) || {}).name || agentId || 'Codex';
    devDrawerNode('dev-bound-title').textContent = (st.thread.title || '已绑定聊天') + ' · ' + name;
    meta.textContent = `ID ${st.thread.id}` + (st.workspace ? ` · ${st.workspace}` : '');
  } else meta.textContent = '';
  const hint = devDrawerNode('dev-agent-hint');
  if (bound) hint.textContent = '';
  else if (pending) hint.textContent = '在 Codex 发出首条消息后，点击「刷新绑定」。也可以手动绑定聊天 ID。';
  else if (agentId === 'codex') hint.textContent = '填写本机聊天 ID，或粘贴 codex://threads/… 链接。';
  else hint.textContent = '填写该智能体已有的会话 ID，或点击「新建聊天」。';
  if (!devDrawerNode('dev-workspace').value && st.workspace) devDrawerNode('dev-workspace').value = st.workspace;
}
async function openDevDrawer() {
  if (!task?.key) return;
  devDrawer.generation++;
  devDrawer.busy = false;
  devDrawer.key = task.key;
  devDrawerNode('dev-drawer-subtitle').textContent = `#${task.id} · ${task.name}`;
  devDrawerNode('dev-thread').value = '';
  devDrawerNode('dev-workspace').value = task.local_path || '';
  devDrawerWarn('');
  devDrawerNote('');
  devDrawer.state = null;
  renderDevDrawer();
  const dlg = devDrawerNode('dev-drawer');
  if (!dlg.open) dlg.showModal();
  await devDrawerPost('dev-bind-state', {});
}
function closeDevDrawer() {
  devDrawer.generation++;
  const dlg = devDrawerNode('dev-drawer');
  if (dlg?.open) dlg.close();
  devDrawerWarn('');
  devDrawerNote('');
}
async function devDrawerPost(action, body, note) {
  if (devDrawer.busy) return null;
  const generation = devDrawer.generation;
  devDrawer.busy = true;
  devDrawerWarn('');
  devDrawerNote('正在处理…');
  try {
    const result = await post(action, {key: devDrawer.key, ...body});
    if (generation !== devDrawer.generation) return null;
    // Launch-only responses carry no binding state and must not clear an existing link.
    if (Array.isArray(result.agents)) {
      devDrawer.state = result;
      if (result.workspace && (result.thread || result.pending)) devDrawerNode('dev-workspace').value = result.workspace;
      renderDevDrawer();
      devDrawerWarn(result.warning);
    }
    devDrawerNote(note || '');
    return result;
  } catch (error) {
    if (generation !== devDrawer.generation) return null;
    devDrawerWarn(error.message);
    devDrawerNote('');
    return null;
  } finally { if (generation === devDrawer.generation) devDrawer.busy = false; }
}
async function devDrawerBind() {
  const agent = devDrawerNode('dev-agent').value;
  const thread = devDrawerNode('dev-thread').value.trim();
  const workspace = devDrawerNode('dev-workspace').value.trim();
  if (!agent) return devDrawerWarn('请先在「设置」里启用一个智能体。');
  if (!thread) return devDrawerWarn('请填写聊天 / 会话 ID，或点击「新建聊天」。');
  // 绑定成功后抽屉保持打开（用户要求），只刷新已绑定区。
  await devDrawerPost('dev-bind', {agent, thread, workspace}, '已绑定。可以关闭，或继续开发。');
}
async function openDevSession(result) {
  if (!result.agent || (!result.fresh && !result.thread)) return devDrawerWarn('会话信息不完整，请刷新绑定后再试。');
  if (!leave()) return;
  const key = devDrawer.key;
  const name = task?.name || (state.tasks || []).find(t => t.key === key)?.name || key;
  const options = new URLSearchParams({agent: result.agent});
  if (result.workspace) options.set('workspace', result.workspace);
  if (result.thread) options.set('thread', result.thread);
  if (result.session_id) options.set('session', result.session_id);
  closeDevDrawer();
  await navigate('sessions', `task:${encodeURIComponent(key)}:${encodeURIComponent(name)}?${options}`);
}
async function devDrawerNew() {
  const agent = devDrawerNode('dev-agent').value;
  const workspace = devDrawerNode('dev-workspace').value.trim();
  if (!agent) return devDrawerWarn('请先在「设置」里启用一个智能体。');
  const result = await devDrawerPost('dev-new-chat', {agent, workspace});
  if (!result) return;
  if (result.mode === 'session') return openDevSession(result);
  devDrawerNote('已打开 Codex 新聊天。发出首条消息后可回来刷新绑定。');
}
async function devDrawerLaunch() {
  const result = await devDrawerPost('dev-launch', {expected: devDrawer.state?.thread?.id, agent: devDrawer.state?.agent});
  if (!result) return;
  if (result.mode === 'session') return openDevSession(result);
  devDrawerNote('已打开 Codex 聊天。');
}
async function devDrawerUnbind() {
  const id = devDrawer.state?.thread?.id || '';
  const marker = devDrawer.state?.pending_marker;
  if (!id && !marker) return devDrawerWarn('未找到绑定，请刷新后重试。');
  const result = await devDrawerPost('dev-unbind-chat', {expected: id, agent: devDrawer.state?.agent, pending_marker: marker}, id ? '已解除绑定。' : '已取消等待。');
  if (result) devDrawerNode('dev-thread').value = '';
}
function developFromTask() {
  if (dirty && !leave()) return;
  openDevDrawer();
}
function taskFormHTML(t) {
  const bugfix = (t.labels || []).includes('bug');
  // New tasks start on the requirement tab (name lives there); the drawer for saved tasks opens on config.
  // Bug-fix tasks get a dedicated tab that carries the Bug and the fix steps.
  const tabs = {bugfix:'修 Bug', config:'配置与资料', requirement:'需求与设计', verify:currentRole()==='qa'?'测试验收':'自测与验收', history:'流转记录'};
  if (!tab || !tabs[tab]) tab = t.key ? (bugfix ? 'bugfix' : 'config') : 'requirement';
  return `<div class="detail-head drawer-tabs"><div class="tabs">${Object.entries(tabs).filter(([key]) => key !== 'bugfix' || bugfix).map(([key,name]) =>
    button('tab',name,'',tab===key?'current':'',data(key))).join('')}</div></div>
    <form id="task-form" class="form-scroll">
      <fieldset ${t.archived?'disabled':''}>
        <div data-panel="bugfix" class="stack" ${tab!=='bugfix'?'hidden':''}>${bugfix ? bugfixPanel(t) : ''}</div>
        <div data-panel="config" class="stack" ${tab!=='config'?'hidden':''}>${setup(t)}</div>
        <div data-panel="requirement" class="stack" ${tab!=='requirement'?'hidden':''}>
        ${taskIdentity(t)}
        ${requirement(t)}</div>
        <div data-panel="verify" class="stack" ${tab!=='verify'?'hidden':''}>${verification(t)}</div>
      </fieldset>
      <div data-panel="history" class="stack" ${tab!=='history'?'hidden':''}>${timeline(t)}</div>
    </form>`;
}
/* Second layer: the configuration drawer. The #task-form node is moved between the page (new task)
   and the drawer (saved task) so unsaved input survives closing and re-opening. */
function openTaskDrawer(panel='config') {
  const drawer = $('#task-drawer');
  if (!drawer || !task?.key) return;
  if (modal.open) closeModal(true);
  // Unsaved edits belong to the task shown in this form. Re-opening the drawer keeps them; switching
  // tasks goes through openTask(), which discards the drawer, so edits never leak across tasks.
  if (dirty && !confirm('有未保存的修改，继续编辑？')) return;
  // Only the current task's form may live in the drawer; remove any stale copy first.
  $$('#drawer-body > #task-form-wrap').forEach(stale => stale.remove());
  $('#drawer-body').appendChild($('#task-form-wrap'));
  $('#task-form-wrap').hidden = false;
  switchTab(panel);
  $('#drawer-title').textContent = task.name;
  $('#drawer-subtitle').textContent = `#${task.id} · ${task.project || '未分配项目'}`;
  if (!drawer.open) drawer.showModal();
  if (!library || library.role !== currentRole()) readLibrary().then(() => { if ($('#checks')) $('#checks').innerHTML = skillChecks(task); });
}
function closeTaskDrawer() {
  const drawer = $('#task-drawer');
  if (!drawer?.open) return;
  // No ``busy`` check here: the button path runs inside guarded() which has already set ``busy``.
  if (dirty && !confirm('有未保存的修改，仍然关闭？')) return;
  // Closing with unsaved edits means "discard": rebuild the form from the saved task so the next
  // open shows this task's own configuration instead of what was just abandoned. The stale form is
  // removed first; ``parkTaskForm`` (bound to the dialog's async ``close`` event) would otherwise
  // rescue it back into #detail.
  const discard = dirty;
  drawer.close();
  if (discard) {
    $$('#drawer-body > #task-form-wrap').forEach(stale => stale.remove());
    markDirty(false);
    renderTask(true);
  }
}
/* Switching tasks: close the drawer without prompting and drop the previous task's form entirely.
   Called from openTask() before #detail is rebuilt, so the drawer can never keep a stale form. */
function discardTaskDrawer() {
  const drawer = $('#task-drawer');
  if (!drawer) return;
  if (drawer.open) drawer.close();
  $$('#drawer-body > #task-form-wrap').forEach(stale => stale.remove());
}
/* When the drawer closes, park the form back in the page (hidden) so re-opening keeps its state. */
function parkTaskForm() {
  const wrap = $('#task-form-wrap');
  const host = $('#detail');
  if (wrap && host && !host.contains(wrap)) host.insertBefore(wrap, $('#task-week'));
  if (wrap) wrap.hidden = true;
}
/* Hours are tracked per task-week: a task from last week is logged against that week, not this one. */
const openTaskWeek = () => task?.week || state.week;
function loadTaskWeek() {
  const host = $('#task-week-rows');
  if (!host || !task?.key || !task.week) return;
  const key = task.key;
  request('/api/work-tasks/task-week', {task_id: task.id, date: openTaskWeek()})
    .then(data => {
      if (!task || task.key !== key || host !== $('#task-week-rows') || weekDirtyDays().length) return;
      weekState = data;
      renderTaskWeek();
    })
    .catch(error => {
      if (!$('#task-week-rows')) return;
      host.innerHTML = `<p class="warning">${h(error.message)}</p>`;
    });
}
/* ---- 本周工时（任务页第一层） ---- */
const weekDayLabel = day => `${Number(day.slice(5, 7))}/${Number(day.slice(8))} 周${'日一二三四五六'[new Date(day + 'T00:00:00').getDay()]}`;
const weekStatusText = {written: '已写入', sending: '待核对', draft: '草稿'};
function hourText(value) {
  const n = Number(value) || 0;
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}
function weekEntry(day) {
  return (weekState?.days || []).find(item => item.day === day);
}
function renderTaskWeek() {
  const host = $('#task-week-rows');
  if (!host || !weekState || !task) return;
  const start = openTaskWeek(), today = state.today;
  const days = Array.from({length: 7}, (_, i) => shiftDay(start, i));
  const sum = pred => (weekState.days || []).reduce((total, d) => total + d.rows.filter(pred).reduce((s, r) => s + Number(r.hours || 0), 0), 0);
  const written = weekState.days.reduce((n,d) => [...d.logs, ...AIWWorkHours.unlinkedReceipts(d.rows,d.logs)]
    .reduce((total,r) => total + Number(r.hours || 0), n), 0);
  const draft = sum(r => r.status === 'draft');
  $('#week-hours-hint').textContent = weekState.days.length
    ? `已写入 ${hourText(written)}h${draft ? ` · 草稿 ${hourText(draft)}h` : ''} · 任务累计 ${hourText(weekState.consumed)}h`
    : '这一周没有工时记录';
  const future = day => day > today;
  const locked = isFinished(task) || task.archived;
  const block = day => {
    const entry = weekEntry(day), rows = entry?.rows || [], logs = entry?.logs || [];
    const isToday = day === today;
    // Hours already written on a later day lock this (earlier) day for this task.
    const writtenLater = (weekState?.latest_written || '') > day;
    const editable = !future(day) && !locked && !writtenLater;
    const pending = rows.some(r => r.status === 'sending');
    const header = `<div class="week-day-head"><span class="week-day${isToday ? ' today' : ''}">${weekDayLabel(day)}</span>${isToday ? '<small>今天</small>' : ''}${future(day) ? '<small>未到</small>' : ''}</div>`;
    const writtenRows = logs.map(log => `<div class="week-row written"><span class="hours-num">${hourText(log.hours)}h</span><span class="clip">${h(log.work)}</span><span class="week-state">已写入</span></div>`).join('');
    const finishing = rows.some(r => r.mode === 'finish' && r.status === 'draft');
    const addable = editable && !pending && !finishing;
    const draftRows = [...rows.filter(r => r.status !== 'written'), ...AIWWorkHours.unlinkedReceipts(rows, logs)]
      .map(row => weekRowHTML(row, addable)).join('');
    return `<div class="week-day-block${isToday ? ' today' : ''}" data-day="${day}">${header}${writtenRows}${draftRows}
      ${addable ? `<button type="button" class="text week-add-day" data-action="week-add" ${data(day)}>＋ 记一笔</button>` : ''}
      ${writtenLater && !locked ? '<p class="hint">更晚的日期已写入工时，这一天不能再补录。</p>' : ''}
      ${pending || finishing ? button('day-open',pending ? '核对写入结果' : '核对完成草稿','clock','text',data(day)) : ''}
    </div>`;
  };
  // Current week: today first so the common case needs no scrolling. Other weeks: natural order.
  const order = days.includes(today) ? [today, ...days.filter(d => d !== today)] : days;
  host.innerHTML = order.map(block).join('');
  for (const item of $$('.week-day-block',host)) item.dataset.saved = JSON.stringify(collectWeekRows(item.dataset.day));
  updateWeekControls();
}
function weekRowHTML(row, editable) {
  if (row.status !== 'draft' || !editable) {
    const label = (row.mode === 'finish' ? '完成 · ' : '') + (weekStatusText[row.status] || row.status);
    return `<div class="week-row ${h(row.status)}"><span class="hours-num">${hourText(row.hours)}h</span><span class="clip">${h(row.work)}</span><span class="week-state">${label}</span></div>`;
  }
  return `<div class="week-row editable draft" data-row-id="${h(row.id)}">
    <input type="number" name="hours" min="1" max="24" step="1" value="${hourText(row.hours)}" aria-label="小时" required>
    <input type="text" name="work" maxlength="600" value="${h(row.work)}" aria-label="工作内容" placeholder="做了什么" required>
    ${remainingInput(row)}
    ${mini('week-remove','移除','trash',data(row.id))}
  </div>`;
}
function collectWeekRows(day) {
  return $$(`.week-day-block[data-day="${day}"] .week-row.editable`).map(rowEl => ({
    ...weekEntry(day)?.rows.find(r => r.id === rowEl.dataset.rowId),
    id: rowEl.dataset.rowId || undefined, task_id: task?.id, mode: 'log',
    remaining: $('[name=remaining]', rowEl).value,
    hours: $('[name=hours]', rowEl).value, work: $('[name=work]', rowEl).value,
  }));
}
function weekDirtyDays() {
  return $$('.week-day-block').filter(block => block.dataset.saved && block.dataset.saved !== JSON.stringify(collectWeekRows(block.dataset.day))).map(block => block.dataset.day);
}
function updateWeekControls() {
  const dirty = weekDirtyDays().length > 0;
  const drafts = (weekState?.days || []).some(d => d.rows.some(r => r.status === 'draft'));
  const save = $('#week-save'), submit = $('#week-submit');
  if (save) { save.hidden = !dirty; save.disabled = busy; }
  if (submit) { submit.hidden = dirty || !drafts; submit.disabled = busy; }
}
function weekFeedback(text = '', warning = false) {
  const node = $('#week-feedback');
  if (!node) return;
  node.hidden = !text;
  node.textContent = text;
  node.classList.toggle('error', !!warning);
}
function remainingInput(row = {}) {
  const value = row.automatic_remaining ? '' : row.remaining ?? '';
  const hint = row.automatic_remaining ? '预计剩余 ' + row.remaining + 'h' : '预计剩余';
  return `<input type="number" name="remaining" min="0" max="99999" step="1" value="${h(String(value))}" aria-label="预计剩余小时，留空自动计算" placeholder="${h(hint)}" title="预计剩余小时，留空自动计算">`;
}
async function weekSave() {
  const changes = weekDirtyDays().map(day => ({day, rows:collectWeekRows(day),
    version:weekEntry(day)?.version || weekState.versions?.[day] || ''}));
  if (!changes.length) return;
  for (const {rows} of changes) validateHours(rows);
  const host = $('#task-week-rows');
  host.inert = true;
  try {
    let result;
    for (const change of changes) {
      result = await request('/api/work-tasks/task-save', {task_id:task.id, date:change.day, ...change});
      weekState = result.task;
      const block = $(`.week-day-block[data-day="${change.day}"]`);
      block.dataset.saved = JSON.stringify(collectWeekRows(change.day));
    }
    renderTaskWeek();
    await refreshHours(result, task.id);
    weekFeedback('草稿已保存。核对后可写入禅道。');
  } finally { host.inert = false; }
}
async function weekSubmit() {
  if (weekDirtyDays().length) throw Error('请先保存工时草稿。');
  const days = weekState.days.filter(d => d.rows.some(r => r.status === 'draft'));
  if (days.some(d => d.rows.some(r => r.status === 'sending' || (r.mode === 'finish' && r.status === 'draft'))))
    throw Error('请先在对应日期核对完成草稿或写入结果。');
  const rows = days.flatMap(d => d.rows.filter(r => r.status === 'draft'));
  if (!rows.length || !confirm('确认写入禅道？任务 #' + task.id + ' · ' + AIWWorkHours.summary(rows))) return;
  const versions = Object.fromEntries(days.map(d => [d.day,d.version]));
  const host = $('#task-week-rows');
  host.inert = true;
  try {
    const result = await request('/api/work-tasks/task-submit', {task_id:task.id, date:openTaskWeek(), versions, confirmed:true});
    weekState = result.task;
    renderTaskWeek();
    await refreshHours(result, task.id);
    const warning = (result.warnings || []).join('\n');
    weekFeedback(warning || '已写入禅道。', !!warning);
  } finally { host.inert = false; }
}
/* ---- 今日工时 · 合并自工时页 ----------------------------------------------------------
   One dialog does what the standalone 工时明细 page did for a single day: generate a draft from
   Git activity, edit / add rows, top the day up to 8h, save, and write to ZenTao. It talks to
   the same /api/work-tasks endpoints, so every rule (locked days, daily ceiling, version check)
   stays in one place on the server. */
let dayState = null, dayTab = 'draft';
/* 7.0 智能工时建议：按当天研发记录（提交 / 合并请求 / 会话 / 说明）整理出的建议行，只存在内存里；
 * 用户逐条「加入草稿」后才写入（dev-accept），不会自动凑满 8 小时，也不写入禅道。 */
let daySuggestions = [];
let daySuggestDate = '';
let daySuggestLoading = false;
function dayRowsOf(taskId) {
  return (dayState?.draft?.rows || []).filter(r => r.task_id === taskId);
}
function dayHoursOf(taskId) {
  const rows = dayRowsOf(taskId), logs = (dayState?.logs || []).filter(l => l.task_id === taskId);
  const draft = rows.filter(r => r.status === 'draft').reduce((s, r) => s + Number(r.hours || 0), 0);
  const written = AIWWorkHours.unlinkedReceipts(rows, logs).reduce((s, r) => s + Number(r.hours || 0), 0)
    + logs.reduce((s, l) => s + Number(l.hours || 0), 0);
  return {draft, written};
}
function todayBadge(t) {
  if (!dayState || dayState.date !== state.today) return '';
  const {draft, written} = dayHoursOf(t.id);
  if (!draft && !written) return '';
  return `<span class="day-hours${draft ? ' has-draft' : ''}" title="今天：已写入 ${hourText(written)}h${draft ? ` · 草稿 ${hourText(draft)}h` : ''}">${written ? hourText(written) + 'h' : ''}${draft ? `<b>+${hourText(draft)}h</b>` : ''}</span>`;
}
async function loadDay(date = state.today) {
  // GET with ?date=; the server answers with that day's draft, logs and week stats.
  dayState = await request('/api/work-tasks' + (date && date !== state.today ? '?date=' + date : ''));
  return dayState;
}
async function openDay(date = state.today, taskId = '') {
  if (weekDirtyDays().length) throw Error('请先保存任务下的工时草稿。');
  dayTab = 'draft';
  pop('填写工时', `<div id="day-body">${loading('正在读取工时…', true)}</div>`,
    button('close', '关闭', '', 'quiet') + button('day-save', '保存草稿', 'check', 'primary', 'id="day-save" disabled'), 'day', true);
  const host = $('#day-body');
  try {
    const snapshot = await request('/api/work-tasks?date=' + encodeURIComponent(date));
    if (!host.isConnected) return;
    dayState = snapshot;
    if (daySuggestDate !== snapshot.date) daySuggestions = [];
    renderDay(taskId);
  } catch (error) { host.innerHTML = `<p class="warning">${h(error.message)}</p>`; }
}
function updateDayControls() {
  const save = $('#day-save'), submit = $('#day-batch-submit');
  if (save) {
    save.hidden = dayTab !== 'draft';
    save.disabled = !modalDirty;
  }
  if (submit) {
    submit.disabled = modalDirty || !dayState.draft.rows.some(r => r.status === 'draft')
      || dayState.draft.rows.some(r => r.status === 'sending');
  }
}
function dayDiscardSafe() {
  if (modalDirty) throw Error('请先保存工时草稿。');
}
function renderDay(taskId = '') {
  const host = $('#day-body');
  if (!host || !dayState) return;
  const s = dayState, today = state.today;
  const draftRows = s.draft.rows.filter(r => r.status === 'draft');
  const pending = s.draft.rows.filter(r => r.status === 'sending');
  const written = AIWWorkHours.unlinkedReceipts(s.draft.rows, s.logs);
  const sum = rows => hourText(rows.reduce((t, r) => t + Number(r.hours || 0), 0));
  const logSum = hourText(s.logs.reduce((t, l) => t + Number(l.hours || 0), 0));
  const writtenHours = Number(sum(written)) + Number(logSum);
  const draftHours = Number(sum(draftRows.filter(r => !r.finished_at || r.finished_at.startsWith(s.date))));
  const total = writtenHours + draftHours;
  const tasks = new Map(s.tasks.filter(t => t.active).map(t => [t.id, t]));
  const locked = new Set(s.locked_tasks || []);
  const blockers = s.generation_blockers || [];
  const finishable = s.tasks.filter(t => t.active && !isFinished(t) && !locked.has(t.id));
  const finishList = finishable.map(t => {
    const pendingTask = draftRows.some(r => r.task_id === t.id) || pending.some(r => r.task_id === t.id);
    return `<div><span>#${h(t.id)} ${h(t.name)}</span>${pendingTask
      ? '<small>请先处理工时草稿或核对写入结果</small>'
      : button('day-finish', '完成任务', 'check', 'quiet', data(t.id))}</div>`;
  }).join('');
  const rowHTML = r => {
    const task = tasks.get(r.task_id), done = r.status !== 'draft';
    const name = task?.name || (state.tasks.find(t => t.id === r.task_id)?.name) || '';
    const finish = r.mode === 'finish';
    return `<div class="day-row ${h(r.status)}" data-row-id="${h(r.id || '')}" data-task="${h(r.task_id)}">
      <span class="day-task">#${h(r.task_id)} <span class="clip">${h(name)}</span></span>
      ${done ? `<span class="hours-num">${hourText(r.hours)}h</span><span class="clip">${h(r.work)}</span><span class="week-state">${weekStatusText[r.status] || r.status}</span>`
        : `<input type="number" name="hours" min="${finish ? 0 : 1}" max="24" step="1" value="${hourText(r.hours)}" aria-label="小时" required>
           <input type="text" name="work" maxlength="600" value="${h(r.work)}" aria-label="工作内容" placeholder="做了什么" required>
           ${finish ? '<span class="week-state">完成 · 剩余 0h</span>' : remainingInput(r)}
           ${mini('day-remove', '移除', 'trash', data(r.id))}
           ${finish ? `<div class="aw-finish-row">
             <label>实际完成时间 <input type="datetime-local" name="finished_at" value="${h(r.finished_at.replace(' ','T'))}"></label>
             <label>AI 辅助比例 <select name="ai"><option value="70" ${r.ai == 70 ? 'selected' : ''}>70%</option><option value="80" ${r.ai == 80 ? 'selected' : ''}>80%</option></select></label>
             <span>交付物 ${h(r.review_url)}</span></div>` : ''}`}
    </div>`;
  };
  const addRow = `<div class="day-row add"><select name="task_id" aria-label="任务"><option value="">选择任务…</option>
      ${s.tasks.filter(t => t.active && !isFinished(t)).map(t => `<option value="${h(t.id)}" ${locked.has(t.id) ? 'disabled' : ''}>#${h(t.id)} ${h(t.name)}${locked.has(t.id) ? '（更晚日期已写入，不能补录）' : ''}</option>`).join('')}</select>
      <input type="number" name="hours" min="1" max="24" step="1" placeholder="小时" aria-label="小时">
      <input type="text" name="work" maxlength="600" placeholder="做了什么" aria-label="工作内容">
      ${remainingInput()}${mini('day-add', '添加', 'plus')}</div>`;
  const stats = s.weeks.map(w => `<tr class="${w.start === s.start ? 'current' : ''}"><td>${h(w.label || w.start)}</td>
      <td class="numeric">${hourText(w.hours)}</td><td class="numeric">${hourText(w.logged_hours)}</td><td class="numeric">${hourText(w.draft_hours)}</td></tr>`).join('');
  host.innerHTML = `<div class="day-head"><label class="date-control">工作日期 <input type="date" id="day-date" value="${h(s.date)}" max="${h(today)}"></label>
      <div class="day-metrics"><span>已写入 <strong>${hourText(writtenHours)}</strong>h</span><span>草稿 <strong>${hourText(draftHours)}</strong>h</span><span>合计 <strong>${hourText(total)}</strong>h</span>
        ${s.supplement ? `<span class="hint">还可补充到 ${s.supplement.ceiling}h</span>` : ''}</div></div>
    ${blockers.length ? `<p class="message warning">${blockers.map(h).join('；')}</p>` : ''}
    <div class="day-tabs"><button type="button" class="${dayTab === 'draft' ? 'current' : ''}" data-action="day-tab" data-id="draft">工时草稿</button>
      <button type="button" class="${dayTab === 'suggest' ? 'current' : ''}" data-action="day-tab" data-id="suggest">AI 建议${daySuggestions.length ? ` <span class="chip">${daySuggestions.length}</span>` : ''}</button>
      <button type="button" class="${dayTab === 'stats' ? 'current' : ''}" data-action="day-tab" data-id="stats">每周统计</button>
      ${dayTab === 'draft' ? `<span class="day-batch">
        ${supplementRoom(s) > 0 ? `<button type="button" class="quiet" data-action="day-supplement-open" data-tip="从尚未记工时的任务里补几小时">${icon('plus')}补充工时</button>` : ''}
        <button type="button" class="quiet" data-action="day-generate" id="day-batch-generate" ${s.generation_blockers?.length ? 'disabled' : ''} data-tip="按当天 Git 提交一键生成全部草稿">${icon('sync')}生成草稿</button>
        <button type="button" class="primary" data-action="day-submit" id="day-batch-submit" ${!draftRows.length || pending.length ? 'disabled' : ''} data-tip="把当天全部草稿一次写入禅道">${icon('check')}${draftRows.some(r => r.mode === 'finish') ? '确认写入并完成任务' : '确认写入禅道'}</button>
      </span>` : ''}</div>
    ${dayTab === 'suggest' ? daySuggestHTML(s) : ''}
    <div ${dayTab === 'draft' ? '' : 'hidden'} id="day-draft-panel">
      ${s.logs.length ? `<details class="day-logged"><summary>禅道已记录 ${s.logs.length} 条 · ${logSum}h</summary>
        ${s.logs.map(l => `<div class="day-row written"><span class="hours-num">${hourText(l.hours)}h</span><span class="clip">${h(l.work)}</span></div>`).join('')}</details>` : ''}
      ${pending.length ? button('day-recheck', '核对写入结果','sync','quiet') : ''}
      <p class="hint">按任务填写本次耗时、工作内容和预计剩余（小时）。预计剩余留空时自动扣减。保存草稿不会写入禅道。</p>
      ${written.map(rowHTML).join('')}${pending.map(rowHTML).join('')}${draftRows.map(rowHTML).join('')}
      ${addRow}
      ${finishList ? `<details class="aw-day-finish"><summary>完成任务</summary>${finishList}</details>` : ''}
      ${!s.tasks.some(t => t.active) ? '<p class="empty-line">本周还没有可记工时的任务。请在「我的任务」里同步禅道任务（只有绑定了禅道的任务才能记录工时）。</p>' : ''}
    </div>
    <div ${dayTab === 'stats' ? '' : 'hidden'} id="day-stats-panel">
      <table class="day-stats"><thead><tr><th>周</th><th class="numeric">合计</th><th class="numeric">已写入</th><th class="numeric">草稿</th></tr></thead><tbody>${stats}</tbody></table>
    </div>`;
  modalDirty = false;
  const pick = $('.day-row.add select[name=task_id]', host);
  if (taskId) {
    const target = $$('.day-row.sending,.day-row.draft', host).find(row => row.dataset.task === String(taskId));
    const option = Array.from(pick?.options || []).find(o => o.value === String(taskId));
    if (target) {
      target.tabIndex = -1;
      target.classList.add('hours-target');
      ($('[name=hours]', target) || target).focus();
      target.scrollIntoView({block:'center'});
    } else if (pick && option && !option.disabled) {
      pick.value = String(taskId);
      $('.day-row.add [name=hours]', host)?.focus();
    } else notice('该任务在此日期不可填报，请核对任务状态和已写入的日期。', true);
  }
  wireSearchSelects(host);
  window.AIW?.mount?.(host);
  updateDayControls();
  $('#day-date')?.addEventListener('change', e => {
    const next = e.target.value;
    if (!next || next === s.date || next > today || (modalDirty && !confirm('切换日期将放弃未保存的修改，确定切换？'))) {
      e.target.value = s.date;
      e.target._flatpickr?.setDate(s.date, false);
      return;
    }
    void openDay(next);
  });
  if (dayTab === 'suggest' && !daySuggestLoading && daySuggestDate !== s.date) void daySuggest();
}
/* ---- AI 建议（7.0）：读取当天研发记录 → 建议行；每条可改小时 / 内容后加入草稿。没有记录的任务不出现。 ---- */
function daySuggestHTML(s) {
  const tasks = new Map(s.tasks.map(t => [t.id, t]));
  const locked = new Set(s.locked_tasks || []);
  const hasRow = id => (dayState?.draft?.rows || []).some(r => r.task_id === id) || (dayState?.logs || []).some(l => l.task_id === id);
  if (daySuggestLoading) return '<p class="hint" id="day-suggest-body">正在按当天研发记录整理工时建议…</p>';
  const rows = daySuggestions.filter(r => !hasRow(r.task_id));
  return `<div class="day-suggest" id="day-suggest-body">
    <div class="between day-suggest-head">
      <p class="hint" style="margin:0">依据当天的提交、合并请求、AI 会话和人工说明整理；工时为估算，加入草稿后请核对。没有记录的任务不会出现，也不会凑满 8 小时。</p>
      <button type="button" class="quiet" data-action="day-suggest" id="day-suggest-reload">${icon('sync')}重新整理</button>
    </div>
    ${daySuggestions.length && !rows.length ? '<p class="hint">这些任务当天已有草稿或已写入工时，不再重复建议。</p>' : ''}
    ${!daySuggestions.length ? '<p class="hint">当天没有可整理的研发记录，未生成工时建议。可以先关联代码目录或在任务详情里添加说明。</p>' : ''}
    ${rows.map(r => {
      const t = tasks.get(r.task_id), name = t?.name || (state.tasks.find(x => x.id === r.task_id)?.name) || '';
      const isLocked = locked.has(r.task_id);
      return `<div class="day-row suggested" data-task="${h(r.task_id)}">
        <span class="day-task">#${h(r.task_id)} <span class="clip">${h(name)}</span></span>
        <input type="number" name="hours" min="1" max="12" step="1" value="${hourText(r.hours)}" aria-label="小时" ${isLocked ? 'disabled' : ''}>
        <input type="text" name="work" maxlength="600" value="${h(r.work)}" aria-label="工作内容" ${isLocked ? 'disabled' : ''}>
        <span class="day-basis" title="${h(r.basis || '')}">${h(r.basis || '')}${r.ai !== '' && r.ai !== null && r.ai !== undefined ? ` · AI ${hourText(r.ai)}h` : ''}</span>
        ${isLocked ? '<span class="week-state">更晚日期已写入，不能补录</span>' : `<button type="button" class="mini" data-action="day-suggest-accept" data-id="${h(r.task_id)}">加入草稿</button>`}
      </div>`;
    }).join('')}
  </div>`;
}
async function daySuggest() {
  if (!dayState) return;
  daySuggestLoading = true;
  const snapshot = dayState;
  if ($('#day-suggest-body')) $('#day-suggest-body').innerHTML = '<p class="hint">正在按当天研发记录整理工时建议…</p>';
  try {
    const result = await post('dev-suggest', {date: dayState.date});
    if (snapshot !== dayState) return;
    daySuggestions = result.suggestions || [];
    daySuggestDate = dayState.date;
  } catch (error) {
    if (snapshot !== dayState) return;
    daySuggestions = []; daySuggestDate = snapshot.date;
    notice(error.message, true);
  } finally {
    daySuggestLoading = false;
    if (dayTab === 'suggest') renderDay();
  }
}
async function daySuggestAccept(id) {
  const host = $('#day-suggest-body');
  const row = host ? $(`.day-row[data-task="${CSS.escape(String(id))}"]`, host) : null;
  const hours = row ? Number($('[name=hours]', row)?.value || 0) : 0;
  const work = row ? $('[name=work]', row)?.value : '';
  if (!Number.isInteger(hours) || hours < 1 || hours > 12) throw new Error('工时需为 1–12 的整数小时。');
  if (!work?.trim()) throw new Error('请填写工作内容。');
  await post('dev-accept', {date: dayState.date, task_id: id, rows: daySuggestions, work: work.trim(), hours});
  dayState = await loadDay(dayState.date);
  daySuggestions = daySuggestions.filter(r => r.task_id !== id);
  dayTab = 'draft';
  renderDay();
  await refreshHours(dayState,id);
  notice('已加入草稿，确认后才会写入禅道。');
}
/* ---- 补充工时（用户自选小时数；范围 1 … min(上限 − 当前合计, 任务可用容量)，与独立工时页同一套后端规则） ---- */
function supplementRoom(s = dayState) {
  const room = s?.supplement;
  if (!room) return 0;
  const draft = (s.draft?.rows || []).filter(r => r.status === 'draft').reduce((t, r) => t + Number(r.hours || 0), 0);
  const written = (s.draft?.rows || []).filter(r => r.status === 'written').reduce((t, r) => t + Number(r.hours || 0), 0)
    + (s.logs || []).reduce((t, l) => t + Number(l.hours || 0), 0);
  const total = Number(room.total ?? (draft + written));
  return Math.max(0, Math.min(Number(room.ceiling || 10) - total, Number(room.capacity || 0)));
}
function daySupplementDialog() {
  const room = dayState?.supplement || {total: 0, ceiling: 10, extended: 12, capacity: 0};
  const max = supplementRoom();
  if (max < 1) throw new Error(Number(room.capacity || 0) < 1 ? '当前没有可补充的任务工时。' : `已达每日 ${room.ceiling} 小时上限，不可再补充。`);
  const chips = [];
  for (let hour = 1; hour <= Math.min(max, 6); hour++) chips.push(hour);
  if (max > 6) chips.push(max);
  pop('补充工时', `<div class="stack small-gap" id="supplement-body">
      <p class="hint" style="margin:0">从当天尚未记工时的任务里补几小时。可补充 <b>1–${max}</b> 小时（当前合计 ${hourText(room.total ?? 0)}h，上限 ${room.ceiling}h）。</p>
      <div class="day-supplement-chips">${chips.map((n, i) => `<button type="button" class="chip${i === Math.min(1, chips.length - 1) ? ' current' : ''}" data-action="day-supplement-pick" data-id="${n}" aria-pressed="${i === Math.min(1, chips.length - 1)}">${n}h</button>`).join('')}</div>
      ${input('hours', '或填写小时数', String(chips[Math.min(1, chips.length - 1)] || 1), '', 'type="number" min="1" max="' + max + '" step="1"')}
    </div>`,
    button('close', '取消', '', 'quiet') + button('day-supplement-save', '补充', 'check', 'primary'), 'day-supplement');
}
function validateHours(rows) {
  for (const r of rows) {
    if (!r.task_id) throw Error('请选择任务。');
    const minimum = r.mode === 'finish' ? 0 : 1;
    if (!r.work?.trim() && minimum) throw Error('请填写每条工时的工作内容。');
    const hours = Number(r.hours);
    if (r.hours === '' || !Number.isInteger(hours) || hours < minimum || hours > 24)
      throw Error(`本次耗时需为 ${minimum}–24 的整数小时。`);
    const remaining = Number(r.remaining || 0);
    if (!Number.isInteger(remaining) || remaining < 0 || remaining > 99999)
      throw Error('预计剩余需为非负整数，或留空自动计算。');
  }
}
function collectDayRows() {
  const host = $('#day-draft-panel');
  const rows = $$('.day-row.draft, .day-row.add', host).map(row => {
    const id = row.dataset.rowId || undefined;
    const previous = dayState.draft.rows.find(r => r.id === id);
    const task_id = row.dataset.task || $('[name=task_id]', row)?.value;
    const hours = $('[name=hours]', row).value, work = $('[name=work]', row).value;
    const remaining = $('[name=remaining]', row)?.value ?? '';
    if (!id && row.classList.contains('add') && !hours && !work && !remaining) return null;
    const result = {...previous, id, task_id, hours, work, remaining};
    if (previous?.mode === 'finish') {
      result.finished_at = $('[name=finished_at]', row).value;
      result.ai = $('[name=ai]', row).value;
    }
    return result;
  }).filter(Boolean);
  validateHours(rows);
  return rows;
}
async function daySave() {
  if (dayTab !== 'draft' || !modalDirty) return;
  const rows = collectDayRows();
  dayState = await request('/api/work-tasks/save', {
    date:dayState.date, version:dayState.draft.version, note:dayState.draft.note, rows});
  renderDay();
  await refreshHours(dayState);
  notice('草稿已保存。核对后可写入禅道。');
}
async function daySubmit(recheck = false) {
  dayDiscardSafe();
  const rows = dayState.draft.rows.filter(r => r.status === 'draft');
  if (!recheck && (!rows.length || !confirm('确认写入禅道？' + dayState.date + ' · ' + AIWWorkHours.summary(rows)))) return;
  dayState = await request('/api/work-tasks/' + (recheck ? 'recheck' : 'submit'),
    {date:dayState.date, version:dayState.draft.version, confirmed:!recheck});
  renderDay();
  await refreshHours(dayState);
  const warning = (dayState.warnings || []).join('\n');
  notice(warning || (recheck ? '已核对禅道日志。' : '已写入禅道。'), !!warning);
}
async function dayGenerate() {
  dayDiscardSafe();
  const b = $('#day-batch-generate');
  if (b) { b.disabled = true; b.classList.add('is-loading'); }
  try {
    dayState = await request('/api/work-tasks/generate', {date: dayState.date, version: dayState.draft.version});
    renderDay();
    await refreshHours(dayState);
    const warning = (dayState.warnings || []).join('\n');
    notice(warning || `已生成 ${dayState.generated ?? 0} 条草稿，请核对。`, !!warning && !dayState.generated);
  } catch (error) { notice(error.message, true); }
  finally { if (b?.isConnected) { b.disabled = false; b.classList.remove('is-loading'); } }
}
function switchTab(id) {
  tab = id;
  $$('.tabs button').forEach(b=>b.classList.toggle('current', b.dataset.id === id));
  $$('[data-panel]').forEach(div=>div.hidden = div.dataset.panel !== id);
  const scroller = $('#task-form-wrap');
  if (scroller) scroller.scrollTop = 0;
  // The drawer re-renders its own body on save; keep the form inside it if it is open.
  const drawer = $('#task-drawer');
  if (drawer?.open && !$('#drawer-body').contains($('#task-form-wrap'))) $('#drawer-body').appendChild($('#task-form-wrap'));
}
function taskData() {
  const form = $('#task-form');
  const values = formData(form);
  const data = new FormData(form);
  const selected = !library || library.error ? task.skills[currentRole()] || [] : data.getAll('selected');
  // Labels are multi-valued (开发 / 修 Bug / 优化); FormData keeps only the last one under fromEntries.
  values.labels = data.getAll('labels');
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
  const drawerOpen = $('#task-drawer')?.open;
  renderTask(keepPosition);
  // A save while the drawer is open re-renders the detail pane; move the fresh form back in and
  // drop the previous copy so the drawer never carries two forms (or another task's input).
  if (drawerOpen && $('#task-form-wrap')) {
    $$('#drawer-body > #task-form-wrap').forEach(stale => stale.remove());
    $('#drawer-body').appendChild($('#task-form-wrap'));
    $('#task-form-wrap').hidden = false;
  }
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

/* ---- Bug 二级页面：读取禅道指派给我的 Bug → 绑定任务 → 解决并回写，一条路完成。 ---- */
function bugLabel(row) {
  const st = row.raw_status || '';
  if (st === 'closed') return ['已关闭', 'closed'];
  if (st === 'resolved' || row.resolution) return ['已解决', 'done'];
  return [row.status || '未解决', 'doing'];
}
function bugScopeCounts(rows) {
  const counts = {active: 0, resolved: 0, closed: 0};
  for (const row of rows) {
    for (const [key, test] of Object.entries(bugScopeSet)) if (test(row)) counts[key]++;
  }
  return counts;
}
function bugFiltered() {
  const rows = (bugsState?.bugs || []).filter(bugScopeSet[bugsScope] || bugScopeSet.active);
  const needle = bugsQuery.trim().toLowerCase();
  if (!needle) return rows;
  return rows.filter(b => [b.id, b.title, b.severity, b.pri, b.status, b.product, b.module, b.bound?.name || '']
    .join(' ').toLowerCase().includes(needle));
}
function bugsListHTML() {
  const all = bugsState?.bugs || [];
  const rows = bugFiltered();
  const counts = bugScopeCounts(all);
  const scopes = [['active', '待处理'], ['resolved', '已解决'], ['closed', '已关闭']];
  return `${bugsError ? `<div class="blank"><p class="warning">${h(bugsError)}</p>${button('bugs-refresh', '重试', 'sync', 'primary')}</div>` : ''}
    ${!bugsState && !bugsError ? `<div class="bug-list-skeleton">${Array.from({length: 4}).map(() => `<div class="bug-skel"><span class="bone w40"></span><span class="bone"></span><span class="bone w70"></span></div>`).join('')}</div>` : ''}
    ${bugsState ? `<div class="filters"><label class="search">${icon('search')}<input type="search" id="bug-search" value="${h(bugsQuery)}" placeholder="搜索 Bug 编号、标题或已绑定任务" aria-label="搜索 Bug"></label>
      <div class="scopes">${scopes.map(([id, text]) => button('bug-scope', `${text} ${counts[id] || 0}`, '', id === bugsScope ? 'current' : '', data(id))).join('')}</div></div>
      <div class="bug-list" id="bug-rows">${rows.map(bugRowHTML).join('') || `<div class="nothing">${all.length ? '没有符合条件的 Bug。' : '禅道里没有指派给你的 Bug。'}</div>`}</div>` : ''}`;
}
function bugRowHTML(b) {
  const [label, cls] = bugLabel(b);
  const bound = b.bound || {};
  return `<article class="bug-row" data-bug="${h(b.id)}">
    <div class="between"><div class="bug-row-head"><span class="bug-id">#${h(b.id)}</span><h3>${h(b.title || '（无标题）')}</h3></div>
      <span class="row-status ${h(cls)}">${h(label)}</span></div>
    <div class="bug-row-meta">${b.severity ? `<span>严重程度 ${h(b.severity)}</span>` : ''}${b.pri ? `<span>优先级 ${h(b.pri)}</span>` : ''}${b.opened_at ? `<span>${h(b.opened_at)}</span>` : ''}${b.deadline ? `<span>截止 ${h(b.deadline)}</span>` : ''}${b.bound?.step && b.bound.step !== 'done' ? `<span>修复进度：${h({triage:'已定位', fix:'已修复', commit:'已提交'}[b.bound.step] || b.bound.step)}</span>` : ''}</div>
    ${bound.key ? `<p class="bug-row-bind">${icon('link')}已绑定任务 <button type="button" class="link" data-action="bug-open-task" data-key="${h(bound.key)}">${h(bound.name || bound.key)}</button></p>` : ''}
    <div class="bug-row-actions">
      ${button('bug-detail-open', '查看详情', 'notes', 'quiet', data(b.id))}
      ${bound.key
        ? button('bug-open-task', '打开任务', 'arrow', 'quiet', `data-key="${h(bound.key)}"`)
        : button('bug-bind-open', '绑定到任务', 'link', 'quiet', data(b.id))}
      ${['closed'].includes(b.raw_status || '') ? '' : button('bug-resolve-open', '解决 Bug', 'check', 'primary', data(b.id))}
      ${b.url ? `<a class="button text" href="${h(b.url)}" target="_blank" rel="noopener">${icon('external')}禅道</a>` : ''}
    </div>
  </article>`;
}
function refreshBugRows() {
  const host = $('#bug-rows');
  if (!host) return;
  const rows = bugFiltered();
  host.innerHTML = rows.map(bugRowHTML).join('') || `<div class="nothing">${(bugsState?.bugs || []).length ? '没有符合条件的 Bug。' : '禅道里没有指派给你的 Bug。'}</div>`;
}
/* Bug 页由 Vue 渲染（frontend/src/features/bugs）：列表、筛选、详情、绑定与解决对话框都在模块里；
   壳层只负责挂载、导航与「绑定后打开任务」。旧版 ``bugsState`` 相关函数仅作为 bundle 缺失时的回退。 */
function showBugs() {
  const content = $('#content');
  if (!content) return;
  if (!state.connections.zentao_ready) {
    content.innerHTML = blank('先把禅道连接配置好', 'Bug 页面会读取指派给你的禅道 Bug，并支持绑定任务、解决并回写。',
      button('nav', '去配置连接', 'link', 'primary', data('settings') + ' data-section="connections"'));
    return;
  }
  if (window.AIWFrontend?.mountBugs) {
    if (!bugsMount) {
      content.innerHTML = '<div id="bugs-vue"></div>';
      bugsMount = window.AIWFrontend.mountBugs($('#bugs-vue'), icons, featureTransport, bugsSeed());
    } else bugsMount.update(bugsSeed());
    return;
  }
  // ---- legacy fallback (bundle missing) ----
  content.innerHTML = `<div class="page bug-page"><div class="between"><div><h2>指派给我的 Bug</h2>
      <p class="hint" id="bug-sub" style="margin:2px 0 0">${bugSubtitleHTML()}</p></div></div>
    <div id="bug-list-wrap">${bugsListHTML()}</div></div>`;
  loadBugs();
}
function bugSubtitleHTML() {
  if (!bugsState) return '读取禅道里指派给你的 Bug，可绑定到任务，或直接解决并回写禅道。';
  if (bugsError) return '读取失败，可稍后点右上角「刷新 Bug」重试。';
  const total = (bugsState.bugs || []).length;
  return `${bugsState.account ? `禅道账号 ${h(bugsState.account)} · ` : ''}共 ${total} 个。读取 Bug 后可绑定到任务，或直接解决并回写禅道。`;
}
/* 日报周报页（7.0）：Vue 渲染（范围、生成、编辑、草稿、复制、导出），壳层只提供页面容器与路由。 */
let reportsMount = null;
function unmountReports() { if (reportsMount) { try { reportsMount.unmount(); } catch {} reportsMount = null; } }
function showReports() {
  const content = $('#content');
  if (!content) return;
  if (!window.AIWFrontend?.mountReports) {
    content.innerHTML = '<div class="card"><p>前端资源（aiw-frontend.js）缺失，请重新打包或刷新页面。</p></div>';
    return;
  }
  content.innerHTML = '<div id="reports-vue"></div>';
  unmountReports();
  reportsMount = window.AIWFrontend.mountReports($('#reports-vue'), icons, featureTransport);
}
async function loadBugs(force = true, background = false) {
  if (bugsLoading) return;
  if (bugsState && !force) { $('#bug-list-wrap').innerHTML = bugsListHTML(); return; }
  bugsLoading = true;
  bugsError = '';
  const wrap = $('#bug-list-wrap');
  if (wrap) wrap.innerHTML = bugsListHTML();
  const headerButton = $('.page-head [data-action=bugs-refresh]');
  if (headerButton) { headerButton.disabled = true; headerButton.innerHTML = `${icon('sync')}读取中…`; }
  try {
    bugsState = await post('bugs-state', {background});
    bugsError = '';
  } catch (error) {
    bugsState = null;
    bugsError = error.message || '读取禅道 Bug 失败。';
  } finally {
    bugsLoading = false;
    if (headerButton && headerButton.isConnected) { headerButton.disabled = false; headerButton.innerHTML = `${icon('sync')}刷新 Bug`; }
  }
  if (page === 'bugs' && $('#bug-list-wrap')) $('#bug-list-wrap').innerHTML = bugsListHTML();
  const sub = $('#bug-sub');
  if (sub) sub.innerHTML = bugSubtitleHTML();
}
async function openBugDetail(id) {
  const row = (bugsState?.bugs || []).find(b => String(b.id) === String(id)) || {};
  pop(`Bug #${id} 详情`, `<div class="bug-detail"><div class="score-loading"><span class="spinner"></span><span>正在读取禅道 Bug 详情…</span></div></div>`,
    button('close', '关闭', '', 'quiet') + (row.url ? `<a class="button" href="${h(row.url)}" target="_blank" rel="noopener">${icon('external')}在禅道打开</a>` : '') + button('bug-resolve-open', '解决 Bug', 'check', 'primary', data(id)), 'bug-detail', true);
  try {
    const detail = (await post('bug-open', {id})).bug;
    const facts = [['严重程度', detail.severity], ['优先级', detail.pri], ['状态', detail.status], ['产品', detail.product],
      ['模块', detail.module], ['创建人', detail.opened_by], ['创建日期', detail.opened_at], ['负责人', detail.assigned_to]].filter(([, v]) => v);
    const host = $('.bug-detail');
    if (!host) return;
    host.innerHTML = `<div class="stack small-gap"><h3><span class="bug-id">Bug #${h(detail.id)}</span> ${h(detail.title || '')}</h3>
      <div class="task-facts bug-facts">${facts.map(([k, v]) => `<span class="fact"><small>${h(k)}</small>${h(v)}</span>`).join('')}</div>
      ${detail.steps ? `<details class="source" open><summary>复现步骤</summary><p>${h(detail.steps)}</p></details>` : '<p class="hint">这个 Bug 没有填写复现步骤。</p>'}
      ${(detail.upstream_links || []).length ? `<p class="hint">相关链接：${detail.upstream_links.map(l => `<a href="${h(l)}" target="_blank" rel="noopener">${h(l.replace(/^https?:\/\//, '').slice(0, 56))}</a>`).join(' · ')}</p>` : ''}
      ${(detail.history || []).length ? `<details class="source"><summary>禅道处理动态 · ${detail.history.length}</summary>${detail.history.map(e => `<p><small>${h(e.when)} ${h(e.who)} ${h(e.action)}</small>${e.note ? `<br>${h(e.note)}` : ''}</p>`).join('')}</details>` : ''}
    </div>`;
  } catch (error) {
    const host = $('.bug-detail');
    if (host) host.innerHTML = `<p class="warning">${h(error.message)}</p>`;
  }
}
function bugBindDialog(id) {
  const row = (bugsState?.bugs || []).find(b => String(b.id) === String(id)) || {id};
  const bound = row.bound?.key;
  const candidates = bugsState?.tasks || [];
  const local = candidates.filter(t => t.source !== 'zentao');
  const remote = candidates.filter(t => t.source === 'zentao' && t.key !== bound);
  // Open tasks first, then the closed ones (greyed out) so the list stays informative.
  const closedStatus = new Set(['done', 'pause', 'closed', 'cancel']);
  const isOpen = t => t.selectable !== false && !closedStatus.has(t.status);
  const ordered = [...candidates.filter(isOpen), ...candidates.filter(t => !isOpen(t))];
  const label = t => {
    const st = t.status ? `（${statusNames[t.status] || t.status}）` : '';
    const dead = t.deadline && !t.deadline.startsWith('0000') ? ` · 截止 ${t.deadline.slice(5)}` : '';
    return `${t.source === 'zentao' ? '#' + t.key.slice(3) + ' ' : '本地 · '}${t.name}${st}${dead}`;
  };
  const openCount = candidates.filter(isOpen).length;
  const closedCount = candidates.length - openCount;
  const hint = candidates.length
    ? `共 ${candidates.length} 个任务：可选 ${openCount} 个（本地修 Bug 任务 ${local.filter(isOpen).length} 个，远端未完成任务 ${remote.filter(isOpen).length} 个）${closedCount ? `，已完成 / 已暂停 ${closedCount} 个（不可选）` : ''}。`
    : '还没有可选任务，可以直接新建一个「修 Bug」任务。';
  // Native <select> with disabled options: done / paused tasks are listed but cannot be picked.
  const picker = candidates.length ? `<label>选择任务（本地修 Bug 任务 / 远端未完成任务）
      <select name="key">
        <option value="">请选择…</option>
        ${ordered.map(t => `<option value="${h(t.key)}" ${t.key === bound ? 'selected' : ''} ${isOpen(t) ? '' : 'disabled'}>${h(label(t))}${isOpen(t) ? '' : ' — 不可选'}</option>`).join('')}
      </select></label>` : '';
  return pop(`绑定 Bug #${h(id)} 到任务`, `<div class="stack small-gap">
      <p>将 Bug <strong>#${h(id)}</strong> ${h(row.title || '')} 绑定到任务；绑定后可在任务页按步骤修复并回写禅道。</p>
      <p class="hint" style="margin-top:0">${hint}</p>
      ${picker}
      <label class="tick"><input type="checkbox" name="create_new" value="1" ${candidates.some(isOpen) ? '' : 'checked'}> 新建「修 Bug」任务并绑定</label>
    </div>`,
    button('close', '取消', '', 'quiet') + button('bug-bind-submit', '绑定并打开任务', 'check', 'primary', data(id)), 'bug-bind');
}
async function bugBindSubmit(id) {
  const form = $('#dialog-body');
  const values = formData(form);
  const createNew = !!values.create_new || !values.key;
  if (!createNew) {
    const picked = (bugsState?.tasks || []).find(t => t.key === values.key);
    if (picked && picked.selectable === false) throw new Error(`「${picked.name}」已完成或已暂停，不能再绑定 Bug。请选择一个进行中的任务。`);
  }
  if (!createNew && !values.key) throw new Error('请选择一个任务，或勾选新建任务。');
  const result = await post('bug-bind-task', createNew ? {id} : {id, key: values.key});
  closeModal(true);
  notice(result.message || '已绑定到任务。');
  state = await load();
  await navigate('tasks', result.key);
  if (task) { tab = 'bugfix'; renderTask(true); }
}
function bugResolveDialog(id) {
  const row = (bugsState?.bugs || []).find(b => String(b.id) === String(id)) || {id};
  const boundName = row.bound?.name || '';
  pop(`解决 Bug #${h(id)}`, `<div class="stack small-gap">
      <p><strong>#${h(id)}</strong> ${h(row.title || '')}</p>
      ${area('comment', '处理记录（写入禅道备注）', '', '根因、改动文件、验证步骤', 4, 6000)}
      <div class="grid">${input('resolvedBuild', '解决版本', 'trunk', '如 trunk / 2.3.1', 'maxlength="100"')}
        ${select('resolution', '解决方案', {fixed:'已解决', notrepro:'无法重现', duplicate:'重复 Bug', external:'外部原因'}, 'fixed')}</div>
      <label class="tick"><input type="checkbox" name="log_task" value="1" checked> 是否记录日志到任务中${boundName ? `（写入禅道任务「${h(boundName)}」备注）` : '（Bug 绑定禅道任务后生效）'}</label>
      <p class="hint">解决会直接回写禅道；勾选后会同时把处理记录作为备注写入所绑定的禅道任务。</p>
    </div>`,
    button('close', '取消', '', 'quiet') + button('bug-resolve-submit', '回写禅道', 'external', 'primary', data(id)), 'bug-resolve');
}
async function bugResolveSubmit(id) {
  const values = formData($('#dialog-body'));
  if (!String(values.comment || '').trim()) throw new Error('请填写处理记录（根因、改动文件或验证步骤）后再回写禅道。');
  const result = await post('bug-resolve-quick', {
    id,
    comment: values.comment,
    resolvedBuild: values.resolvedBuild,
    resolution: values.resolution,
    log_task: values.log_task ? '1' : '0',
  });
  closeModal(true);
  notice(result.message || `已回写禅道 Bug #${id}。`);
  state = await load();
  syncShellSnapshot();
  if (page === 'bugs') { bugsState = null; await loadBugs(); }
}
function bugOpenTask(key) {
  if (!leave()) return;
  navigate('tasks', key);
}
/* Skills 仓库放在设置中心里：按当前角色维护规范，支持切换共享 / 个人目录。 */
function skillsSection() {
  const role = currentRole();
  if (!library) return `${settingsHeader('Skills 仓库', '管理当前角色的 Skills 规范。')}
    <div class="settings-card pad"><div class="agent-loading"><span class="spinner"></span><span>正在读取规范…</span></div></div>`;
  return `${settingsHeader('Skills 仓库', `当前角色「${roles[role][0]}」的开发规范。可添加团队共享的 Skill，也可切换仓库目录。`)}
    <section class="settings-subsection">
      <div class="between"><div><h3 class="settings-subsection-title">${roles[role][0]}规范</h3>
        <p class="${library.error?'warning':'settings-row-description'}">${h(library.error || (library.shared?'共享目录':'个人目录') + ' · ' + library.directory)}</p></div>
        <span class="actions">${button('directory','仓库目录','folder','quiet')}${button('refresh-skills','刷新','sync','quiet')}${button('skill','新建 Skill','plus','primary')}</span></div>
      <div class="between settings-skills-bar">${search('搜索名称、用途或正文')}
        <div class="scopes">${button('skill-scope','使用中','',skillScope?'':'current')+button('skill-scope',`已移除 ${library.deleted.length}`,'',skillScope?'current':'',data('removed'))}</div></div>
      <div id="cards" class="cards settings-cards"></div>
    </section>`;
}
function cards() {
  const box = $('#cards');
  if (!box || !library) return;
  const items = skillScope ? library.deleted : library.skills;
  const rows = items.filter(item=>[item.name,item.description,item.content].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
  box.innerHTML = rows.map(item => {
    const actions = skillScope ? button('skill-restore','恢复','back','',data(item.id)) :
      button('skill','编辑','pen','',data(item.id))+mini('skill-delete','移除','trash',data(item.id));
    return `<article class="tile ${currentRole()}"><div class="between"><i>${icon('notes')}</i>
      <small>${item.builtin?'内置模板':'团队规范'}</small></div>
      <h3>${h(item.name)}</h3><p>${h(item.description)}</p><pre>${h(item.content.slice(0,220))}</pre>
      <div class="actions">${actions}</div></article>`;
  }).join('') || (query || skillScope ? '<p>没有匹配的记录。</p>' :
    blank('暂无规范','可以添加一份团队共同维护的 Skill。',button('skill','新建 Skill','plus','primary')));
}
/* ========== 设置中心：左侧分组导航 + 右侧分段内容（结构取自 Antumi） ========== */
/* 分区键名即路由名（#settings/<section>），与 Vue ``shellStore.SETTINGS_GROUPS`` 保持一致。 */
const settingsTitle = {appearance:'外观', general:'通用设置', shortcuts:'快捷键', workspace:'本机工作区', connections:'连接配置', agents:'外部智能体', accounts:'账号与用量', skills:'Skills 仓库', archive:'已归档任务', about:'关于与更新'};
const settingsGroups = [
  ['个性化', [['appearance', '外观', 'pen'], ['general', '通用设置', 'settings'], ['shortcuts', '快捷键', 'code']]],
  ['工作区', [['workspace', '本机工作区', 'laptop'], ['connections', '连接配置', 'link']]],
  ['智能体', [['agents', '外部智能体', 'ai'], ['accounts', '账号与用量', 'account'], ['skills', 'Skills 仓库', 'books']]],
  ['数据管理', [['archive', '已归档任务', 'archive']]],
  ['其他', [['about', '关于与更新', 'notes']]],
];
const paletteName = id => (palettes.find(([key]) => key === id) || palettes[0])[1];
const schemeName = id => ({light:'浅色', dark:'深色', system:'跟随系统'}[id] || '跟随系统');
function settingsNav() {
  return `<nav class="settings-nav" aria-label="设置分组">${settingsGroups.map(([group, items]) => `<div class="settings-group">
    <p class="settings-group-title">${h(group)}</p>
    ${items.map(([id, text, symbol]) => `<button type="button" class="settings-nav-item" data-action="settings-section" ${data(id)}
      ${settingsSection === id ? 'aria-current="page"' : ''}>${icon(symbol)}${h(text)}</button>`).join('')}
  </div>`).join('')}</nav>`;
}
function settingsHeader(title, sub) {
  return `<header class="settings-section-header"><h2>${h(title)}</h2><p>${h(sub)}</p></header>`;
}
function paletteOptions() {
  const current = document.documentElement.dataset.palette || 'indigo';
  return `<div class="palette-options" role="radiogroup" aria-label="配色">${palettes.map(([id, name, note]) => `
    <button type="button" class="palette-option" role="radio" data-palette-set="${id}" data-palette-pick="${id}"
      aria-checked="${current === id}" title="${h(name + ' · ' + note)}">
      <span class="palette-swatch" aria-hidden="true">
        <span class="palette-swatch-half" data-palette="${id}" data-scheme="light"><span class="palette-swatch-card"><i class="palette-swatch-dot"></i><i class="palette-swatch-line"></i></span></span>
        <span class="palette-swatch-half" data-palette="${id}" data-scheme="dark"><span class="palette-swatch-card"><i class="palette-swatch-dot"></i><i class="palette-swatch-line"></i></span></span>
      </span>
      <span>${h(name)}</span>
    </button>`).join('')}</div>`;
}
function appearanceSection() {
  const scheme = document.documentElement.dataset.scheme || 'system';
  return `${settingsHeader('外观', '选择界面配色与明暗方案。选择会立即生效，并记住在本机。')}
    <section class="settings-subsection"><h3 class="settings-subsection-title">明暗</h3>
      <div class="settings-card"><div class="settings-row">
        <div class="settings-row-text"><div class="settings-row-label">界面方案</div>
          <p class="settings-row-description">「跟随系统」会随 macOS 的浅色 / 深色自动切换。</p></div>
        <div class="settings-row-control"><div class="segmented" role="radiogroup" aria-label="界面方案">
          ${[['light','浅色'],['dark','深色'],['system','跟随系统']].map(([id, text]) => `<button type="button" role="radio"
            data-scheme-set="${id}" data-scheme-pick="${id}" aria-checked="${scheme === id}">${text}</button>`).join('')}
        </div></div></div></div></section>
    <section class="settings-subsection"><h3 class="settings-subsection-title">配色</h3>
      <div class="settings-card"><div class="settings-row">
        <div class="settings-row-text"><div class="settings-row-label">主题配色</div>
          <p class="settings-row-description">当前：${h(paletteName(document.documentElement.dataset.palette || 'indigo'))}。五套配色各自定义浅色与深色两面的颜色。</p></div>
        <div class="settings-row-control">${paletteOptions()}</div></div></div></section>
    <section class="settings-subsection"><h3 class="settings-subsection-title">实时预览</h3>
      <div class="appearance-preview">
        <div class="preview-card">
          <div class="preview-head"><span class="preview-dot"></span><strong>卡片标题</strong><span class="preview-pill">进行中</span></div>
          <div class="preview-line"></div><div class="preview-line short"></div>
          <div class="preview-actions"><button type="button" class="primary">主要操作</button><button type="button">次要操作</button></div>
          <div class="preview-swatches" aria-hidden="true"><i class="t1"></i><i class="t2"></i><i class="t3"></i><i class="t4"></i><i class="t5"></i></div>
        </div>
        <div class="preview-card">
          <div class="preview-head"><span class="preview-pill" style="margin-left:0">${h(schemeName(document.documentElement.dataset.scheme || 'system'))} · ${h(paletteName(document.documentElement.dataset.palette || 'indigo'))}</span></div>
          <div class="preview-line"></div><div class="preview-line short"></div>
          <p class="settings-row-description">正文文本、弱化文本与状态色都取自当前配色。</p>
        </div>
      </div></section>`;
}
/* Official brand marks for the coding agents (Simple Icons, CC0; inlined for offline + CSP). The legacy
 * shell still renders the settings / accounts pages, so it needs the same glyphs as the Vue bundle.
 * Unknown ids and WorkBuddy (no public mark) fall back to a neutral line icon. */
const AGENT_BRAND_SVG = {
  codex: '<path fill="currentColor" d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"/>',
  claude: '<path fill="currentColor" d="M17.3041 3.541h-3.6718l6.696 16.918H24Zm-10.6082 0L0 20.459h3.7442l1.3693-3.5527h7.0052l1.3693 3.5528h3.7442L10.5363 3.5409Zm-.3712 10.2232 2.2914-5.9456 2.2914 5.9456Z"/>',
  cursor: '<path fill="currentColor" d="M11.503.131 1.891 5.678a.84.84 0 0 0-.42.726v11.188c0 .3.162.575.42.724l9.609 5.55a1 1 0 0 0 .998 0l9.61-5.55a.84.84 0 0 0 .42-.724V6.404a.84.84 0 0 0-.42-.726L12.497.131a1.01 1.01 0 0 0-.996 0M2.657 6.338h18.55c.263 0 .43.287.297.515L12.23 22.918c-.062.107-.229.064-.229-.06V12.335a.59.59 0 0 0-.295-.51l-9.11-5.257c-.109-.063-.064-.23.061-.23"/>',
  dsh: '<path fill="currentColor" d="M23.748 4.651c-.254-.124-.364.113-.512.233-.051.04-.094.09-.137.137-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.155-.708-.311-.955-.65-.172-.24-.219-.509-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.094.172.187.129.323-.082.28-.18.553-.266.833-.055.179-.137.218-.328.14a5.5 5.5 0 0 1-1.737-1.179c-.857-.828-1.631-1.743-2.597-2.46a12 12 0 0 0-.689-.47c-.985-.957.13-1.743.387-1.836.27-.098.094-.433-.778-.428-.872.003-1.67.295-2.687.685a3 3 0 0 1-.465.136 9.6 9.6 0 0 0-2.883-.101c-1.885.21-3.39 1.1-4.497 2.622C.082 8.776-.231 10.854.152 13.02c.403 2.284 1.568 4.175 3.36 5.653 1.857 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.132-.284 4.994-1.86.47.234.962.328 1.78.398.629.058 1.235-.031 1.705-.129.735-.155.684-.836.418-.961-2.155-1.004-1.682-.595-2.112-.926 1.095-1.295 2.768-3.598 3.284-6.733.05-.346.115-.834.108-1.114-.004-.171.035-.238.23-.257a4.2 4.2 0 0 0 1.545-.475c1.397-.763 1.96-2.016 2.093-3.517.02-.23-.004-.467-.247-.588M11.58 18.168c-2.088-1.642-3.101-2.183-3.52-2.16-.39.024-.32.472-.234.763.09.288.207.487.371.74.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.168-1.361-.801-2.5-1.86-3.301-3.306-.775-1.393-1.225-2.888-1.299-4.482-.02-.385.094-.522.477-.592a4.7 4.7 0 0 1 1.53-.038c2.131.311 3.946 1.264 5.467 2.774.868.86 1.525 1.887 2.202 2.89.72 1.066 1.494 2.082 2.48 2.915.348.291.626.513.892.677-.802.09-2.14.109-3.055-.615zm1.001-6.44a.306.306 0 0 1 .415-.287.3.3 0 0 1 .113.074.3.3 0 0 1 .086.214c0 .17-.136.307-.308.307a.303.303 0 0 1-.306-.307m3.11 1.596c-.2.081-.4.151-.591.16a1.25 1.25 0 0 1-.798-.254c-.274-.23-.47-.358-.551-.758a1.7 1.7 0 0 1 .015-.588c.07-.327-.007-.537-.238-.727-.188-.156-.426-.199-.689-.199a.6.6 0 0 1-.254-.078.253.253 0 0 1-.114-.358 1 1 0 0 1 .192-.21c.356-.202.767-.136 1.146.016.352.144.618.408 1.001.782.392.451.462.576.685.915.176.264.336.536.446.848.066.194-.02.353-.25.45"/>',
  codebuddy: '<path fill="currentColor" d="M18.636.289a1 1 0 0 0-.11 0c-.18.01-.195.02-.442.24-.716.636-1.722 2.546-2.703 5.137l-.274.72-.499.16c-1.554.498-2.934 1.128-4.157 1.893-1.174.73-1.81 1.207-2.768 2.056l-.578.51-.262-.045c-2.528-.447-4.8-.612-5.843-.43-.414.077-.757.216-.862.35-.092.12-.138.263-.138.474 0 .182.034.414.098.727.265 1.236.952 2.854 2.035 4.78l.7 1.236-.023.466c-.027.499 0 1.27.06 1.793.036.319.031.327-.135.516-.565.647-.708 1.676-.408 2.84h5.364l-.33-.57c-.64-1.108-.96-1.663-1.134-2.177a5.46 5.46 0 0 1 1.564-5.84c.408-.358.962-.678 2.072-1.32l6.38-3.683c1.11-.64 1.665-.96 2.18-1.134A5.46 5.46 0 0 1 24 10.275V6.462l-.117-.06-.504-.25-.357-.662c-.924-1.702-2.41-3.696-3.477-4.666-.4-.364-.655-.517-.91-.535M11.57 17.634a1.26 1.26 0 0 1 1.722.462l1.358 2.35c.842 1.455-1.341 2.717-2.183 1.262l-1.358-2.352a1.26 1.26 0 0 1 .461-1.722m6.802-3.926a1.26 1.26 0 0 1 1.721.46l1.358 2.352c.84 1.455-1.343 2.715-2.183 1.26l-1.358-2.35a1.26 1.26 0 0 1 .462-1.722"/>',
};
function agentIcon(id) {
  return {codex:'ai', claude:'ai', cursor:'code', dsh:'ai', codebuddy:'ai', workbuddy:'laptop'}[id] || 'ai';
}
function agentMark(id) {
  const brand = AGENT_BRAND_SVG[id];
  if (brand) return `<svg class="icon agent-brand" data-agent="${h(id)}" aria-hidden="true" viewBox="0 0 24 24">${brand}</svg>`;
  return icon(agentIcon(id));
}async function copyPlain(text) {
  if (navigator.clipboard?.writeText && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); return; } catch (error) { /* fall through to execCommand */ }
  }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed'; area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  const ok = document.execCommand('copy');
  area.remove();
  if (!ok) throw new Error('浏览器不允许自动复制，请手动选中命令复制。');
}
const codeLine = text => `<div class="agent-code"><pre>${h(text)}</pre>${button('agent-copy', '复制', 'copy', 'quiet', `data-copy="${h(text)}"`)}</div>`;
function agentLoginText(row) {
  return row.login === 'in' ? ('已登录' + (row.login_account ? ' · ' + row.login_account : ''))
    : row.login === 'out' ? '未登录' : '无法确认登录状态';
}
function agentPanel(row) {
  const ready = row.state === 'ready';
  const gate = row.gatekeeper || {};
  const blocked = row.state === 'blocked';
  const line = !row.installed ? '未安装：按下面的步骤安装后再回来启用。'
    : blocked ? (gate.reason || 'macOS 已拦截该工具，请查看下方处理方法。')
    : row.state === 'login' ? '已安装但未登录：点右侧「登录」完成登录，启用后即可使用。'
    : row.state === 'off' ? '已安装，默认停用：确认已安装并登录后，打开右侧开关启用。'
    : '环境已就绪：已安装、已登录并已启用，任务里可以选择这个工具。';
  const install = row.install ? codeLine(row.install)
    : `<p>这个工具通过桌面应用分发，请从${row.docs ? `<a href="${h(row.docs)}" target="_blank" rel="noopener">官网</a>` : '官网'}下载安装并登录。</p>`;
  const canRun = !row.blocked && LOGIN_AGENTS.includes(row.id);
  const login = row.login === 'in'
    ? `<p class="agent-login-ok">${icon('check')}已检测到登录${row.login_account ? `：${h(row.login_account)}` : ''}。已登录的工具可以直接在会话里使用，不需要在这里绑定账号。</p>
       ${canRun ? `<div class="agent-step-actions">${button('agent-login-start', '重新登录', 'key', '', `data-agent="${h(row.id)}"`)}</div>` : ''}`
    : `<p>${h(row.login_hint || '登录由工具自身完成。')}</p>
       ${row.login_cmd ? codeLine(row.login_cmd) : ''}
       <div class="agent-step-actions">
         ${canRun ? button('agent-login-start', row.login === 'out' ? '开始登录' : '登录 / 重新登录', 'key', 'primary', `data-agent="${h(row.id)}"`) : ''}
         <button type="button" class="quiet" data-action="agent-login-refresh" data-agent="${h(row.id)}">${icon('sync')}刷新登录状态</button>
       </div>`;
  const gateBlock = blocked ? `<div class="agent-step"><h4>处理方法</h4>
      ${gate.fix_command
        ? `<p>核实工具来源后，可在「系统设置 → 隐私与安全性」查看拦截提示，或执行以下命令，再点「重新检测」。</p>${codeLine(gate.fix_command)}`
        : `<p>${h(gate.fix || '请从官方渠道更新该工具，然后重新检测。')}</p>`}
    </div>` : '';
  return `<div class="agent-panel">
    <p class="agent-ready ${ready ? 'ok' : (blocked ? 'blocked' : '')}">${icon(ready ? 'check' : 'ai')}<span>${h(line)}</span></p>
    <dl class="agent-detail">
      <div><dt>最新版本</dt><dd>${row.version ? h(row.version) : '未检测到'}${row.latest ? (row.outdated ? ` → <b class="agent-new">${h(row.latest)}（可升级）</b>` : `（npm 最新 ${h(row.latest)}）`) : ' · 点「检查更新」查询 npm 最新版本'}</dd></div>
      <div><dt>登录状态</dt><dd>${h(agentLoginText(row))}</dd></div>
      ${row.path || row.app_path ? `<div><dt>可执行文件</dt><dd class="path">${h(row.path || row.app_path)}</dd></div>` : ''}
      <div><dt>说明</dt><dd>${h(row.hint || '')}${row.docs ? ` · <a href="${h(row.docs)}" target="_blank" rel="noopener">官方文档</a>` : ''}</dd></div>
    </dl>
    ${gateBlock}
    <div class="agent-step"><h4>${row.installed ? '升级 / 重装' : '安装'}</h4>${install}
      <p class="hint">本产品不会自动执行安装命令，请复制后在终端运行。</p></div>
    <div class="agent-step"><h4>登录</h4>${login}
      <p class="hint">${canRun ? '点「登录」会在右侧打开登录控制台，实时显示登录命令输出，并自动打开浏览器授权页。' : '登录由工具自身完成；本产品只检查是否已登录，不保存登录凭据。'}</p></div>
    <div class="agent-step-actions">${button('agents-check', '检查更新', 'sync', 'quiet')}</div>
  </div>`;
}
function agentsSection() {
  if (!agentsState) return `${settingsHeader('外部智能体', '检测本机已安装的 AI 编程工具。外部智能体默认全部停用，需要你确认后才启用。')}
    <div class="settings-card pad"><div class="agent-loading"><span class="spinner"></span><span>正在检测本机的命令行与桌面应用…</span></div></div>`;
  if (agentsState.error && !(agentsState.agents || []).length) return `${settingsHeader('外部智能体', '检测本机已安装的 AI 编程工具。')}
    <div class="settings-card pad"><p class="warning">${h(agentsState.error)}</p>${button('agents-refresh','重新检测','sync','primary')}</div>`;
  const rows = agentsState.agents || [];
  const updates = rows.filter(r => r.outdated).length;
  const checking = agentsState.checking;
  return `${settingsHeader('外部智能体', '检测本机已安装的 AI 编程工具。外部智能体默认全部停用；确认已安装并登录后，再逐个启用，启用后才会出现在任务的 AI 工具选项里（复制提示词始终可用）。')}
    <section class="settings-subsection">
      <div class="between"><h3 class="settings-subsection-title">本机已检测到 ${agentsState.installed} 个 · 已启用 ${agentsState.enabled} 个 · 可更新 ${updates} 个</h3>
        <span class="actions">${button('agents-refresh','重新检测','sync','quiet')}${button('agents-check', checking ? '正在检查更新…' : '检查更新', 'arrow-up', 'quiet', checking ? 'disabled' : '')}</span></div>
      <div class="settings-card agent-card"><div class="agent-list">${rows.map(row => {
        const open = expandedAgents.has(row.id);
        const stateText = !row.installed ? '未安装' : row.state === 'blocked' ? '被系统拦截' : row.state === 'login' ? '未登录' : row.enabled ? '已启用' : '未启用';
        // Antumi: an installed-but-signed-out tool gets a「登录」button right in the row; a blocked
        // one gets「处理」which opens the panel with the fix. The enable switch stays where it was.
        const rowAction = !row.installed ? ''
          : row.state === 'blocked' ? button('agent-expand', '处理', 'external', '', `data-id="${h(row.id)}" data-open="1"`)
          : row.login === 'out' && LOGIN_AGENTS.includes(row.id) ? button('agent-login-start', '登录', 'key', 'primary', `data-agent="${h(row.id)}"`)
          : '';
        return `<div class="agent-item${open ? ' open' : ''}" data-off="${!row.ready}">
          <div class="agent-item-main">
            <button type="button" class="agent-expand" data-action="agent-expand" ${data(row.id)} aria-expanded="${open ? 'true' : 'false'}" title="查看安装与登录步骤">
              <span class="agent-row-icon">${agentMark(row.id)}</span>
              <div class="agent-item-text">
                <div class="agent-row-head">
                  <span class="settings-row-label">${h(row.name)}</span>
                  ${row.version ? `<span class="agent-row-pill">${h(row.version)}</span>` : ''}
                  ${row.outdated ? `<span class="agent-row-pill warn">有更新 ${h(row.latest)}</span>` : ''}
                  ${row.tools && row.tools.length ? `<span class="agent-row-tool">任务工具</span>` : ''}
                </div>
                <p class="agent-row-version"><span class="agent-login ${h(row.login || 'unknown')}">${h(agentLoginText(row))}</span> · ${h(row.hint || '')}</p>
              </div>
              <span class="agent-chevron" aria-hidden="true">${icon('chevron')}</span>
            </button>
            <div class="agent-item-actions">
              <span class="agent-status ${row.ready ? 'ready' : (row.state === 'blocked' ? 'blocked' : (row.installed ? 'off' : ''))}"><i></i>${stateText}</span>
              ${rowAction}
              <button type="button" class="switch" role="switch" aria-checked="${row.enabled ? 'true' : 'false'}"
                aria-label="${h(row.name)} 启用开关" data-action="agent-toggle" ${data(row.id)} ${row.installed ? '' : 'disabled'}>
                <span class="switch-track"></span></button>
            </div>
          </div>
          ${open ? agentPanel(row) : ''}
        </div>`; }).join('')}</div></div>
      <p class="settings-note">默认停用是为了避免未经确认就调用本机工具：未安装、未登录、被系统拦截或未启用的工具，任务启动时都会被拦截。启用状态只影响任务里的 AI 工具选择；工具优先级在「设置 → 本机工作区」中调整。</p></section>`;
}

/* ---- 会话（仿 Antumi）：侧栏会话列表 + 对话页 + 智能体输入框 + 模型弹层 + 登录控制台。 ----
   后端在 ai_work_tasks/integrations/workspace_chat.py：每个会话绑定一个本机智能体（或自定义模型），
   首轮之后用 thread 续聊；运行期间前端轮询 chat-poll 取流式文本。 */
const CHAT_AGENT_ICON = id => id === 'custom' ? 'key' : agentIcon(id);
function chatsNav() {
  const brief = state.chats || {count: 0, running: 0};
  const count = brief.running ? `<b class="chip-run" title="${brief.running} 个会话执行中">${brief.count || ''}</b>` : `<b id="chat-count">${brief.count || ''}</b>`;
  return `<button type="button" data-action="nav" ${data('sessions')} class="nav ${page === 'sessions' ? 'active' : ''}">${icon('terminal')}会话${count}</button>`;
}
/* ---- 会话页：Vue 挂载点 --------------------------------------------------------------------
   渲染、流式（SSE + 轮询降级）、会话树、草稿都在 frontend/src/features/chat 里；壳层提供：
   - transport（post，带 CSRF token 与当前角色）；
   - SSE 地址与 token（同源 /api/workspace/chat-events）；
   - 导航：回到任务、打开外部智能体设置；
   - 「会话设置」弹窗（工作区 / 任务绑定），由 Vue 通过 openContext 回调唤起。
   bundle 缺失时只显示一条提示，不再回退到旧的轮询实现。 */
/* 主侧栏折叠（⌘B / Ctrl+B）：会话页里把更多宽度让给线程；记在本机。 */
const NAV_FOLD_KEY = 'aiw.nav.folded';
const navFolded = () => { try { return localStorage.getItem(NAV_FOLD_KEY) === '1'; } catch { return false; } };
function toggleNavFolded() {
  // 6.0: the fold state lives in the Vue shell store (the layout binds ``.folded`` from it); the
  // legacy class toggle stays for the no-bundle fallback.
  if (appMount) { appMount.setFolded(!appMount.folded()); return; }
  const next = !navFolded();
  try { localStorage.setItem(NAV_FOLD_KEY, next ? '1' : '0'); } catch {}
  const shellEl = $('.shell');
  if (shellEl) shellEl.classList.toggle('folded', next);
}
function chatRuntime() {
  return {
    transport: (action, body) => post(action, body),
    stream: {token: state.token, url: path => path},
    openTask: async key => { if (leave()) await navigate('tasks', key); },
    openSettings: section => { if (leave()) navigate('settings', section); },
    openContext: current => new Promise(resolve => {
      chatContextResolve = resolve;
      chatContextCurrent = current;
      pop('会话设置', chatContextHTML(current), button('close', '取消', '', 'quiet') + button('chat-context-save', '保存', 'check', 'primary'), 'chat-context');
    }),
    notify: (message, error) => notice(message, !!error)
  };
}
let chatContextResolve = null, chatContextCurrent = null;
function chatContextHTML(current) {
  const roots = knownPaths();
  const listId = 'chat-cwd-list';
  const task = current.task_key ? (state.tasks || []).find(t => t.key === current.task_key) : null;
  return `<div class="stack small-gap">
    <p><strong>${h(current.task_name || '新会话')}</strong></p>
    <label>工作区（本机代码目录）
      <input name="cwd" id="chat-cwd" value="${h(current.cwd || '')}" placeholder="留空使用本机数据目录；也可填写或选择代码目录" list="${listId}" maxlength="2000">
      <datalist id="${listId}">${roots.map(p => `<option value="${h(p)}">`).join('')}</datalist></label>
    <p class="hint" style="margin:0">${current.cwd ? '当前工作区：' + h(current.cwd) : '留空时在工作台数据目录里运行。'}</p>
    ${task ? `<p class="hint" style="margin:0">关联任务：${h(task.name || task.key)}</p>` : (current.task_name ? `<p class="hint" style="margin:0">关联任务：${h(current.task_name)}</p>` : '')}
    <p class="hint" style="margin:0">切换工作区后，下一条消息会在新目录中运行；换智能体或模型会开始新的对话线程。</p>
  </div>`;
}
function unmountChat() {
  if (chatMount) { try { chatMount.unmount(); } catch {} chatMount = null; }
}
function showSessions(key = '') {
  const content = $('#content');
  if (!content) return;
  if (key) chatPendingKey = key;
  if (!window.AIWFrontend?.mountChat) {
    content.innerHTML = `<div class="chat-layout"><section class="chat-main"><div class="chat-guide compact"><h3>会话模块未加载</h3>
      <p class="chat-guide-hint">前端资源（aiw-frontend.js）缺失，请重新打包或刷新页面。</p></div></section></div>`;
    return;
  }
  if (chatMount) {
    // Already mounted (shell re-render on the same page is avoided by keeping #content); just route.
    if (chatPendingKey) { chatMount.show(chatPendingKey); chatPendingKey = ''; }
    return;
  }
  content.innerHTML = '<div id="chat-vue"></div>';
  chatMount = window.AIWFrontend.mountChat($('#chat-vue'), icons, chatRuntime(), chatPendingKey);
  chatPendingKey = '';
  chatMount.update({profiles: state.profiles || [], tasks: state.tasks || []});
}
/* After a workspace reload the product tree / task list the sidebar groups by may have changed. */
function refreshChatContext() {
  if (chatMount) chatMount.update({profiles: state.profiles || [], tasks: state.tasks || []});
}
/* 从任务进入会话：已有绑定该任务的会话就打开最新一条，否则在任务的代码目录里按任务新建会话。 */
async function openChatForTask(taskKey) {
  const found = (state.tasks || []).find(t => t.key === taskKey);
  if (!found) return;
  let existing = null;
  try {
    const fresh = await post('chat-state');
    existing = (fresh.sessions || []).filter(s => s.task_key === taskKey)
      .sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')))[0] || null;
  } catch (error) { notice(error.message, true); return; }
  if (existing) { if (leave()) await navigate('sessions', existing.id); return; }
  if (!leave()) return;
  await navigate('sessions', `task:${encodeURIComponent(taskKey)}:${encodeURIComponent(found.name || taskKey)}`);
}
/* 从 Bug 进入会话：已绑定任务 → 走任务的会话入口；未绑定 → 以 Bug 编号 + 标题新建会话（cwd 留空）。 */
async function openChatForBug(id) {
  if (!id) return;
  const row = (bugsState?.bugs || []).find(b => String(b.id) === String(id));
  // Vue 列表里每张已绑定的 Bug 卡都带「打开任务」按钮；旧版列表则从 bugsState 取。
  const boundNode = document.querySelector(`[data-bug="${CSS.escape(String(id))}"] [data-action="bug-open-task"]`);
  const boundKey = row?.bound?.key || boundNode?.dataset?.key || '';
  if (boundKey) return openChatForTask(boundKey);
  const title = row?.title || document.querySelector(`[data-bug="${CSS.escape(String(id))}"] h3`)?.textContent?.trim() || '';
  if (!leave()) return;
  await navigate('sessions', `bug:${encodeURIComponent(id)}:${encodeURIComponent(title)}`);
}
/* 新建会话：cwd 可选（从目录树的项目行或某个子项目进来）。 */
async function openChatForNew(key = '', cwd = '') {
  if (!leave()) return;
  await navigate('sessions', key || 'new');
}
/* ---- 登录控制台：右侧抽屉里实时显示登录命令的输出，自动识别授权链接并打开浏览器 ---- */
function loginDrawerHTML(job) {
  if (!job) return loading('正在启动登录命令…');
  const running = job.state === 'running';
  const stopped = job.state === 'stopped';
  const done = job.state === 'done';
  const lines = job.output || [];
  const statusText = running ? '登录命令运行中…' : done ? '登录完成' : stopped ? '已取消' : job.state === 'error' ? '登录未完成' : '空闲';
  const statusClass = running ? 'running' : done ? 'done' : stopped ? 'stopped' : job.state === 'error' ? 'error' : '';
  return `<div class="login-drawer stack small-gap">
    <div class="login-head">
      <span class="agent-row-icon">${agentMark(job.agent)}</span>
      <div><strong>${h(job.name || job.agent)} 登录</strong>
        <p class="login-sub"><span class="login-state ${statusClass}"><i></i>${h(statusText)}</span>${job.login ? ` · 当前：${h(agentLoginText({login: job.login, login_account: job.login_account || ''}))}` : ''}</p></div>
    </div>
    <p class="login-hint">${h(job.hint || '')}</p>
    ${job.supported === false ? `<div class="login-manual">
        <p>${h(job.login_hint || job.hint || '这个工具没有独立的登录命令，请在工具里完成登录。')}</p>
        ${job.login_cmd ? codeLine(job.login_cmd) : ''}
        <p class="hint" style="margin:0">本产品不会代替这个工具执行交互式登录；在终端完成后再回来刷新状态。</p>
      </div>` : ''}
    ${job.command ? `<div class="login-cmd"><span class="login-prompt">$</span><code>${h(job.command)}</code>${button('agent-login-open', '重新打开浏览器', 'external', 'quiet', running && job.url ? '' : 'disabled')}</div>` : ''}
    ${job.url ? `<div class="login-url"><span class="clip">${h(job.url)}</span>${button('agent-copy', '复制链接', 'copy', 'quiet', `data-copy="${h(job.url)}"`)}</div>` : ''}
    ${job.supported === false ? '' : `<div class="login-terminal" id="login-terminal" role="log" aria-live="polite">${lines.length ? lines.map(line => `<div class="${/^\$ /.test(line) ? 'login-line-cmd' : /^\[本机\]|^\[已/.test(line) ? 'login-line-note' : ''}">${h(line)}</div>`).join('') : '<div class="login-line-note">等待命令输出…</div>'}${running ? '<div class="login-line-cursor"><span class="chat-caret" aria-hidden="true"></span></div>' : ''}</div>`}
    ${running && job.needs_input ? `<form class="login-input-row" id="login-input-form">
        <input name="code" autocomplete="off" placeholder="粘贴浏览器里显示的授权码" aria-label="授权码" maxlength="4000">
        ${button('agent-login-input', '提交授权码', 'enter', 'primary')}</form>` : ''}
    ${job.error ? `<p class="login-error">${h(job.error)}</p>` : ''}
    ${done ? `<p class="login-ok">${icon('check')}已检测到登录状态，可以直接在会话里使用 ${h(job.name || job.agent)}。</p>` : ''}
  </div>`;
}
function renderLoginDrawer() {
  if (!modal.open || modal.dataset.type !== 'login') return;
  const body = $('#login-body');
  if (!body) return;
  const box = $('#login-terminal');
  const stick = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  body.innerHTML = loginDrawerHTML(loginJob);
  const term = $('#login-terminal');
  if (term && stick) term.scrollTop = term.scrollHeight;
  const footer = $('.login-actions', modal);
  if (footer) footer.innerHTML = loginFooterHTML();
}
function loginFooterHTML() {
  const running = loginJob?.state === 'running';
  return `${button('close', '关闭', '', 'quiet')}
    ${running ? button('agent-login-stop', '取消登录', 'stop', 'quiet') : ''}
    ${button('agent-login-refresh', '刷新登录状态', 'sync', running ? 'quiet' : 'primary')}`;
}
function openLoginDrawer(agent) {
  loginAgent = agent;
  loginJob = null;
  loginNotified = false;
  modal.className = 'drawer login-dialog';
  modal.dataset.type = 'login';
  modal.innerHTML = `<header><h2 id="dialog-title">${h(agent)} 登录</h2>${mini('close', '关闭', 'close')}</header>
    <div id="login-body" class="login-body"></div><footer><div class="warning" role="alert"></div><div class="actions login-actions">${loginFooterHTML()}</div></footer>`;
  modalDirty = false;
  if (!modal.open) modal.showModal();
  renderLoginDrawer();
}
async function startAgentLogin(agent) {
  if (!agent) return;
  openLoginDrawer(agent);
  try {
    loginJob = await post('agent-login-start', {id: agent});
  } catch (error) {
    loginJob = {agent, name: agent, state: 'error', output: [], error: error.message, supported: true, login: '', login_account: ''};
  }
  renderLoginDrawer();
  scheduleLoginPoll();
  if (loginJob.supported === false) return;
}
function scheduleLoginPoll() {
  clearTimeout(loginTimer);
  if (!loginAgent || !loginJob || loginJob.state !== 'running') return;
  loginTimer = setTimeout(async () => {
    try {
      loginJob = await post('agent-login-state', {id: loginAgent});
    } catch (error) {
      loginJob = {...loginJob, state: 'error', error: error.message};
    }
    renderLoginDrawer();
    if (loginJob.state === 'running') scheduleLoginPoll();
    else finishLogin();
  }, 350);
}
async function finishLogin() {
  clearTimeout(loginTimer);
  if (loginNotified) return;
  loginNotified = true;
  const ok = loginJob?.state === 'done';
  if (ok) notice(`${loginJob.name || loginAgent} 登录完成，可在会话里直接使用。`);
  else if (loginJob?.state === 'error') notice(loginJob.error || '登录未完成。', true);
  // Refresh agent / account / chat provider state so the new login shows up everywhere.
  try {
    if (page === 'settings' && settingsSection === 'agents') { agentsState = await post('agents-state'); }
    if (page === 'settings' && settingsSection === 'accounts') { updateAccounts(await post('accounts-state')); }
    state = await load();
    // Rebuild the shell first (it replaces #content), then paint the current page's content.
    await shell();
    if (page === 'settings') showSettings();
    // The shell re-render dropped the Vue chat screen; mount a fresh one, which reloads providers.
    if (page === 'sessions') { showSessions(chatPendingKey); chatPendingKey = ''; }
    if (page === 'home' && board) showHome();
    if (isList() && $('#rows')) refreshList();
  } catch (error) { /* the login result itself stands; a refresh failure is not fatal */ }
}
/* After a login / provider change the mounted chat screen re-reads providers and sessions. */
async function reloadChatProviders() {
  try {
    if (chatMount?.reload) await chatMount.reload();
    else if (page === 'sessions') showSessions();
  } catch (error) { /* keep the previous list */ }
}

/* ---- 账号：把不同模型的账号绑定到对应智能体，记录额度用量，并在当前账号用完时切换。 ---- */
const loginText = value => value === 'in' ? '已登录' : value === 'out' ? '未登录' : '无法确认登录状态';
/* Window labels as the vendors' own /status screens name them. */
const WINDOW_LABEL = {session: '5 小时', daily: '每天', weekly: '本周', monthly: '本月'};
const WINDOW_ORDER = {session: 0, daily: 1, weekly: 2, monthly: 3};
/* One vendor usage window →「5h ▬▬▬ 0%」+ reset line, like Antumi's usage popover. */
function liveWindowRow(w) {
  const label = WINDOW_LABEL[w.kind] || w.kind;
  const pct = Math.round(Number(w.used_percent) || 0);
  return `<div class="usage-window">
    <div class="usage-window-head"><span class="usage-window-label">${h(label)}</span>
      ${meterHTML(pct)}<b>${pct}%</b></div>
    ${w.reset_at ? `<div class="usage-window-reset">${relativeReset(w.reset_at)}</div>` : ''}
  </div>`;
}
/* 通用进度条：状态栏 / 账号卡 / 悬停卡共用一个组件。按用量自动取色：<60 主色、<85 警告、其余危险。 */
function meterTone(pct) {
  return pct >= 85 ? 'danger' : pct >= 60 ? 'warn' : '';
}
function meterHTML(pct, extra='') {
  const n = Math.max(0, Math.min(100, Number(pct) || 0));
  const tone = meterTone(n);
  return `<span class="meter${extra ? ' ' + extra : ''}"${tone ? ` data-tone="${tone}"` : ''} role="progressbar" aria-valuenow="${Math.round(n)}" aria-valuemin="0" aria-valuemax="100" aria-hidden="true"><i style="width:${n}%"></i></span>`;
}
function relativeReset(text) {
  const at = new Date(text.replace(' ', 'T'));
  if (isNaN(at)) return `重置于 ${text}`;
  const mins = Math.max(0, Math.round((at - Date.now()) / 60000));
  if (mins < 60) return `${mins} 分钟后重置（今天 ${text.slice(11, 16)}）`;
  const hours = Math.round(mins / 60);
  if (hours < 48) return `${hours} 小时后重置（${weekdayName(at)} ${text.slice(11, 16)}）`;
  return `${Math.round(hours / 24)} 天后重置（${weekdayName(at)} ${text.slice(11, 16)}）`;
}
function weekdayName(at) {
  return ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][at.getDay()] + ' ' + `${at.getMonth() + 1}月${at.getDate()}日`;
}
/* The usage block of a card: live vendor windows when we have them, else the manual「本月已用」row. */
function accountUsageHTML(a) {
  const live = a.live;
  const windows = (live?.windows || []).slice().sort((x, y) => (WINDOW_ORDER[x.kind] ?? 9) - (WINDOW_ORDER[y.kind] ?? 9));
  if (windows.length) {
    return `<div class="account-usage live" data-tip="${h(usageRowTip(a))}">
      <div class="usage-windows">${windows.map(liveWindowRow).join('')}</div>
      <div class="usage-foot">${live.fetched_at ? agoText(live.fetched_at) : ''}${a.plan ? ` · ${h(a.plan)}` : ''}</div>
    </div>`;
  }
  const pct = typeof a.usage?.percent === 'number' ? a.usage.percent : null;
  const manual = pct !== null || a.usage?.reset_at
    ? `<p class="account-usage" data-tip="${h(usageRowTip(a))}">${meterHTML(pct ?? 0)} 本月已用 <b>${pct === null ? '未统计' : pct + '%'}</b>${a.usage?.reset_at ? ` · 重置 ${h(a.usage.reset_at)}` : ''}${a.usage?.updated_at ? ` · 更新于 ${h(String(a.usage.updated_at).slice(0, 16).replace('T', ' '))}` : ''}</p>`
    : '';
  const why = live?.reason ? `<p class="account-usage-note">${h(live.reason)}</p>` : '';
  return manual + why;
}
function agoText(epoch) {
  const mins = Math.max(0, Math.round((Date.now() / 1000 - Number(epoch)) / 60));
  return mins < 1 ? '刚刚更新' : mins < 60 ? `${mins} 分钟前更新` : `${Math.round(mins / 60)} 小时前更新`;
}
/* 用量悬停：鼠标停在用量条或状态栏账号上时展示明细，像 Antumi 的账号用量卡片。 */
function usageRowTip(a) {
  const pct = typeof a.usage?.percent === 'number' ? a.usage.percent : null;
  const lines = [`${a.agent_name || a.agent || '账号'} · ${a.label || a.email || ''}`.trim()];
  for (const w of a.live?.windows || []) lines.push(`${WINDOW_LABEL[w.kind] || w.kind}：已用 ${Math.round(w.used_percent)}%${w.reset_at ? `，${w.reset_at} 重置` : ''}`);
  if (!(a.live?.windows || []).length) lines.push(pct === null ? (a.live?.reason || '本月 未统计') : `本月已用 ${pct}%`);
  if (a.plan) lines.push(`套餐 / 说明：${a.plan}`);
  if (a.email && a.email !== a.label) lines.push(`登录标识：${a.email}`);
  if (a.usage?.reset_at) lines.push(`额度重置：${a.usage.reset_at}`);
  lines.push(a.usage?.updated_at ? `更新于 ${String(a.usage.updated_at).slice(0, 16).replace('T', ' ')}` : '还没有记录用量');
  lines.push('点击「记录用量」可手动更新');
  return lines.join('|');
}
function accountRow(a) {
  const pct = typeof a.usage?.percent === 'number' ? a.usage.percent : null;
  const virtual = !!a.virtual;
  // Antumi-style card: title line = name · 「当前」pill · green「已登录」pill; meta line; usage bar;
  // right side = a single「…」menu (重新登录 / 改名 / 记录用量 / 设为当前 / 删除).
  // A *virtual* card is the tool's own on-disk login (nothing bound yet): it can be re-logged-in,
  // renamed (creates a bound row) and given a usage number, but not edited or deleted.
  const canLogin = LOGIN_AGENTS.includes(a.agent) && a.agent !== 'custom';
  return `<div class="account-row${a.active ? ' active' : ''}" data-account="${h(a.id)}">
    <div class="account-main">
      <div class="account-title">
        <strong>${h(a.label || a.agent_name)}</strong>
        ${a.active ? '<span class="account-badge active">当前</span>' : ''}
        ${a.login === 'in' ? '<span class="account-badge ok">已登录</span>' : a.login === 'out' ? '<span class="account-badge warn">未登录</span>' : ''}
        ${a.agent === 'custom' ? '<span class="account-badge">自定义模型</span>' : ''}
        ${virtual ? '<span class="account-badge" title="这是工具自身的登录记录，还没有在这里绑定账号">本机登录</span>' : ''}
      </div>
      <p class="account-meta">${a.email && a.email !== a.label ? h(a.email) : ''}${a.plan ? ' · ' + h(a.plan) : ''}${a.model ? ' · 模型 ' + h(a.model) : ''}${a.base_url ? ' · ' + h(a.base_url) : ''}${a.has_key ? ' · API Key 已保存在系统凭据库' : ''}${a.login_account && a.agent !== 'custom' && a.login_account !== a.label ? ' · 本机登录 ' + h(a.login_account) : ''}</p>
      ${accountUsageHTML(a)}
    </div>
    <div class="account-actions">
      <sl-dropdown class="menu account-menu" placement="bottom-end" distance="6" hoist>
        <button type="button" slot="trigger" class="menu-trigger" aria-label="账号操作" title="更多操作">${icon('more')}</button>
        <sl-menu>
          ${a.agent !== 'custom' && (a.login === 'in' || virtual) ? menuItem('account-usage-refresh', '刷新用量', 'sync', '', `data-agent="${h(a.agent)}"`) : ''}
          ${canLogin ? menuItem('agent-login-start', '重新登录', 'key') : ''}
          ${menuItem('account-rename', '改名', 'edit', '', data(a.id) + (virtual ? ` data-agent="${h(a.agent)}"` : ''))}
          ${menuItem('account-usage-open', '记录用量', 'chart', '', data(a.id) + (virtual ? ` data-agent="${h(a.agent)}"` : ''))}
          ${virtual ? '' : menuItem('account-edit', '编辑', 'settings', '', data(a.id) + ` data-agent="${h(a.agent)}"`)}
          ${!a.active && !virtual && (a.agent === 'custom' || a.identity_match === true) ? menuItem('account-use', '设为当前', 'check', '', data(a.id)) : ''}
          ${virtual ? '' : menuItem('account-delete', '删除', 'trash', 'danger', data(a.id))}
        </sl-menu>
      </sl-dropdown>
    </div>
  </div>`;
}
function accountsSection() {
  if (!accountsState) return `${settingsHeader('账号', '先在本机工具里登录，再把账号绑定到这里。')}
    <div class="settings-card pad"><div class="agent-loading"><span class="spinner"></span><span>正在读取已绑定的账号…</span></div></div>`;
  // Vue owns the page when the bundle is loaded; the markup below is the fallback.
  if (window.AIWFrontend?.mountAccounts) return '<div id="accounts-vue" class="settings-accounts"></div>';
  if (accountsState.error && !(accountsState.groups || []).length) return `${settingsHeader('账号', '先在本机工具里登录，再把账号绑定到这里。')}
    <div class="settings-card pad"><p class="warning">${h(accountsState.error)}</p>${button('accounts-refresh','重新读取','sync','primary')}</div>`;
  const all = accountsState.accounts || [];
  const groups = accountsState.groups || [];
  const standalone = accountsState.standalone || [];
  const bound = all.filter(a => a.id).length;
  const signedIn = all.filter(a => a.virtual).length;
  const groupCard = group => {
    const mine = all.filter(a => a.agent === group.id);
    const custom = group.id === 'custom';
    const hint = custom
      ? ''
      : group.login === 'in'
        ? `<p class="account-login-cmd">${icon('check')}已在本机登录${group.login_account ? ' · <b>' + h(group.login_account) + '</b>' : ''}，可直接在会话里使用；有多个账号时再在这里登记。</p>`
        : `<div class="account-login-cmd">${group.login_exec ? button('agent-login-start', '登录', 'key', 'primary', `data-agent="${h(group.id)}"`) : ''}
            ${group.login_cmd ? `<span>登录命令：<code>${h(group.login_cmd)}</code></span>${button('agent-copy', '复制', 'copy', 'quiet', `data-copy="${h(group.login_cmd)}"`)}` : `<span>${h(group.login_hint || '')}</span>`}</div>`;
    // Antumi header: "<Icon> Codex  <n> 个账号 ............ [添加 Codex 账号]"
    const count = mine.length ? `<span class="account-count">${mine.length} 个账号</span>` : '';
    return `<section class="settings-card pad account-group">
      <div class="between"><div>
        <h2><span class="agent-row-icon">${custom ? icon('key') : agentMark(group.id)}</span><span class="agent-row-name">${h(group.name)}</span>
          ${count}</h2>
        <p class="settings-row-description">${custom ? '自定义 OpenAI 兼容接口：登记地址、模型与 API Key，Key 只保存到系统凭据库，不会回显。保存后可在会话的模型列表里选用。' : '这里只记录同一工具下的多个账号与各自额度；账号的登录由工具自身完成。'}</p>
      </div>
      <span class="actions">${group.docs ? `<a class="button text" href="${h(group.docs)}" target="_blank" rel="noopener">${icon('external')}官方文档</a>` : ''}
        ${button('account-add', custom ? '添加模型' : `添加 ${group.name} 账号`, 'plus', custom ? 'primary' : '', `data-agent="${h(group.id)}"`)}</span></div>
      ${hint}
      ${mine.length ? `<div class="account-list">${mine.map(accountRow).join('')}</div>`
        : `<p class="hint" style="margin:0">${custom ? '还没有自定义模型。点击「添加模型」登记接口地址、模型和 API Key。' : '这个工具还没有在本机登录，也没有绑定账号。先登录，或点右上角「添加账号」手动登记。'}</p>`}
    </section>`;
  };
  const builtin = groups.filter(g => g.id !== 'custom');
  const custom = groups.find(g => g.id === 'custom');
  // Signed-in tools now appear as their own group card with a「当前 · 已登录」row, so the
  // separate「已登录 · 可直接使用」block is only a short note pointing at them.
  const standaloneCard = standalone.length ? `<p class="settings-note">${standalone.map(s => h(s.name)).join('、')} 已在本机登录，可直接在会话里选用（见下方各自的账号卡片）。</p>` : '';
  return `${settingsHeader('账号', '已登录的工具可以直接在会话里使用，不需要先绑定账号。这里用于补充：自定义模型（OpenAI 兼容接口）与同一工具下的多账号/额度记录。')}
    ${standaloneCard}
    <section class="settings-subsection"><h3 class="settings-subsection-title">已绑定账号</h3><div class="settings-card">
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">自动切换账号</div>
        <p class="settings-row-description">当前账号的已用额度达到 100% 时，自动切到同一工具下的下一个账号（需要至少两个账号，且用量是手动记录或已统计的）。</p></div>
        <div class="settings-row-control"><button type="button" class="switch" role="switch" aria-checked="${accountsState.autoSwitch ? 'true' : 'false'}"
          aria-label="自动切换账号" data-action="accounts-autoswitch"><span class="switch-track"></span></button></div></div>
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">已绑定账号</div>
        <p class="settings-row-description">已绑定 ${bound} 个，分布在 ${groups.filter(g => (g.accounts || []).length).length} 个工具下${signedIn ? `；另有 ${signedIn} 个工具已在本机登录，可直接使用` : ''}。底部状态栏显示当前账号的本月用量，鼠标移上去可看明细。</p></div>
        <div class="settings-row-control">${button('accounts-refresh','重新读取','sync','quiet')}</div></div>
    </div></section>
    ${builtin.length ? `<section class="settings-subsection"><h3 class="settings-subsection-title">内置智能体账号</h3>
      <div class="stack">${builtin.map(groupCard).join('')}</div></section>` : ''}
    ${custom ? `<section class="settings-subsection"><h3 class="settings-subsection-title">自定义模型</h3>${groupCard(custom)}</section>` : ''}
    <p class="settings-note">用量百分比需手动「记录用量」，或保持未统计——本产品不伪造真实额度。当前账号显示在底部状态栏与这里的「当前」标记。模型名称可在编辑账号时修改。</p>`;
}
function accountDialog(agent, id = '') {
  const existing = (accountsState?.accounts || []).find(a => a.id === id) || {};
  const names = accountsState?.agent_names || {};
  const custom = agent === 'custom';
  const body = `<div class="stack small-gap">
      ${id ? `<p>账号类型：<strong>${h(names[agent] || agent)}</strong></p>` : `<p>绑定到：<strong>${h(names[agent] || agent)}</strong></p>`}
      ${input('label', '账号名称', existing.label || (custom ? '' : names[agent] || ''), custom ? '如：公司网关 / DeepSeek' : '如：个人账号 / 工作账号', 'maxlength="80"')}
      ${custom ? input('base_url', 'API 地址（Base URL）', existing.base_url || '', 'https://api.example.com/v1', 'maxlength="300"')
        + input('model', '模型名称', existing.model || '', '如：deepseek-chat', 'maxlength="120"')
        + input('api_key', 'API Key', '', existing.has_key ? '已保存，留空保留' : 'sk-…（保存在系统凭据库，不会回显）', 'type="password" autocomplete="new-password" maxlength="4000"')
        : input('email', '邮箱 / 登录标识', existing.email || '', '用来区分同一工具的多个账号', 'maxlength="160"')
        + input('plan', '套餐 / 说明', existing.plan || '', '如：Pro / Plus / 团队版', 'maxlength="60"')
        + input('model', '使用的模型（备注）', existing.model || '', '如：gpt-5 / claude-sonnet（可留空）', 'maxlength="120"')}
      <p class="hint" style="margin:0">${custom ? 'API Key 保存在本机系统凭据库；接口地址不要包含账号密码。保存后可在会话的模型列表里选用。' : '已登录的工具可以直接在会话里使用，这里只登记账号信息用于区分与记录额度；登录本身请在对应工具里完成。'}</p>
    </div>`;
  pop(id ? '编辑账号' : '添加账号', body,
    button('close', '取消', '', 'quiet') + button('account-save', id ? '保存账号' : '添加账号', 'check', 'primary',
      `data-id="${h(id)}" data-agent="${h(agent)}"`), 'account');
}
function accountRenameDialog(id, agent = '') {
  const existing = (accountsState?.accounts || []).find(a => a.id === id) || {};
  pop('改名', `<div class="stack small-gap">
      ${input('label', '账号名称', existing.label || '', '如：个人账号 / 工作账号', 'maxlength="80"')}
    </div>`,
    button('close', '取消', '', 'quiet') + button('account-rename-save', '保存', 'check', 'primary', data(id) + ` data-agent="${h(agent || existing.agent || '')}"`), 'account-rename');
}
function accountUsageDialog(id, agent = '') {
  const existing = (accountsState?.accounts || []).find(a => a.id === id) || {};
  const current = existing.usage?.percent;
  pop('记录本月用量', `<div class="stack small-gap">
      <p>账号：<strong>${h(existing.label || existing.agent_name || '')}</strong></p>
      ${input('percent', '已用额度（0–100%）', current === null || current === undefined ? '' : String(current), '如：42；留空表示未统计', 'type="number" min="0" max="100" step="1"')}
      ${input('reset_at', '额度重置日期', existing.usage?.reset_at || '', '', 'type="date"')}
      <p class="hint" style="margin:0">本产品不读取外部工具的真实额度，请按工具里显示的用量填写。</p>
    </div>`,
    button('close', '取消', '', 'quiet') + button('account-usage-save', '保存用量', 'check', 'primary', data(id) + ` data-agent="${h(agent || existing.agent || '')}"`), 'account-usage');
}
function connectionsSection() {
  const c = state.connections;
  const mark = core => core ? '<b class="dot" title="核心配置，建议先完成"></b>' : '';
  const service = (key, title, field, label, known, core) => `<section class="settings-card pad">
    <div class="between"><h2>${title}${mark(core)}</h2>${button('test','测试已保存的连接','link','',data(key))}</div>
    <div class="grid">${input(key+'_url',key==='zentao'?'站点地址':'站点根地址（可带端口）',c[key+'_url'],'https://…')}
      ${input(key+'_account','登录账号',c[key+'_account'],'填写账号','autocomplete="off"')}</div>
    ${key==='zentao' ? '<p class="settings-note" style="margin:0">可粘贴「我的地盘」的 /my 地址，保存时会自动去掉页面路径。</p>' : ''}
    ${input(field,label,'',known?'已配置，留空保留凭据':'保存在本机系统凭据库','type="password" autocomplete="new-password"')}
    ${c[key+'_stored'] ? `<label class="tick"><input name="clear_${key}" type="checkbox">移除已保存的系统凭据</label>`:''}
    </section>`;
  return `${settingsHeader('连接配置', '设置一次，所有项目和任务都会沿用。标红点的为核心配置，未完成时侧栏会提示红点；密码和 Token 存放在系统凭据库。')}
    <form id="settings" class="settings-form">
      ${service('zentao','禅道','zentao_password','登录密码',c.has_password,true)}
      ${service('gitlab','GitLab','gitlab_token','只读 API Token',c.has_token,false)}
      <section class="settings-card pad"><h2>本机 Git${mark(!c.git_root)}</h2>
        <p class="settings-row-description">影响每日工时的 Git 提交归集。代码目录和提交者姓名 / 邮箱在「设置 → 本机工作区」里统一登记。</p>
        <div class="between"><small>${(c.git_roots || (c.git_root?[c.git_root]:[])).length} 个代码目录${c.git_root?' · '+h(c.git_root):''}</small>
          ${button('nav','去登记目录','arrow','text',data('settings')+' data-section="workspace"')}</div></section>
      <section class="settings-card pad"><h2>飞书发布</h2>
        ${input('feishu_webhook','飞书自定义机器人 Webhook',c.feishu_webhook || '','https://open.feishu.cn/open-apis/bot/v2/hook/…','autocomplete="off"')}
        <p class="settings-row-description">可选。在飞书群「设置 → 群机器人 → 添加自定义机器人」获取。用于日报发布，发布前仍需人工确认。</p></section>
      <details class="settings-card pad"><summary style="margin:0">高级设置</summary>
        <div class="between" style="margin-top:10px"><div><strong>工作角色</strong><p class="settings-row-description">当前：${roles[currentRole()][0]}。角色在本机已锁定，不能在这里更改。</p></div></div>
      </details>
      <div class="between"><small>本机数据 · ${h(state.directory)}</small>${button('connections-save','保存设置','check','primary')}</div>
    </form>`;
}
/* 已归档任务：从主菜单移入设置（统一入口），仍可查询、恢复与永久删除；归档只收起本机副本，禅道与工时记录不变。 */
function archiveSection() {
  const rows = (state.tasks || []).filter(t => t.archived).sort((a, b) => String(b.updated || '').localeCompare(String(a.updated || '')));
  const q = (archiveQuery || '').trim().toLowerCase();
  const shown = q ? rows.filter(t => [t.name, t.key, t.project, t.id, t.story].some(v => String(v || '').toLowerCase().includes(q))) : rows;
  const list = shown.map(t => `<div class="settings-row archive-row" data-id="${h(t.key)}">
      <div class="settings-row-text"><div class="settings-row-label">${h(t.name || t.key)}${t.id ? ` <small class="muted">#${h(t.id)}</small>` : ''}</div>
        <p class="settings-row-description">${h(t.project || '')}${t.status ? ` · ${h(t.status)}` : ''}${t.week ? ` · ${h(t.week)}` : ''}${t.archived_at ? ` · 归档于 ${h(String(t.archived_at).slice(0, 10))}` : ''}</p></div>
      <div class="settings-row-control">${button('archive-restore','恢复','back','quiet',data(t.key))}${button('archive-delete','永久删除','trash','danger quiet',data(t.key))}</div></div>`).join('');
  return `${settingsHeader('已归档任务', '归档只收起本机副本，禅道任务与每日工时记录保持不变；恢复后回到任务清单。')}
    <section class="settings-subsection"><div class="settings-card">
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">搜索</div>
        <p class="settings-row-description">按名称、编号或项目查找已归档任务。</p></div>
        <div class="settings-row-control"><input type="search" id="archive-search" placeholder="名称 / 编号 / 项目" value="${h(archiveQuery)}" data-vue="1" aria-label="搜索已归档任务"></div></div>
      ${rows.length ? `<div class="archive-list">${list || '<p class="settings-row-description pad">没有匹配的归档任务。</p>'}</div>`
        : '<p class="settings-row-description pad">还没有归档任务。</p>'}
    </div></section>`;
}
function aboutSection() {
  const role = currentRole();
  const update = appUpdate || state.app_update || {};
  const current = update.current || {};
  const latest = update.latest || {};
  const detail = b => b.build_id ? `${b.version || ''} · ${b.revision || b.build_id} · ${(b.built_at || '').slice(0,16).replace('T',' ')}` : b.version || '未标记版本';
  const windowsLink = update.windows && external(update.download_url || update.releases_url,
    update.download_url ? '下载 Windows 安装包' : '查看 GitHub 发布页');
  return `${settingsHeader('关于', '本机工作台的基本信息。')}
    <section class="settings-subsection"><div class="settings-card">
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">软件更新</div>
        <p class="settings-row-description">当前版本：${h(detail(current))}</p>
        ${update.available ? `<p class="settings-row-description">新版本：${h(detail(latest))} · ${(latest.size/1048576).toFixed(1)} MB</p>
          ${latest.notes ? `<p class="settings-row-description update-notes">${h(latest.notes)}</p>` : ''}` : ''}
        <p class="settings-row-description" role="status" id="update-status">${h(appUpdateInstalling ? '正在核对版本…' : appUpdateChecking ? '正在检查更新…' : update.message)}</p>
        ${appUpdateInstalling ? '<progress id="update-progress" aria-label="下载进度" hidden></progress>' : ''}
        ${update.last_result?.message ? `<p class="settings-row-description">上次更新：${h(update.last_result.message)}</p>` : ''}
        ${update.windows ? windowsLink : ''}
        ${update.enabled ? `${update.windows ? '' : '<p class="settings-row-description">更新时会自动备份并重启，保留个人数据。请先结束正在运行的任务和会话。</p>'}
          <label class="update-pref"><input type="checkbox" id="update-automatic" ${update.automatic ? 'checked' : ''} ${appUpdateChecking || appUpdateInstalling ? 'disabled' : ''}>启动时自动检查更新</label>` : ''}</div>
        ${update.enabled ? `<div class="actions">${button('app-update-check','检查更新','sync','quiet',appUpdateChecking || appUpdateInstalling ? 'disabled' : '')}
        ${update.available && !update.windows ? button('app-update-install','一键更新','arrow-up','primary',appUpdateChecking || appUpdateInstalling ? 'disabled' : '') : ''}</div>` : ''}</div>
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">产品</div>
        <p class="settings-row-description">${h(PRODUCT_NAME[state.app] || 'AI Work')} · ${state.app === 'manage' ? '管理端' : '工作台'}</p></div></div>
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">当前角色</div>
        <p class="settings-row-description">${h(roles[role]?.[0] || '')}（已在本机锁定）</p></div></div>
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">本机数据目录</div>
        <p class="settings-row-description">${h(state.directory)}</p></div></div>
      <div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">数据与凭据</div>
        <p class="settings-row-description">任务记录保存在本机数据目录；禅道密码与 GitLab Token 保存在系统凭据库。</p></div></div>
    </div></section>`;
}
function updateIndicator() {
  return icon('arrow-up') + ((appUpdate || state.app_update)?.available
    ? '<i class="dot" aria-hidden="true"></i>软件有新版' : '软件更新');
}

async function showUpdateProgress() {
  const progress = await request(workURL + 'app-update-progress');
  const label = $('#update-status'), bar = $('#update-progress');
  if (!appUpdateInstalling || !label || !bar) return;
  bar.hidden = progress.phase !== 'download';
  if (!bar.hidden) {
    bar.max = progress.size;
    bar.value = progress.received;
    label.textContent = '正在下载更新 ' + Math.floor(100 * bar.value / bar.max) + '%';
  } else if (progress.phase === 'verify') {
    label.textContent = '正在校验并备份，完成后将自动重启…';
  }
}

async function saveUpdatePreference(input) {
  input.disabled = true;
  try {
    const result = await post('app-update-preference', {automatic:input.checked});
    state.app_update.automatic = result.automatic;
    if (appUpdate) appUpdate.automatic = result.automatic;
  } catch (error) {
    input.checked = !input.checked;
    notice(error.message, true);
  } finally {
    input.disabled = false;
  }
}

async function checkAppUpdate() {
  if (appUpdateChecking || appUpdateInstalling) return;
  appUpdateChecking = true;
  if (page === 'settings' && settingsSection === 'about') renderSettingsBody();
  try {
    appUpdate = await post('app-update-state');
    if (state) state.app_update = appUpdate;
    const indicator = $('#app-update-indicator');
    if (indicator) indicator.innerHTML = updateIndicator();
  } catch (error) {
    notice(error.message || '检查更新失败。', true);
  } finally {
    appUpdateChecking = false;
    if (page === 'settings' && settingsSection === 'about') renderSettingsBody();
  }
}
async function installAppUpdate() {
  const update = appUpdate || state.app_update;
  if (appUpdateInstalling || !update?.available) return;
  if (dirty || modalDirty || syncing) {
    notice('请先保存未完成的编辑，或等待正在运行的操作结束。', true);
    return;
  }
  appUpdateInstalling = true;
  renderSettingsBody();
  const timer = setInterval(() => showUpdateProgress().catch(() => {}), 350);
  try {
    const result = await post('app-update-install', {build_id: update.latest.build_id});
    notice(result.message || '正在自动重启并更新。');
  } catch (error) {
    appUpdateInstalling = false;
    notice(error.message || '更新失败，旧版本保持不变。', true);
    if (page === 'settings' && settingsSection === 'about') renderSettingsBody();
  } finally {
    clearInterval(timer);
  }
}
function settingsBody() {
  if (settingsSection === 'workspace') return workspaceSection();
  if (settingsSection === 'general') return generalSection();
  if (settingsSection === 'shortcuts') return shortcutsSection();
  if (settingsSection === 'archive') return archiveSection();
  if (settingsSection === 'skills') return skillsSection();
  if (settingsSection === 'agents') return agentsSection();
  if (settingsSection === 'accounts') return accountsSection();
  if (settingsSection === 'connections') return connectionsSection();
  if (settingsSection === 'about') return aboutSection();
  return appearanceSection();
}
function renderSettingsBody() {
  let body = $('#settings-body');
  if (!body) return;
  unmountAccounts();
  body.innerHTML = settingsBody();
  // The Vue ``SettingsLayout`` owns ``#settings-nav`` (highlight follows the store); only the legacy
  // no-bundle layout re-renders its own nav here. Never patch Vue's DOM from the shell.
  if (appMount) appMount.setSettingsSection(settingsSection);
  else { const nav = $('.settings-nav'); if (nav) nav.outerHTML = settingsNav(); }
  if (page === 'settings' && settingsSection === 'skills') cards();
  mountAccountsPage();
}
/* 挂载设置 → 账号的 Vue 页面。无论 ``accountsState`` 是否已缓存、是首次进入还是切换分类后回来，
   ``showSettings`` / ``renderSettingsBody`` 重建了 ``#accounts-vue`` 都要重新挂载，否则页面空白。 */
function mountAccountsPage() {
  const host = $('#accounts-vue');
  if (!host || !window.AIWFrontend?.mountAccounts) return;
  unmountAccounts();
  accountsMount = window.AIWFrontend.mountAccounts(host, icons, accountsPayload());
}
async function loadAgents() {
  try { agentsState = await post('agents-state'); } catch (error) { agentsState = {agents: [], installed: 0, enabled: 0, error: error.message}; }
  if (page === 'settings' && settingsSection === 'agents') renderSettingsBody();
}
let usagePrimed = false;
async function loadAccounts() {
  try { updateAccounts(await post('accounts-state')); } catch (error) { updateAccounts({accounts: [], groups: [], standalone: [], autoSwitch: false, error: error.message}); }
  if (page === 'settings' && settingsSection === 'accounts') renderSettingsBody();
  // First visit: the server has no cached vendor reading yet — fetch it in the background so the
  // cards fill in with real「5h / 本周」windows instead of waiting for a manual refresh.
  if (!usagePrimed && !accountsState?.error) { usagePrimed = true; refreshUsage(''); }
}
/* Ask the server to re-read the vendors' usage endpoints (one agent or all); shows a spinner on the card. */
async function refreshUsage(agent) {
  if (accountsState?.refreshing) return;
  updateAccounts({...accountsState, refreshing: agent || 'all'});
  try {
    updateAccounts(await post('account-usage-refresh', {agent: agent || ''}));
  } catch (error) {
    updateAccounts({...accountsState, refreshing: ''});
    notice(error.message, true);
    return;
  }
  updateAccounts({...accountsState, refreshing: ''});
  if (page === 'settings' && settingsSection === 'accounts') renderSettingsBody();
}
async function checkAgentUpdates(b) {
  if (agentsState?.checking) return;
  if (agentsState) agentsState = {...agentsState, checking: true};
  if (page === 'settings' && settingsSection === 'agents') renderSettingsBody();
  try {
    agentsState = await post('agents-check');
    agentsState = {...agentsState, checking: false};
    state = await load();
    syncShellSnapshot();
    const updates = (agentsState.agents || []).filter(r => r.outdated).length;
    notice(updates ? `检查完成：${updates} 个工具可更新。` : '检查完成：已安装的 npm 工具均为最新。');
  } catch (error) {
    if (agentsState) agentsState = {...agentsState, checking: false};
    notice(error.message, true);
  }
  if (page === 'settings') { await shell(); showSettings(); }
}
function showSettings() {
  if (!settingsTitle[settingsSection]) settingsSection = 'appearance';
  if (settingsSection === 'workspace') pending = {};
  unmountAccounts();
  const body = $('#settings-body');
  if (body) {
    // 6.0 Vue layout: the frame (search + grouped nav +「返回」) is ``SettingsLayout``; only the
    // section body is ours. Nothing here touches ``#content`` (it does not exist on this screen).
    body.innerHTML = settingsBody();
    appMount?.setSettingsSection(settingsSection);
  } else {
    $('#content').innerHTML = `<div class="settings-layout">${settingsNav()}
      <div class="settings-content"><div class="settings-inner" id="settings-body">${settingsBody()}</div></div></div>`;
  }
  if (settingsSection === 'agents' && !agentsState) loadAgents();
  if (settingsSection === 'accounts') {
    // 已缓存时也必须挂载 Vue（loadAccounts 只在首次读取后调用 renderSettingsBody）。
    if (!accountsState) loadAccounts(); else mountAccountsPage();
  }
  if (settingsSection === 'skills' || settingsSection === 'workspace') {
    if (!library) {
      readLibrary().then(() => {
        if (page === 'settings' && (settingsSection === 'skills' || settingsSection === 'workspace')) renderSettingsBody();
      });
    } else if (settingsSection === 'skills') {
      cards();
    }
  }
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
  skillScope = query = '';
  renderSettingsBody();
  cards();
  notice(action==='skills-directory'?'已切换目录，原有文件保持不变。':'Skills 仓库已更新。');
}
async function branches(form) {
  const base=inherited(form.elements.profile_id && projectById(form.elements.profile_id.value));
  const repo=form.elements.repo?.value || '';
  const params=new URLSearchParams({repo,local_path:form.elements.local_path?.value || (repo?'':base.local_path || '')});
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
    <p>接收方在「本周任务 → 导入任务 → 接收交接单」粘贴。双方已导入同一禅道任务时可以合并资料。</p>`,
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
async function synchronize(links, {background=false}={}) {
  if (syncing) return;
  const explicit = links !== undefined;
  const id = task?.key;
  const version = generation;
  syncing = true;
  function progress() {
    // The Vue pages (dashboard / tasks / Bugs / status bar) share the sync store: tell it too.
    document.dispatchEvent(new CustomEvent('aiw:syncing', { detail: { syncing } }));
    // Only text buttons get their label swapped; icon-only buttons (status bar) keep their icon
    // and just show the spinner, so nothing is squeezed or overwritten.
    $$('[data-action=sync]').forEach(b=>{
      b.disabled=syncing;
      const label = syncing ? '同步中…' : '同步禅道';
      if (b.classList.contains('mini')) {
        b.dataset.tip = syncing ? '正在同步禅道…' : '同步禅道任务';
        b.setAttribute('aria-label', label);
        b.classList.toggle('is-loading', syncing);
        b.setAttribute('aria-busy', String(syncing));
      } else {
        b.innerHTML=icon('sync')+h(label);
      }
    });
  }
  progress();
  try {
    // A background sync (after sign-in) may reuse the「指派给我」reading made moments ago.
    const result = await post('sync',{links, background});
    if (explicit && modal.open) {
      if (!result.keys.length && result.warnings.length) throw new Error(result.warnings.join('\n'));
      closeModal(true);
    }
    const next = await load();
    state.tasks = next.tasks;
    state.profiles = next.profiles || state.profiles;
    state.week = next.week;
    state.usage = next.usage;
    state.sync = next.sync;
    board = overview = null;
    syncShellSnapshot();
    // Vue 页面各自持有快照：推最新 tasks / sync 给它们，再按需重读 pipeline / Bug。
    if (dashboardMount) { dashboardMount.update(dashboardSeed()); void dashboardMount.refresh(true); }
    if (bugsMount) { bugsMount.update(bugsSeed()); void bugsMount.refresh(true); }
    if (tasksMount) {
      tasksMount.update(tasksSeed());
      if (explicit) resetFilters();
      if (version===generation && !dirty && !modal.open && !busy && (!task || (task.key && task.key===id))) {
        if (explicit && result.keys[0]) { tasksPendingKey = result.keys[0]; tasksMount.select(result.keys[0]); void openTask(result.keys[0]); }
      }
    } else if (page === 'home' && !previewIsOn() && !usesRequirements(page)) { await loadBoard(); showHome(); }
    else if (page==='tasks' && version===generation && !dirty && !modal.open && !busy && (!task || (task.key && task.key===id))) {
      if (explicit) resetFilters();
      await showList(explicit ? result.keys[0] : id);
    } else if (isList()) {
      refreshList();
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
  const stateText = {running:'运行中',finished:'已返回结果',error:'运行失败',stopped:'已停止'};
  // Bug-fix runs are adopted through the fix panel's own button, not the generic one.
  const isBug = run.kind?.startsWith('bug:');
  return `<section class="source stack small-gap"><div class="between"><strong>Codex CLI · ${roles[run.role][0]} · ${stateText[run.state]}</strong>
    ${run.state==='running' ? button('stop','停止运行','','',data(run.id)) : ''}</div>
    ${run.result ? `<pre>${h(run.result)}</pre>` : ''}
    ${run.state==='finished' && !isBug ? button('use-result','将结果填入'+({dev:'自测记录',qa:'待执行用例',product:'需求说明',ui:'设计说明',admin:'需求说明'})[run.role],'enter','text') : ''}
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
  const name = {product:'requirement',ui:'design',dev:'evidence',admin:'requirement'}[job.role];
  const field = $('#task-form').elements[name];
  const value = [field.value,job.result].filter(Boolean).join('\n\n');
  if (value.length > field.maxLength) throw new Error('内容超出字段长度，请从报告中复制必要部分。');
  field.value=value;
  switchTab(name==='evidence'?'verify':'requirement');
  field.focus();
  markDirty();
}

async function chooseRole(role) {
  // Chosen once per data directory; the server refuses a later change, so no "switch" prompt here.
  await post('role',{role});
  library = null;
  board = overview = null;
  state = await load();
  if (state.runs.length) await updateRuns();
  // Next step is always the ZenTao + GitLab setup (or straight in when they are already configured).
  page = '';
  await navigate(state.setup?.ready ? 'home' : 'settings');
  if (state.setup?.ready) autoSyncAfterLogin();
}
/* After a successful login (role chosen / connections saved / a ready workspace opened) the
   ZenTao side is brought up to date in the background: project ownership first, then the
   account's own tasks and Bugs. One job at a time — a second call while one runs is ignored —
   and nothing is awaited by navigation, so the page never blocks on the VPN. The manual
   「同步禅道」/「同步禅道归属」/「刷新 Bug」buttons stay and share the same guards. */
let autoSyncJob = null;
/* 登录后的后台同步：只走统一的 ``sync-all``（任务 → 项目树归属 → Bug），一次请求、一次持久化摘要。
   完成后把最新快照推给当前挂载的 Vue 页面；任何一步失败都只记录在 ``state.sync``，不阻塞页面。
   手动「同步禅道」按钮（需要拿到导入结果的 keys）与「导入任务」仍走 ``synchronize()``。 */
function autoSyncAfterLogin() {
  // Personal workbench only: the admin console has its own 「刷新工作流」 and no personal task list.
  if (autoSyncJob || isAdmin() || !state.setup?.ready || !state.connections?.zentao_ready) return autoSyncJob;
  autoSyncJob = (async () => {
    syncing = true;
    document.dispatchEvent(new CustomEvent('aiw:syncing', { detail: { syncing: true } }));
    try {
      await post('sync-all',{background:true});
      await afterSyncAll();
    } catch { /* background: stay quiet, the manual buttons surface errors */ }
    finally {
      syncing = false;
      document.dispatchEvent(new CustomEvent('aiw:syncing', { detail: { syncing: false } }));
      autoSyncJob = null;
    }
  })();
  return autoSyncJob;
}
/* 手动同步同时更新个人任务、归属、Bug、团队目录和需求，写入仍由各表单单独确认。 */
async function syncInbox() {
  const active = inboxMount;
  if (!active || previewIsOn()) return;
  if (autoSyncJob) await autoSyncJob;
  if (active !== inboxMount) return;
  if (syncing) throw Error('正在同步，请稍后再试。');
  syncing = true;
  document.dispatchEvent(new CustomEvent('aiw:syncing', {detail:{syncing}}));
  try {
    const result = await post('sync-all', {background:false});
    await afterSyncAll(false);
    if (active !== inboxMount) return;
    if (requirementMount) await requirementMount.syncNow();
    else await post('requirements-sync');
    active.synced();
    if (!result.ok || result.warnings?.length) notice('部分数据未更新，请检查同步记录。', true);
  } finally {
    syncing = false;
    document.dispatchEvent(new CustomEvent('aiw:syncing', {detail:{syncing}}));
  }
}
async function afterSyncAll(refreshRequirements=true) {
  state = await load();
  board = overview = null;
  syncShellSnapshot();
  if (refreshRequirements) {
    void requirementMount?.refreshBindings();
    void inboxMount?.refresh();
  }
  if (dashboardMount) { dashboardMount.update(dashboardSeed()); void dashboardMount.refresh(true); }
  if (tasksMount) tasksMount.update(tasksSeed());
  if (bugsMount) { bugsMount.update(bugsSeed()); void bugsMount.refresh(true); }
  if (page === 'profiles' && typeof projectList === 'function') projectList();
}
async function taskAction(action,id,b) {
  switch (action) {
    case 'new': if (leave()) await openTask(''); break;
    case 'cancel-new': if (leave()) await navigate('tasks'); break;
    case 'detail': if ((!task || id!==task.key || dirty) && leave()) await openTask(id); break;
    case 'tab': switchTab(id); break;
    case 'schedule-zentao': {
      // Copy the ZenTao schedule (estStarted / deadline) into the local start / end fields.
      if (!task?.zentao_start && !task?.zentao_end) return notice('禅道里没有填写排期。', true);
      const form = $('#task-form');
      if (form?.elements.start) form.elements.start.value = task.zentao_start || '';
      if (form?.elements.end) form.elements.end.value = task.zentao_end || '';
      markDirty(true);
      break;
    }
    case 'drawer-save': await saveIfNeeded(true); break;
    case 'drawer-close': closeTaskDrawer(); break;
    case 'config': openTaskDrawer('config'); break;
    case 'week-add': {
      const day = id || state.today;
      const block = $(`.week-day-block[data-day="${day}"]`);
      if (!block) break;
      const add = $('.week-add-day', block);
      if (!add) throw Error('该日不能添加工时。');
      const row = document.createElement('div');
      row.className = 'week-row editable draft';
      row.innerHTML = `<input type="number" name="hours" min="1" max="24" step="1" value="1" aria-label="小时" required>
        <input type="text" name="work" maxlength="600" aria-label="工作内容" placeholder="做了什么" required>
        ${remainingInput()}${mini('week-remove','移除','trash')}`;
      add?.before(row);
      $('[name=hours]', row).focus();
      updateWeekControls();
      break;
    }
    case 'week-remove':
      b.closest('.week-row').remove();
      updateWeekControls();
      break;
    case 'week-save': await weekSave(); break;
    case 'week-submit':
      await weekSubmit();
      break;
    case 'finish': await finishFromTask(b); break;
    case 'develop': await developFromTask(b); break;
    case 'dev-drawer-close': closeDevDrawer(); break;
    case 'dev-drawer-bind': await devDrawerBind(); break;
    case 'dev-drawer-new': await devDrawerNew(); break;
    case 'dev-drawer-launch': await devDrawerLaunch(); break;
    case 'dev-drawer-refresh': await devDrawerPost('dev-bind-state', {}); break;
    case 'dev-drawer-unbind': await devDrawerUnbind(); break;
    case 'goto-project':
      if (leave()) {
        const selectedScope = b.dataset.scope || task?.personal_scope;
        await navigate('profiles');
        showProject(id, selectedScope);
      }
      break;
    case 'reset-skills':
      task.inherit_skills=true;
      delete $('#checks').dataset.changed;
      $('#checks').innerHTML=skillChecks({skills:state.defaults.skills || {}});
      markDirty();
      break;
    case 'accept-project':
    case 'keep-project': {
      // Resolve one 「项目值 → 任务值」 row. Save pending edits first so the choice applies to the
      // same content the user is looking at; the server returns the task with the row resolved.
      await saveIfNeeded();
      const result = await mutate('accept-project', {field: id, choice: b.dataset.choice});
      notice(b.dataset.choice === 'accept' ? '已接受项目配置。' : '已保留任务自己的设置。');
      break;
    }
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
    case 'bug-rebind': {
      const row = $('#bug-rebind-row');
      row.hidden = false;
      $('[name=bug]', row).focus();
      break;
    }
    case 'bug-bind': {
      const value = $('[data-panel=bugfix] [name=bug]')?.value.trim();
      if (!value) throw new Error('请粘贴禅道 Bug 链接或填写编号。');
      await saveIfNeeded();
      await mutate('bug-bind', {bug: value});
      tab = 'bugfix';
      renderTask(true);
      notice(`已读取 Bug #${task.bugfix.bug}「${task.bugfix.detail?.title || ''}」。`);
      break;
    }
    case 'bug-step': {
      await saveIfNeeded();
      const step = b.dataset.id;
      await mutate('bug-step', {step});
      tab = 'bugfix';
      renderTask(true);
      notice(task.history[0]?.text || '已执行。');
      scheduleRuns();
      break;
    }
    case 'bug-accept': {
      const job = state.runs.find(r => r.task === task.key && r.state === 'finished' && r.kind?.startsWith('bug:'));
      if (!job) throw new Error('AI 还没有返回结果。');
      await mutate('bug-accept', {result: job.result});
      tab = 'bugfix';
      renderTask(true);
      notice(task.history[0]?.text || '已采纳。');
      break;
    }
    case 'bug-resolve': {
      const panel = $('[data-panel=bugfix]');
      await mutate('bug-resolve', {
        comment: $('[name=bug_comment]', panel)?.value || '',
        resolvedBuild: $('[name=bug_build]', panel)?.value || '',
        resolution: $('[name=bug_resolution]', panel)?.value || 'fixed',
        log_task: $('[name=bug_log_task]', panel)?.checked ? '1' : '0',
      });
      tab = 'bugfix';
      renderTask(true);
      notice(task.history[0]?.text || '已回写禅道。');
      break;
    }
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
    case 'task-delete': {
      // Hard delete: nothing is kept (archive is the way to keep a task). For a ZenTao task every
      // local copy, hour log and draft row is erased; the upstream ZenTao task is not touched.
      const prompt=task.week
        ? `永久删除「${task.name}」？\n\n本机的任务副本、工时草稿和附件都会被清除，无法恢复。禅道里的任务不受影响。`
        : `永久删除「${task.name}」？\n\n任务及附件会彻底清除，无法恢复。需要保留记录请改用「归档」。`;
      if (!leave() || !confirm(prompt)) return;
      await post('task-delete',ref());
      state=await load();
      task=null;
      await navigate('tasks');
      notice('任务已永久删除。');
      break;
    }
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
  }
}

async function dispatch(b) {
  const {action,id,role}=b.dataset;
  // Only the role picker's own buttons (.choice, no data-action) select a role. Other buttons
  // must never carry data-role, but a stray one should still run its action instead of hijacking the picker.
  if (role && !action) {
    selectedRole=role;
    $$('[data-role]').forEach(item=>item.setAttribute('aria-pressed',String(item===b)));
    $('[data-action=choose-role]').disabled=false;
    return;
  }
  switch (action) {
    case 'choose-role': await chooseRole(selectedRole); break;
    case 'setup-save': await saveSetup(b); break;
    case 'nav':
      // During the role preview the nav buttons drive the previewed role's pages, not the real workbench.
      if (previewIsOn() && id !== 'settings') { previewMount.open(id); appMount?.setPage(id); break; }
      if (leave()) await navigate(id, b.dataset.section || ''); break;
    case 'chat-new': await openChatForNew(); break;
    case 'chat-context-save': {
      const value = formData($('#dialog-body'));
      const cwd = String(value.cwd || '').trim();
      const before = chatContextCurrent || {task_key: '', task_name: ''};
      closeModal(true);
      if (chatContextResolve) { const resolve = chatContextResolve; chatContextResolve = null; chatContextCurrent = null; resolve({cwd, task_key: before.task_key, task_name: before.task_name}); }
      break;
    }
    case 'chat-task-new': await openChatForTask(id || ''); break;
    case 'agent-login-start': await startAgentLogin(b.dataset.agent || id); break;
    case 'agent-login-stop': {
      if (!loginAgent) break;
      loginJob = await post('agent-login-stop', {id: loginAgent});
      renderLoginDrawer();
      await finishLogin();
      break;
    }
    case 'agent-login-refresh': {
      const agent = b.dataset.agent || loginAgent || '';
      if (loginAgent && modal.open && modal.dataset.type === 'login') {
        loginJob = await post('agent-login-state', {id: loginAgent});
        renderLoginDrawer();
        if (loginJob.state !== 'running') await finishLogin();
        else notice('登录命令仍在运行，完成后会自动更新状态。');
      } else if (agent) {
        // From the agent panel: just re-read the current login state.
        await finishLogin();
        notice('已刷新登录状态。');
      }
      break;
    }
    case 'agent-login-input': {
      if (!loginAgent) break;
      const values = formData($('#login-input-form'));
      loginJob = await post('agent-login-input', {id: loginAgent, text: values.code});
      renderLoginDrawer();
      scheduleLoginPoll();
      break;
    }
    case 'agent-login-open': {
      if (!loginAgent) break;
      loginJob = await post('agent-login-open', {id: loginAgent});
      renderLoginDrawer();
      break;
    }
    case 'chat-open-task': if (leave()) await navigate('tasks', id); break;
    /* 工作台「今日研发记录」→ 打开任务详情并展开指定区块（record / delivery / summary）。 */
    case 'open-task-dev': if (leave()) { devPanelOpen = b.dataset.section || 'record'; await navigate('tasks', id); } break;
    case 'task-requirement': {
      if (!leave() || !/^zt-\d+$/.test(id)) break;
      const version = generation;
      const target = await post('requirements-for-task', {task_id:id.slice(3)});
      if (generation === version && task?.key === id) await navigate('collaboration', target.id);
      break;
    }
    case 'task-chat': await openChatForTask(id || b.dataset.key || ''); break;
    case 'bugs-refresh':
      if (bugsMount) { await bugsMount.refresh(false); if (page === 'bugs') bugsMount.update(bugsSeed()); }
      else await loadBugs();
      break;
    case 'bug-scope':
      if (bugsMount) break;
      bugsScope = ['active', 'resolved', 'closed'].includes(id) ? id : 'active';
      if (page === 'bugs' && $('#bug-list-wrap')) $('#bug-list-wrap').innerHTML = bugsListHTML();
      break;
    case 'bug-detail-open': if (bugsMount) { bugsMount.openDetail(id); break; } await openBugDetail(id); break;
    case 'bug-bind-open': if (bugsMount) { bugsMount.openBind(id); break; } bugBindDialog(id); break;
    case 'bug-bind-submit': await bugBindSubmit(id); break;
    case 'bug-resolve-open':
      if (!id) break;
      if (bugsMount) { bugsMount.openResolve(id); break; }
      if (modal.open) closeModal(true);
      bugResolveDialog(id);
      break;
    case 'bug-resolve-submit': await bugResolveSubmit(id); break;
    case 'bug-open-task': bugOpenTask(b.dataset.key || id); break;
    /* 从 Bug 进入会话：有绑定任务就走任务的会话入口；否则按 Bug 新建（cwd 留空，任务名带 Bug 编号）。 */
    case 'bug-chat': await openChatForBug(id); break;
    /* 工作台（Vue）统计卡 / 待办行 / 最近会话：进入相应页面并预选。 */
    case 'dashboard-metric': {
      const target = b.dataset.page || 'tasks';
      if (target === 'bugs') { if (leave()) await navigate('bugs'); break; }
      if (target === 'sessions') { if (leave()) await navigate('sessions', b.dataset.key || 'new'); break; }
      // 能力评分卡：整卡可点，进入评分明细页（路由 #score）。
      if (target === 'score') { if (leave()) await navigate('score'); break; }
      if (!leave()) break;
      dashboardPendingScope = b.dataset.scope || '';
      dashboardPendingWeek = b.dataset.week || '';
      await navigate('tasks');
      break;
    }
    case 'inbox-messages':
      if (!previewIsOn() && leave()) {
        if (page !== 'home') await navigate('home');
        inboxMount?.showMessages();
        $('#content').scrollTop = 0;
      }
      break;
    case 'dashboard-task': if (leave()) await navigate('tasks', id); break;
    case 'dashboard-bug': if (leave()) { await navigate('bugs'); bugsMount?.openDetail(id); } break;
    case 'dashboard-chat': if (leave()) await navigate('sessions', id); break;
    case 'agent-toggle': {
      const enabled = b.getAttribute('aria-checked') !== 'true';
      if (enabled) {
        const row = (agentsState?.agents || []).find(r => r.id === id);
        if (!row?.installed) throw new Error('该工具尚未安装，请先展开查看安装步骤。');
        const name = row?.name || id;
        const warn = row?.login === 'out' ? `\n\n注意：尚未检测到 ${name} 的登录状态，请先完成登录，否则任务启动时会被拦截。` : '';
        if (!confirm(`确认启用 ${name}？\n\n启用后，任务里的 AI 工具选项可以选择 ${name} 并启动本机工具。请确认已安装并登录。${warn}`)) break;
      }
      agentsState = await post('agent-toggle', {id, enabled});
      state = await load();
      await shell();
      showSettings();
      await reloadChatProviders();
      notice(enabled ? '已启用（请确认已登录并可正常使用）。' : '已停用该外部智能体。');
      break;
    }
    case 'agent-expand': {
      if (!id) break;
      // The row-level「处理」button must always open the panel (never toggle it shut).
      const forceOpen = b.dataset.open === '1';
      if (forceOpen) expandedAgents.add(id);
      else if (expandedAgents.has(id)) expandedAgents.delete(id); else expandedAgents.add(id);
      renderSettingsBody();
      break;
    }
    case 'agent-copy': {
      const text = b.dataset.copy || '';
      await copyPlain(text);
      notice('已复制到剪贴板。');
      break;
    }
    case 'app-update-check': await checkAppUpdate(); break;
    case 'app-update-install': await installAppUpdate(); break;
    case 'agents-check': await checkAgentUpdates(b); break;
    case 'accounts-refresh':
      accountsState = null;
      renderSettingsBody();
      await loadAccounts();
      break;
    case 'accounts-autoswitch': {
      const enabled = b.getAttribute('aria-checked') !== 'true';
      updateAccounts(await post('accounts-autoswitch', {enabled}));
      state = await load();
      await shell();
      showSettings();
      notice(enabled ? '已开启自动切换账号。' : '已关闭自动切换账号。');
      break;
    }
    case 'account-add': accountDialog(b.dataset.agent || 'custom'); break;
    case 'account-edit': accountDialog(b.dataset.agent || 'custom', id); break;
    case 'account-save': {
      const values = formData($('#dialog-body'));
      const target = b.dataset.id || id || '';
      if (!target && values.key) delete values.key;
      updateAccounts(await post('account-save', {...values, id: target, agent: b.dataset.agent}));
      state = await load();
      closeModal(true);
      await shell();
      showSettings();
      await reloadChatProviders();
      notice(target ? '账号已更新。' : '账号已添加。');
      break;
    }
    case 'account-use': {
      updateAccounts(await post('account-use', {id}));
      state = await load();
      await shell();
      showSettings();
      await reloadChatProviders();
      notice('已设为当前账号。');
      break;
    }
    case 'account-delete': {
      const target = (accountsState?.accounts || []).find(a => a.id === id);
      if (!confirm(`删除账号「${target?.label || id}」？${target?.has_key ? '保存在系统凭据库里的 API Key 也会一并移除。' : ''}`)) break;
      updateAccounts(await post('account-delete', {id}));
      state = await load();
      await shell();
      showSettings();
      await reloadChatProviders();
      notice('账号已删除。');
      break;
    }
    case 'account-usage-refresh': await refreshUsage(b.dataset.agent || ''); break;
    case 'account-usage-open': accountUsageDialog(id, b.dataset.agent || ''); break;
    case 'account-rename': accountRenameDialog(id, b.dataset.agent || ''); break;
    case 'account-rename-save': {
      const values = formData($('#dialog-body'));
      if (!String(values.label || '').trim()) throw new Error('请填写账号名称。');
      updateAccounts(await post('account-rename', {id, label: values.label.trim().slice(0, 80), agent: b.dataset.agent || ''}));
      closeModal(true);
      state = await load();
      syncShellSnapshot();
      showSettings();
      notice('已改名。');
      break;
    }
    case 'account-usage-save': {
      const values = formData($('#dialog-body'));
      updateAccounts(await post('account-usage', {id, agent: b.dataset.agent || '', percent: values.percent ?? '', reset_at: values.reset_at || ''}));
      state = await load();
      closeModal(true);
      await shell();
      showSettings();
      notice('已记录本月用量。');
      break;
    }
    case 'settings-section':
      if (!id || !settingsTitle[id] || id === settingsSection) break;
      if (dirty && !confirm('当前设置有未保存的修改，确认放弃并切换？')) break;
      settingsSection = id;
      markDirty(false);
      // Same-page section change: replace the hash so Back does not step through every section.
      syncRoute(false);
      if ((settingsSection === 'skills' || settingsSection === 'workspace') && !library) { $('#settings-body').innerHTML = loading('正在读取规范…'); await readLibrary(); }
      showSettings();
      break;
    case 'settings-back': {
      // 6.0 settings layout「返回」: restore the page / selection the user came from (unsaved guard).
      const back = appMount?.returnTo() || {page: 'home', key: ''};
      if (!leave()) break;
      if (back.page === 'settings' || !back.page) await navigate('home');
      else await navigate(back.page, back.key || '');
      break;
    }
    case 'archive-restore':
    case 'archive-delete': {
      // Settings → 已归档任务: independent of the currently open task, so the key comes from the button.
      const row = (state.tasks || []).find(t => t.key === id);
      if (!row) { notice('任务不存在，可能已被其他窗口处理。', true); break; }
      if (action === 'archive-delete' && !confirm(`永久删除「${row.name || id}」？\n\n本机副本、工时草稿和附件会被清除，无法恢复。禅道里的任务不受影响。`)) break;
      b.disabled = true;
      try {
        await post(action === 'archive-restore' ? 'restore' : 'task-delete', {key: id, revision: row.revision || ''});
        state = await load();
        syncShellSnapshot();
        notice(action === 'archive-restore' ? '任务已恢复到清单。' : '任务已永久删除。');
      } catch (error) { notice(error.message, true); }
      finally { b.disabled = false; }
      if (page === 'settings' && settingsSection === 'archive') renderSettingsBody();
      break;
    }
    case 'agents-refresh':
      agentsState = null;
      renderSettingsBody();
      await loadAgents();
      break;
    case 'admin-refresh':
      board = overview = null;
      await navigate(isAdmin() ? 'overview' : 'home');
      break;
    case 'day-open': await openDay(id || state.today,b.dataset.task); break;
    case 'day-tab': dayDiscardSafe(); dayTab = id; renderDay(); break;
    case 'day-generate': await dayGenerate(); break;
    case 'day-suggest': await daySuggest(); break;
    case 'day-suggest-accept': await daySuggestAccept(id); break;
    case 'day-save': try { await daySave(); } catch (error) { notice(error.message, true); } break;
    case 'day-submit': try { await daySubmit(); } catch (error) { notice(error.message, true); } break;
    case 'day-recheck': await daySubmit(true); break;
    case 'day-finish': {
      dayDiscardSafe();
      const previous = dayState;
      await openFinishById(id, previous.date);
      if (previous !== dayState && $('#day-body')) renderDay();
      break;
    }
    case 'day-supplement-open': try { dayDiscardSafe(); daySupplementDialog(); } catch (error) { notice(error.message, true); } break;
    case 'day-supplement-pick': {
      const input = $('[name=hours]', $('#dialog-body'));
      if (input) input.value = id;
      $$('#dialog-body .day-supplement-chips .chip').forEach(c => { const on = c.dataset.id === id; c.classList.toggle('current', on); c.setAttribute('aria-pressed', String(on)); });
      break;
    }
    case 'day-supplement-save': {
      const values = formData($('#dialog-body'));
      const max = supplementRoom();
      const hours = Number(values.hours);
      if (!Number.isInteger(hours) || hours < 1 || hours > max) throw new Error(`请填写 1–${max} 之间的整数小时。`);
      dayState = await request('/api/work-tasks/supplement', {date: dayState.date, version: dayState.draft.version, hours});
      closeModal(true);
      await refreshHours(dayState);
      await openDay(dayState.date);
      notice(`已补充 ${hours} 小时，请核对草稿。`);
      break;
    }
    case 'day-remove': {
      // A saved row is removed by sending the remaining rows back; an unsaved one just vanishes.
      const row = b.closest('.day-row');
      row?.remove();
      modalDirty = true;
      updateDayControls();
      break;
    }
    case 'day-add': {
      const row = b.closest('.day-row');
      const task_id = $('[name=task_id]', row)?.value;
      if (!task_id) throw new Error('请选择任务。');
      const copy = `<div class="day-row draft" data-task="${h(task_id)}">
        <span class="day-task">#${h(task_id)} <span class="clip">${h(dayState.tasks.find(t => t.id === task_id)?.name || '')}</span></span>
        <input type="number" name="hours" min="1" max="24" step="1" value="${h($('[name=hours]', row)?.value || '')}" aria-label="小时" required>
        <input type="text" name="work" maxlength="600" value="${h($('[name=work]', row)?.value || '')}" aria-label="工作内容" placeholder="做了什么" required>
        ${remainingInput({remaining:$('[name=remaining]',row).value})}${mini('day-remove', '移除', 'trash')}</div>`;
      row.insertAdjacentHTML('beforebegin', copy);
      $('[name=task_id]', row).value = ''; $('[name=hours]', row).value = ''; $('[name=work]', row).value = '';
      // No full re-render here: that would drop the row just inserted before it is saved.
      $('[name=remaining]',row).value = '';
      const search = $('.ss-input',row);
      if (search) search.value = '';
      modalDirty = true;
      updateDayControls();
      break;
    }
    case 'admin-product': {
      // Switching product keeps the page; only the right-hand flow reloads.
      adminProduct = id;
      overview = {...overview, product: null, flow: []};
      showOverview();
      try { await loadOverview(id); } catch (error) { notice(error.message, true); }
      if (page === 'overview') showOverview();
      break;
    }
    case 'flow-task': {
      // Read-only task card from the flow lanes: what the admin needs to judge a stuck point.
      const found = (overview?.flow || []).flatMap(f => Object.entries(f.lanes)
        .flatMap(([stage, cards]) => cards.map(card => ({card, stage}))));
      const hit = found.find(entry => entry.card.id === id);
      if (!hit) break;
      const card = hit.card;
      pop(`任务 #${card.id}`, `<div class="stack small-gap"><strong>${h(card.name)}</strong>
        <p>${h([stages[hit.stage] || '', card.assignee, card.project].filter(Boolean).join(' · '))}</p>
        <p>${h(card.description || '暂无描述')}</p>
        <p class="hint">预计 ${h(String(card.estimate))}h · 已消耗 ${h(String(card.consumed))}h · 剩余 ${h(String(card.remaining))}h${card.deadline && !card.deadline.startsWith('0000') ? ' · 截止 ' + h(card.deadline) : ''}</p>
        <p><a href="${h(card.url)}" target="_blank" rel="noopener">${icon('external')}在禅道打开</a></p></div>`,
        button('close', '关闭', '', 'quiet'));
      break;
    }
    case 'competence-period':
      // Period type only edits the filter; the user presses 查询 to apply it (same as the score page).
      if (!id || id === competencePeriod || competenceLoading) break;
      competencePeriod = id;
      if (page === 'competence') showCompetence();
      break;
    case 'competence-apply':
      if (competenceLoading) break;
      competenceDetail = null;
      try { await loadCompetence(); } catch (error) { competence = {error: error.message}; }
      if (page === 'competence') showCompetence();
      break;
    case 'competence-project-open':
      // Clicking a project name anywhere scopes the whole view to that project and re-reads.
      if (competenceLoading) break;
      competenceProject = id ? String(id) : '';
      competenceDetail = null;
      try { await loadCompetence(); } catch (error) { competence = {error: error.message}; }
      if (page === 'competence') showCompetence();
      break;
    case 'competence-refresh':
      if (competenceLoading) break;
      competenceDetail = null;
      try { await loadCompetence(); } catch (error) { competence = {error: error.message}; }
      if (page === 'competence') showCompetence();
      break;
    case 'competence-tab':
      competenceTab = id || 'overview';
      competenceDetail = null;
      if (page === 'competence') showCompetence();
      break;
    case 'competence-role':
      // Clicked as a button (overview role list) or with an explicit id; '' clears the filter.
      if (typeof id === 'string') competenceRole = id;
      if (page === 'competence') showCompetence();
      break;
    case 'competence-persons':
      competenceRole = id || '';
      competenceTab = 'person';
      if (page === 'competence') showCompetence();
      break;
    case 'competence-person':
      if (!id || competenceDetailLoading) break;
      competenceTab = 'person';
      await loadCompetencePerson(id);
      break;
    case 'competence-export':
      downloadCompetence();
      break;
    case 'score-period':
      // Switching a period only edits the draft; the user presses 查询 to apply it. This keeps the
      // filter bar and the numbers below from ever disagreeing about which range is shown.
      if (id === scorePeriod || scoreLoading) break;
      scorePeriod = id;
      if (id !== 'custom') scoreDraft = {start: '', end: ''};
      if (page === 'score') showScore();
      break;
    case 'score-query': {
      if (scoreLoading) break;
      const form = $('form[data-form="score-query"]');
      if (!form) break;
      const values = formData(form);
      const start = (values.start || '').trim(), end = (values.end || '').trim();
      const who = resolveAccount(values.people);
      if (who.error) { notice(who.error, true); break; }
      if (scorePeriod === 'custom') {
        if (!start || !end) { notice('请选择开始和结束日期。', true); break; }
        if (start < '2025-12-01') { notice('禅道的度量数据从 2025-12-01 开始留存，开始日期不能更早。', true); break; }
        if (start > end) { notice('开始日期不能晚于结束日期。', true); break; }
      }
      scoreDraft = scorePeriod === 'custom' ? {start, end} : {start: '', end: ''};
      try { await loadScores(scorePeriod, who.account, scoreDraft); } catch (error) { scores = {error: error.message}; }
      if (page === 'score') showScore();
      break;
    }
    case 'score-refresh':
      if (scoreLoading) break;
      scores = null;
      if (page === 'home') showHome(); else if (page === 'score') showScore();
      try { await loadScores(); } catch (error) { scores = {error: error.message}; }
      if (page === 'home') showHome(); else if (page === 'score') showScore();
      break;
    case 'flow-open':
      if (leave()) await navigate('tasks', id);
      break;
    case 'retry': await initialize(); break;
    case 'close': closeModal(); break;
    case 'week-prev': case 'week-next':
      viewWeek = shiftDay(viewWeek, action === 'week-prev' ? -7 : 7);
      rowLimit=80;
      $('.filters').outerHTML = listControls();
      syncWeekCaption();
      refreshList();
      break;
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
      const field = b.dataset.target ? $(`[name="${b.dataset.target}"]`) : b.closest('.folder-field').querySelector('input');
      const result = await request('/api/work-tasks/choose-directory',{start:field.value || (id==='local_path'?state.connections.git_root:'')});
      if (result.path) {
        field.value=result.path;
        field.dispatchEvent(new Event('input',{bubbles:true}));
      }
      break;
    }
    case 'branches': await branches(b.closest('form')); break;
    case 'defaults-save': case 'workspace-save':
    case 'period-toggle': case 'project-list': case 'project-open': case 'project-task': case 'project-detail': case 'project-bind': case 'project-sync':
    case 'profile': case 'profile-sub': case 'profile-save': case 'profile-delete':
    case 'profile-finish': case 'profile-archive': case 'profile-reopen':
    case 'backend-repo-add': case 'backend-repo-remove': case 'sub-branches':
    case 'sub-repo-add': case 'sub-repo-remove':
    case 'side-edit': case 'side-done':
    case 'task-create': case 'zentao-create':
    case 'task-new': case 'task-new-in': case 'wizard-new-form': case 'wizard-import':
    case 'story': case 'story-save': case 'story-delete': case 'remote-story':
    case 'root-add': case 'root-remove': case 'tool-up': case 'tool-down': case 'group-toggle':
    case 'repo-block-add': case 'repo-block-edit': case 'repo-block-cancel': case 'repo-block-pick':
    case 'repo-block-save': case 'repo-block-remove': case 'gitlab-refresh':
      await projectAction(action,id,b); break;
    case 'skill-scope': skillScope=id || ''; renderSettingsBody(); cards(); break;
    case 'skill': editSkill(id); break;
    case 'refresh-skills': await readLibrary(); renderSettingsBody(); cards(); notice('规范已刷新。'); break;
    case 'directory':
      if (!library) { await readLibrary(); renderSettingsBody(); }
      pop('Skills 仓库目录',
        folderField('directory','所有角色共用的根目录',library?.shared?library.directory:'','留空使用个人目录') +
        '<p>选择已挂载的共享文件夹或本地仓库。按角色维护各自的 SKILL.md，切换目录不会搬移文档。共享目录里的编辑会直接影响使用者。</p>',
        button('close','取消')+button('skills-directory','保存目录','check','primary'),'directory');
      break;
    case 'skill-save':
    case 'skill-delete':
    case 'skill-restore':
    case 'skills-directory': await changeSkill(action,id); break;
    case 'test': {
      // On the first-run page the inputs may be unsaved; test what is saved, not what is typed.
      if (dirty && !$('#setup-form')) throw new Error('连接信息已修改，请先保存设置。');
      const service = id;
      b.disabled = true;
      try {
        const message = (await post('connections-test',{service})).message;
        $('#setup-form')?.querySelector(`.setup-card[data-service="${service}"]`)?.classList.add('ok');
        notice(message);
      } catch (error) {
        if ($('#setup-form')) markFieldError($('#setup-form'), SERVICE_META[service].secret, error.message);
        else throw error;
      } finally {
        b.disabled = false;
      }
      break;
    }
    case 'connections-save': {
      const form = $('#settings');
      const body = form ? formData(form) : {};
      for (const key of ['clear_zentao','clear_gitlab']) body[key]=!!body[key];
      const result = await post('connections-save',body);
      state.connections=result.settings;
      state.setup=(await post('setup-state')).setup;
      markDirty(false);
      await shell();
      if (page === 'settings') showSettings();
      else if (page === 'company') showCompany();
      notice(result.message);
      break;
    }
    default: await taskAction(action,id,b);
  }
}
async function connectFirst() {
  if (leave()) {
    await navigate('settings', 'connections');
    notice('请先保存禅道地址、账号和登录凭据，再回到「本周任务」同步。');
    $('[name=zentao_url]').focus();
  }
}
// 外观切换（theme.js 触发）后，设置中心里的当前配色文字与预览要同步。
document.addEventListener('aiwork:appearance', () => {
  if (typeof page !== 'undefined' && page === 'settings' && settingsSection === 'appearance') renderSettingsBody();
});
async function guarded(fn, b) {
  if (busy) return;
  busy=true;
  const disabled=b?.disabled;
  if (b && !b.dataset.role) { b.disabled=true; b.classList.add('is-loading'); b.setAttribute('aria-busy','true'); }
  const form = modal.open ? $('#dialog-body') : $('#task-form') || $('#settings') || $('#workspace-form');
  try {
    if (modal.open) $('.warning',modal).textContent='';
    const result=fn();
    if (form && document.contains(form) && !['copy','launch','tab','edit-title','resource','case','from-acceptance','side-edit','side-done','backend-repo-add','backend-repo-remove','sub-repo-add','sub-repo-remove','bug-rebind','root-add','root-remove','tool-up','tool-down','skill-scope'].includes(b?.dataset.action)) {
      form.inert=true;
    }
    await result;
  } catch(error) {
    notice(error.message,true);
  } finally {
    if (form) form.inert=false;
    if (b) { b.disabled=disabled; b.classList.remove('is-loading'); b.removeAttribute('aria-busy'); }
    busy=false;
    if ($('#week-save')) updateWeekControls();
    if ($('#day-body')) updateDayControls();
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
document.addEventListener('keydown',event=>{
  const el = event.target;
  // ⌘B / Ctrl+B folds the main navigation (like Antumi's sidebar toggle); there is no rich-text
  // field in the shell, so the shortcut is safe to claim everywhere.
  if ((event.metaKey || event.ctrlKey) && (event.key === 'b' || event.key === 'B') && !event.shiftKey && !event.altKey) {
    event.preventDefault();
    toggleNavFolded();
    return;
  }
  if (event.key === 'Escape') {
    const openMenu = $('details.menu[open]');
    if (openMenu) { openMenu.open = false; event.preventDefault(); return; }
  }
  if (event.key!=='Enter' && event.key!==' ') return;
  const row=el.closest('.sub-project[data-action]');
  if (row && el===row) { event.preventDefault(); row.click(); }
});
/* 切换模型/智能体或发送后，弹层里的搜索框会先被 focus；输入框失去焦点并不影响草稿。 */
document.addEventListener('click',event=>{
  //「…」menus: close any open one when clicking elsewhere (Antumi-style popover behaviour).
  $$('details.menu[open]').forEach(d => { if (!d.contains(event.target)) d.open = false; });
  // A menu that would run past the bottom of the window opens upwards instead.
  const toggled = event.target.closest?.('details.menu > summary');
  if (toggled) {
    const menu = toggled.parentElement;
    requestAnimationFrame(() => {
      const list = menu.querySelector('.menu-list');
      if (!list) return;
      const room = window.innerHeight - menu.getBoundingClientRect().bottom;
      menu.classList.toggle('open-up', room < list.offsetHeight + 16);
    });
  }
  const b=event.target.closest('[data-action], [data-role]');
  if (!b || b.disabled || busy) return;
  const action=b.dataset.action;
  // Picking an item from a menu (Shoelace dropdown or legacy <details>) closes it before the action runs.
  const menu = b.closest('sl-dropdown, details.menu');
  if (menu) { if (menu.tagName === 'SL-DROPDOWN') menu.hide(); else menu.open = false; }
  if (action==='sync' || action==='sync-links') {
    if (!state.connections.zentao_ready) return guarded(connectFirst,b);
    if (action==='sync' && inboxMount) return guarded(async () => {
      await syncInbox();
      await inboxMount?.refresh();
    }, b);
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
document.addEventListener('submit',e=>{
  e.preventDefault();
  // Enter inside the first-run form behaves like pressing 保存并完成配置.
  if (e.target.id === 'setup-form') {
    const b = $('[data-action=setup-save]', e.target);
    if (b && !busy) guarded(()=>dispatch(b), b);
    return;
  }
  if (e.target.id === 'login-input-form') {
    const b = $('[data-action="agent-login-input"]', e.target);
    if (b && !busy) guarded(()=>dispatch(b), b);
    return;
  }
  // Enter inside the score filter form behaves like pressing 查询.
  if (e.target.matches && e.target.matches('form[data-form="score-query"]')) dispatch({action:'score-query', id:''});
});
document.addEventListener('input',event=>{
  const el=event.target;
  if (el.id==='search') {
    // The Vue project list owns its own search box (v-model → store); only the legacy pages read it here.
    if (el.dataset.vue) return;
    query=el.value;
    if (isList()) applyFilters();
    else if (page==='profiles') projectList();
    else if (page==='competence') {
      // Re-render only the list so the caret in the search box is not lost.
      competenceQuery = el.value;
      const card = $('.competence-page .cv-card');
      if (card && competenceTab === 'person') card.outerHTML = competencePersons(competence);
      const again = $('#search');
      if (again) { again.focus(); again.setSelectionRange(again.value.length, again.value.length); }
    }
    else if (page === 'settings' && settingsSection === 'skills') cards();
    return;
  }
  if (el.id==='bug-search') {
    bugsQuery = el.value;
    refreshBugRows();
    return;
  }
  if (el.id==='archive-search') {
    // Re-render only the rows so the caret in the search box is not lost.
    archiveQuery = el.value;
    const host = $('.archive-list');
    if (host && page === 'settings' && settingsSection === 'archive') {
      const fresh = document.createElement('div');
      fresh.innerHTML = archiveSection();
      const next = $('.archive-list', fresh);
      if (next) { host.outerHTML = next.outerHTML; const again = $('#archive-search'); if (again) { again.focus(); again.setSelectionRange(again.value.length, again.value.length); } }
    }
    return;
  }
  if (el.id==='project') {
    project=el.value;
    applyFilters();
    return;
  }
  if (el.id==='week-select') {
    viewWeek=el.value;
    rowLimit=80;
    syncWeekCaption();
    refreshList();
    return;
  }
  if (el.id==='files') return;
  // Typing into a searchable select is only a search; the form is dirty once a value is chosen.
  if (el.classList.contains('ss-input')) return;
  if (el.closest('.week-row.editable')) updateWeekControls();
  if (el.closest('#dialog-body') && el.id !== 'day-date' && !el.closest('#day-suggest-body')) {
    modalDirty=true;
    if (el.closest('#day-body')) updateDayControls();
  }
  if (el.closest('#task-form, #settings, #workspace-form')) markDirty();
  // Typing on the first-run page clears that field's error; nothing else is touched.
  if (el.closest('#setup-form')) {
    el.classList.remove('invalid');
    const card = el.closest('.setup-card');
    card?.classList.remove('invalid');
    const line = $('.card-error', card);
    if (line) { line.hidden = true; line.textContent = ''; }
  }
  if (el.closest('#checks')) $('#checks').dataset.changed='1';
  if (el.closest('#task-form') && ['tool','profile_id','story_id','stack','local_path','model','repo','side','repo_index'].includes(el.name)) {
    // Switching the side re-renders the backend repository list for that side.
    if (el.name === 'side') $('#side-picker').outerHTML = sidePicker(projectById(el.form.elements.profile_id.value), {side: el.value, repo_index: 0});
    updateContext(el.name==='profile_id');
  }
  if (el.name==='tool' && !el.closest('#task-form')) $('#tool-info',el.form).textContent=toolHint(el.value || defaultTool());
  if (el.id==='week-filter') { projectRowFilter = el.value; projectRows(); }
  if (el.id==='project-status-filter') { projectStatusFilter = el.value; projectRows(); }
  if (el.name==='sides' && el.closest('#dialog-body')) {
    // Toggling a side shows or hides its configuration block in the project dialog.
    const form = el.form;
    const chosen = [...form.querySelectorAll('[name=sides]:checked')].map(box => box.value);
    // Only the two side sections toggle; repository tiles and the editor also carry data-side.
    [...form.children].filter(block => block.dataset?.side).forEach(block => block.hidden = !chosen.includes(block.dataset.side));
    let warn = $('.side-warning', form);
    if (!chosen.length) {
      warn ||= form.querySelector('.side-checks').insertAdjacentElement('afterend', Object.assign(document.createElement('p'), {className:'hint side-warning'}));
      warn.textContent = '请至少选择一个涉及端，否则无法保存。';
    } else warn?.remove();
  }
  if (el.name==='labels' && el.checked) {
    // 开发 and 修 Bug are exclusive: ticking one clears the other. 优化 combines freely.
    const other = el.value === 'dev' ? 'bug' : el.value === 'bug' ? 'dev' : '';
    if (other) {
      const twin = el.form.querySelector(`[name=labels][value="${other}"]`);
      if (twin?.checked) twin.checked = false;
    }
  }
  if (el.name==='labels') {
    const chosen = [...el.form.querySelectorAll('[name=labels]:checked')].map(box => box.value);
    const hint = $('#label-hint', el.form);
    if (hint) hint.textContent = labelHint(chosen);
  }
  if (el.name && /^(repos|default_repos)\.\d+\.name$/.test(el.name)) {
    const row = el.closest('.repo-row');
    if (row) $('legend', row).textContent = `${+row.dataset.index + 1}. ${el.value.trim() || '新仓库'}`;
    if (row?.dataset.group === 'default') markDirty();
  }
  if (el.classList.contains('res-value')) $('.open-link',el.parentElement).innerHTML=external(el.value.trim(),'打开');
});
document.addEventListener('change',e=>{
  if (e.target.id === 'update-automatic') return saveUpdatePreference(e.target);
  if (e.target.id==='files' && e.target.files.length) {
    const files=[...e.target.files];
    e.target.value='';
    guarded(()=>upload(files));
  }
  // Filter selects on the capability view: role filters the list immediately; scope (period) and
  // project only edit the filter, the user presses 查询 to apply them.
  if (e.target.matches && e.target.matches('select[data-action="competence-role"]')) {
    competenceRole = e.target.value;
    if (page === 'competence') showCompetence();
  }
  if (e.target.matches && e.target.matches('select[data-action="competence-scope"]')) {
    competenceScope = e.target.value;
    if (page === 'competence') showCompetence();
  }
  if (e.target.matches && e.target.matches('select[data-action="competence-project"]')) {
    competenceProject = e.target.value;
    if (page === 'competence') showCompetence();
  }
});
const taskDrawer = $('#task-drawer');
if (taskDrawer) {
  taskDrawer.addEventListener('close', parkTaskForm);
  taskDrawer.addEventListener('cancel', e=>{
    e.preventDefault();
    closeTaskDrawer();
  });
}
// 「开发」抽屉：ESC / 点遮罩关闭；切换智能体只更新提示，不发请求。
const devDrawerEl = $('#dev-drawer');
if (devDrawerEl) {
  devDrawerEl.addEventListener('cancel', e => { e.preventDefault(); closeDevDrawer(); });
  devDrawerEl.addEventListener('click', e => {
    // A click on the <dialog> element itself (not a child) means the backdrop was hit.
    if (e.target === devDrawerEl) closeDevDrawer();
  });
  $('#dev-agent')?.addEventListener('change', renderDevDrawer);
}
modal.addEventListener('cancel',e=>{
  e.preventDefault();
  if (!busy) closeModal();
});
window.addEventListener('beforeunload',e=>{
  if (dirty || modalDirty || weekDirtyDays().length) {
    e.preventDefault();
    e.returnValue='';
  }
});
async function initialize() {
  try {
    state=await load();
    document.title = PRODUCT_NAME[state.app] || 'AI Work';
    // ?week=YYYY-MM-DD (any day of the wanted week) opens the tasks page on that week.
    const wanted = new URLSearchParams(location.search).get('week');
    if (wanted && /^\d{4}-\d{2}-\d{2}$/.test(wanted)) viewWeek = mondayOf(wanted);

    // #tasks/new opens a fresh local task directly (also handy as a bookmark).
    // #tasks/<key> and #profiles/<id> deep-link into a task / a sub project (also handy as bookmarks).
    const [raw, ...rest] = location.hash.replace(/^#\/?/, '').split('/');
    if (rest[0]) {
      try { rest[0] = decodeURIComponent(rest[0]); } catch { rest[0] = ''; }
    }
    // 旧深链兼容：#defaults / #skills 已并入设置中心，跳到对应子页。
    const legacy = {defaults:'workspace', skills:'skills'}[raw];
    const destination = legacy ? 'settings' : raw;
    const allowed = Object.hasOwn(pages,destination) && (destination !== 'overview' && destination !== 'delivery' && destination !== 'company' && destination !== 'competence' || isAdmin());
    const linked = rest[0] && rest[0] !== 'new' ? rest[0] : '';
    const key = legacy || (destination === 'sessions' ? linked : destination === 'profiles' ? linked : (!isAdmin() ? linked : ''));
    await navigate(allowed ? destination : 'home', key);
    // Deep-linked scope is applied after navigate(), which would otherwise reset it to 进行中.
    const wantedScope = new URLSearchParams(location.search).get('scope');
    if (page === 'tasks' && wantedScope !== null && ['open','done','removed',''].includes(wantedScope) && wantedScope !== scope) {
      scope = wantedScope || '';
      $('.filters').outerHTML = listControls();
      refreshList();
    }
    if (destination === 'tasks' && rest[0] === 'new' && page === 'tasks') await openTask('');
    if (destination === 'tasks' && rest[0] && rest[0] !== 'new' && page === 'tasks' && !isAdmin()) {
      const target = state.tasks.find(t => t.key === rest[0]);
      if (target) { await openTask(target.key); if (rest[1] === 'config') openTaskDrawer('config'); }
    }
    if (state.app_update?.enabled && state.app_update.automatic) void checkAppUpdate();
    if (state.runs.length) await updateRuns();
    // Opening an already configured workspace counts as a login too: refresh ZenTao in the background.
    autoSyncAfterLogin();
    // Usage of the signed-in accounts is refreshed in the background on startup, not on the
    // first visit to Settings → 账号. The server deduplicates; errors stay silent here.
    if (!isAdmin()) { try { void post('accounts-prime', {}); } catch { /* background */ } }
  } catch(error) {
    app.innerHTML=blank('暂时无法打开工作台',error.message,button('retry','重新读取','sync'),'dev');
  }
}
initialize();
