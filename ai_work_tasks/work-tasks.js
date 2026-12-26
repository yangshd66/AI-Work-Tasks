'use strict';

const byId = id => document.getElementById(id);
const hourFormat = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2});
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const labels = {wait: '未开始', doing: '进行中', done: '已完成', pause: '已暂停', cancel: '已取消', closed: '已关闭'};
const params = new URLSearchParams(location.search);
let state;
let token;
let statsWeek;
let busy = false;
let dirty = false;
let configTask;
let configOpener;
let cleanupExpected;
let developmentTask;
let developmentOpener;
let developmentThread;
let developmentReference;
let developmentEpoch = 0;
const resourcePresets = ['Figma', '需求文档', '接口文档', '项目地址'];
let versionRequest = 0;
let mappingRepos = [];
let selectedRepo = '';

// The daily page is also a standalone entry. Keep it usable if navigation data is unavailable.
async function loadSidebar() {
  const roles = {
    product: ['产品', 'M5 3h10l4 4v14H5ZM8 11h8m-8 4h5M14 3v5h5'],
    ui: ['UI', 'm4 16 12-12q1-1 2 0l2 2q1 1 0 2L8 20l-5 1ZM14 6l4 4'],
    dev: ['研发', 'm7 7-5 5 5 5m10-10 5 5-5 5m-3-14-4 18'],
    qa: ['测试', 'M8 5H5v16h14V5h-3M9 3h6v4H9zM8 14l3 3 5-6'],
    admin: ['管理员', 'M12 3a9 9 0 1 0 9 9h-9V3Zm3-1v6h6A6 6 0 0 0 15 2Z'],
  };
  try {
    const response = await fetch('/api/workspace?summary=1');
    if (!response.ok) return;
    const payload = await response.json();
    if (payload.binding && payload.binding.ready !== true) {
      location.replace('/workspace');
      return;
    }
    const {role, tasks, week} = payload;
    if (role === 'admin') {
      // 管理员没有工时视角，统一回管理总览，避免出现半残缺的每日工时页。
      location.replace('/workspace#overview');
      return;
    }
    // Same rule as the workspace sidebar (task-scope.js), so the two badges never disagree.
    byId('active-task-count').textContent = TaskScope.openCount(tasks, week) || '';
    if (!Object.hasOwn(roles, role)) return;
    const [title, symbol] = roles[role];
    byId('role-link').classList.add(role);
    byId('role-name').textContent = title;
    byId('role-link').querySelector('i path').setAttribute('d', symbol);
  } catch {
    // A missing sidebar summary must not prevent users from saving their drafts.
  }
}

function el(tag, content = '', className = '') {
  const element = document.createElement(tag);
  element.textContent = content;
  if (className) element.className = className;
  return element;
}

function button(label, action) {
  const element = el('button', label);
  element.type = 'button';
  element.addEventListener('click', action);
  return element;
}

function notify(text = '', warning = false, target = 'message') {
  const line = byId(target);
  line.textContent = text;
  line.dataset.tone = warning ? 'warning' : '';
  line.hidden = !text;
}

async function request(action, payload, day) {
  const suffix = action ? '/' + action : (day ? '?date=' + encodeURIComponent(day) : '');
  const options = action ? {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Notebook-Token': token},
    body: JSON.stringify(payload),
  } : {};
  const reply = await fetch('/api/work-tasks' + suffix, options);
  if (reply.status === 401) {
    location.href = '/workspace';
    await new Promise(() => {});
  }
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || '操作失败，请稍后重试。');
  if (data.token) token = data.token;
  return data;
}

function switchTab(tab) {
  for (const name of ['week', 'stats']) {
    const selected = tab === name;
    const element = byId(name + '-tab');
    element.setAttribute('aria-selected', String(selected));
    element.tabIndex = selected ? 0 : -1;
    byId(name + '-panel').hidden = !selected;
  }
}

function taskLink(task) {
  const link = el('a', task.name, 'task-name');
  link.href = task.url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  return link;
}

function dateLabel(value) {
  return !value || value.startsWith('0000-') ? '—' : value;
}

function dateAt(start, offset) {
  const date = new Date(start + 'T00:00:00Z');
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

function tasksInWeek() {
  return state.tasks.filter(task => task.active);
}

function searchablePicker(inputId, listId) {
  const input = byId(inputId);
  const list = byId(listId);
  let items = [];
  let selected = -1;

  function close() {
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    selected = -1;
  }

  function choose(value) {
    input.value = value;
    input.dispatchEvent(new Event('input', {bubbles: true}));
    close();
  }

  function render(query) {
    const words = query.toLowerCase().trim().split(/\s+/);
    const matches = items.filter(value => words.every(word => value.toLowerCase().includes(word))).slice(0, 40);
    close();
    list.replaceChildren(...matches.map((value, index) => {
      const row = el('li', value);
      row.id = listId + '-' + index;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', 'false');
      row.addEventListener('mousedown', event => event.preventDefault());
      row.addEventListener('click', () => choose(value));
      return row;
    }));
    if (matches.length) {
      list.hidden = false;
      input.setAttribute('aria-expanded', 'true');
    }
  }

  input.addEventListener('input', () => render(input.value));
  input.addEventListener('click', () => render(items.includes(input.value) ? '' : input.value));
  input.addEventListener('blur', close);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !list.hidden) {
      event.preventDefault();
      close();
    } else if (event.key === 'Enter' && !list.hidden && selected >= 0) {
      event.preventDefault();
      choose(list.children[selected].textContent);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (list.hidden) render(items.includes(input.value) ? '' : input.value);
      if (!list.children.length) return;
      event.preventDefault();
      if (selected >= 0) list.children[selected].setAttribute('aria-selected', 'false');
      const step = event.key === 'ArrowDown' ? 1 : -1;
      selected = selected < 0 && step < 0 ? list.children.length - 1
        : (selected + step + list.children.length) % list.children.length;
      const row = list.children[selected];
      row.setAttribute('aria-selected', 'true');
      input.setAttribute('aria-activedescendant', row.id);
      row.scrollIntoView({block: 'nearest'});
    }
  });
  return {
    setItems(values) {
      items = values;
      if (document.activeElement === input && !input.disabled && values.length) render(input.value);
      else close();
    },
    close,
  };
}

const repoPicker = searchablePicker('mapping-repo', 'known-repositories');
const branchPicker = searchablePicker('mapping-version', 'known-versions');

async function repositoryData(repo, localPath = '') {
  const params = new URLSearchParams();
  if (repo) params.set('repo', repo);
  if (localPath) params.set('local_path', localPath);
  const response = await fetch('/api/work-tasks/repos?' + params);
  if (response.status === 404) {
    throw new Error('当前服务未提供仓库选择接口，请重新启动每日任务后刷新页面。');
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '无法读取仓库和分支。');
  return data;
}

function setMappingHelp(text = '') {
  byId('mapping-help').textContent = text;
  byId('mapping-help').hidden = !text;
}

async function loadVersions(selected = '') {
  const requestId = ++versionRequest;
  const repo = byId('mapping-repo').value.trim();
  const localPath = byId('config-local-path').value.trim();
  const input = byId('mapping-version');
  const validRepo = mappingRepos.includes(repo);
  const canRead = validRepo || (!repo && localPath);
  input.value = selected;
  input.disabled = !validRepo;
  branchPicker.setItems([]);
  setMappingHelp(canRead ? '正在读取分支。' : '');
  if (!canRead) return;
  try {
    const data = await repositoryData(repo, localPath);
    if (requestId !== versionRequest) return;
    branchPicker.setItems(data.versions);
    setMappingHelp(data.current ? '当前检出 ' + data.current : '');
  } catch (error) {
    if (requestId === versionRequest) setMappingHelp(error.message);
  }
}

