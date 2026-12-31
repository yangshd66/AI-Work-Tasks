'use strict';

let openedProject = '', openedScope = '';
const personalScopes = {active:'进行中', paused:'暂停', history:'历史', pending:'待确认'};
const personalProjects = () => currentRole()==='dev' && state.tasks.some(t=>t.personal_scope);
const scopedRows = (rows, scope) => scope ? rows.filter(t=>t.personal_scope===scope) : rows;
/* 设置中心「本机工作区」里尚未保存的本机级改动（代码目录、AI 工具优先级），保存时一并提交。 */
let pending = {};
const projectById = id => state.profiles.find(p => p.id === id);
const projectLabel = p => [p.project, p.release].filter(Boolean).join(' · ');
/* Tasks of one project. ``withSubs`` (a main project's detail page) adds the tasks of every sub
   project, de-duplicated by key — the same set the project list counts, so the two never disagree. */
const projectTasks = (p, withSubs=false) => {
  if (!p) return [];
  const ids = withSubs && !p.parent_id ? [p.id, ...subProjects(p.id).map(s => s.id)] : [p.id];
  const seen = new Set();
  return state.tasks.filter(t => {
    if (t.archived || !ids.includes(t.profile_id) || seen.has(t.key)) return false;
    seen.add(t.key);
    return true;
  });
};
const projectPeriod = p => [p.start || '未定', p.end || '未定'].join(' 至 ');
const taskWeek = t => t.task_week || t.week || t.updated?.slice(0,10) || '';
const choiceMap = (list, label) => Object.fromEntries(list.map(item=>[item.id,label(item)]));
function inherited(p={}) {
  // Sub projects fall back to their main project before personal defaults; tool falls back to the preferred one.
  const chain=[projectById(p.parent_id) || {}, p];
  const out = {tool:defaultTool(), ...state.defaults};
  for (const item of chain) for (const [key,value] of Object.entries(item)) if (value) out[key]=value;
  if (!out.tool) out.tool=defaultTool();
  return out;
}
const SIDE_NAMES = {frontend: '前端', backend: '后端'};
/* Company-wide stacks: every frontend is Vue + Element Plus (+ Three.js where 3D is needed) and every
   backend is Java or Python. Projects rarely change these, so they are the built-in defaults and the
   fields stay editable only for exceptions. */
const STACKS = {
  frontend: ['Vue 3 · Element Plus · Three.js', 'Vue 3 · Element Plus', 'Vue 2 · Element UI', 'React · Ant Design'],
  backend: ['Java 17 · Spring Boot', 'Java 8 · Spring Cloud', 'Python · FastAPI', 'Python · Django']
};
const stackOptions = (side, id = side) => `<datalist id="${id}-stacks">${STACKS[side].map(s => `<option>${s}</option>`).join('')}</datalist>`;
/* 涉及端 follow the main project: a sub project (禅道项目 / 执行) never decides them itself, so when
   it carries none (or the product changed since) the parent's sides apply — same rule as the server's
   ``sides_of``. Keeps the task form's「涉及端」picker in step with the product configuration. */
const sidesOf = p => p?.sides?.length ? p.sides : (p?.parent_id ? sidesOf(projectById(p.parent_id)) : ['frontend']);
const backendOf = p => p.backend || {};
const reposOf = p => backendOf(p).repos || [];
/* Usable backend repositories of a project, in the order the task's repo_index refers to.
   Mirrors ``backend_repos`` on the server: a sub project lists the main project's repositories first,
   each with the branch the sub project chose, then the repositories it registered itself. */
function effectiveRepos(p) {
  const usable = list => list.filter(r => r && (r.local_path || r.gitlab));
  if (!p?.parent_id) return usable(reposOf(p));
  const parentRows = usable(reposOf(projectById(p.parent_id) || {}));
  const own = reposOf(p);
  const rows = parentRows.map((base, i) => ({...base, branch: own[i]?.branch || base.branch || ''}));
  return [...rows, ...usable(own.slice(parentRows.length))];
}
/* Per-repository keys registered on a main project or in the personal defaults (branches live on sub projects / tasks). */
const REPO_KEYS = ['name', 'local_path', 'gitlab'];
/* Frontend side: the original flat profile fields, minus the branch (sub projects and tasks carry it). */
function frontendFields(values, base, {release = true} = {}) {
  const fallback = (k, text) => base[k] || text;
  // Git checkout and GitLab link sit on one row: they describe the same repository.
  return `${input('stack', '主要技术栈', values.stack, fallback('stack', STACKS.frontend[0]), 'list="frontend-stacks" maxlength="200"')}${stackOptions('frontend')}
    <div class="grid repo-pair">${folderField('local_path', '本地代码目录', values.local_path, fallback('local_path', '选择 Git 仓库或项目子目录'))}
      ${input('gitlab', 'GitLab 项目链接', values.gitlab, base.gitlab || 'https://…', 'maxlength="1500"')}</div>
    ${release ? input('release', '项目版本', values.release, base.release || '可选', 'maxlength="100"') : ''}
    ${area('rules', '前端开发约定', values.rules, base.rules || '目录结构、检查命令和代码规范', 2, 6000)}`;
}
/* Backend side: one stack/rules plus a list of repositories (ACX ships several micro-services). */
function backendFields(backend, base, {id = 'backend', placeholder = ''} = {}) {
  const repos = reposOf({backend});
  return `${input(`${id}_stack`, '后端技术栈', backend.stack || '', base.stack || STACKS.backend[0], `list="${id}-stacks" maxlength="200"`)}${stackOptions('backend', id)}
    ${area(`${id}_rules`, '后端开发约定', backend.rules || '', base.rules || '模块划分、接口规范和检查命令', 2, 6000)}
    <div class="between repo-list-head"><h4>后端仓库 <small>${repos.length} 个</small></h4>${button(`${id}-repo-add`, '添加仓库', 'plus', 'text', `data-target="${id}"`)}</div>
    <div id="${id}-repos" class="stack small-gap">${repos.map((r, i) => repoRow(r, i, id)).join('') || `<p class="hint">${placeholder || '还没有登记后端仓库。添加后，任务里可以按仓库选择要改的服务。'}</p>`}</div>`;
}
function repoRow(r = {}, i = 0, id = 'backend', {numbered = true} = {}) {
  const prefix = `${id === 'backend' ? 'repos' : `${id}_repos`}.${i}`;
  // Git checkout and GitLab link share one row so a repository card stays compact.
  // ``numbered`` is off for a sub project's own repositories: their index continues after the main
  // project's rows, so "3." would read as a count that means nothing here.
  const legend = numbered ? `${i + 1}. ${h(r.name || '新仓库')}` : h(r.name || '新仓库');
  const hint = id === 'sub'
    ? '仅本子项目才有的微服务登记在这里，会与主项目的仓库一起出现在任务的后端仓库下拉里。'
    : '技术栈、目录和 GitLab 登记在这里；分支在子项目和任务里选择。';
  return `<fieldset class="repo-row" data-index="${i}" data-group="${h(id)}"><legend>${legend}</legend>
    ${input(`${prefix}.name`, '仓库名称', r.name || '', '如 acx-auth', 'maxlength="100"')}
    <div class="grid repo-pair">${folderField(`${prefix}.local_path`, '本地代码目录', r.local_path || '', '选择 Git 仓库')}
      ${input(`${prefix}.gitlab`, 'GitLab 项目链接', r.gitlab || '', 'https://…', 'maxlength="1500"')}</div>
    <div class="between"><small class="hint">${hint}</small>
      <span class="actions">${mini(`${id}-repo-remove`, '移除仓库', 'trash', data(i))}</span></div></fieldset>`;
}
/* ---- repository blocks: the project binds repositories, one block each ----
   A block shows the repository name (sacp-ui); hover reveals the local folder and the GitLab link.
   Each block carries a one-line note that replaces the old per-side 开发约定. Front and back end
   may both have several blocks, so "which side" is a property of the block, not of the project. */