function configSnapshot(task) {
  return {mapping: task.mapping || null, local_path: task.local_path || '',
    routes: task.routes || [], resources: task.resources || []};
}

function configSection(title) {
  const section = el('section', '', 'config-section');
  section.append(el('h3', title));
  return section;
}

function resourceContent(value) {
  const fragment = document.createDocumentFragment();
  for (const line of value.split('\n')) {
    const candidate = line.trim();
    let url;
    if (/^https?:\/\/\S+$/i.test(candidate)) {
      try {
        url = new URL(candidate);
      } catch {
        // Keep manually entered content readable even if it is not a valid URL.
      }
    }
    if (url && !url.username && !url.password) {
      const link = el('a', candidate);
      link.href = url.href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      fragment.append(link);
    } else {
      fragment.append(el('span', line || ' '));
    }
  }
  return fragment;
}

function orderedResources(resources) {
  const custom = resources.slice();
  const presets = resourcePresets.map(label => {
    const index = custom.findIndex(item => item.label === label);
    const entry = index >= 0 ? custom.splice(index, 1)[0] : {label, value: ''};
    return {...entry, preset: true};
  });
  return [...presets, ...custom];
}

function viewConfiguration() {
  versionRequest++;
  repoPicker.close();
  branchPicker.close();
  const task = configTask;
  const config = configSnapshot(task);
  const routes = configSection('页面路由');
  if (config.routes.length) routes.append(routeList(config.routes, 'config-paths'));
  else routes.append(el('p', '未配置页面路由', 'empty'));

  const gitlab = configSection('GitLab');
  const local = configSection('本地项目目录');
  const path = el('p', config.local_path || (config.mapping ? '按关联仓库定位' : '未配置本地目录'),
    'config-local-path');
  local.append(path);
  if (config.mapping) {
    gitlab.append(el('p', config.mapping.repo),
      el('p', config.mapping.version || '本人记录 · 全部分支', 'config-caption'));
  } else if (!config.local_path) {
    gitlab.append(el('p', '未关联仓库', 'empty'));
  }
  if (config.mapping || config.local_path) {
    repositoryData(config.mapping?.repo, config.local_path).then(data => {
      if (!gitlab.isConnected) return;
      if (!config.local_path && data.checkout_path) path.textContent = data.checkout_path;
      if (data.project_url) {
        const link = el('a', '打开 GitLab 仓库 ↗');
        link.href = data.project_url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        gitlab.append(link);
      } else if (!config.mapping) {
        gitlab.append(el('p', '未关联仓库', 'empty'));
      }
    }).catch(() => {
      if (!config.mapping && gitlab.isConnected) gitlab.append(el('p', '未关联仓库', 'empty'));
    });
  }

  const references = configSection('资料链接与说明');
  const list = el('dl', '', 'config-stack');
  for (const resource of orderedResources(config.resources)) {
    const item = el('div');
    const content = el('dd');
    if (resource.value) content.append(resourceContent(resource.value));
    else content.append(el('span', '未配置', 'config-caption'));
    item.append(el('dt', resource.label), content);
    list.append(item);
  }
  references.append(list);
  byId('config-form').hidden = true;
  byId('config-view').replaceChildren(routes, gitlab, local, references);
  byId('config-view').hidden = false;
  byId('config-edit').hidden = !task.active;
  byId('config-save').hidden = true;
  byId('config-cancel').hidden = true;
  byId('cleanup-materials').hidden = false;
  byId('config-content').scrollTop = 0;
}

function openConfiguration(task, opener, edit = false) {
  configTask = task;
  configOpener = opener;
  byId('config-task').textContent = '#' + task.id + ' ' + task.name;
  byId('attachment-upload').hidden = !task.active;
  byId('cleanup-materials').open = false;
  byId('cleanup-scope').replaceChildren(new Option('仅此任务', 'task'));
  if (task.project) byId('cleanup-scope').append(new Option('同一禅道项目 · ' + task.project, 'project'));
  resetCleanupPlan();
  renderAttachments();
  notify('', false, 'config-feedback');
  viewConfiguration();
  byId('config-drawer').showModal();
  if (edit) editConfiguration();
}

function renderAttachments() {
  const files = configTask.attachments || [];
  byId('attachments-empty').hidden = Boolean(files.length);
  const list = byId('attachment-list');
  list.replaceChildren(...files.map(file => {
    const row = el('li');
    const info = el('div');
    const link = el('a', file.name);
    link.href = '/api/work-tasks/attachment?' + new URLSearchParams({
      date: state.date, task_id: configTask.id, id: file.id,
    });
    link.download = file.name;
    const size = file.size < 1024 ? file.size + ' B'
      : file.size < 1024 * 1024 ? hourFormat.format(file.size / 1024) + ' KB'
        : hourFormat.format(file.size / 1024 ** 2) + ' MB';
    info.append(link, el('small', size));
    const remove = button('移除', () => {
      if (!confirm('移除「' + file.name + '」？文件将移入本机清理备份。')) return;
      updateMaterials(async () => {
        const result = await request('attachment-remove', {date: state.date, task_id: configTask.id, id: file.id});
        acceptAttachments(result);
        notify(result.warning || '已移除附件。', Boolean(result.warning), 'config-feedback');
      });
    });
    remove.setAttribute('aria-label', '移除 ' + file.name);
    row.append(info, remove);
    return row;
  }));
}

function acceptAttachments(result) {
  configTask.attachments = result.attachments;
  renderAttachments();
  resetCleanupPlan();
}

function resetCleanupPlan() {
  byId('cleanup-plan').hidden = true;
  byId('cleanup-task-list').replaceChildren();
  cleanupExpected = undefined;
}

async function updateMaterials(action) {
  if (busy) return;
  setBusy(true);
  notify('正在处理…', false, 'config-feedback');
  try {
    await action();
  } catch (error) {
    notify(error.message, true, 'config-feedback');
  } finally {
    setBusy(false);
  }
}

function resourceEditor({label = '', value = ''}, preset = false) {
  const row = el('div', '', preset ? 'config-resource' : 'config-resource custom');
  row.dataset.preset = preset ? label : '';
  const content = el('textarea');
  Object.assign(content, {name: 'resource-value', rows: 2, maxLength: 3000, value,
    placeholder: preset && label === '接口文档' ? '粘贴飞书接口文档链接' : '输入链接或文字'});
  if (!preset) {
    const name = el('input');
    Object.assign(name, {name: 'resource-label', maxLength: 60, value: label, placeholder: '如 测试环境'});
    const remove = button('移除', () => {
      const next = row.nextElementSibling?.querySelector('input, textarea');
      row.remove();
      (next || byId('config-add-resource')).focus();
    });
    const actions = el('div', '', 'config-resource-actions');
    actions.append(field('资料名称', name), remove);
    row.append(actions);
  }
  row.append(field(preset ? label : '资料内容', content));
  return row;
}

async function editConfiguration() {
  const requestId = ++versionRequest;
  const config = configSnapshot(configTask);
  const repo = byId('mapping-repo');
  mappingRepos = [];
  repoPicker.setItems([]);
  branchPicker.setItems([]);
  selectedRepo = config.mapping?.repo || '';
  repo.value = selectedRepo;
  repo.disabled = true;
  byId('mapping-version').value = config.mapping?.version || '';
  byId('mapping-version').disabled = true;
  byId('routes-input').value = config.routes.join('\n');
  byId('config-local-path').value = config.local_path;
  setMappingHelp('正在读取本机仓库。');
  const rows = orderedResources(config.resources).map(item => resourceEditor(item, item.preset));
  byId('config-resources').replaceChildren(...rows);
  byId('config-view').hidden = true;
  byId('config-form').hidden = false;
  byId('config-edit').hidden = true;
  byId('config-save').hidden = false;
  byId('config-cancel').hidden = false;
  byId('cleanup-materials').hidden = true;
  resetCleanupPlan();
  byId('config-content').scrollTop = 0;
  notify('', false, 'config-feedback');
  byId('routes-input').focus({preventScroll: true});
  try {
    const data = await repositoryData();
    if (requestId !== versionRequest) return;
    mappingRepos = data.repos;
    repo.disabled = false;
    repoPicker.setItems(mappingRepos);
    await loadVersions(config.mapping?.version || '');
    if (!mappingRepos.length && !config.local_path) setMappingHelp(data.warnings.join('\n'));
  } catch (error) {
    if (requestId === versionRequest) setMappingHelp(error.message);
  }
}

function routeList(routes, className) {
  const list = el('ul', '', className);
  list.append(...routes.map(route => el('li', route)));
  return list;
}

function mappingCell(task) {
  const cell = el('td');
  const control = button(task.mapping?.repo || '＋', () => openConfiguration(task, control, true));
  control.className = task.mapping ? 'mapping-button' : 'mapping-add';
  control.setAttribute('aria-label', '编辑 #' + task.id + ' 的仓库和版本');
  if (task.mapping) control.append(el('small', task.mapping.version || '本人记录 · 全部分支'));
  cell.append(control);
  return cell;
}

function routeCell(task) {
  const cell = el('td', '', 'routes-cell');
  const routes = task.routes || [];
  const control = button(routes.length ? '编辑' : '＋', () => openConfiguration(task, control, true));
  control.setAttribute('aria-label', '编辑 #' + task.id + ' 的页面路由');
  if (routes.length) cell.append(routeList(routes, 'route-list'));
  // Sibling tasks that share every route cannot be told apart by route when a commit is assigned;
  // the draft then falls back to task names and folders, which is less exact. Say so once per task.
  const twins = (state.tasks || []).filter(other => other.id !== task.id && other.active &&
    routes.length && [...(other.routes || [])].sort().join('\n') === [...routes].sort().join('\n') &&
    (other.mapping?.repo || other.local_path) === (task.mapping?.repo || task.local_path));
  if (twins.length) {
    const note = el('p', '与 #' + twins.map(other => other.id).join('、#') + ' 的路由相同，提交按任务名和目录归属；如需更准确，请为各任务填写各自的页面路由。', 'hint route-twins');
    cell.append(note);
  }
  cell.append(control);
  return cell;
}

function updateDevelopment(result) {
  developmentThread = result.thread;
  developmentReference = result.reference_path;
  byId('development-reference').hidden = !developmentReference;
  byId('development-reference-path').textContent = developmentReference || '';
  byId('development-reference-path').hidden = true;
  const linked = Boolean(developmentThread);
  byId('development-bound').hidden = !linked;
  byId('development-unbound').hidden = linked;
  byId('development-continue').hidden = !linked;
  byId('development-unlink').hidden = !linked;
  byId('development-start').hidden = linked;
  byId('development-pending').hidden = !result.pending;
  byId('development-workspace').value = result.workspace || '';
  byId('development-thread-title').textContent = developmentThread?.title || '';
  byId('development-thread-workspace').textContent = developmentThread?.workspace || '';
  const candidates = result.candidates || [];
  const hint = candidates.length ? '选择一条已有聊天' : '暂无可绑定的项目聊天';
  byId('development-candidates').replaceChildren(
    new Option(hint, ''),
    ...candidates.map(chat => new Option(chat.title, chat.id)),
  );
}

function setDevelopmentBusy(value) {
  byId('development-drawer').querySelectorAll('button:not(#development-close), input, select')
    .forEach(item => { item.disabled = value; });
}

async function develop(action, options = {}, success = '') {
  const epoch = developmentEpoch;
  setDevelopmentBusy(true);
  notify('正在处理…', false, 'development-feedback');
  try {
    const value = await request('development', {
      date: state.date, task_id: developmentTask.id, action, ...options,
    });
    if (epoch !== developmentEpoch) return;
    updateDevelopment(value);
    if (action === 'link' || action === 'unlink') byId('development-thread').value = '';
    notify(value.warning || success, Boolean(value.warning), 'development-feedback');
  } catch (error) {
    if (epoch === developmentEpoch) notify(error.message, true, 'development-feedback');
  } finally {
    if (epoch === developmentEpoch) setDevelopmentBusy(false);
  }
}

function openDevelopment(task, opener) {
  developmentEpoch++;
  developmentTask = task;
  developmentOpener = opener;
  byId('development-task').textContent = '#' + task.id + ' ' + task.name;
  byId('development-thread').value = '';
  updateDevelopment({});
  byId('development-drawer').showModal();
  develop('inspect');
}

// ---- one-click finish ----
let finishTask;
let finishOpener;
let finishEpoch = 0;
let finishQueue = [];

function finishBusy(value) {
  byId('finish-dialog').querySelectorAll('button, input, select, textarea')
    .forEach(item => { item.disabled = value; });
}

function finishFeedback(text = '', warning = false) {
  const line = byId('finish-feedback');
  line.textContent = text;
  line.dataset.tone = warning ? 'warning' : '';
  line.hidden = !text;
}

function localMoment(value) {
  // 'YYYY-MM-DD HH:MM' -> 'YYYY-MM-DDTHH:MM' for datetime-local inputs.
  return (value || '').replace(' ', 'T').slice(0, 16);
}

function finishTotals() {
  const before = Number(byId('finish-consumed').textContent) || 0;
  const hours = Number(byId('finish-hours').value) || 0;
  byId('finish-total').textContent = hourFormat.format(before + hours);
}

function showFinishForm(data) {
  byId('finish-loading').hidden = true;
  byId('finish-form').hidden = false;
  byId('finish-task').textContent = '#' + data.task_id + ' ' + data.name;
  byId('finish-consumed').textContent = hourFormat.format(data.consumed);
  byId('finish-finished-at').value = localMoment(data.finished_at);
  byId('finish-hours').value = data.hours;
  const select = byId('finish-delivery');
  select.required = data.requires_review !== false;
  select.hidden = !select.required;
  select.labels[0].hidden = !select.required;
  select.replaceChildren();
  if (select.required) {
    if (data.delivery) {
      select.append(new Option(data.delivery.url + '  (标识 ' + data.delivery.id + ')', data.delivery.url));
    } else {
      select.append(new Option('未找到本人合并请求，请粘贴交付物链接', ''));
    }
    select.append(new Option('手动填写交付物链接…', '__manual__'));
  }
  byId('finish-work').value = '';
  document.querySelector('input[name="finish-ai"][value="80"]').checked = true;
  finishTotals();
  finishFeedback(data.warning || '', select.required && !data.delivery);
  finishBusy(false);
  byId('finish-hours').focus();
  byId('finish-hours').select();
}

async function openFinish(task, opener, queue = []) {
  finishTask = task;
  finishOpener = opener;
  finishQueue = queue;
  byId('finish-loading').hidden = false;
  byId('finish-form').hidden = true;
  finishFeedback();
  byId('finish-dialog').showModal();
  // Bump the epoch only after showModal(): the previous dialog's asynchronous
  // 'close' event must not invalidate the request we are about to start.
  finishBusy(true);
  finishEpoch++;
  const epoch = finishEpoch;
  try {
    const data = await request('finish-preview', {task_id: task.id, date: state.date});
    if (epoch !== finishEpoch) return;
    showFinishForm(data);
  } catch (error) {
    if (epoch !== finishEpoch) return;
    byId('finish-dialog').close();
    notify(error.message, true);
  }
}

function nextFinish() {
  // Skip tasks completed in the meantime; re-read status from the freshly rendered state.
  let task;
  while ((task = finishQueue.shift())) {
    const latest = tasksInWeek().find(item => item.id === task.id);
    if (latest && !['done', 'closed', 'cancel'].includes(latest.status)) {
      task = latest;
      break;
    }
    task = null;
  }
  if (!task) return;
  openFinish(task, finishOpener, finishQueue);
}