let gitlabProjects = null;   // cached list of GitLab repositories for the pickers
function blockTip(b) {
  return [`本地：${b.local_path || '未配置'}`, `GitLab：${b.url || '未配置'}`, b.branch ? '分支：' + b.branch : ''].filter(Boolean).join('|');
}
function repositoryBlocks(p, side, {editable = true} = {}) {
  const blocks = (p.repositories || []).filter(r => r.side === side);
  const add = editable ? `<button type="button" class="repo-block add" data-action="repo-block-add" data-side="${side}">
      ${icon('plus')}<span>添加${SIDE_NAMES[side]}仓库</span></button>` : '';
  // Edit and remove are two small icon buttons inside the tile; clicking the name also opens the editor.
  // A block without a local checkout carries a red dot so the gap is visible on the card.
  return blocks.map(b => `<div class="repo-block${b.local_path ? '' : ' incomplete'}" data-id="${h(b.id)}" data-side="${side}" data-tip="${h(blockTip(b))}">
      <button type="button" class="repo-block-main" data-action="repo-block-edit" data-id="${h(b.id)}" data-side="${side}">
        <strong>${h(b.name || '仓库')}</strong>${b.note ? `<small>${h(b.note)}</small>` : ''}${b.local_path ? '' : '<i class="dot" aria-label="未配置本地目录"></i>'}</button>
      <span class="repo-block-tools">
        ${mini('repo-block-edit', '编辑', 'edit', `data-id="${h(b.id)}" data-side="${side}"`)}
        ${mini('repo-block-remove', '移除', 'trash', `data-id="${h(b.id)}" data-side="${side}"`)}</span>
    </div>`).join('') + add;
}
function blockTitle(b) {
  return [b.local_path || '未关联本地目录', b.url || '未关联 GitLab', b.branch ? '分支 ' + b.branch : ''].filter(Boolean).join(' · ');
}
function blockPickItems(side, current) {
  const projects = gitlabProjects?.projects || [];
  const usable = projects.filter(p => p.local_path || p.path);
  return [['', '选择 GitLab 仓库…'], ...usable.map(p => {
    const value = JSON.stringify({path: p.path, url: p.url, local_path: p.local_path, name: p.name});
    return [value, `${p.name} · ${p.path}${p.local_path ? ' ✓ 本机' : ''}`];
  })];
}
function blockEditor(b = {}, side = 'frontend') {
  const current = gitlabProjects?.projects?.find(p => p.path === b.path);
  const pickValue = current ? JSON.stringify({path: current.path, url: current.url, local_path: current.local_path, name: current.name}) : '';
  return `<div class="repo-editor stack small-gap" data-side="${side}">
    <div class="grid">
      ${searchSelect('block_pick', 'GitLab 仓库', blockPickItems(side, b), pickValue, '选择或搜索 GitLab 仓库…', 'data-action="repo-block-pick"')}
      <label>仓库名称<input name="block_name" value="${h(b.name || '')}" placeholder="如 sacp-ui" maxlength="100"></label>
    </div>
    <div class="grid">
      <label>本地目录${folderField('block_local_path', '', b.local_path || '', '选择 Git 仓库或项目子目录')}</label>
      <label>GitLab 链接<input name="block_url" value="${h(b.url || '')}" placeholder="https://…" maxlength="1500"></label>
    </div>
    <div class="repo-editor-foot">
      <label>备注<input name="block_note" value="${h(b.note || '')}" placeholder="这个仓库负责什么" maxlength="6000"></label>
      <span class="actions">${button('repo-block-cancel', '取消', '', 'quiet small')}${button('repo-block-save', '保存', 'check', 'primary small')}</span>
    </div>
  </div>`;
}
function backendSummary(backend, base) {
  const repos = reposOf({backend});
  const fact = (label, value) => `<div class="cfg-fact"><span>${label}</span><b>${h(value || '未填写')}</b></div>`;
  const brief = text => text ? text.replace(/\s+/g, ' ').slice(0, 72) + (text.length > 72 ? '…' : '') : '';
  return `<div class="cfg-facts">${fact('技术栈', backend.stack || base.stack)}
    ${fact('开发约定', brief(backend.rules))}</div>
    <div class="repo-cards">${repos.map(r => `<div class="repo-card">
      <strong>${h(r.name || '未命名仓库')}</strong>${r.gitlab && /^https?:\/\//i.test(r.gitlab) ? external(r.gitlab, 'GitLab') : ''}
      <span class="path">${h(r.local_path || '未选择目录')}</span></div>`).join('')}
      <button type="button" class="repo-add" data-action="backend-repo-add" data-target="backend">${icon('plus')}添加仓库</button></div>`;
}
/* Rebuild a side's summary from the current form values after the user folds the edit area. */
function refreshSideSummary(side) {
  const form = $('#dialog-body');
  const view = form?.querySelector(`[data-side="${side}"] .side-view`);
  if (!view) return;
  const value = name => (form.elements[name]?.value || '').trim();
  if (side === 'frontend') {
    view.innerHTML = frontendSummary({stack: value('stack'), local_path: value('local_path'),
      gitlab: value('gitlab'), rules: value('rules')}, {});
    return;
  }
  const repos = [...form.querySelectorAll('.repo-row[data-group="backend"]')].map(row => {
    const i = row.dataset.index;
    return {name: value(`repos.${i}.name`), local_path: value(`repos.${i}.local_path`), gitlab: value(`repos.${i}.gitlab`)};
  });
  view.innerHTML = backendSummary({stack: value('backend_stack'), rules: value('backend_rules'), repos}, {});
}
/* Project dialog (a wide drawer). 涉及端 comes first because it decides which repository blocks are
   shown; 通用配置 follows; each side then lists its repository blocks — no conventions form, the
   note on each block replaces it. The blocks are the whole point of the dialog, so they stay visible
   instead of hiding behind an 「编辑」 button. */
function projectConfiguration(p, base) {
  const sides = sidesOf(p);
  // 通用配置 first (tool / model / IDE), then 涉及端 and the repository blocks it unlocks.
  return `<section class="cfg-section"><h4>通用配置</h4>
    <div class="grid">${select('tool', '本地 AI 工具', toolChoices(base.tool || defaultTool()), p.tool || '')}
      ${input('model', '模型', p.model, base.model || '使用工具默认模型', 'maxlength="100"')}
      ${input('ide', '开发软件', p.ide, base.ide || 'WebStorm、IDEA…', 'maxlength="100"')}
      ${input('release', '项目版本', p.release, base.release || '可选', 'maxlength="100"')}</div></section>
    <div class="field"><span class="label">涉及端</span>
      <div class="checks side-checks">${Object.entries(SIDE_NAMES).map(([id, name]) =>
        `<label class="tick"><input type="checkbox" name="sides" value="${id}" ${sides.includes(id) ? 'checked' : ''}>${name}</label>`).join('')}
      <small class="hint">勾选哪一端，就为哪一端绑定代码仓库；任务里按端选用。</small></div></div>
    <div data-side="frontend" ${sides.includes('frontend') ? '' : 'hidden'}>
      <div class="side-head"><h4>前端仓库</h4><small class="hint">项目绑定的前端代码仓库，可多个</small></div>
      <div class="repo-blocks" data-blocks="frontend">${repositoryBlocks(p, 'frontend')}</div>
      <div class="repo-editor-slot" data-editor="frontend"></div></div>
    <div data-side="backend" ${sides.includes('backend') ? '' : 'hidden'}>
      <div class="side-head"><h4>后端仓库</h4><small class="hint">后端微服务，可多个</small></div>
      <div class="repo-blocks" data-blocks="backend">${repositoryBlocks(p, 'backend')}</div>
      <div class="repo-editor-slot" data-editor="backend"></div></div>
    <div class="side-edit-foot">${button('gitlab-refresh', '重新读取 GitLab 仓库', 'sync', 'quiet')}${gitlabProjects?.account ? `<small class="hint">GitLab · ${h(gitlabProjects.account)}</small>` : ''}</div>`;
}
/* The dialog keeps the repository blocks in a hidden field so the normal form post carries them. */
function projectConfigurationBody(form) {
  const body = formData(form);
  if (!form.querySelector('[name=sides]')) return body;
  const sides = [...form.querySelectorAll('[name=sides]:checked')].map(el => el.value);
  delete body.sides;
  delete body.block_pick; delete body.block_name; delete body.block_local_path;
  delete body.block_url; delete body.block_note;
  body.repositories = readBlocks(form);
  body.sides = sides;
  return body;
}
/* Repository blocks live in the DOM (``.repo-block[data-id]``) while the dialog is open; the hidden
   ``repositories`` input is only a fallback for a submit that bypasses the block editor. */
function readBlocks(form) {
  const raw = form.elements.repositories?.value;
  try { return JSON.parse(raw || '[]'); } catch { return []; }
}
function writeBlocks(form, blocks) {
  let field = form.elements.repositories;
  if (!field) {
    field = document.createElement('input');
    field.type = 'hidden'; field.name = 'repositories';
    form.appendChild(field);
  }
  field.value = JSON.stringify(blocks);
  form.querySelectorAll('[data-blocks]').forEach(area => {
    const side = area.dataset.blocks;
    area.innerHTML = repositoryBlocks({repositories: blocks}, side);
  });
}
function currentBlocks(form) {
  return readBlocks(form);
}
function configurationFields(t, base) {
  // Per-task exceptions only. Stacks, repositories, conventions and versions belong to the project
  // (and through it to ZenTao / GitLab); a task inherits them and may only differ in the few
  // things that really vary per task: the branch, the AI tool, the model and the IDE.
  const values = t.overrides || {};
  const fallback = (k,text) => base[k] || text;
  const known = [...new Set((t.repos || []).map(r => r.branch).filter(Boolean))];
  return `<div class="grid">
    ${input('branch','目标分支',values.branch,fallback('branch','沿用项目分支'),'list="branches" maxlength="180"')}
    ${input('ide','开发软件',values.ide,fallback('ide','沿用项目设置'),'maxlength="100"')}</div>
    <datalist id="branches">${known.map(b => `<option value="${h(b)}">`).join('')}</datalist>
    <div class="grid">${select('tool','本地 AI 工具',toolChoices(base.tool || defaultTool()),values.tool || '')}
      ${input('model','模型',values.model,fallback('model','沿用项目设置'),'maxlength="100"')}</div>
    <p class="hint" id="tool-info">${toolHint(values.tool || base.tool || defaultTool())}</p>`;
}
/* Differences between this task and its project since the project was last edited. Each row reads
   「字段：项目值 → 任务值」 and offers 接受 (drop the task's own value) or 保留 (keep it, hide the row). */
function driftRows(t) {
  const rows = t.drift || [];
  if (!rows.length) return '';
  const brief = v => { v = String(v || ''); return v.length > 60 ? v.slice(0, 60) + '…' : v; };
  return `<div class="drift" id="drift"><div class="between"><strong>项目配置有更新</strong>
      <small>与当前任务的设置不一致，请确认是否跟随项目。</small></div>
    ${rows.map(d => `<div class="drift-row${d.followed ? ' followed' : ''}" data-field="${h(d.field)}">
      <span class="drift-field">${h(d.name)}</span>
      ${d.followed
        ? `<span class="drift-values"><del>${h(brief(d.own))}</del>${icon('arrow')}<ins>${h(brief(d.project))}</ins><small>任务未单独设置，已自动跟随项目</small></span>`
        : `<span class="drift-values"><span class="project">${h(brief(d.project))}</span>${icon('arrow')}<span class="own">${h(brief(d.own))}</span></span>
           <span class="actions">${mini('accept-project','接受项目值','check',`${data(d.field)} data-choice="accept"`)}${mini('keep-project','保留任务值','close',`${data(d.field)} data-choice="keep"`)}</span>`}
    </div>`).join('')}</div>`;
}
/* 设置中心「本机工作区」（6.0 分区）：这台机器上的代码目录与 Git 提交者。影响每日工时的提交归集和会话左侧的
   本地项目树。技术栈、代码仓库、分支和约定都来自项目（禅道 / GitLab），不在这里重复配置。
   个人习惯类（开发软件 / 默认模型 / AI 工具顺序 / 默认 Skills）在「通用设置」里。 */
function workspaceSection() {
  const c = state.connections || {};
  return `${settingsHeader('本机工作区', '登记这台机器上的代码目录和 Git 提交者。保存后，项目、任务和会话会直接沿用。')}
    <form id="workspace-form" class="settings-form">
      <section class="settings-subsection"><h3 class="settings-subsection-title">本地代码目录</h3>
        <div class="settings-card pad">
          <p class="settings-row-description" style="margin:0">本机可能有多个 Git 工作区（前端、ACX 等后端微服务、其他定制分支）。全部登记后，项目和任务里直接下拉选择；一个任务涉及多个仓库时在任务里分别关联。会话左侧的项目树也从这些目录读取。</p>
          <div id="git-roots" class="stack small-gap">${rootsMarkup(pending.roots ?? knownPaths())}</div>
          <div class="inline">${input('root_new','','','添加一个代码目录，或粘贴路径','list="paths-root_new"')}
            <datalist id="paths-root_new">${folderSuggestions().map(p=>`<option value="${h(p)}">`).join('')}</datalist>
            ${button('folder','选择目录','folder','', 'data-target="root_new"')}${button('root-add','添加','plus')}</div>
        </div></section>
      <section class="settings-subsection"><h3 class="settings-subsection-title">Git 提交者</h3>
        <div class="settings-card pad">
          <p class="settings-row-description" style="margin:0">每日工时会按这里的姓名 / 邮箱归集本机提交；留空时使用各仓库自己的配置。</p>
          <div class="grid">${input('git_name','提交者姓名',c.git_name || '','默认使用仓库配置')}${input('git_email','提交者邮箱',c.git_email || '','默认使用仓库配置')}</div>
        </div></section>
      <div class="between"><small class="hint">本机数据 · ${h(state.directory)}</small>${button('workspace-save','保存工作区','check','primary')}</div>
    </form>`;
}
/* 设置中心「通用设置」：只放个人习惯——开发软件、默认模型、AI 工具优先级、当前角色默认 Skills。 */
function generalSection() {
  const d = state.defaults || {};
  return `${settingsHeader('通用设置', '个人习惯类偏好，只保存在本机。项目和任务会把它作为默认值，单个任务仍可例外调整。')}
    <form id="general-form" class="settings-form">
      <section class="settings-subsection"><h3 class="settings-subsection-title">日常开发</h3>
        <div class="settings-card pad">
          <div class="grid">${input('ide','开发软件',d.ide || '','WebStorm、IDEA…','maxlength="100"')}
            ${input('model','默认模型',d.model || '','使用工具默认模型','maxlength="100"')}</div>
        </div></section>
      <section class="settings-subsection"><h3 class="settings-subsection-title">本地 AI 工具优先级</h3>
        <div class="settings-card pad">
          <p class="settings-row-description" style="margin:0">按顺序尝试：排在第一位的作为默认工具，直接代入所有任务。后续可在具体任务里单独调整。工具的启用 / 登录在「外部智能体」里管理。</p>
          <ol id="tool-order" class="tool-order">${toolOrderMarkup(pending.tools ?? toolOrder())}</ol>
        </div></section>
      <section class="settings-subsection"><h3 class="settings-subsection-title">${roles[currentRole()][0]}默认 Skills</h3>
        <div class="settings-card pad"><div class="checks" style="margin-top:0">${skillChecks({skills:d.skills || {}})}</div>
          <p class="settings-row-description" style="margin:0">新建任务默认勾选这些规范；单个任务里仍可临时调整。规范正文在「Skills 仓库」里维护。</p></div></section>
      <div class="between"><small class="hint">本机数据 · ${h(state.directory)}</small>${button('defaults-save','保存通用设置','check','primary')}</div>
    </form>`;
}
/* 设置中心「快捷键」：列出壳层与会话输入框当前真实注册的快捷键（见 workspace.js / ChatComposer.vue）。 */
function shortcutsSection() {
  const rows = [
    ['折叠 / 展开主菜单', '⌘B', 'Ctrl+B', '会话页把更多宽度让给对话；状态记在本机。'],
    ['设置中心搜索', '⌘F 或 ⌘,', 'Ctrl+F 或 Ctrl+,', '仅设置页；搜索结果按回车打开第一项。'],
    ['返回 / 关闭', 'Esc', 'Esc', '设置页清空搜索；弹层与「…」菜单关闭；会话输入框关闭文件引用。'],
    ['发送会话消息', 'Enter', 'Enter', 'Shift+Enter 换行；引用文件时 Enter / Tab 选中，↑↓ 切换。'],
    ['打开子项目', 'Enter 或 Space', 'Enter 或 Space', '项目树里聚焦到子项目行时触发。'],
  ];
  return `${settingsHeader('快捷键', '当前版本注册的键盘快捷键。')}
    <div class="settings-card pad shortcuts">
      ${rows.map(([name, mac, win, note]) => `<div class="settings-row"><div class="settings-row-text"><div class="settings-row-label">${h(name)}</div>
        <p class="settings-row-description">${h(note)}</p></div>
        <div class="settings-row-control"><span class="kbd-set"><kbd>${h(mac)}</kbd><small>${h(win)}</small></span></div></div>`).join('')}
    </div>`;
}
const rootsMarkup = roots => roots.map(p=>`<div class="between root-line">
  <span class="path-text">${icon('code')}${h(p)}</span>${mini('root-remove','移除','trash',data(p))}</div>`).join('') || '<p class="hint">还没有登记代码目录。</p>';
const toolOrderMarkup = order => order.map((t,i)=>`<li class="between" data-tool="${t}">
  <span class="ordinal">${i+1}</span><div class="tool-text"><strong>${h(tools[t])}</strong><small>${h(toolHint(t))}</small></div>
  <span class="actions">${mini('tool-up','上移','arrow-up',data(t))}${mini('tool-down','下移','arrow-down',data(t))}</span></li>`).join('');
function renderRoots() { $('#git-roots').innerHTML=rootsMarkup(pending.roots ?? knownPaths()); markDirty(); }
function renderToolOrder() { $('#tool-order').innerHTML=toolOrderMarkup(pending.tools ?? toolOrder()); markDirty(); }
/* Suggestions for a new root: parent folders of known roots, so the chooser opens nearby. */
function folderSuggestions() {
  const set=new Set();
  for (const p of knownPaths()) { const parts=p.split('/'); parts.pop(); set.add(parts.join('/') || '/'); }
  return [...set];
}
/* The project list is rendered by the Vue bundle (frontend/src/features/projects). The shell
   keeps the page chrome and the dialogs: it mounts Vue on #content, feeds it the snapshot and
   lets its own dispatcher handle every data-action the Vue buttons carry. When the bundle is
   missing the legacy markup below still renders, so the page never goes blank. */
let projectsMount = null;
function projectsSnapshot() {
  return {personalView:currentRole()==='dev', profiles:state.profiles, tasks:state.tasks, defaults:state.defaults || {},
    toolOrder:(state.connections?.tool_order || Object.keys(tools)), week:state.week, role:currentRole(), tools};
}
function showProfiles() {
  openedProject='';
  $('.page-head h1').textContent=isAdmin() ? '产品' : '项目';
  // 研发 only: no product / node maintenance here — the tree is kept by admins. 新增任务 lives in the page body.
  $('.page-head .actions').innerHTML=isAdmin() ? button('nav','刷新工作流','sync','quiet',data('overview'))
    // No data-role here: the global click dispatcher treats any [data-role] as a role picker.
    // post() already sends the current role and the server verifies it.
    : '';
  if (window.AIWFrontend?.mountProjects) {
    $('#content').innerHTML='';
    unmountProjects();
    projectsMount=window.AIWFrontend.mountProjects($('#content'), icons, projectsSnapshot());
    return;
  }
  $('#content').innerHTML=`<div class="page"><div class="between">${search('搜索产品、节点、版本或技术栈')}
    ${isAdmin() ? `<small class="hint">这里是本工作台绑定过的产品和节点。禅道的完整产品树在「项目总览」。</small>` : `<span class="actions">${button('nav','本机工作区','code','quiet',data('settings')+' data-section="workspace"')}${button('nav','Skills 仓库','books','quiet',data('settings')+' data-section="skills"')}</span>`}</div><div class="stack" id="project-list"></div></div>`;
  projectList();
}
function unmountProjects() {
  if (projectsMount) { try { projectsMount.unmount(); } catch {} projectsMount=null; }
}
/* 禅道归属标记：产品显示「禅道产品 #id」，节点显示「节点 #id」；自动补齐的条目再加「自动」小标。 */
function zentaoBadge(p) {
  const isNode=!!p.parent_id;
  const ident=isNode ? p.zentao_id : p.product_id;
  if (!ident) return '';
  const url=p.zentao_url || '';
  const label=(isNode?'禅道节点 #':'禅道产品 #')+h(ident);
  return `<small class="zentao-badge${p.auto?' auto':''}">${icon('link')}${url?`<a href="${h(url)}" target="_blank" rel="noopener">${label}</a>`:label}${p.auto?'<i>自动</i>':''}</small>`;
}
function projectCard(p) {
  // A main project counts its own tasks plus those of its sub projects (same as the Vue list and the
  // detail page); a sub project row counts its own.
  const rows=projectTasks(p, !p.parent_id), config=inherited(p);
  const archived=p.status==='archived';
  const missing=p.missing || [];
  // Repositories are the project's core: show their names (one chip each) so the card says at a glance
  // which code bases this project owns. Front and back end are marked on the chip.
  const blocks=(p.repositories || []).filter(r => r.path || r.local_path || r.url);
  const chips=blocks.length ? blocks.map(r => `<span class="repo-chip ${h(r.side)}${r.local_path ? '' : ' incomplete'}" data-tip="${h(blockTip(r))}">${h(r.name || '仓库')}${r.local_path ? '' : '<i class="dot"></i>'}</span>`).join('')
    : `<span class="path">${h([p.stack || config.stack, backendOf(p).stack ? '后端 ' + backendOf(p).stack : ''].filter(Boolean).join(' · ') || '未指定技术栈')}</span>`;
  const admin=isAdmin();
  const gear = archived || !admin ? '' : `<span class="dot-host"${missing.length ? ` data-tip="${h('待完善：' + missing.join('、'))}"` : ''}>${mini('profile','项目设置','settings',data(p.id))}${missing.length ? '<i class="dot"></i>' : ''}</span>`;
  return `<article class="tile dev project-tile${archived?' archived':''}" data-project="${h(p.id)}">
    <div class="between project-head"><i>${icon(archived?'archive':'folder')}</i>
      <span class="project-meta">${h(p.release)}${archived?' · 已归档':''}<b class="tool-chip" title="默认使用的 AI 工具">${h(tools[config.tool])}</b>
        ${gear}</span></div>
    <h3>${h(p.project)}</h3>${zentaoBadge(p)}<p>${h(p.start || p.end ? projectPeriod(p) : '未设置周期')}</p>
    <div class="repo-chips">${sidesOf(p).map(s => `<span class="side-chip ${s}">${SIDE_NAMES[s]}</span>`).join('')}${chips}</div>
    <div class="between"><small>${rows.length} 项任务 · 本周进行中 ${rows.filter(t=>inWeekView(t, state.week) && taskScope(t) === 'open').length} 项</small>
      <span class="actions">${archived
        ? (admin ? button('profile-reopen','恢复项目','back','',data(p.id)) : '')
        : (admin ? button('profile-archive','归档','archive','quiet',data(p.id)) : '')+button('project-open','进入项目','chevron','text',data(p.id))}</span></div></article>`;
}
/* Sub projects shown as a mini timeline inside the main project's period (or the subs' own span). */
const collapsed = new Set();
const toTs = s => s ? new Date(s + 'T00:00:00').getTime() : NaN;
function timelineMarkup(parent, subs) {
  const spans=[parent, ...subs].map(s=>[toTs(s.start), toTs(s.end)]).flat().filter(Number.isFinite);
  if (!spans.length) spans.push(Date.now());
  const min=Math.min(...spans), max=Math.max(...spans, min + 24*3600*1000);
  const pct = ts => Number.isFinite(ts) ? Math.max(0, Math.min(100, (ts-min)/(max-min)*100)) : null;
  const day = ts => { const d=new Date(ts); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; };
  return `<div class="tl-axis"><span>${day(min)}</span><span>${day(max)}</span></div>
    ${subs.map(s=>{
      const rows=projectTasks(s), l=pct(toTs(s.start)), r=pct(toTs(s.end));
      const left=l ?? 0, width=(r ?? 100) - left;
      const done=s.status==='done';
      return `<div class="sub-project${done?' done':''}" data-action="project-open" ${data(s.id)} role="button" tabindex="0">
        <i>${icon(done?'check':'branch')}</i><span class="sub-body"><strong>${h(s.project)}</strong>
          <small>${h(s.release || '未设版本')}${s.zentao_id?' · 节点 #'+h(s.zentao_id)+(s.auto?' · 自动':''):''} · ${rows.length} 项任务${s.start||s.end?' · '+h(projectPeriod(s)):' · 未设周期'}</small></span>
        <span class="tl-track"><span class="tl-bar${s.start||s.end?'':' unset'}" style="left:${left.toFixed(1)}%;width:${Math.max(width,3).toFixed(1)}%"></span></span>
        <span class="actions">${button('task-new-in','新增任务','plus','quiet',data(s.id))}
          ${isAdmin() ? `<span class="dot-host"${s.missing?.length ? ` data-tip="${h('待完善：' + s.missing.join('、'))}"` : ''}>${mini('profile','节点设置','settings',data(s.id))}${s.missing?.length ? '<i class="dot"></i>' : ''}</span>
          ${mini(done?'profile-reopen':'profile-finish',done?'重新开启':'完结节点',done?'back':'check',data(s.id))}` : ''}</span></div>`;
    }).join('')}`;
}
function projectList() {
  // Vue owns the list when mounted: just hand it the fresh snapshot (search stays in its store).
  if (projectsMount) { projectsMount.update(projectsSnapshot()); return; }
  const unmatched=new Map();
  for (const t of state.tasks) {
    if (!t.profile_id && !t.archived && t.project) unmatched.set(t.project_id || t.project,t);
  }
  const needle=query.trim().toLowerCase();
  const matches = p => [p.project,p.release,p.stack].join(' ').toLowerCase().includes(needle);
  const hit = p => matches(p) || subProjects(p.id).some(matches);
  const related = p => currentRole()!=='dev' || projectTasks(p,true).some(t=>!t.personal_scope || t.personal_scope==='active');
  const active=mainProjects().filter(p=>p.status!=='archived' && related(p)).filter(hit);
  const archived=currentRole()==='dev' ? [] : mainProjects().filter(p=>p.status==='archived').filter(hit);
  const unbound=[...unmatched.values()].filter(t => [t.project].join(' ').toLowerCase().includes(needle));
  // Only an admin maintains products / nodes here; developers get the read-only list.
  const empty=active.length?'':blank(query?'未找到产品':'绑定第一个产品',
    '产品对应禅道的产品（如 Gridview、SACP、Fabricview）。在这里绑定一次仓库和技术栈，下面的节点和任务全部继承。',
    isAdmin() ? button('profile','新建产品','plus','primary') : '','dev');
  const group = p => {
    const all=subProjects(p.id).filter(related), open=!collapsed.has(p.id);
    const subs=all.filter(matches);
    return `<div class="project-group" data-project="${h(p.id)}">${projectCard(p)}
      ${all.length?`<div class="sub-projects" ${open?'':'hidden'}>${timelineMarkup(p,subs)}
        <div class="between sub-foot">${isAdmin() ? button('profile-sub','＋ 新建节点','plus','text',data(p.id)) : ''}
          <small>${all.length} 个节点${subs.length!==all.length?' · 显示 '+subs.length:''}${all.filter(s=>s.status==='done').length?' · 已完结 '+all.filter(s=>s.status==='done').length:''}</small></div></div>
      ${button('group-toggle',open?'收起节点':'展开节点 · '+all.length,'chevron','text toggle',data(p.id))}`:''}
    </div>`;
  };
  $('#project-list').innerHTML=`<div class="cards">${active.map(group).join('')}</div>
    ${unbound.length?`<section class="settings stack"><h2>待关联项目</h2>${unbound.map(t=>`<div class="between">
      <span>${h(t.project)} ${t.project_id?' · 禅道 #'+h(t.project_id):''}</span>${isAdmin() ? button('project-bind','建立项目','plus','',data(t.key)) : ''}</div>`).join('')}</section>`:''}
    ${archived.length?`<details class="settings stack archived-projects"><summary>已归档 · ${archived.length}</summary>
      <p class="hint">一段时间没有相关任务的主项目可以归档，不再占用项目列表；恢复后立即可用。</p>
      <div class="cards">${archived.map(group).join('')}</div></details>`:''}
    ${empty}`;
}
/* One-line configuration summary: side chips + what each side points at. */
function projectSummary(p, cfg) {
  const sides = sidesOf(p);
  const chips = sides.map(s => `<span class="side-chip ${s}">${SIDE_NAMES[s]}</span>`).join('');
  const parts = [];
  if (sides.includes('frontend')) parts.push([p.stack || cfg.stack, p.branch].filter(Boolean).join(' · '));
  if (sides.includes('backend')) {
    const repos = reposOf(p);
    parts.push([backendOf(p).stack, repos.length ? `${repos.length} 个仓库 · ${repos.map(r => r.name).filter(Boolean).join('/')}` : '未登记仓库'].filter(Boolean).join(' · '));
  }
  return `<div class="project-summary">${chips}<span>${h(parts.filter(Boolean).join(' ｜ ') || '未填写技术栈')}</span>
    <small>${h([tools[cfg.tool], cfg.model].filter(Boolean).join(' · '))}</small></div>`;
}
function showProject(id, scope='active') {
  const p=projectById(id);
  if (!p) return showProfiles();
  // The list below is a Vue app; drop it before this function rewrites #content.
  unmountProjects();
  openedProject=id;
  openedScope = personalProjects() ? (Object.hasOwn(personalScopes, scope) ? scope : 'active') : '';
  projectRowFilter = openedScope ? '' : 'current';
  projectStatusFilter = openedScope ? 'all' : 'open';
  projectOpenPeriods = [];
  projectPeriodsTouched = false;
  const cfg=inherited(p);
  const parent=projectById(p.parent_id);
  const status=p.status || '';
  // Maintenance (settings, new node, archive / finish) is the admin's; developers get the read-only
  // project page plus「新建任务」. The server enforces the same boundary on profile-save / -archive.
  const admin=isAdmin();
  const statusAction=status==='archived' ? button('profile-reopen','恢复项目','back','',data(id))
    : status==='done' ? button('profile-reopen','重新开启','back','',data(id))
    : parent ? button('profile-finish','完结节点','check','',data(id))
    : button('profile-archive','归档项目','archive','',data(id));
  // Same task set as the project list: a main project counts its own tasks plus those of its sub
  // projects (de-duplicated by key); a sub project counts its own. Filters below apply on top.
  const rows=scopedRows(projectTasks(p, !parent), openedScope);
  $('.page-head h1').textContent=parent?`${parent.project} · 节点`:'产品';
  $('.page-head .actions').innerHTML=button('project-list','全部项目','back','quiet')+
    (admin ? button('profile','项目设置','settings','',data(id)) : '')+
    (admin && !parent && status!=='archived' ? button('profile-sub','新建节点','plus','',data(id)) : '')+
    (admin ? statusAction : '')+
    (status==='archived'?'':button('project-task','新建任务','plus','primary'));
  const stories=(p.stories || []).filter(s=>!openedScope || rows.some(t=>t.story_id===s.id));
  const weeks=[...new Set(rows.flatMap(t=>t.weeks || [taskWeek(t)]).filter(Boolean))].sort().reverse();
  const remote=[...new Map(rows.filter(t=>t.week && !t.story_id && (t.remote_story_id || t.story))
    .map(t=>[t.remote_story_id || t.key, t])).values()];
  const banner={archived:'该项目已归档，不再出现在项目列表中。恢复后可继续新建任务。',
    done:'该子项目已完结。重新开启后可继续新建任务。'}[status];
  $('#content').innerHTML=`<div class="page project-page">
    ${banner?`<p class="status-banner">${icon(status==='done'?'check':'archive')}${h(banner)}</p>`:''}
    <section class="settings stack small-gap"><div class="between"><h2>${h(projectLabel(p))} ${zentaoBadge(p)}</h2>
      <small>${h(p.start || p.end ? projectPeriod(p) : '')}</small></div>
      ${parent?`<p class="parent-line">${icon('folder')}所属主项目
        <button type="button" class="link" data-action="project-open" data-scope="${openedScope}" ${data(parent.id)}>${h(parent.project)}</button> ${zentaoBadge(parent)}</p>`:''}
      ${projectSummary(p, cfg)}</section>
    <section class="settings stack small-gap"><div class="between"><h2>${openedScope ? personalScopes[openedScope] : ''}任务 · ${rows.length}</h2>
       <div class="actions">${button('project-task','新建任务','plus','primary')}<select id="project-status-filter" aria-label="按任务状态查看"><option value="open">未完成</option><option value="done">已完成</option><option value="cancelled">已取消</option><option value="all">全部</option></select><select id="week-filter" aria-label="按周期查看任务"><option value="current">当前周期</option><option value="">全部周期</option>${weeks.map(w=>`<option value="${h(w)}">${h(weekLabel(w))}</option>`).join('')}</select></div></div>
       <div id="project-rows"></div></section>
    ${stories.length||remote.length?`<details class="settings stack small-gap stories"><summary>需求 · ${stories.length+remote.length}${remote.length?'（含禅道关联）':''}</summary>
      <div class="between"><h2>需求</h2>${admin ? button('story','新建需求','plus','text') : ''}</div>
      ${stories.map(s=>`<div class="between project-line">
        <div><strong>${h(s.title)}</strong><p>${rows.filter(t=>t.story_id===s.id).length} 项任务</p></div>
        <div class="actions">${button('project-task','建任务','plus','',data(s.id))}${admin ? mini('story','编辑需求','pen',data(s.id))+mini('story-delete','移除需求','trash',data(s.id)) : ''}</div></div>`).join('')}
      ${remote.map(t=>`<div class="between project-line"><span>${t.remote_story_id?'#'+h(t.remote_story_id)+' ':''}${h(t.story)}</span>${button('remote-story','查看关联任务','chevron','text',data(t.key))}</div>`).join('')}</details>`:''}</div>`;
  $('#project-status-filter').value = projectStatusFilter;
  $('#week-filter').value = projectRowFilter;
  projectRows();
}
/* Project task list, grouped by period (a Monday..Sunday week). Each group can be collapsed;
   the group of the current week is open by default, earlier/later weeks start collapsed. */
let projectRowFilter = 'current';
let projectStatusFilter = 'open';
let projectOpenPeriods = [];
let projectPeriodsTouched = false;
function projectRows(week, story='') {
  const opened = projectById(openedProject);
  const all = scopedRows(projectTasks(opened, !opened?.parent_id), openedScope).filter(t => (!story || t.story === story)
    && (projectStatusFilter === 'all' || projectTaskStatus(t) === projectStatusFilter));
  // week === undefined → use the dropdown; '' (全部周期) must not fall back to the stored filter.
  const scope = week === undefined ? projectRowFilter : week;
  const periodOf = t => taskWeek(t);
  const rows = scope === 'current'
    ? all.filter(t => periodOf(t) === state.week || TaskScope.scopeOf(t) === 'open')
    : scope ? all.filter(t => periodOf(t) === scope || t.weeks?.includes(scope)) : all;
  if (openedScope) {
    $('#project-rows').innerHTML = rows.map(taskRowHTML).join('') || '<p class="empty-line">当前筛选下没有任务。</p>';
    return;
  }
  // A task listed in several weeks appears once per period it touched.
  const expanded = new Set(projectOpenPeriods);
  const periods = [...new Set(rows.flatMap(t => t.weeks?.length ? t.weeks : [periodOf(t)]))].sort().reverse();
  if (!rows.length) {
    $('#project-rows').innerHTML = '<p class="empty-line">当前状态和周期下没有任务。可切换「已完成」「已取消」或「全部周期」查看历史。</p>';
    return;
  }
  const inPeriod = (t, w) => t.weeks?.length ? t.weeks.includes(w) : periodOf(t) === w;
  const group = w => {
    const items = rows.filter(t => inPeriod(t, w));
    // Until the user folds anything, the current week (or the only group) is open; afterwards only the explicit set is.
    const open = projectPeriodsTouched ? expanded.has(w) : (w === state.week || periods.length === 1);
    const done = items.filter(t => TaskScope.scopeOf(t) === 'done').length;
    return `<section class="period" data-period="${h(w)}">
      <button type="button" class="period-head" data-action="period-toggle" ${data(w)} aria-expanded="${open}">
        ${icon('chevron')}<strong>${h(weekLabel(w))}</strong>
        <small>${w === state.week ? '当前周期 · ' : ''}${items.length} 项${done ? ` · 已完成 ${done}` : ''}</small>
      </button>
      <div class="period-body" ${open ? '' : 'hidden'}>${items.map(taskRowHTML).join('')}</div></section>`;
  };
  $('#project-rows').innerHTML = periods.map(group).join('');
}
function projectTaskStatus(t) {
  const status = TaskScope.scopeOf(t);
  return t.personal_scope === 'history' && status === 'open' ? 'done' : status;
}
function taskRowHTML(t) {
  const s = projectTaskStatus(t);
  const label = {open: statusNames[t.status] || '未完成', done: '已完成', cancelled: '已取消', removed: '已归档'}[s];
  const period = weekLabel(taskWeek(t));
  const deadline = t.deadline && !t.deadline.startsWith('0000') ? t.deadline.slice(5) : '';
  const late = deadline && t.deadline < state.today && s === 'open';
  return `<button type="button" class="project-row ${h(t.status)}${s === 'done' || s === 'cancelled' ? ' finished' : ''}" data-action="project-detail" ${data(t.key)}>
    <span class="status ${h(t.status)}">${h(label)}</span>
    <span class="project-row-main">${h(t.name)}<small>${h([t.week ? '禅道 #' + t.id : '本机任务',t.story].filter(Boolean).join(' · '))}</small></span>
    <span class="project-row-time"><small>${h(period.split(' · ')[1] || period)}</small>
      ${deadline ? `<small class="${late ? 'late' : ''}">${h(deadline)} 截止${late ? ' · 已逾期' : ''}</small>` : ''}</span>
    ${hoursCell(t)}${icon('chevron')}</button>`;
}
const mainProjects = () => state.profiles.filter(p => !p.parent_id);
const subProjects = parent => state.profiles.filter(p => p.parent_id === parent);
/* Sub projects inherit the main project's frontend checkout, stack, GitLab and conventions untouched;
   the frontend block is folded away because it almost never changes. The backend side is where a sub
   project differs: it picks a branch per inherited repository and may register repositories of its own
   (services that only this sub project ships). */
function subProjectBranches(p) {
  const parent = projectById(p.parent_id) || {};
  const sides = sidesOf(parent);
  const own = backendOf(p);
  const backendRepos = reposOf(parent).filter(r => r.local_path || r.gitlab);
  const extra = (own.repos || []).filter(r => r && (r.local_path || r.gitlab));
  // Branches live here and on tasks. Personal defaults no longer carry one, so an empty box means
  // 「由任务自己指定」.
  const hint = '留空则由任务自己指定分支；这里填写的分支会成为本子项目下任务的默认值。';
  const repoName = (r, i) => r.name || r.local_path?.split('/').pop() || '仓库 ' + (i + 1);
  return `<p class="hint">技术栈、本地目录、GitLab 和开发约定沿用主项目 <strong>${h(parent.project || '')}</strong>，不需要在这里重复填写。子项目只决定自己的分支。</p>
    ${sides.includes('frontend')?`<section class="cfg-section"><h4>前端分支</h4>
      <div class="inline">${input('branch','前端目标分支',p.branch || '','留空则由任务指定','list="sub-branches" maxlength="180"')}
        <datalist id="sub-branches"></datalist>${button('sub-branches','读取分支','branch',data('frontend'))}</div><small class="hint">${hint}</small></section>`:''}
    ${sides.includes('backend')?`<section class="cfg-section"><h4>后端分支 <small>按主项目的仓库逐个指定</small></h4>
      <div class="stack small-gap">${backendRepos.length
        ? backendRepos.map((r, i) => `<div class="inline sub-repo-line"><span class="repo-label">${h(repoName(r, i))}</span>${input(`sub_repo_branch.${i}`, `${repoName(r, i)} 分支`, (own.repos || [])[i]?.branch || '','留空则由任务指定','maxlength="180"')}
            ${button('sub-branches','读取分支','branch',data(String(i)))}</div>`).join('')
        : '<p class="hint">主项目还没有登记后端仓库，可在主项目里添加，或在下面登记本子项目自己的仓库。</p>'}</div>
      <details class="sub-own-repos"><summary>本子项目自己的仓库 <small>${extra.length} 个 · 仅本子项目才有的微服务</small></summary>
      <div class="between repo-list-head">${button('sub-repo-add','添加仓库','plus','text')}</div>
      <div id="sub-repos" class="stack small-gap">${extra.map((r, i) => repoRow(r, backendRepos.length + i, 'sub', {numbered: false})).join('') || '<p class="hint">仅本子项目才有的微服务在这里登记，会与主项目的仓库一起出现在任务的后端仓库下拉里。</p>'}</div></details>
      </section>`:''}
    ${!sides.includes('backend')?'<p class="hint">该主项目只涉及前端，子项目只需决定前端分支。</p>':''}`;
}
/* Collect the sub-project dialog: flat keys plus ``backend.repos``. The first entries line up with the
   main project's repositories and carry only a branch; entries after that are the sub project's own
   repositories (name / local_path / gitlab / branch) posted through ``sub_repos.N.*``. */
function subProjectBody(form) {
  const body = formData(form);
  const backend = {repos: []};
  const value = name => (form.elements[name]?.value || '').trim();
  for (const el of form.querySelectorAll('[name^="sub_repo_branch."]')) {
    backend.repos[+el.name.split('.')[1]] = {branch: el.value.trim()};
  }
  backend.repos = backend.repos.map(r => r || {branch: ''});
  form.querySelectorAll('.repo-row[data-group="sub"]').forEach(row => {
    const i = row.dataset.index;
    backend.repos[i] = {branch: value(`sub_repos.${i}.branch`) || '', name: value(`sub_repos.${i}.name`),
      local_path: value(`sub_repos.${i}.local_path`), gitlab: value(`sub_repos.${i}.gitlab`)};
  });
  return {...body, backend};
}
/* Load the GitLab repository list once per session (the server caches it for ten minutes). */
async function loadGitlabProjects(refresh = false) {
  try {
    gitlabProjects = await request('/api/work-tasks/gitlab-projects' + (refresh ? '?refresh=1' : ''));
  } catch (error) {
    gitlabProjects = {projects: [], warnings: [error.message]};
  }
  return gitlabProjects;
}
function editProfile(id, source={}) {
  const p=projectById(id) || {project:source.project,zentao_id:source.project_id,parent_id:source.parent_id || ''};
  const parents=mainProjects().filter(item => item.id !== id);
  const sub=Boolean(p.parent_id || source.parent_id);
  const body=`<div class="grid">${input('project',sub?'节点名称':'产品名称',p.project,
        sub?'例如：智算一体化 2.3':'产品名称，如 SACP、Gridview、Fabricview','maxlength="200"')}
      ${select('parent_id','所属产品',{'':sub?'':'无 · 作为产品',...choiceMap(parents,item=>item.project)},p.parent_id)}</div>
    ${sub?`<div class="stack small-gap">${input('zentao_id','禅道节点',p.zentao_id,'粘贴禅道项目链接或编号，如 831','maxlength="200"')}
      <p class="hint">对应禅道里该产品下的项目 / 迭代。粘贴 project-task-831-unclosed.html 这类链接会自动提取编号；该节点下的禅道任务会归到这里。仓库、技术栈、开发约定等都从产品继承，不用再填。</p></div>`
    :`<div class="stack small-gap">${input('product_id','禅道产品',p.product_id || '','粘贴禅道产品链接或编号','maxlength="200"')}
      <p class="hint">对应禅道的产品。绑定后管理员端的工作流会把本产品的配置和禅道里的节点对应起来；不填也可以先用，只是管理员端看不到「已绑定」标记。</p></div>`}
    <div class="grid">${input('start','开始日期',p.start,'','type="date"')+input('end','结束日期',p.end,'','type="date"')}</div>
    ${sub?subProjectBranches(p):`<p class="hint">按「涉及端」绑定代码仓库；节点会沿用这里的仓库，只挑选自己的分支。这是「绑定一次，全部继承」的那一次。</p>
    ${projectConfiguration(p,inherited(p))}`}`;
  // 项目配置项多，用宽抽屉展示：右侧滑出，摘要与编辑分开。
  pop(id?'项目设置':sub?'新建节点':'新建产品', body,
    (id?button('profile-delete','移除项目','trash','quiet',data(id)):'')+button('close','取消')+
     button('profile-save',sub?'保存节点':'保存产品','check','primary',data(id||'')),'profile',true);
  const zt=$('#dialog-body [name=zentao_id], #dialog-body [name=product_id]');
  if (zt) zt.addEventListener('input',() => {
    const m=zt.value.match(/(?:project|execution)(?:-task)?-(\d+)/i) || zt.value.match(/product-(?:browse|view)-(\d+)/i) || zt.value.match(/(\d{2,})/);
    if (m && /sugon\.com|zentao/i.test(zt.value)) zt.value=m[1];
  });
  if (!sub) {
    // Seed the hidden field with the current blocks, then fill the GitLab pickers when the list arrives.
    const form = $('#dialog-body');
    if (form) {
      writeBlocks(form, p.repositories || []);
      const sidesBox = $('.side-checks', form);
      sidesBox?.addEventListener('change', () => {
        const chosen = [...sidesBox.querySelectorAll(':checked')].map(el => el.value);
        form.querySelectorAll(':scope > [data-side]').forEach(block => { block.hidden = !chosen.includes(block.dataset.side); });
      });
    }
    loadGitlabProjects().then(() => {
      const slot = $('.side-edit-foot', $('#dialog-body'));
      if (slot) slot.innerHTML = button('gitlab-refresh', '重新读取 GitLab 仓库', 'sync', 'quiet') +
        (gitlabProjects?.account ? `<small class="hint">GitLab · ${h(gitlabProjects.account)}</small>` : '') +
        (gitlabProjects?.warnings?.length ? `<small class="hint warning">${h(gitlabProjects.warnings[0])}</small>` : '');
    });
  }
}
function editStory(id) {
  const s=(projectById(openedProject).stories || []).find(item=>item.id===id) || {};
  pop(id?'编辑需求':'新建需求',input('title','需求名称',s.title,'输入需求名称','maxlength="300"')+
    area('requirement','需求说明',s.requirement,'说明适用场景和目标',4,24000)+area('acceptance','验收条件',s.acceptance,'写明操作和预期结果')+
    area('design','设计说明',s.design,'可填写 Figma 链接和设计要点',2),
    button('close','取消')+button('story-save','保存需求','check','primary',data(id||'')),'story',true);
}
async function projectAction(action,id,el) {
  if (action === 'period-toggle') {
    // First interaction materialises the currently-open set, then flips the clicked one.
    if (!projectPeriodsTouched) {
      projectOpenPeriods = $$('.period').filter(node => !$('.period-body', node)?.hidden).map(node => node.dataset.period);
      projectPeriodsTouched = true;
    }
    projectOpenPeriods = projectOpenPeriods.includes(id)
      ? projectOpenPeriods.filter(w => w !== id) : [...projectOpenPeriods, id];
    projectRows();
    return;
  }
  if (action==='sub-repo-add' || action==='sub-repo-remove') {
    // Sub-project repositories are indexed after the main project's ones (``sub_repo_branch.N`` rows),
    // so the first sub row starts at that offset instead of 0.
    const list = $('#sub-repos', modal);
    if (!list) return;
    const parent = projectById($('#dialog-body [name=parent_id]')?.value);
    const offset = reposOf(parent).filter(r => r.local_path || r.gitlab).length;
    if (action === 'sub-repo-add') {
      const count = list.querySelectorAll('.repo-row').length;
      if (offset + count >= 12) return notice('后端最多登记 12 个仓库。', true);
      // The list lives in a folded sub-section; open it so the new row is not added out of sight.
      list.closest('details')?.setAttribute('open', '');
      list.insertAdjacentHTML('beforeend', repoRow({}, offset + count, 'sub', {numbered: false}));
      list.querySelector('.hint')?.remove();
      modalDirty = true;
      return $(`[name="sub_repos.${offset + count}.name"]`, list)?.focus();
    }
    const row = $(`.repo-row[data-index="${id}"][data-group="sub"]`, list);
    if (!row) return;
    row.remove();
    // Re-index the remaining sub rows so their field names stay contiguous after the offset.
    $$('.repo-row[data-group="sub"]', list).forEach((node, i) => {
      const old = node.dataset.index;
      node.dataset.index = offset + i;
      node.querySelector('legend').textContent = `${offset + i + 1}. ${$(`[name="sub_repos.${old}.name"]`, node).value || '新仓库'}`;
      $$(`[name^="sub_repos."]`, node).forEach(el => el.name = el.name.replace(`sub_repos.${old}.`, `sub_repos.${offset + i}.`));
      $$('[data-action]', node).forEach(el => el.dataset.id = offset + i);
    });
    if (!$$('.repo-row[data-group="sub"]', list).length)
      list.innerHTML = '<p class="hint">仅本子项目才有的微服务在这里登记，会与主项目的仓库一起出现在任务的后端仓库下拉里。</p>';
    modalDirty = true;
    return;
  }
  if (action==='backend-repo-add') {
    const list = $('#backend-repos', modal);
    const index = list.querySelectorAll('.repo-row').length;
    if (index >= 12) return notice('后端最多登记 12 个仓库。', true);
    list.insertAdjacentHTML('beforeend', repoRow({}, index, 'backend'));
    list.querySelector('.hint')?.remove();
    // New rows always open the backend editor: a summary cannot collect the row's fields.
    const block = list.closest('[data-side]');
    if (block && !block.classList.contains('editing')) projectAction('side-edit', 'backend');
    modalDirty = true;
    return $(`[name="repos.${index}.name"]`, list)?.focus();
  }
  if (action==='backend-repo-remove') {
    const row = $(`.repo-row[data-index="${id}"][data-group="backend"]`, modal);
    if (!row) return;
    row.remove();
    // Re-index the remaining rows so the field names stay contiguous.
    $$('.repo-row[data-group="backend"]', modal).forEach((node, i) => {
      const old = node.dataset.index;
      node.dataset.index = i;
      node.querySelector('legend').textContent = `${i + 1}. ${$(`[name="repos.${old}.name"]`, node).value || '新仓库'}`;
      $$(`[name^="repos."]`, node).forEach(el => el.name = el.name.replace(`repos.${old}.`, `repos.${i}.`));
      $$('[data-action]', node).forEach(el => el.dataset.id = i);
    });
    if (!$$('.repo-row[data-group="backend"]', modal).length)
      $('#backend-repos', modal).innerHTML = '<p class="hint">还没有登记后端仓库。添加后，任务里可以按仓库选择要改的服务。</p>';
    modalDirty = true;
    return;
  }
  if (action==='sub-branches') {
    // Read branches from the main project's checkout of that side / repository and fill the input next to the button.
    const parent = projectById($('#dialog-body [name=parent_id]')?.value);
    if (!parent) throw new Error('请先选择所属主项目。');
    const localPath = id === 'frontend' ? parent.local_path : (reposOf(parent).filter(r => r.local_path || r.gitlab)[+id] || {}).local_path;
    if (!localPath) throw new Error('主项目没有登记这一端的本地代码目录，无法读取分支。');
    const result = await request('/api/work-tasks/repos?' + new URLSearchParams({local_path: localPath}));
    const scope = $('.sub-branches', modal);
    const field = id === 'frontend' ? $('[name=branch]', scope) : $(`[name="sub_repo_branch.${id}"]`, scope);
    const list = $('[name=branch]', scope) ? $('#sub-branches', modal) : null;
    if (list) list.innerHTML = result.versions.map(v=>`<option value="${h(v)}"></option>`).join('');
    if (field && !field.value) field.value = result.current;
    field?.focus();
    modalDirty = true;
    return;
  }
  if (action==='defaults-save') {
    const form=$('#general-form') || $('#workspace-form'), body=formData(form);
    const checks = [...form.querySelectorAll('[name=selected]')];
    if (library && !library.error && checks.length) body.selected = checks.filter(c=>c.checked).map(c=>c.value);
    // The preferred tool (first in the order) becomes the personal default applied to every task.
    const order = pending.tools ?? toolOrder();
    body.tool = order[0];
    body.revision = state.defaults.revision;
    await post('defaults-save', body);
    // 6.0: code roots and the Git committer live in「本机工作区」(workspace-save); only the tool order
    // is written here so the two forms never overwrite each other's pending edits.
    await post('connections-save', {tool_order: order});
    state.setup = (await post('setup-state')).setup;
    pending = {};
    state = await load();
    markDirty(false);
    await shell();
    if (page === 'settings') showSettings();
    return notice('通用设置已保存。');
  }
  if (action==='workspace-save') {
    // 本机工作区：代码目录 + Git 提交者 → local.json（与连接配置同一入口，缺省字段保留已保存值）。
    const body = formData($('#workspace-form'));
    const roots = pending.roots ?? knownPaths();
    const device = {git_roots: roots};
    for (const key of ['git_name','git_email']) if (body[key] !== undefined) device[key] = body[key].trim();
    const result = await post('connections-save', device);
    state.connections = result.settings;
    state.setup = (await post('setup-state')).setup;
    pending = {};
    // 目录有变化时让会话左侧的本地项目树重新扫描。
    if (typeof chatState !== 'undefined' && chatState) chatState.projects = [];
    state = await load();
    markDirty(false);
    await shell();
    if (page === 'settings') showSettings();
    return notice('本机工作区已保存。');
  }
  if (action === 'gitlab-refresh') {
    const foot = $('.side-edit-foot', $('#dialog-body'));
    if (foot) foot.innerHTML = '<small class="hint">正在读取 GitLab 仓库…</small>';
    await loadGitlabProjects(true);
    if (foot) foot.innerHTML = button('gitlab-refresh', '重新读取 GitLab 仓库', 'sync', 'quiet') +
      (gitlabProjects?.account ? `<small class="hint">GitLab · ${h(gitlabProjects.account)} · ${gitlabProjects.projects.length} 个仓库</small>` : '') +
      (gitlabProjects?.warnings?.length ? `<small class="hint warning">${h(gitlabProjects.warnings[0])}</small>` : '');
    return notice(gitlabProjects?.projects?.length ? `已读取 ${gitlabProjects.projects.length} 个仓库。` : '没有读到仓库。');
  }
  if (action === 'repo-block-add' || action === 'repo-block-edit') {
    // Open the editor in the slot of that side; an existing block is edited in place.
    const form = $('#dialog-body');
    const side = el?.dataset?.side || 'frontend';
    const slot = $(`[data-editor="${side}"]`, form);
    if (!slot) return;
    const blocks = currentBlocks(form);
    const block = action === 'repo-block-edit' ? blocks.find(b => b.id === id) : {side};
    form.querySelectorAll('.repo-editor').forEach(editor => editor.remove());
    slot.innerHTML = blockEditor(block || {side}, side);
    wireSearchSelects(slot);
    // Remember which block is being edited so saving replaces it instead of adding a duplicate.
    const editor = $('.repo-editor', slot);
    if (editor && block?.id) {
      editor.dataset.id = block.id;
      editor.dataset.branch = block.branch || '';
      editor.dataset.path = block.path || '';
    }
    return $('[name=block_pick]', slot)?.focus();
  }
  if (action === 'repo-block-cancel') {
    el.closest('.repo-editor')?.remove();
    return;
  }
  if (action === 'repo-block-pick') {
    // Choosing a GitLab repository fills name, link and local folder in one go.
    const pick = $('.ss-select', el)?.value || '';
    if (!pick) return;
    let chosen;
    try { chosen = JSON.parse(pick); } catch { return; }
    const editor = el.closest('.repo-editor');
    const field = name => editor.querySelector(`[name=${name}]`);
    field('block_name').value = chosen.name || '';
    field('block_url').value = chosen.url || '';
    if (chosen.local_path) field('block_local_path').value = chosen.local_path;
    modalDirty = true;
    return;
  }
  if (action === 'repo-block-save') {
    const form = $('#dialog-body');
    const editor = el.closest('.repo-editor');
    const side = editor.dataset.side;
    const value = name => (editor.querySelector(`[name=${name}]`)?.value || '').trim();
    const pick = value('block_pick') ? JSON.parse(value('block_pick')) : {};
    const block = {
      id: editor.dataset.id || ('rb-' + Date.now().toString(36)),
      side,
      name: value('block_name') || pick.name || '',
      path: pick.path || editor.dataset.path || '',
      url: value('block_url') || pick.url || '',
      local_path: value('block_local_path') || pick.local_path || '',
      branch: editor.dataset.branch || '',
      note: value('block_note'),
    };
    if (!block.path && !block.local_path && !block.url) return notice('请选择 GitLab 仓库，或填写本地目录。', true);
    if (!block.name) return notice('请填写仓库名称。', true);
    const blocks = currentBlocks(form).filter(b => b.id !== block.id);
    blocks.push(block);
    writeBlocks(form, blocks);
    editor.remove();
    modalDirty = true;
    return;
  }
  if (action === 'repo-block-remove') {
    const form = $('#dialog-body');
    writeBlocks(form, currentBlocks(form).filter(b => b.id !== id));
    modalDirty = true;
    return;
  }
  if (action==='root-add') {
    const input=$('#workspace-form [name=root_new]');
    const value=input.value.trim();
    if (!value) return notice('请选择或粘贴一个代码目录。');
    pending.roots=[...(pending.roots ?? knownPaths())];
    if (pending.roots.includes(value)) return notice('这个目录已经在列表里了。');
    pending.roots.push(value);
    input.value='';
    return renderRoots();
  }
  if (action==='root-remove') {
    pending.roots=(pending.roots ?? knownPaths()).filter(p=>p!==id);
    return renderRoots();
  }
  if (action==='tool-up' || action==='tool-down') {
    const list=pending.tools ?? toolOrder();
    const i=list.indexOf(id), j=action==='tool-up'?i-1:i+1;
    if (j<0 || j>=list.length) return;
    [list[i],list[j]]=[list[j],list[i]];
    pending.tools=list;
    return renderToolOrder();
  }
  if (action==='project-list') return showProfiles();
  if (action==='project-open') return showProject(id,el.dataset.scope);
  if (action==='side-edit') {
    // 「编辑」 opens one side's form and hides its summary; the form stays open until 「完成」.
    const block = $(`#dialog-body [data-side="${id}"]`);
    if (!block) return;
    block.classList.add('editing');
    block.querySelector('.side-view').hidden = true;
    const editor = $('.side-edit-body', block);
    editor.hidden = false;
    editor.querySelector('input, textarea')?.focus();
    modalDirty = true;
    return;
  }
  if (action==='side-done') {
    const block = $(`#dialog-body [data-side="${id}"]`);
    if (!block) return;
    block.classList.remove('editing');
    block.querySelector('.side-view').hidden = false;
    $('.side-edit-body', block).hidden = true;
    refreshSideSummary(id);
    return;
  }
  if (action==='group-toggle') {
    const block=$(`.project-group[data-project="${id}"] .sub-projects`);
    const btn=$(`.project-group[data-project="${id}"] .toggle`);
    if (collapsed.has(id)) { collapsed.delete(id); block.hidden=false; }
    else { collapsed.add(id); block.hidden=true; }
    const count=subProjects(id).length;
    btn.innerHTML=`${icon('chevron')}${collapsed.has(id)?'展开子项目 · '+count:'收起子项目'}`;
    btn.classList.toggle('closed', collapsed.has(id));
    return;
  }
  if (action==='project-bind') return editProfile('',state.tasks.find(t=>t.key===id));
  // 新增任务 wizard (研发 entry). ``id`` may preselect a product or a sub project row.
  if (action==='task-new' || action==='task-new-in') return taskWizard(id);
  if (action==='wizard-new-form') {
    const nodeValue=$('#dialog-body [name=wizard_node]')?.value;
    if (!nodeValue) return notice('请先选择禅道项目 / 执行。',true);
    const product=remoteWizardProduct();
    const node=projectById(wizardNodeProfile[nodeValue] || '');
    // A node the account may see in ZenTao but has not bound here is fine: the task is created
    // upstream and its product / execution are mirrored into the local tree afterwards (by remote
    // ID, nothing is duplicated). The developer does not have to maintain the project first.
    const remote=product || !node ? {id:nodeValue,
      name:product?.executions?.find(e=>e.id===nodeValue)?.name || nodeSelectName(nodeValue),
      product_id:product?.id || '', product_name:product?.name || ''} : null;
    // Repositories come from the admin-maintained product binding; a project without any is still
    // usable (the task simply starts without a checkout), but say so instead of guessing by name.
    const bound=node && ['frontend','backend'].some(side=>reposForSide(node,side).length);
    closeModal(true);
    if (!node) notice(`「${remote.name}」尚未绑定到本工作台，任务将在禅道创建后自动归入「${remote.product_name}」。本机目录可稍后在任务里补充。`);
    else if (!bound) notice('「'+projectLabel(node)+'」尚未绑定代码仓库，任务将不带代码目录创建；本机目录可稍后在任务里补充。');
    return newTaskDialog(node?.id || '', '', remote);
  }
  if (action==='wizard-import') {
    // Explicit click = human confirmation. Importing reads the task from ZenTao into this week's
    // list; it never writes upstream. ``guarded()`` already holds the busy lock and has disabled the
    // button for the loading state, so ``disabled`` can not be read here (it is always true by now);
    // the in-flight guard is the lock plus the button's own loading marker set by importExisting().
    const nodeValue=$('#dialog-body [name=wizard_node]')?.value || '';
    const node=projectById(el.dataset.node || wizardNodeProfile[nodeValue] || '');
    return importExisting(id, node, el);
  }
  if (action==='project-sync') {
    if (el) { el.disabled=true; el.innerHTML=icon('sync')+'正在同步…'; }
    try {
      const result=await post('project-sync',{role:currentRole()});
      state=await load();
      projectList();
      const created=(result.created_products||[]).length+(result.created_nodes||[]).length;
      const warnings=(result.warnings||[]).length+(result.skipped||[]).length;
      notice(`已按禅道归属整理：新增 ${created} 个${created?'':'（已有项目和节点按禅道编号对应，未重复创建）'}，${(result.linked||[]).length} 项任务归入节点。`+(warnings?` 另有 ${warnings} 条提示。`:''), !created && warnings ? true : false);
    } catch (error) {
      notice(error.message,true);
    } finally {
      if (el?.isConnected) { el.disabled=false; el.innerHTML=icon('sync')+'同步禅道归属'; }
    }
    return;
  }
  if (action==='profile') return editProfile(id);
  if (action==='profile-sub') return editProfile('',{parent_id:id});
  if (action==='profile-finish' || action==='profile-archive' || action==='profile-reopen') {
    const p=projectById(id);
    if (!p) return;
    const label=projectLabel(p);
    const prompt={ 'profile-finish':`完结「${label}」？完结后不再出现在进行中的子项目里，可随时重新开启。`,
      'profile-archive':`归档「${label}」？一段时间没有相关任务的主项目可以归档，不再占用项目列表；可随时恢复。`,
      'profile-reopen':(p.status==='archived'?'恢复':'重新开启')+`「${label}」？`}[action];
    if (!confirm(prompt)) return;
    try {
      await post(action,{id,revision:p.revision});
    } catch (error) {
      // Blocked by unfinished bound tasks: the backend lists them.
      pop('无法' + (action==='profile-finish'?'完结':'归档'), `<p>${h(error.message)}</p>
        <p class="hint">请先在相关任务里推进到「完成」，或打开任务把「所属项目」改为其他项目后再试。</p>`,
        button('close','知道了','check','primary'),'blocked');
      return;
    }
    state=await load();
    query='';
    showProject(id);
    return notice({ 'profile-finish':'子项目已完结。','profile-archive':'项目已归档。','profile-reopen':'项目已恢复。' }[action]);
  }
  if (action==='task-create' || action==='zentao-create') {
    const form=$('#dialog-body');
    const values=formData(form);
    if (!values.name.trim()) throw new Error('请填写任务名称。');
    if (values.estimate && !(Number(values.estimate) >= 0)) throw new Error('请检查预计工时。');
    if (values.estStarted && values.deadline && values.estStarted > values.deadline) throw new Error('截止日期不能早于开始日期。');
    const profileId=id || (el.dataset.remoteId ? '' : openedProject);
    // A node taken straight from ZenTao (not bound here): its product / execution ride along so the
    // server can mirror them into the local tree once the task exists upstream.
    const remote=el.dataset.remoteId ? {product:el.dataset.productId, product_name:el.dataset.productName,
      execution_name:el.dataset.remoteName} : {};
    if (action==='zentao-create') {
      // Writing to ZenTao is upstream and visible to the whole team: always confirm first.
      if (!confirm(`将在禅道${remote.product?'执行':'项目'} #${id} 创建任务「${values.name.trim()}」并导入本周清单。\n指派给：${values.assignedTo || '自己'} · 预计 ${values.estimate || 0} 小时\n确认写入禅道？`)) return;
      const result=await post('zentao-create',{...values,project:id,day:state.week,...remote});
      closeModal(true);
      state=await load();
      await navigate('tasks','',true);
      // The imported task is bound to this sub project through its ZenTao project id.
      await openTask('zt-'+result.id);
      const binding=result.binding || {};
      return notice((result.message || '已在禅道创建任务。') + (binding.created ? ` 已自动归入「${remote.product_name || '产品'}」。` : '') + (binding.profile_id && !['frontend','backend'].some(side=>reposForSide(projectById(binding.profile_id),side).length) ? ' 本机目录可稍后在任务里补充。' : '') + (result.warnings||[]).join('；'));
    }
    // Local task: ZenTao-only fields are folded into the description so nothing is lost.
    const notes=[
      values.type && values.type!=='devel' ? `类型：${ZENTAO_TYPES[values.type]}` : '',
      values.pri ? `优先级：${values.pri}` : '',
      values.estimate ? `预计工时：${values.estimate} 小时` : '',
      values.deadline ? `截止日期：${values.deadline}` : '',
    ].filter(Boolean).join('\n');
    // A remote node without a local binding is bound first (by remote ID, through the normal merge
    // path) so the local task has a project to inherit from; no repositories are implied.
    let boundProfile=profileId;
    if (el.dataset.remoteId && !profileId) {
      const made=await post('node-bind',{role:currentRole(),id:el.dataset.remoteId, name:el.dataset.remoteName,
        product:el.dataset.productId, product_name:el.dataset.productName});
      boundProfile=made.profile_id || '';
      state=await load();
    }
    const body={name:values.name,profile_id:boundProfile,story_id:values.story_id || '',
      requirement:[notes,values.desc || ''].filter(Boolean).join('\n\n'),acceptance:values.acceptance || '',
      task_week:values.estStarted || state.week,inherit_skills:true,selected:[],resources:[],cases:[],routes:''};
    const result=await post('save',body);
    closeModal(true);
    await navigate('tasks','',true);
    task=result.task;
    acceptTask(result);
    return notice('任务已在本机创建。');
  }
  if (action==='story') return editStory(id);
  if (action==='remote-story') {
    const source=scopedRows(projectTasks(projectById(openedProject),true),openedScope).find(t=>t.key===id);
    if (source) return navigate('tasks',source.key);
    return;
  }
  if (action==='project-task' || action==='project-detail') {
    const profileId=openedProject;
    if (action==='project-detail') return navigate('tasks',id);
    // Story pre-selected: the direct ZenTao-style form (the story is passed along for local creation).
    if (id) return newTaskDialog(profileId,id);
    // Same entry as the project list / sub project rows: the 禅道产品 → 项目/执行 → 关联或新建 wizard.
    return taskWizard(profileId);
  }
  const story=action.startsWith('story-');
  const p=projectById(story?openedProject:id);
  if (action==='profile-delete' && !confirm(`移除「${p.project}」及项目中的需求？本地代码和禅道数据不受影响。`)) return;
  if (action==='story-delete' && !confirm('确认移除该需求？不会删除任务。')) return;
  // The project dialog carries per-side blocks; collect them into the flat shape the API expects.
  const dialog = $('#dialog-body');
  const values = action === 'profile-save'
    ? (dialog.querySelector('[name=sides]') ? projectConfigurationBody(dialog)
      : dialog.querySelector('.sub-branches') ? subProjectBody(dialog) : formData(dialog))
    : action.endsWith('-save') ? formData(dialog) : {};
  const result=await post(action,{...values,id:p?.id,revision:p?.revision,story_id:story?id:''});
  if (modal.open) closeModal(true);
  state=await load();
  query='';
  if (action==='profile-delete') showProfiles();
  else showProject(result.id);
}


/* New task wizard (研发): 禅道产品 → 禅道项目/执行 → 关联现有任务 or 新建任务.
   Products and executions come live from ZenTao (every product the account may see, with the
   executions under it), so the wizard is not limited to products that already have local tasks;
   the bound local profiles are only used to preselect and to label. The「现有任务」list is read
   live from ZenTao (my unfinished tasks in that execution / project, project-level tasks without
   an execution included) and importing one is an explicit click — nothing is written to ZenTao
   here. Every async read carries a version stamp so a slow old response never overwrites a newer
   selection. */
let wizardVersion = 0;
/* Node select value → bound local profile id (empty when that execution is not bound yet), kept
   current by the open wizard so the dispatcher can open the new-task form for the right project. */
let wizardNodeProfile = {};
/* Remote products / executions as read from ZenTao by the open wizard, plus the node names it
   offered, so the dispatcher can describe an unbound node when the task is created upstream. */
let wizardRemoteProducts = [];
let wizardNodeNames = {};
function remoteWizardProduct() {
  const id=$('#dialog-body [name=wizard_product]')?.value || '';
  return wizardRemoteProducts.find(p=>(p.profile_id||p.id)===String(id)) || null;
}
function nodeSelectName(value) {
  return wizardNodeNames[value] || $('#dialog-body [name=wizard_node] option[value="'+CSS.escape(value)+'"]')?.textContent || value;
}
function taskWizard(profileId='') {
  const seed=projectById(profileId);
  const productProfile=seed ? (seed.parent_id ? projectById(seed.parent_id) : seed) : null;
  const canZentao=Boolean(state.connections.zentao_ready);
  // Local fallback when ZenTao is not reachable: the bound tree still lets the user create a local task.
  const localProducts=mainProjects().filter(p=>p.product_id && p.status!=='archived');
  const nodesOfLocal=p=>subProjects(p.id).filter(s=>s.zentao_id && s.status!=='archived' && s.status!=='done');
  ++wizardVersion;
  wizardRemoteProducts=[];
  const productItems=localProducts.map(p=>[p.id,p.project+(p.release?' · '+p.release:'')]);
  const chosenProduct=productProfile?.product_id ? productProfile.id : (localProducts[0]?.id || '');
  pop('新增任务',
    `<div class="wizard-steps"><span class="done">1 · 选择产品</span><span class="done">2 · 选择项目 / 执行</span><span>3 · 关联或新建</span></div>
    <div class="grid"><label>禅道产品<select name="wizard_product">
        <option value="">选择禅道产品…</option>${productItems.map(([id,text])=>`<option value="${h(id)}" ${id===chosenProduct?'selected':''}>${h(text)}</option>`).join('')}</select></label>
      <label>禅道项目 / 执行<select name="wizard_node"></select></label></div>
    <p class="hint" id="wizard-tree-hint">${canZentao?'正在读取禅道产品与项目…':'禅道尚未连接，只能在本机创建任务；产品与项目来自本地绑定。'}</p>
    <div id="wizard-existing" class="stack small-gap"></div>
    <details class="wizard-new" ${canZentao?'':'open'}><summary>新建任务${canZentao?'（在禅道创建）':'（仅本机创建：禅道未连接或所选项目未绑定）'}</summary>
      <p class="hint">${canZentao?'填写后在禅道创建任务并自动导入本周清单；写入前会再次确认。':'当前只能在本机创建任务。连接禅道并绑定项目后即可直接在禅道创建。'}</p>
      <button type="button" class="primary" data-action="wizard-new-form" disabled>${icon('plus')}填写新任务</button>
    </details>`,
    button('close','取消'),'wizard');
  const body=$('#dialog-body');
  const productSelect=body.querySelector('[name=wizard_product]');
  const nodeSelect=body.querySelector('[name=wizard_node]');
  const host=()=>body.querySelector('#wizard-existing');
  const newForm=()=>body.querySelector('[data-action=wizard-new-form]');
  // Remote products / executions as read from ZenTao; empty until the tree arrives.
  let remoteProducts=[];
  const remoteProduct=()=>remoteProducts.find(p=>(p.profile_id||p.id)===String(productSelect.value||''));
  /* Nodes offered for a product: remote executions when the tree arrived (the bound local node
     when there is one), else the locally bound sub projects of that product. */
  const localProduct=product=>localProducts.find(p=>p.id===(product ? product.profile_id : productSelect.value));
  const nodeItems=product=>{
    if (product?.executions) return product.executions.map(e=>[e.id,e.name+(e.profile_id?'':'（未绑定）')]);
    const local=localProduct(product);
    return local ? nodesOfLocal(local).map(s=>[s.zentao_id,s.project]) : [];
  };
  /* The local profile a node value points at (see ``wizardNodeProfile``); empty when nothing is
     bound yet — the task is then created without a profile, bound later through 禅道归属. */
  const nodeProfileId=value=>wizardNodeProfile[value] || '';
  /* Button / list state follows the current node: nothing to do without one. */
  const recompute=()=>{
    const node=nodeSelect.value;
    if (newForm()) newForm().disabled=!node;
    if (!node && host()) host().innerHTML='<p class="hint">请选择禅道项目 / 执行。</p>';
  };
  const fillNodes=(items, selected='')=>{
    // Built from an array, not an object: ZenTao ids are numeric strings, and integer-like keys are
    // enumerated first by Object.entries — the empty「选择…」option would land at the end of the list.
    const pick=items.some(([id])=>id===selected)?selected:'';
    nodeSelect.innerHTML=`<option value="">选择项目 / 执行…</option>`+items.map(([id,text])=>`<option value="${h(id)}" ${id===pick?'selected':''}>${h(text)}</option>`).join('');
    nodeSelect.value=pick;
    wizardNodeNames=Object.fromEntries(items);
    // Remember which local profile each offered node stands for (bound executions only).
    const product=remoteProduct();
    wizardNodeProfile=Object.fromEntries(items.map(([id])=>{
      const remote=product?.executions?.find(e=>e.id===id);
      const local=localProduct(product);
      return [id, remote ? remote.profile_id : (local ? (nodesOfLocal(local).find(s=>s.zentao_id===id)?.id || '') : '')];
    }));
    recompute();
  };
  const loadExisting=async()=>{
    const node=nodeSelect.value;
    const stamp=++wizardVersion;
    const target=host();
    if (!target) return;
    if (!node) { recompute(); return; }
    if (!canZentao) { target.innerHTML='<p class="warning">禅道尚未连接，无法读取现有任务。可以切换项目 / 执行，或在下方新建任务。</p>'; return; }
    target.innerHTML='<p class="hint">正在读取禅道中指派给您的未完成任务…</p>';
    try {
      const product=remoteProduct()?.id || localProduct()?.product_id;
      const {tasks=[]}=await post('zentao-my-open',{execution:node,product,background:true});
      // A newer selection (or a reopened dialog) answered first: drop this response.
      if (stamp!==wizardVersion || !document.contains(target)) return;
      const imported=new Set(state.tasks.filter(t=>t.key?.startsWith('zt-')).map(t=>t.key.slice(3)));
      const fallbackName=projectLabel(localProduct(remoteProduct()) || {}) || '';
      target.innerHTML=tasks.length
        ? `<div class="wizard-list">${tasks.map(t=>`<div class="between wizard-row" data-remote="${h(t.id)}">
            <span class="wizard-row-main"><strong>#${h(t.id)} ${h(t.name)}</strong>
              <small>${h(t.execution_name || fallbackName)}${t.execution_id?'':' · 项目级任务（无执行）'}${t.deadline?' · 截止 '+h(t.deadline):''}${t.story?' · 需求：'+h(t.story):''}</small></span>
            ${imported.has(t.id)
              ? '<span class="badge">已导入</span>'
              : button('wizard-import','关联到我的任务','link','quiet',`${data(t.id)} data-node="${h(nodeProfileId(node))}"`)}</div>`).join('')}</div>`
        : '<p class="hint">该项目 / 执行下没有指派给您的未完成任务。可以切换项目 / 执行，或在下方新建任务。</p>';
    } catch (error) {
      if (stamp!==wizardVersion || !document.contains(target)) return;
      target.innerHTML=`<p class="warning">读取失败：${h(error.message)}</p>`;
    }
  };
  const hint=body.querySelector('#wizard-tree-hint');
  let catalogueWarning='';
  const chooseProduct=async(selected='')=>{
    const stamp=++wizardVersion;
    const product=remoteProduct();
    fillNodes([]);
    nodeSelect.disabled=false;
    if (product?.lazy) {
      nodeSelect.disabled=true;
      hint.textContent='正在读取所选产品的项目…';
      try {
        const result=await post('zentao-wizard-tree',{product:product.id});
        if (stamp!==wizardVersion || !nodeSelect.isConnected) return;
        product.executions=result.executions||[];
        product.lazy=false;
        product.error='';
      } catch (error) {
        if (stamp!==wizardVersion || !nodeSelect.isConnected) return;
        product.error=`项目列表读取失败，仅显示本地绑定。${error.message}`;
      }
      nodeSelect.disabled=false;
    }
    hint.textContent=product?.error || catalogueWarning;
    fillNodes(nodeItems(product),selected);
    loadExisting();
  };
  productSelect.addEventListener('change',()=>chooseProduct());
  nodeSelect.addEventListener('change',()=>{ recompute(); loadExisting(); });
  // Initial nodes from the local tree so the dialog is usable at once; the remote tree refines it.
  fillNodes(nodeItems(), seed?.parent_id ? seed.zentao_id : '');
  if (!canZentao) { if (host()) host().innerHTML='<p class="warning">禅道尚未连接，无法读取现有任务。</p>'; return; }
  (async()=>{
    try {
      const result=await post('zentao-wizard-tree',{catalog_only:true});
      if (!nodeSelect.isConnected) return;
      remoteProducts=(result.products||[]).filter(p=>p.id);
      wizardRemoteProducts=remoteProducts;
      catalogueWarning=(result.warnings||[]).join('；');
      const current=productSelect.value;
      const items=remoteProducts.map(p=>[p.profile_id||p.id,p.name+(p.profile_id?'':'（未绑定）')]);
      const pick=items.some(([id])=>id===current)?current:'';
      const previousNode=pick ? nodeSelect.value : '';
      productSelect.innerHTML=`<option value="">选择禅道产品…</option>`+items.map(([id,text])=>`<option value="${h(id)}" ${id===pick?'selected':''}>${h(text)}</option>`).join('');
      productSelect.value=pick;
      await chooseProduct(previousNode);
    } catch (error) {
      if (!nodeSelect.isConnected) return;
      catalogueWarning=`禅道产品列表读取失败，产品与项目来自本地绑定：${error.message}`;
      hint.textContent=catalogueWarning;
      loadExisting();
    }
  })();
}

/* The server rechecks this pair against the remote task before binding the import. */
async function importExisting(remoteId, node, el) {
  if (el) { el.disabled=true; el.textContent='正在关联…'; }
  try {
    const product=remoteWizardProduct();
    const project=$('#dialog-body [name=wizard_node]')?.value;
    const selection=product && project ? {product:product.id,product_name:product.name,project,
      execution_name:product.executions?.find(e=>e.id===project)?.name || node?.project} : undefined;
    const result=await post('sync',{links:String(remoteId),day:state.week,selection});
    if (!(result.keys||[]).length) throw new Error((result.warnings||[])[0] || '禅道没有返回该任务。');
    closeModal(true);
    state=await load();
    if (page==='profiles') { showProfiles(); }
    await navigate('tasks','',true);
    await openTask('zt-'+remoteId);
    if (result.warnings?.length) return notice(result.warnings.join('；'),true);
    notice(node ? `已关联「${projectLabel(node)}」的任务 #${remoteId}。` : `已关联禅道任务 #${remoteId}。`);
  } catch (error) {
    notice(error.message,true);
    if (el?.isConnected) { el.disabled=false; el.innerHTML=icon('link')+'关联到我的任务'; }
  }
}
/* New task: a ZenTao-style form. Same fields work for both targets —
   "仅本机创建" saves a local task, "在禅道创建" posts to ZenTao then imports it. */
const ZENTAO_TYPES = {devel:'开发',test:'测试',design:'设计',study:'研究',discuss:'讨论',affair:'事务',misc:'管理',story:'需求',install:'实施'};
async function newTaskDialog(profileId, storyId='', remote=null) {
  const p=projectById(profileId);
  const stories=p?.stories || [];
  const story=stories.find(s=>s.id===storyId);
  // ZenTao target: the bound sub project's id, or — for a node the wizard offered straight from
  // ZenTao — the remote execution id. Both post to the same create form; the latter also mirrors
  // the product / execution into the local tree once the task exists upstream.
  const zt=p?.zentao_id || remote?.id || '';
  const canZentao=Boolean(zt && state.connections.zentao_ready);
  const today=state.today || '';
  const defaultStart=today, defaultEnd=shiftDay(today,7);
  const storyChoices={'':'不关联',...choiceMap(stories,s=>s.title)};
  pop('新建任务' + (p?` · ${projectLabel(p)}`:remote?` · ${remote.name}（禅道 #${remote.id}）`:''),
    `<div class="grid">${input('name','任务名称',story?.title || '','本周要完成什么？','maxlength="500"')}
      ${select('type','任务类型',ZENTAO_TYPES,'devel')}</div>
    <div class="grid">${select('pri','优先级',{1:'1 · 最高',2:'2 · 较高',3:'3 · 普通',4:'4 · 较低'},3)}
      ${input('estimate','预计工时（小时）','','如 8 或 0.5','inputmode="decimal"')}
      ${canZentao?select('module','所属模块',{'0':'正在读取模块…'} , '0'):''}
      ${select('story_id','关联需求',storyChoices,story?.id || '')}</div>
    <div class="grid">${input('estStarted','开始日期',defaultStart,'','type="date"')}
      ${input('deadline','截止日期',defaultEnd,'','type="date"')}
      ${canZentao?input('assignedTo','指派给',state.connections.zentao_account || '','留空则指派给自己','maxlength="100"'):''}</div>
    ${canZentao?'':'<p class="hint">该子项目未绑定禅道项目或禅道尚未连接，只能在本机创建任务。绑定后即可直接在禅道创建。</p>'}
    ${remote?'<p class="hint">禅道创建后自动归入「'+h(remote.product_name)+'」下的「'+h(remote.name)+'」，本机目录可稍后补充。</p>':''}
    ${area('desc','任务描述',story?.requirement || '','目标、范围和注意事项',5,20000)}
    ${area('acceptance','验收条件',story?.acceptance || '','怎样算完成',3,8000)}
    <p class="hint">本机创建：工时、开始日期会记入任务，截止日期写入任务说明。禅道创建：所有字段按禅道任务提交，创建后自动导入本周清单。</p>`,
    button('close','取消')+
    button('task-create','仅本机创建','check','',`${data(profileId||'')}${remote?` data-remote-id="${h(remote.id)}" data-remote-name="${h(remote.name)}" data-product-id="${h(remote.product_id)}" data-product-name="${h(remote.product_name)}"`:''}`)+
    (canZentao?button('zentao-create','在禅道创建','external','primary',`${data(zt)} disabled${remote?` data-remote-id="${h(remote.id)}" data-remote-name="${h(remote.name)}" data-product-id="${h(remote.product_id)}" data-product-name="${h(remote.product_name)}"`:''}`):''),'task-create',true);
  $('[name=name]')?.focus();
  if (canZentao) {
    const sel=$('#dialog-body [name=module]');
    loadModules(zt,sel,$('[data-action=zentao-create]',modal),$('#dialog-body'));
  }
}
/* Module options come from ZenTao's create form; runs in the background so the dialog is usable at once. */
async function loadModules(zt, sel, submit, dialog) {
  try {
    const {modules={}}=await post('zentao-form',{project:zt});
    if (!document.contains(dialog)) return;
    sel.innerHTML=options({'0':'/',...modules},sel.value);
  } catch (error) {
    if (!document.contains(dialog)) return;
    sel.closest('label').hidden=true;
    // Without the module list ZenTao still accepts the root module (0), so allow submitting.
    $('.warning',modal).textContent=`未能读取禅道模块列表，将按根模块创建。${error.message}`;
  }
  if (submit) submit.disabled=false;
}
function taskIdentity(t) {
  const project=projectById(t.profile_id);
  const loose=t.profile_id?'':t.project || '';
  const mains=mainProjects();
  const groups=[['主项目',mains],...mains.map(m=>[m.project,subProjects(m.id)])];
  const orphan=state.profiles.filter(p=>p.parent_id && !projectById(p.parent_id));
  if (orphan.length) groups.push(['未分组',orphan]);
  // Opening a task is mostly: pick a label and confirm the window. Everything else lives below or in 配置与资料.
  const fromZentao = t.zentao_start || t.zentao_end;
  return `<div id="identity" class="stack small-gap">
    ${taskLabels(t)}
    <div class="grid schedule">
      ${input('start','开始日期',t.start || '','','type="date"')}
      ${input('end','结束日期',t.end || '','','type="date"')}
      ${t.week ? `<span class="field schedule-source"><span class="label">&nbsp;</span>
        <button type="button" class="quiet small" data-action="schedule-zentao" title="${h(fromZentao ? '禅道排期：' + (t.zentao_start || '?') + ' ~ ' + (t.zentao_end || '?') : '禅道未填写排期')}">从禅道获取</button></span>` : ''}
    </div>
    ${t.week?'':`<div class="grid">${input('name','任务名称',t.name,'本周要完成什么？','maxlength="500"')+
      input('task_week','所属周（任选一天）',t.task_week || state.week,'','type="date"')}</div>`}
    <div class="grid">${searchSelect('profile_id', '所属项目', [['', loose || (t.week?'自动匹配':'不关联项目')],
        ...groups.filter(([,items])=>items.length).flatMap(([label,items]) => Object.entries(choiceMap(items,projectLabel)).map(([value, text]) => [value, text, label]))],
        t.profile_id, '选择或搜索项目…')}
      ${select('story_id','关联需求',{'':t.week&& !t.story_id ? t.story || '未关联':'可选',...choiceMap(project?.stories || [],s=>s.title)},t.story_id)}</div>
      <div id="inherited-story"></div></div>`;
}
/* Task labels: 开发 / 修 Bug / 优化. ``dev`` and ``bug`` are exclusive (ticking one clears the other);
   ``optimize`` combines with either or stands alone. No label = no special handling. A "?" marker
   carries the rules as a tooltip and an inline line spells out the exclusivity. */
const LABEL_INFO = {
  dev: {name: '开发', help: '按需求和 UI 设计实现新功能。与「修 Bug」互斥。'},
  bug: {name: '修 Bug', help: '关联禅道 Bug，按「定位分析 → 修复代码 → 提交改动 → 回写禅道」依次进行，每步保留处理记录。与「开发」互斥。'},
  optimize: {name: '优化', help: '梳理并拆分代码，做更深入的代码改进。可单独使用，也可与开发 / 测试同时存在。'}
};
function taskLabels(t) {
  const chosen = t.labels || [];
  const marker = `<span class="label-help" tabindex="0" aria-label="标签说明" title="${h(Object.values(LABEL_INFO).map(x => x.name + '：' + x.help).join('\n'))}">?</span>`;
  return `<div class="field"><span class="label">任务标签 ${marker}</span>
    <div class="checks task-labels" id="task-labels">${Object.entries(LABEL_INFO).map(([id, x]) =>
      `<label class="tick label-${id}" title="${h(x.help)}"><input type="checkbox" name="labels" value="${id}" ${chosen.includes(id) ? 'checked' : ''}>${x.name}</label>`).join('')}</div>
    <small class="hint" id="label-hint">${labelHint(chosen)}</small></div>`;
}
function labelHint(chosen) {
  if (!chosen.length) return '不选标签则按普通任务处理，不附加额外要求。';
  return chosen.map(id => LABEL_INFO[id].name + '：' + LABEL_INFO[id].help).join(' ');
}
/* 涉及端 for a task: hidden when the project has a single side; a backend with several
   repositories also offers the repository. Both default to what the task already carries. */
/* Repositories a task on ``p`` may pick for ``side``: product blocks → sub project branch overrides →
   own extra rows. Resolved by the Vue bundle when present (same rules as the server), else the legacy
   backend-only fallback. Names are never used for matching. */
function reposForSide(p, side) {
  if (!p) return [];
  if (window.AIWFrontend?.effectiveRepos) return window.AIWFrontend.effectiveRepos(p, state.profiles, side);
  return side === 'backend' ? effectiveRepos(p) : (p.local_path ? [{name: p.project || '前端仓库', local_path: p.local_path, gitlab: p.gitlab, branch: p.branch}] : []);
}
const repoOptionLabel = (r, i) => window.AIWFrontend?.repoLabel ? window.AIWFrontend.repoLabel(r, i) : (r.name || r.local_path || '仓库 ' + (i + 1));
function sidePicker(project, t) {
  const sides = project ? sidesOf(project) : [];
  const current = t.side && sides.includes(t.side) ? t.side : sides[0];
  const repos = project ? reposForSide(project, current) : [];
  if (sides.length < 2 && repos.length < 2) return '';
  return `<div class="grid" id="side-picker">${sides.length > 1
      ? select('side', '涉及端', Object.fromEntries(sides.map(s => [s, SIDE_NAMES[s]])), current) : ''}
    ${repos.length > 1 ? select('repo_index', (current === 'backend' ? '后端' : '前端') + '仓库', Object.fromEntries(repos.map((r, i) => [String(i), repoOptionLabel(r, i) + (r.branch ? ' · ' + r.branch : '')])), String(t.repo_index || 0)) : ''}</div>`;
}
function updateContext(changedProject=false) {
  const form=$('#task-form'), f=form.elements;
  const p=projectById(f.profile_id.value);
  const stories=p?.stories || [];
  if (changedProject) f.story_id.innerHTML=options({'':'可选',...choiceMap(stories,s=>s.title)},'');
  const story=stories.find(s=>s.id===f.story_id.value);
  $('#inherited-story').innerHTML=story ? `<details class="source"><summary>沿用项目需求 · ${h(story.title)}</summary>
    ${['requirement','acceptance','design'].map(k=>story[k]?`<p>${h(story[k])}</p>`:'').join('')}</details>`:'';
  // 涉及端 / 仓库 pick which slice of the project configuration this task inherits.
  const sides = p ? sidesOf(p) : [];
  if (changedProject && $('#side-picker')) $('#side-picker').outerHTML = sidePicker(p, {side: sides[0], repo_index: 0});
  const side = f.side?.value || sides[0] || 'frontend';
  // Both sides resolve through the same product → sub project → task chain; the checkout and branch
  // come from the repository the admin bound, never from a name match.
  const repos = p ? reposForSide(p, side) : [];
  const repo = repos[+f.repo_index?.value || 0] || {};
  const base = {...inherited(p)};
  if (side === 'backend') {
    const backend = backendOf(p), defaults = backendOf(state.defaults), parent = backendOf(projectById(p.parent_id));
    Object.assign(base, {stack: backend.stack || parent.stack || defaults.stack || STACKS.backend[0],
      rules: backend.rules || parent.rules || defaults.rules || base.rules,
      local_path: repo.local_path || '', branch: repo.branch || defaults.branch || '', gitlab: repo.gitlab || ''});
  } else {
    Object.assign(base, {local_path: repo.local_path || base.local_path || '', branch: repo.branch || base.branch || '', gitlab: repo.gitlab || base.gitlab || ''});
  }
  const current=field=>f[field]?.value.trim() || base[field];
  const tool=current('tool');
  const mapping=f.repo?.value.trim();
  const source = repo.origin === 'sub' ? '子项目' : (repo.origin === 'task' ? '任务' : (repo.origin === 'product' ? '产品' : ''));
  $('#effective').textContent=[SIDE_NAMES[side],current('stack'),tools[tool],current('model'),
    (f.local_path?.value || mapping || base.local_path || '未选择代码目录') + (source && repos.length > 1 ? '（' + source + '）' : '')].filter(Boolean).join(' · ');
  f.tool.options[0].textContent='沿用 · '+tools[base.tool];
  $('#tool-info',form).textContent=toolHint(tool);
  for (const key of ['model','ide','branch','requirement','acceptance','design']) {
    const el=f[key];
    if (!el) continue;
    el.dataset.original ??= el.placeholder;
    const value=key==='branch' ? (repo.branch || base.branch) : (story?.[key] || base[key]);
    el.placeholder=value ? '沿用 · '+value.slice(0,120) : el.dataset.original;
  }
}
function setup(t) {
  return `${sidePicker(projectById(t.profile_id), t)}<div class="source"><strong>当前开发配置</strong><p id="effective"></p></div>
    ${driftRows(t)}
    <div><div class="between"><h3>${roles[currentRole()][0]} Skills</h3>${button('nav','管理规范','books','text',data('settings')+' data-section="skills"')}</div>
    <div id="checks" class="checks">${skillChecks(t)}</div>
    ${button('reset-skills','恢复个人默认','','text')}</div>
    ${area('routes','页面路由',t.routes.join('\n'),'每行一个路由或完整页面地址',2,3000)}
    <details class="task-overrides"><summary><span class="ov-icon">${icon('settings')}</span><span>高级配置<small>分支、AI 工具等 · 默认沿用项目配置，仅例外时修改</small></span></summary>
    <div class="stack"><p>技术栈、代码仓库、开发约定都来自项目，这里只改本任务例外的那几项；清空后恢复沿用项目。</p>
    ${t.week ? `<div class="inline">${input('repo','工时关联仓库（可选）',t.mapping?.repo,'相对代码根目录的仓库名','list="repos"')}<datalist id="repos"></datalist>${button('repos','读取仓库')}</div>` : ''}
    ${configurationFields(t, projectValues(t))}</div></details>`;
}
/* What the project says for the per-task fields, used as the placeholder of an empty input. */
function projectValues(t) {
  const out = {...(t.project_values || {})};
  if (!out.branch && t.repos?.length) out.branch = t.repos[t.repo_index || 0]?.branch || '';
  return out;
}
function askForDevelopment() {
  const missing=[];
  if (!task.requirement && !task.description && !task.story_spec) missing.push(area('requirement','这次需要开发什么？','','描述要实现的效果',3,24000));
  if (!task.acceptance && !task.story_verify) missing.push(area('acceptance','怎样算完成？','','写明验收条件',2));
  if (!task.local_path && !task.mapping) missing.push(folderField('local_path','在哪个代码目录开发？','','选择本机 Git 工作区'));
  if (!missing.length) return false;
  pop('本地 AI 开发',`<p>补充以下信息后即可核对任务说明。本次填写将保存到当前任务。</p>${missing.join('')}`,
    button('preview-only','仅查看说明')+button('complete-context','继续','arrow','primary'),'missing');
  return true;
}