byId('finish-close').addEventListener('click', () => {
  if (!busy) byId('finish-dialog').close();
});
byId('finish-cancel').addEventListener('click', () => byId('finish-dialog').close());
byId('finish-dialog').addEventListener('close', () => {
  // Invalidate any in-flight preview request for the dialog that just closed.
  // The close event fires asynchronously, so bump the epoch only when the dialog
  // is actually still closed (a reopen for the next queued task keeps its own epoch).
  if (!byId('finish-dialog').open) finishEpoch++;
  finishOpener?.focus();
});
byId('finish-dialog').addEventListener('cancel', event => {
  if (busy) event.preventDefault();
});
byId('finish-hours').addEventListener('input', finishTotals);
byId('finish-delivery').addEventListener('change', event => {
  if (event.target.value === '__manual__') {
    const value = prompt('粘贴 GitLab 合并请求链接：');
    if (value) {
      event.target.selectedOptions[0].textContent = value;
      event.target.selectedOptions[0].value = value;
    } else {
      event.target.value = '';
    }
  }
});
byId('finish-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy || byId('finish-submit').disabled || !finishTask) return;
  finishFeedback();
  finishBusy(true);
  try {
    const result = await request('finish', {
      task_id: finishTask.id, date: state.date, confirmed: true,
      requires_review: byId('finish-delivery').required,
      hours: byId('finish-hours').value,
      finished_at: byId('finish-finished-at').value,
      review_url: byId('finish-delivery').value,
      ai: document.querySelector('input[name="finish-ai"]:checked')?.value || '80',
      work: byId('finish-work').value,
    });
    state = result;
    render();
    finishBusy(false);
    const warning = (result.warnings || []).join('\n');
    byId('finish-dialog').close();
    notify(warning || '已完成 #' + finishTask.id + '「' + (result.finished || finishTask.name) + '」，本次 '
      + hourFormat.format(result.hours) + ' 小时。', Boolean(warning));
    nextFinish();
  } catch (error) {
    finishBusy(false);
    finishFeedback(error.message, true);
  }
});
byId('finish-all').addEventListener('click', () => {
  const queue = tasksInWeek().filter(task => !['done', 'closed', 'cancel'].includes(task.status));
  if (!queue.length) return;
  if (queue.length === 1) {
    openFinish(queue[0], byId('finish-all'));
    return;
  }
  if (!confirm('将按顺序完成 ' + queue.length + ' 个任务，每个任务单独核对后提交。继续吗？')) return;
  openFinish(queue[0], byId('finish-all'), queue.slice(1));
});

function renderTasks() {
  const tasks = tasksInWeek();
  byId('task-count').textContent = tasks.length + ' 项任务';
  const blockers = byId('generation-blockers');
  const warnings = state.generation_blockers || [];
  blockers.textContent = warnings.join('\n');
  blockers.hidden = !tasks.length || !warnings.length;
  byId('tasks-empty').hidden = Boolean(tasks.length);
  byId('tasks-table').hidden = !tasks.length;
  byId('tasks-body').replaceChildren();
  for (const task of tasks) {
    const tr = el('tr');
    const id = el('td', '#' + task.id);
    const title = el('td');
    title.append(taskLink(task), el('small', [task.project, task.priority ? '优先级 ' + task.priority : ''].filter(Boolean).join(' · ')));
    const links = el('div', '', 'task-links');
    if (task.description || task.story) {
      const details = el('details', '', 'task-detail');
      details.append(el('summary', '任务简介'), el('p', [task.story, task.description].filter(Boolean).join(' · ')));
      links.append(details);
    }
    const config = button('配置信息', () => openConfiguration(task, config));
    config.className = 'task-config-trigger';
    config.dataset.configTask = task.id;
    config.setAttribute('aria-label', '#' + task.id + ' 配置信息');
    config.setAttribute('aria-haspopup', 'dialog');
    links.append(config);
    title.append(links);
    const people = el('td', task.creator || '—');
    people.append(el('small', task.assignee || task.assignee_account || '—'));
    const dates = el('td', dateLabel(task.start));
    dates.append(el('small', dateLabel(task.deadline)));
    const action = el('td');
    const actions = el('div', '', 'task-actions');
    const development = button('开发', () => openDevelopment(task, development));
    development.setAttribute('aria-label', '#' + task.id + ' 开发');
    development.setAttribute('aria-haspopup', 'dialog');
    actions.append(development);
    if (task.status !== 'done' && task.status !== 'closed' && task.status !== 'cancel') {
      const complete = button('完成', () => openFinish(task, complete));
      complete.className = 'finish-trigger';
      complete.setAttribute('aria-label', '#' + task.id + ' 完成');
      complete.setAttribute('aria-haspopup', 'dialog');
      actions.append(complete);
    }
    actions.append(button('移出', () => {
      if (confirm('将 #' + task.id + ' 移出本周清单？已记录工时仍可查询。')) {
        mutate('remove', {task_id: task.id}, '已移出本周清单。');
      }
    }));
    action.append(actions);
    const finish = el('td', dateLabel(task.finish_date));
    if (task.finish_date) finish.append(el('small', '周六 19:00'));
    const hours = ['estimate', 'consumed', 'remaining'].map(key => {
      const value = task[key];
      const amount = Number(value);
      const label = value == null || value === '' ? '—'
        : Number.isFinite(amount) ? hourFormat.format(amount) : value;
      return el('td', label, 'numeric');
    });
    tr.append(id, title, routeCell(task), mappingCell(task), people, dates, finish, ...hours,
      el('td', labels[task.status] || task.status || '—'), action);
    byId('tasks-body').append(tr);
  }
  const removed = state.tasks.filter(task => !task.active);
  const finishable = tasks.filter(task => !['done', 'closed', 'cancel'].includes(task.status));
  byId('finish-all').hidden = !finishable.length;
  byId('finish-all').disabled = busy || !finishable.length;
  byId('finish-all').textContent = finishable.length > 1 ? '全部完成 (' + finishable.length + ')' : '全部完成';
  byId('removed-tasks').hidden = !removed.length;
  byId('removed-task-list').replaceChildren(...removed.map(task => {
    const row = el('li');
    const info = el('div');
    info.append(taskLink(task));
    const config = button('配置信息', () => openConfiguration(task, config));
    config.dataset.configTask = task.id;
    row.append(info, config);
    return row;
  }));
}

function field(label, control) {
  const wrapper = el('label', label);
  wrapper.append(control);
  return wrapper;
}

function deliveryInfo(row) {
  const info = el('div', '', 'finish-delivery');
  if (!row.review_url) {
    info.textContent = row.external ? '无需合并请求' : '交付物待核对';
    return info;
  }
  const link = el('a', row.review_url + ' ↗');
  link.href = row.review_url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  info.append(el('small', '交付物标识 ' + row.review_id), link);
  return info;
}

function lockedRow(row) {
  const task = state.tasks.find(item => item.id === row.task_id);
  const finishing = row.mode === 'finish';
  const article = el('article', '', finishing ? 'draft-row finish-row' : 'draft-row');
  const status = row.status === 'written' ? '已写入' : '待核对写入结果';
  article.append(
    el('p', '#' + row.task_id + ' ' + (task?.name || '') + ' · ' + status, 'locked-title'),
    el('p', finishing ? row.finished_at + ' · 完成耗时 ' + hourFormat.format(row.hours) + ' 小时 · AI 辅助 ' + row.ai + '%'
      : hourFormat.format(row.hours) + ' 小时 · 预计剩余 ' + hourFormat.format(row.remaining) + ' 小时', 'basis'),
    el('p', row.work, 'locked-work'),
  );
  if (finishing) article.append(deliveryInfo(row));
  if (row.status === 'sending' && task) {
    const actions = el('div', '', 'actions recovery-actions');
    const link = el('a', '打开禅道任务核对 ↗');
    link.href = task.url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    actions.append(link, button('恢复为草稿', () => {
      if (confirm('已核对 #' + row.task_id + ' 的禅道' + (finishing ? '完成状态' : '日志') + '，并确认这条尚未写入？')) {
        mutate('recheck', {version: state.draft.version, row_id: row.id, confirmed_missing: true},
          '已核对该任务，请查看工时记录的最新状态。', 'draft-feedback');
      }
    }));
    article.append(actions);
  }
  return article;
}

function editableRow(row = {}) {
  const finishing = row.mode === 'finish';
  const article = el('article', '', finishing ? 'draft-row editable finish-row' : 'draft-row editable');
  article.dataset.mode = finishing ? 'finish' : 'log';
  if (finishing) article.dataset.reviewUrl = row.review_url;
  article.dataset.id = row.id || '';
  article.dataset.basis = row.basis || '';
  article.dataset.automatic = String(row.automatic_remaining ?? row.remaining == null);
  const inputs = el('div', '', 'row-fields');
  const taskSelect = el('select');
  taskSelect.name = 'task_id';
  taskSelect.required = true;
  taskSelect.add(new Option('选择任务', ''));
  const locked = new Set(state.locked_tasks || []);
  for (const task of tasksInWeek()) {
    const option = new Option('#' + task.id + ' ' + task.name, task.id);
    if (locked.has(task.id)) {
      option.disabled = true;
      option.textContent += '（更晚日期已写入工时，不能再补录）';
    }
    taskSelect.add(option);
  }
  taskSelect.value = row.task_id || '';
  const hours = el('input');
  Object.assign(hours, {name: 'hours', type: 'number', min: finishing ? '0' : '1', max: '24', step: '1', required: true, value: row.hours ?? ''});
  const remaining = el('input');
  Object.assign(remaining, {name: 'remaining', type: 'number', min: '0', max: '99999', step: '1', value: row.remaining ?? ''});
  remaining.addEventListener('input', () => { article.dataset.automatic = String(remaining.value === ''); });
  const remove = button('移除此项', () => {
    article.remove();
    edit();
  });
  if (finishing) {
    const task = state.tasks.find(item => item.id === row.task_id);
    const title = el('p', '标记完成 · #' + row.task_id + ' ' + (task?.name || ''), 'locked-title');
    const selectedTask = el('input');
    Object.assign(selectedTask, {name: 'task_id', type: 'hidden', value: row.task_id});
    const finished = el('input');
    Object.assign(finished, {name: 'finished_at', type: 'datetime-local', required: true, value: row.finished_at.replace(' ', 'T')});
    const ai = el('select');
    ai.name = 'ai';
    ai.append(new Option('70%', '70'), new Option('80%', '80'));
    ai.value = String(row.ai);
    const fields = el('div', '', 'finish-fields');
    fields.append(field('实际完成时间', finished), field('AI 辅助完成', ai), deliveryInfo(row));
    inputs.append(title, field('本次耗时（小时）', hours), remove);
    article.append(selectedTask, inputs, fields);
  } else {
    inputs.append(field('禅道任务', taskSelect), field('本次耗时（小时）', hours), field('预计剩余（小时）', remaining), remove);
    article.append(inputs);
  }
  const work = el('textarea');
  Object.assign(work, {name: 'work', rows: 2, maxLength: 600, required: !finishing, value: row.work || ''});
  article.append(field(finishing ? '完成备注' : '工作内容', work));
  if (row.basis) article.append(el('p', row.basis, 'basis'));
  return article;
}

function editableRows() {
  return Array.from(document.querySelectorAll('#draft-rows .editable'), article => ({
    id: article.dataset.id || undefined,
    basis: article.dataset.basis,
    task_id: article.querySelector('[name="task_id"]').value,
    hours: article.querySelector('[name="hours"]').value,
    mode: article.dataset.mode,
    remaining: article.dataset.automatic === 'true' ? '' : (article.querySelector('[name="remaining"]')?.value ?? ''),
    finished_at: article.querySelector('[name="finished_at"]')?.value,
    ai: article.querySelector('[name="ai"]')?.value,
    review_url: article.dataset.reviewUrl,
    work: article.querySelector('[name="work"]').value,
  }));
}

/* ---- 补充工时：让用户选择补多少，而不是直接补到上限 ----
   The picker offers 1 … min(ceiling − total, capacity). Above the ceiling the button is disabled;
   the 12h extension is only offered when the day is already at the 10h ceiling. */
function supplementLimits() {
  const room = state.supplement || {total: 0, ceiling: 10, extended: 12, capacity: 0};
  const total = Number(byId('total-hours').textContent) || room.total;
  const extended = byId('supplement-extend')?.checked;
  const ceiling = extended ? room.extended : room.ceiling;
  const max = Math.max(0, Math.min(ceiling - total, room.capacity));
  return {total, ceiling, max, capacity: room.capacity, atCeiling: total >= room.ceiling};
}

function openSupplement() {
  if (busy) return;
  const limits = supplementLimits();
  if (limits.max < 1) {
    notify(limits.capacity < 1 ? '当前没有可补充的任务工时。' : `已达每日 ${limits.ceiling} 小时上限，不可再补充。`, true, 'draft-feedback');
    return;
  }
  byId('supplement-extend').checked = false;
  byId('supplement-extend-row').hidden = !limits.atCeiling;
  byId('supplement-warning').hidden = true;
  byId('supplement-dialog').showModal();
  renderSupplementPicker(Math.min(2, limits.max));
}

function renderSupplementPicker(chosen) {
  const limits = supplementLimits();
  const input = byId('supplement-hours');
  input.max = String(limits.max);
  const value = Math.min(Math.max(1, Math.floor(Number(input.value) || chosen)), limits.max);
  input.value = String(value);
  // Chips: every reachable hour up to 6, then the ceiling itself, so both "a bit" and "to the max" are one click.
  const chips = new Set();
  for (let hour = 1; hour <= Math.min(limits.max, 6); hour++) chips.add(hour);
  if (limits.max > 6) chips.add(limits.max);
  byId('supplement-chips').replaceChildren(...[...chips].sort((a, b) => a - b).map(hour => {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.textContent = String(hour);
    chip.setAttribute('aria-pressed', String(hour === value));
    chip.addEventListener('click', () => { input.value = String(hour); renderSupplementPicker(hour); });
    return chip;
  }));
  byId('supplement-total').textContent = hourFormat.format(limits.total);
  byId('supplement-after').textContent = hourFormat.format(limits.total + value);
  byId('supplement-range').textContent = `可补充 1–${limits.max} 小时` +
    (limits.max < limits.ceiling - limits.total ? `（任务剩余工时只够 ${limits.capacity} 小时）` : '') +
    `，补充后合计 ${hourFormat.format(limits.total + value)} 小时。`;
}

byId('supplement-hours').addEventListener('input', () => renderSupplementPicker());
byId('supplement-extend').addEventListener('change', () => {
  const limits = supplementLimits();
  byId('supplement-warning').hidden = limits.max >= 1;
  byId('supplement-warning').textContent = limits.max < 1 ? '当前没有可补充的任务工时。' : '';
  renderSupplementPicker(Number(byId('supplement-hours').value));
});
byId('supplement-close').addEventListener('click', () => byId('supplement-dialog').close());
byId('supplement-cancel').addEventListener('click', () => byId('supplement-dialog').close());
byId('supplement-form').addEventListener('submit', event => {
  event.preventDefault();
  if (busy) return;
  const hours = Number(byId('supplement-hours').value);
  const limits = supplementLimits();
  if (!Number.isInteger(hours) || hours < 1 || hours > limits.max) {
    byId('supplement-warning').hidden = false;
    byId('supplement-warning').textContent = `请填写 1–${limits.max} 之间的整数小时。`;
    return;
  }
  const options = {version: state.draft.version, hours};
  if (byId('supplement-extend').checked) options.extend = true;
  if (dirty) options.rows = editableRows();
  byId('supplement-dialog').close();
  mutate('supplement', options, '', 'draft-feedback');
});
byId('supplement-dialog').addEventListener('cancel', event => { event.preventDefault(); byId('supplement-dialog').close(); });

function updateRemaining() {
  const estimates = new Map(state.tasks.map(task => [task.id, Number(task.remaining || 0)]));
  for (const article of document.querySelectorAll('#draft-rows .editable:not(.finish-row)')) {
    const key = article.querySelector('[name="task_id"]').value;
    const hours = article.querySelector('[name="hours"]').value;
    const remaining = article.querySelector('[name="remaining"]');
    const next = Math.ceil(Math.max(0, (estimates.get(key) || 0) - Number(hours)));
    remaining.placeholder = key ? '自动 ' + hourFormat.format(next) : '自动计算';
    if (article.dataset.automatic === 'true' && remaining !== document.activeElement) {
      remaining.value = key && hours ? String(next) : '';
    }
    if (key) estimates.set(key, remaining.value === '' ? next : Number(remaining.value));
  }
}

function updateDraftControls() {
  const rows = editableRows();
  const logged = state.logs.reduce((sum, log) => sum + log.hours, 0);
  const draftHours = rows.reduce((sum, row) => sum +
    (row.finished_at && !row.finished_at.startsWith(state.date) ? 0 : Number(row.hours || 0)), 0);
  const total = Math.round((logged + draftHours) * 100) / 100;
  const sending = state.draft.rows.filter(row => row.status === 'sending').length;
  const locked = state.draft.rows.filter(row => row.status !== 'draft');
  byId('logged-hours').textContent = hourFormat.format(logged);
  byId('draft-hours').textContent = hourFormat.format(draftHours);
  byId('total-hours').textContent = hourFormat.format(total);
  // 8h is the reference load. Supplementing picks an amount and may go up to the 10h ceiling
  // (12h only via the opt-in extension, offered once the day is at 10h).
  const room = state.supplement || {total, ceiling: 10, extended: 12, capacity: 0};
  const exhausted = total >= room.extended || (total >= room.ceiling && !room.capacity);
  byId('supplement-draft').disabled = busy || exhausted;
  byId('supplement-control').tabIndex = exhausted ? 0 : -1;
  byId('supplement-tooltip').hidden = !exhausted;
  byId('supplement-tooltip').textContent = total >= room.extended ? '已达每日 12 小时上限，无需补充。' : '没有可补充的任务工时。';
  const hint = byId('hours-hint');
  hint.textContent = total < 8 ? '距 8 小时还差 ' + hourFormat.format(8 - total) + ' 小时。可补充工时并核对工作内容。' :
    (total < 10 ? '已达到 8 小时。如仍有实际工作，可按需补充，每日最多 10 小时。' :
      total == 10 ? '已达每日 10 小时上限。确有需要可在补充面板中扩充到 12 小时。' :
        total <= 12 ? '合计已超过 10 小时，请核对是否有重复工时。' : '合计超过 12 小时，请核对是否有重复工时。');
  hint.dataset.tone = total > 12 || (total > 0 && total < 8) ? 'warning' : '';
  byId('draft-empty').hidden = Boolean(rows.length || locked.length);
  const blocked = new Set([...locked, ...rows].filter(row => row.mode === 'finish' || row.status === 'sending')
    .map(row => row.task_id));
  const writtenLater = new Set(state.locked_tasks || []);
  byId('add-row').disabled = busy || rows.length >= 30 || rows.some(row => !row.task_id) ||
    tasksInWeek().every(task => blocked.has(task.id) || writtenLater.has(task.id));
  byId('save-draft').disabled = busy || !dirty;
  byId('submit-draft').disabled = busy || dirty || !rows.length;
  byId('submit-draft').textContent = rows.some(row => row.mode === 'finish') ? '确认写入禅道并完成任务' : '确认写入禅道';
  byId('recheck').hidden = !sending;
  byId('recheck').disabled = busy || dirty;
  byId('draft-status').textContent = dirty ? '有未保存的更改' : sending ?
    sending + ' 条等待核对写入结果' : rows.length ? rows.length + ' 条待确认' : '';
}

function renderDraft() {
  const date = byId('work-date');
  date.min = state.start;
  date.max = state.end < state.today ? state.end : state.today;
  date.value = state.date;
  byId('logged-details').hidden = !state.logs.length;
  byId('logged-summary').textContent = '查看禅道已记录日志（' + state.logs.length + ' 条）';
  byId('logged-list').replaceChildren(...state.logs.map(log =>
    el('li', '#' + log.task_id + ' · ' + hourFormat.format(log.hours) + ' 小时 · ' + log.work)));
  const note = state.draft.note.split('\n')
    .filter(line => !/^距 8 小时参考值还差 [\d.]+ 小时，可补充实际联调、测试或排障工作。$/.test(line))
    .join('\n');
  byId('draft-note').textContent = note;
  byId('draft-note').hidden = !note;
  byId('draft-rows').replaceChildren(...state.draft.rows.map(row =>
    row.status === 'draft' ? editableRow(row) : lockedRow(row)));
  dirty = false;
  updateDraftControls();
}

function openDay(day) {
  load(day, 'week').then(ok => {
    if (ok) byId('draft-section').scrollIntoView({block: 'start'});
  });
}

function renderStats() {
  const select = byId('stats-week');
  if (!state.weeks.some(week => week.start === statsWeek)) statsWeek = state.start;
  select.replaceChildren(...state.weeks.map(week => new Option(week.start + ' 至 ' + week.end, week.start)));
  select.value = statsWeek;
  const week = state.weeks.find(item => item.start === select.value);
  const hours = value => value ? hourFormat.format(value) : '0';
  byId('week-hours').textContent = hours(week.hours);
  byId('week-logged').textContent = hours(week.logged_hours);
  byId('week-drafted').textContent = hours(week.draft_hours);
  byId('stats-body').replaceChildren(...weekdays.map((label, index) => {
    const day = dateAt(week.start, index);
    const summary = week.days[day];
    const tr = el('tr');
    const action = el('td', day > state.today ? '—' : '');
    if (day <= state.today) action.append(button('查看', () => openDay(day)));
    const total = summary ? (summary.hours || 0) + (summary.draft_hours || 0) : 0;
    tr.append(el('td', day + ' · ' + label),
      el('td', total ? hourFormat.format(total) + ' 小时' : '—'),
      el('td', summary?.hours ? hourFormat.format(summary.hours) : '—'),
      el('td', summary?.draft_hours ? hourFormat.format(summary.draft_hours) : '—'), action);
    return tr;
  }));
}

function render() {
  byId('week-range').textContent = state.start + ' 至 ' + state.end;
  const historical = state.today > state.end;
  byId('tasks-title').textContent = historical ? '历史周任务' : '当前周任务';
  byId('back-to-today').hidden = !historical;
  renderTasks();
  renderDraft();
  renderStats();
}

function edit() {
  dirty = true;
  updateRemaining();
  notify('', false, 'draft-feedback');
  updateDraftControls();
}

function setBusy(value) {
  busy = value;
  for (const id of ['import-form', 'draft-rows', 'tasks-body', 'removed-task-list']) {
    byId(id).querySelectorAll('button, input, textarea, select').forEach(element => { element.disabled = value; });
  }
  for (const id of ['refresh', 'work-date', 'reload-day', 'back-to-today', 'generate-draft']) {
    byId(id).disabled = value;
  }
  byId('finish-all').disabled = value || !state ||
    !tasksInWeek().some(task => !['done', 'closed', 'cancel'].includes(task.status));
  for (const id of ['attachment-choose', 'cleanup-scope', 'cleanup-preview', 'cleanup-confirm',
    'config-edit', 'config-cancel']) byId(id).disabled = value;
  byId('attachment-list').querySelectorAll('button').forEach(item => { item.disabled = value; });
  if (state) updateDraftControls();
}

async function load(day, tab) {
  if (busy) return false;
  if (dirty && !confirm('草稿有未保存的更改。重新读取会丢弃这些更改，继续吗？')) {
    byId('work-date').value = state.date;
    return false;
  }
  setBusy(true);
  try {
    state = await request(null, null, day);
    const url = new URL(location.href);
    if (state.date !== state.today) url.searchParams.set('date', state.date);
    else url.searchParams.delete('date');
    history.replaceState(null, '', url);
    render();
    switchTab(tab);
    notify();
    notify('', false, 'draft-feedback');
    return true;
  } catch (error) {
    notify(error.message, true);
    if (state) byId('work-date').value = state.date;
    return false;
  } finally {
    setBusy(false);
  }
}

async function mutate(action, options, success, target = 'message') {
  if (!state || busy) return false;
  if (dirty && action !== 'save' && action !== 'supplement') {
    notify('请先保存下面修改过的草稿。', true, target);
    return false;
  }
  setBusy(true);
  notify(action === 'submit' ? '正在写入并核对禅道日志…' : '正在处理…', false, target);
  try {
    state = await request(action, {...options, date: state.date});
    render();
    const warning = state.warnings.length > 0;
    let message = warning ? state.warnings.join('\n') : success;
    if (action === 'generate' || action === 'supplement') {
      const details = [...state.warnings];
      if (state.generated) details.push('已生成 ' + state.generated + ' 条草稿。');
      if (state.supplemented) details.push('已补充 ' + hourFormat.format(state.supplemented) + ' 小时待确认工时。');
      if (state.hours_gap > 0) {
        // The user picks how much to add, so a remaining gap is only a shortage when the requested
        // hours could not be placed in full (the tasks ran out of remaining hours).
        const requested = Number(options.hours) || 0;
        if (action === 'supplement' && !warning && requested > state.supplemented) {
          details.push('任务剩余工时只够补充 ' + hourFormat.format(state.supplemented) + ' 小时。');
        }
        details.push('距 8 小时还差 ' + hourFormat.format(state.hours_gap) + ' 小时。');
      } else if (action === 'supplement' && !state.supplemented) {
        const total = Number(byId('total-hours').textContent) || 0;
        details.push(total >= 12 ? '已达每日 12 小时上限，无需补充。'
          : total >= 10 ? '已达每日 10 小时上限；如确有需要，可在补充面板中扩充到 12 小时。'
            : '已达到 8 小时；没有可继续补充的任务工时。');
      }
      message = details.join('\n') || '没有新增草稿。';
    }
    notify(message, warning, target);
    return !warning || action === 'config';
  } catch (error) {
    notify(error.message, true, target);
    return false;
  } finally {
    setBusy(false);
  }
}

byId('week-tab').addEventListener('click', () => {
  if (state?.today > state?.end) load(null, 'week');
  else switchTab('week');
});
byId('stats-tab').addEventListener('click', () => switchTab('stats'));
document.querySelector('.tabs').addEventListener('keydown', event => {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const next = event.key === 'Home' ? 'week' : event.key === 'End' ? 'stats' :
    (event.target.id === 'week-tab' ? 'stats' : 'week');
  byId(next + '-tab').click();
  byId(next + '-tab').focus();
});
byId('stats-week').addEventListener('change', event => {
  statsWeek = event.target.value;
  renderStats();
});
byId('back-to-today').addEventListener('click', () => load(null, 'week'));
byId('refresh').addEventListener('click', () => mutate('refresh', {}, '已刷新禅道任务和工时。'));
byId('import-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (await mutate('import', {links: byId('links').value}, '任务已导入。')) byId('links').value = '';
});
byId('config-close').addEventListener('click', () => {
  if (!busy) byId('config-drawer').close();
});
byId('config-drawer').addEventListener('close', () => {
  versionRequest++;
  repoPicker.close();
  branchPicker.close();
  const trigger = configOpener?.isConnected ? configOpener
    : document.querySelector('[data-config-task="' + configTask.id + '"]');
  trigger?.focus();
});
byId('config-drawer').addEventListener('cancel', event => {
  if (busy) event.preventDefault();
  else if (!byId('config-form').hidden) {
    event.preventDefault();
    byId('config-cancel').click();
  }
});
byId('config-edit').addEventListener('click', editConfiguration);
byId('attachment-choose').addEventListener('click', () => byId('attachment-input').click());
byId('attachment-input').addEventListener('change', event => {
  const files = Array.from(event.target.files);
  event.target.value = '';
  if (!files.length) return;
  updateMaterials(async () => {
    const warnings = [];
    let uploaded = 0;
    for (const file of files) {
      notify('正在上传 ' + file.name + '…', false, 'config-feedback');
      try {
        const query = new URLSearchParams({date: state.date, task_id: configTask.id, name: file.name});
        const reply = await fetch('/api/work-tasks/attachment-upload?' + query, {
          method: 'POST', headers: {'Content-Type': 'application/octet-stream', 'X-Notebook-Token': token},
          body: file,
        });
        const result = await reply.json();
        if (!reply.ok) throw new Error(result.error || '上传失败，请重试。');
        acceptAttachments(result);
        uploaded++;
        if (result.warning) warnings.push(result.warning);
      } catch (error) {
        warnings.push(file.name + ' · ' + error.message);
      }
    }
    const message = [uploaded ? '已上传 ' + uploaded + ' 个文件。' : '', ...new Set(warnings)].filter(Boolean);
    notify(message.join('\n'), warnings.length > 0, 'config-feedback');
  });
});
byId('cleanup-scope').addEventListener('change', resetCleanupPlan);
byId('cleanup-preview').addEventListener('click', () => updateMaterials(async () => {
  resetCleanupPlan();
  const result = await request('cleanup-preview', {
    date: state.date, task_id: configTask.id, scope: byId('cleanup-scope').value,
  });
  byId('cleanup-task-list').replaceChildren(...result.tasks.map(task => {
    const row = el('li');
    const info = el('div', '#' + task.id + ' ' + task.name);
    info.append(el('small', task.files.length ? '附件：' + task.files.join('、') :
      task.configured ? '有开发配置，无附件' : '无开发配置和附件'));
    row.append(info);
    return row;
  }));
  cleanupExpected = result.expected;
  byId('cleanup-plan').hidden = false;
  byId('cleanup-confirm').hidden = !result.tasks.some(task => task.configured);
  notify('', false, 'config-feedback');
}));
byId('cleanup-confirm').addEventListener('click', () => updateMaterials(async () => {
  if (!cleanupExpected) return;
  const taskId = configTask.id;
  const expected = cleanupExpected;
  resetCleanupPlan();
  const next = await request('cleanup', {
    date: state.date, task_id: taskId, scope: byId('cleanup-scope').value, expected,
  });
  state.tasks = next.tasks;
  state.generation_blockers = next.generation_blockers;
  configTask = state.tasks.find(task => task.id === taskId);
  renderTasks();
  renderAttachments();
  byId('cleanup-materials').open = false;
  viewConfiguration();
  notify('开发配置和附件已清理，任务文字和工时记录已保留。', false, 'config-feedback');
  byId('cleanup-materials').querySelector('summary').focus();
}));
byId('config-cancel').addEventListener('click', () => {
  if (busy) return;
  notify('', false, 'config-feedback');
  viewConfiguration();
  byId('config-edit').focus();
});
byId('config-add-resource').addEventListener('click', () => {
  const row = resourceEditor({});
  byId('config-resources').append(row);
  row.querySelector('input').focus();
});
byId('mapping-repo').addEventListener('input', event => {
  const repo = event.target.value.trim();
  if (repo === selectedRepo) return;
  selectedRepo = repo;
  notify('', false, 'config-feedback');
  loadVersions();
});
byId('config-local-path').addEventListener('change', () => {
  if (!byId('mapping-repo').disabled) loadVersions(byId('mapping-version').value);
});
byId('config-choose-directory').addEventListener('click', async event => {
  const control = event.currentTarget;
  const task = configTask;
  const form = byId('config-form');
  const input = byId('config-local-path');
  const start = input.value.trim();
  control.disabled = true;
  byId('config-save').disabled = true;
  notify('请在系统窗口选择本地项目目录。', false, 'config-feedback');
  try {
    const chosen = await request('choose-directory', {start});
    if (!byId('config-drawer').open || form.hidden || configTask !== task) return;
    notify('', false, 'config-feedback');
    if (chosen.path) {
      input.value = chosen.path;
      input.dispatchEvent(new Event('change'));
    }
  } catch (error) {
    if (byId('config-drawer').open && !form.hidden && configTask === task) {
      notify(error.message, true, 'config-feedback');
    }
  } finally {
    control.disabled = false;
    byId('config-save').disabled = false;
  }
});
byId('config-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  const previous = configSnapshot(configTask);
  const repo = byId('mapping-repo').value.trim();
  if (repo && repo !== previous.mapping?.repo && !mappingRepos.includes(repo)) {
    notify('请从下拉列表选择仓库或子模块。', true, 'config-feedback');
    byId('mapping-repo').focus();
    return;
  }
  const resources = Array.from(byId('config-resources').children, row => ({
    label: row.dataset.preset || row.querySelector('[name="resource-label"]').value,
    value: row.querySelector('[name="resource-value"]').value,
  }));
  const saved = await mutate('config', {
    task_id: configTask.id, repo, code_version: byId('mapping-version').value.trim(),
    local_path: byId('config-local-path').value.trim(),
    routes: byId('routes-input').value, resources, expected: previous,
  }, '任务配置已保存。', 'config-feedback');
  if (saved) {
    configTask = state.tasks.find(task => task.id === configTask.id);
    viewConfiguration();
    byId('config-edit').focus();
  }
});
byId('development-close').addEventListener('click', () => byId('development-drawer').close());
byId('development-drawer').addEventListener('close', () => {
  developmentEpoch++;
  developmentOpener?.focus();
});
byId('development-choose').addEventListener('click', async () => {
  const epoch = developmentEpoch;
  const start = byId('development-workspace').value.trim();
  setDevelopmentBusy(true);
  notify('请在系统窗口选择 Codex 的项目目录。', false, 'development-feedback');
  try {
    const chosen = await request('choose-directory', {start});
    if (epoch !== developmentEpoch) return;
    if (chosen.path) await develop('inspect', {workspace: chosen.path});
    else notify('', false, 'development-feedback');
  } catch (error) {
    if (epoch === developmentEpoch) notify(error.message, true, 'development-feedback');
  } finally {
    if (epoch === developmentEpoch) setDevelopmentBusy(false);
  }
});
byId('development-refresh').addEventListener('click', () => develop('inspect', {
  workspace: byId('development-workspace').value.trim(),
}));
byId('development-start').addEventListener('click', () => develop('start', {
  workspace: byId('development-workspace').value.trim(),
}, '已打开 Codex。'));
byId('development-link').addEventListener('click', () => {
  const thread = byId('development-thread').value.trim() || byId('development-candidates').value;
  if (!thread) {
    notify('请选择已有聊天，或粘贴 Codex 聊天链接。', true, 'development-feedback');
    return;
  }
  develop('link', {thread}, '聊天已绑定。');
});
byId('development-continue').addEventListener('click', () =>
  develop('continue', {}, '已打开原开发聊天。'));
byId('development-reference').addEventListener('click', async () => {
  if (!developmentReference) return;
  try {
    await navigator.clipboard.writeText('请先读取这个任务的最新配置和附件索引：' + developmentReference);
    notify('已复制，请粘贴到绑定的 Codex 聊天。', false, 'development-feedback');
  } catch {
    byId('development-reference-path').hidden = false;
    notify('可手动复制下方资料路径。', false, 'development-feedback');
  }
});
byId('development-unlink').addEventListener('click', () => {
  if (developmentThread) develop('unlink', {expected: developmentThread.id}, '已解除绑定。');
});
byId('generate-draft').addEventListener('click', () => mutate('generate', {version: state.draft.version},
  '', 'draft-feedback'));
byId('supplement-draft').addEventListener('click', openSupplement);
byId('work-date').addEventListener('change', event => {
  if (event.target.value && event.target.checkValidity()) load(event.target.value, 'week');
  else event.target.value = state.date;
});
byId('reload-day').addEventListener('click', () => load(state.date, 'week'));
byId('draft-rows').addEventListener('input', edit);
byId('add-row').addEventListener('click', () => {
  const tasks = tasksInWeek();
  const row = editableRow(tasks.length === 1 ? {task_id: tasks[0].id} : {});
  byId('draft-rows').append(row);
  row.querySelector('select').focus();
  edit();
});
byId('draft-form').addEventListener('submit', event => {
  event.preventDefault();
  mutate('save', {rows: editableRows(), note: state.draft.note, version: state.draft.version},
    '草稿已保存。核对后可确认写入禅道。', 'draft-feedback');
});
byId('submit-draft').addEventListener('click', () => mutate('submit',
  {version: state.draft.version, confirmed: true}, '已在禅道日志中核验写入。', 'draft-feedback'));
byId('recheck').addEventListener('click', () => mutate('recheck', {version: state.draft.version},
  '已核对禅道日志。', 'draft-feedback'));
window.addEventListener('beforeunload', event => {
  if (dirty) {
    event.preventDefault();
    event.returnValue = '';
  }
});

loadSidebar();
// Deep links from the workspace task page: ?finish=<id> opens the finish dialog, ?develop=<id> the
// Codex drawer. ?from=workspace returns to the task page when the dialog closes.
const deepLink = {finish: params.get('finish'), develop: params.get('develop'), from: params.get('from')};
function backToWorkspace() {
  if (deepLink.from !== 'workspace') return;
  deepLink.from = '';
  location.href = '/workspace#tasks';
}
load(params.get('date'), params.get('tab') === 'stats' ? 'stats' : 'week').then(loaded => {
  if (!loaded || params.get('generate') !== '1') return;
  const url = new URL(location.href);
  url.searchParams.delete('generate');
  history.replaceState(null, '', url);
  byId('draft-section').scrollIntoView({block: 'start'});
  return mutate('generate', {version: state.draft.version}, '', 'draft-feedback');
}).then(() => {
  if (!state) return;
  const target = deepLink.finish || deepLink.develop;
  const task = tasksInWeek().find(item => item.id === target);
  if (!task) return;
  const url = new URL(location.href);
  url.searchParams.delete('finish');
  url.searchParams.delete('develop');
  history.replaceState(null, '', url);
  if (deepLink.finish) openFinish(task, byId('finish-all'));
  else if (deepLink.develop) {
    byId('development-drawer').addEventListener('close', backToWorkspace, {once: true});
    openDevelopment(task, byId('finish-all'));
  }
});
byId('finish-dialog').addEventListener('close', () => {
  if (deepLink.from === 'workspace' && !finishQueue.length) backToWorkspace();
});
