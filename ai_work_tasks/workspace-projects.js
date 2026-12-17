'use strict';

let openedProject = '';
const projectById = id => state.profiles.find(p => p.id === id);
const projectLabel = p => [p.project, p.release].filter(Boolean).join(' · ');
const projectTasks = p => state.tasks.filter(t => !t.archived && t.profile_id === p.id);
const projectPeriod = p => [p.start || '未定', p.end || '未定'].join(' 至 ');
const taskWeek = t => t.task_week || t.week || t.updated?.slice(0,10) || '';
const choiceMap = (list, label) => Object.fromEntries(list.map(item=>[item.id,label(item)]));
function inherited(p={}) {
  // Sub projects fall back to their main project before personal defaults.
  const chain=[projectById(p.parent_id) || {}, p];
  const out = {tool:'codex', ...state.defaults};
  for (const item of chain) for (const [key,value] of Object.entries(item)) if (value) out[key]=value;
  return out;
}
function configurationFields(values, base, level) {
  const global = level==='defaults';
  const fallback = (k,text) => base[k] || text;
  const choices = global ? tools : {'':'沿用 · '+tools[base.tool || 'codex'], ...tools};
  return `<div class="grid">
    ${input('stack','主要技术栈',values.stack,fallback('stack','Vue、Java、Python…'),'list="stacks" maxlength="200"')}
    <datalist id="stacks"><option>Vue</option><option>Java</option><option>Python</option><option>React</option></datalist>
    ${input('ide','开发软件',values.ide,fallback('ide','WebStorm、IDEA…'),'maxlength="100"')}</div>
    ${folderField('local_path','本地代码目录',values.local_path,fallback('local_path','选择 Git 仓库或项目子目录'))}
    ${global?'':`<div class="grid">${input('release','项目版本',values.release,base.release || '可选','maxlength="100"')}
      ${input('gitlab','GitLab 项目链接',values.gitlab,base.gitlab || 'https://…','maxlength="1500"')}</div>
      <div class="inline">${input('branch','目标分支',values.branch,base.branch || '默认当前分支','list="branches" maxlength="180"')}
      <datalist id="branches"></datalist>${button('branches','读取分支','branch')}</div>`}
    <div class="grid">${select('tool','本地 AI 工具',choices,values.tool || (global?'codex':''))}
      ${input('model','模型',values.model,base.model || '使用工具默认模型','maxlength="100"')}</div>
    <p class="hint" id="tool-info">${toolHint(values.tool || base.tool || 'codex')}</p>
    ${global?'':area('rules','开发约定',values.rules,base.rules || '目录结构、检查命令和代码规范',2,6000)}`;
}
async function showDefaults() {
  const d=state.defaults;
  if (!library) await readLibrary();
  $('#content').innerHTML=`<form id="defaults" class="page settings-page">
    <section class="settings stack"><h2>日常开发</h2>
      <p>设置一次，所有项目和每周新增任务都会沿用。项目或任务里单独填写的值优先。</p>
      ${configurationFields(d,{},'defaults')}</section>
    <section class="settings stack"><h2>${roles[currentRole()][0]}默认 Skills</h2>
      <div class="checks">${skillChecks({skills:d.skills || {}})}</div></section></form>`;
}
function showProfiles() {
  openedProject='';
  $('.page-head h1').textContent='项目';
  $('.page-head .actions').innerHTML=button('profile','新建项目','plus','primary');
  $('#content').innerHTML=`<div class="page"><div class="between">${search('搜索项目、版本或技术栈')}
    ${button('nav','个人配置','code','quiet',data('defaults'))}</div><div class="stack" id="project-list"></div></div>`;
  projectList();
}
function projectCard(p) {
  const rows=projectTasks(p), config=inherited(p);
  return `<article class="tile dev project-tile" data-project="${h(p.id)}">
    <div class="between"><i>${icon('folder')}</i><small>${h(p.release)}</small></div>
    <h3>${h(p.project)}</h3><p>${h(p.start || p.end ? projectPeriod(p) : '未设置周期')}</p>
    <div class="path">${icon('code')}${h(config.stack || '未指定技术栈')} · ${h(tools[config.tool])}</div>
    <div class="between"><small>${rows.length} 项任务 · 本周 ${rows.filter(t=>taskWeek(t)===state.week).length} 项</small>
      ${button('project-open','进入项目','chevron','text',data(p.id))}</div></article>`;
}
function projectList() {
  const unmatched=new Map();
  for (const t of state.tasks) {
    if (!t.profile_id && !t.archived && t.project) unmatched.set(t.project_id || t.project,t);
  }
  const needle=query.trim().toLowerCase();
  const matches = p => [p.project,p.release,p.stack].join(' ').toLowerCase().includes(needle);
  const hit = p => matches(p) || subProjects(p.id).some(matches);
  const projects=mainProjects().filter(hit);
  const unbound=[...unmatched.values()].filter(t => [t.project].join(' ').toLowerCase().includes(needle));
  const empty=projects.length?'':blank(query?'未找到项目':'建立第一个主项目',
    '主项目对应本地的大项目（如 Gridview、SACP、Fabricview），子项目挂在主项目下，可绑定各自的禅道版本。',
    button('profile','新建主项目','plus','primary'),'dev');
  $('#project-list').innerHTML=`<div class="cards">${projects.map(p=>{
    const subs=subProjects(p.id).filter(matches);
    return `<div class="project-group" data-project="${h(p.id)}">${projectCard(p)}
      <div class="sub-projects">${subs.map(s=>{
        const rows=projectTasks(s);
        return `<button type="button" class="sub-project" data-action="project-open" ${data(s.id)}>
          <span class="tree"></span><i>${icon('branch')}</i><span class="sub-body"><strong>${h(s.project)}</strong>
          <small>${h(s.release || '未设版本')}${s.zentao_id?' · 禅道 #'+h(s.zentao_id):''} · ${rows.length} 项任务</small></span>
          ${mini('profile','子项目设置','settings',data(s.id))}${icon('chevron')}</button>`;
      }).join('')}${button('profile-sub','＋ 新建子项目','plus','text',data(p.id))}</div>
    </div>`;
  }).join('')}</div>
    ${unbound.length?`<section class="settings stack"><h2>待关联项目</h2>${unbound.map(t=>`<div class="between">
      <span>${h(t.project)} ${t.project_id?' · 禅道 #'+h(t.project_id):''}</span>${button('project-bind','建立项目','plus','',data(t.key))}</div>`).join('')}</section>`:''}
    ${empty}`;
}
function showProject(id) {
  const p=projectById(id);
  if (!p) return showProfiles();
  openedProject=id;
  const cfg=inherited(p);
  const parent=projectById(p.parent_id);
  $('.page-head h1').textContent=parent?`${parent.project} · 子项目`:'项目';
  $('.page-head .actions').innerHTML=button('project-list','全部项目','back','quiet')+
    button('profile','项目设置','settings','',data(id))+
    (parent?'':button('profile-sub','新建子项目','plus','',data(id)))+
    button('project-task','新建任务','plus','primary');
  const rows=projectTasks(p);
  const stories=p.stories || [];
  const weeks=[...new Set(rows.flatMap(t=>t.weeks || [taskWeek(t)]).filter(Boolean))].sort().reverse();
  const remote=[...new Set(rows.filter(t=>t.week && !t.story_id && t.story).map(t=>t.story))];
  $('#content').innerHTML=`<div class="page project-page">
    <section class="settings stack small-gap"><div class="between"><h2>${h(projectLabel(p))}</h2>
      <small>${h(p.start || p.end ? projectPeriod(p) : '')}</small></div>
      ${parent?`<p class="parent-line">${icon('folder')}所属主项目
        <button type="button" class="link" data-action="project-open" ${data(parent.id)}>${h(parent.project)}</button></p>`:''}
      <p>${h([cfg.stack,tools[cfg.tool],cfg.model,cfg.branch,cfg.local_path].filter(Boolean).join(' · '))}</p></section>
    <section class="settings stack small-gap"><div class="between"><h2>需求</h2>${button('story','新建需求','plus','text')}</div>
      ${stories.map(s=>`<div class="between project-line">
        <div><strong>${h(s.title)}</strong><p>${rows.filter(t=>t.story_id===s.id).length} 项任务</p></div>
        <div class="actions">${button('project-task','建任务','plus','',data(s.id))+mini('story','编辑需求','pen',data(s.id))+mini('story-delete','移除需求','trash',data(s.id))}</div></div>`).join('')}
      ${remote.map(title=>`<div class="between project-line"><span>${h(title)}</span>${button('remote-story','查看关联任务','chevron','text',data(title))}</div>`).join('')}
      ${!stories.length&&!remote.length?'<p>需求说明、验收条件和设计可供不同周的任务复用。</p>':''}</section>
    <section class="settings stack small-gap"><div class="between"><h2>任务 · ${rows.length}</h2>
       <select id="week-filter" aria-label="按周查看任务"><option value="">全部周次</option>${weeks.map(w=>`<option value="${h(w)}">${w===state.week?'本周 · ':''}${h(w)} 起</option>`).join('')}</select></div>
       <div id="project-rows"></div></section></div>`;
  projectRows();
}
function projectRows(week='',story='') {
  const rows=projectTasks(projectById(openedProject)).filter(t=>(!week || taskWeek(t)===week || t.weeks?.includes(week)) && (!story || t.story===story));
  $('#project-rows').innerHTML=rows.sort((a,b)=>taskWeek(b).localeCompare(taskWeek(a))).map(t=>
    `<button type="button" class="project-row" data-action="project-detail" ${data(t.key)}>
      <small>${h(week || taskWeek(t) || '未设周次')}</small><span>${h(t.name)}<small>${h(t.story || (t.week?'禅道 #'+t.id:'本机任务'))}</small></span>
      ${stageTag(t.stage)}${icon('chevron')}</button>`).join('') || '<p>暂无任务，可以从上方需求创建。</p>';
}
const mainProjects = () => state.profiles.filter(p => !p.parent_id);
const subProjects = parent => state.profiles.filter(p => p.parent_id === parent);
function editProfile(id, source={}) {
  const p=projectById(id) || {project:source.project,zentao_id:source.project_id,parent_id:source.parent_id || ''};
  const parents=mainProjects().filter(item => item.id !== id);
  pop(id?'项目设置':p.parent_id?'新建子项目':'新建项目',
    `<div class="grid">${input('project',p.parent_id?'子项目名称':'项目名称',p.project,
        p.parent_id?'例如：智算一体化 2.3':'主项目或子项目名称，与禅道项目名称一致可自动关联','maxlength="200"')}
      ${select('parent_id','所属主项目',{'':p.parent_id?'':'无 · 作为主项目',...choiceMap(parents,item=>item.project)},p.parent_id)}</div>
    <p class="hint">${p.parent_id?'子项目沿用主项目的开发配置，可单独绑定禅道项目和版本。'
      :parents.length?'不选主项目即作为主项目（如 Gridview、SACP、Fabricview）；选择后成为它的子项目。'
      :'还没有主项目。直接保存即创建主项目，之后可在主项目下新建子项目（如 SACP 智算一体化 x.x）。'}</p>
    <div class="grid">${input('zentao_id','禅道项目编号',p.zentao_id,'可选，优先按编号匹配')}</div>
    <div class="grid">${input('start','开始日期',p.start,'','type="date"')+input('end','结束日期',p.end,'','type="date"')}</div>
    <h3>项目开发配置</h3><p class="hint">${p.parent_id?'留空沿用主项目，再沿用个人配置。':'留空沿用个人配置，以下设置适用于项目各周的任务。'}</p>
    ${configurationFields(p,inherited(),'project')}`,
    (id?button('profile-delete','移除项目','trash','quiet',data(id)):'')+button('close','取消')+
     button('profile-save','保存项目','check','primary',data(id||'')),'profile',true);
}
function editStory(id) {
  const s=(projectById(openedProject).stories || []).find(item=>item.id===id) || {};
  pop(id?'编辑需求':'新建需求',input('title','需求名称',s.title,'输入需求名称','maxlength="300"')+
    area('requirement','需求说明',s.requirement,'说明适用场景和目标',4,24000)+area('acceptance','验收条件',s.acceptance,'写明操作和预期结果')+
    area('design','设计说明',s.design,'可填写 Figma 链接和设计要点',2),
    button('close','取消')+button('story-save','保存需求','check','primary',data(id||'')),'story',true);
}
async function projectAction(action,id) {
  if (action==='defaults-save') {
    const form=$('#defaults'), body=formData(form);
    if (!library.error) body.selected=new FormData(form).getAll('selected');
    await post(action,{...body,revision:state.defaults.revision});
    state=await load();
    markDirty(false);
    await showDefaults();
    return notice('个人配置已保存。');
  }
  if (action==='project-list') return showProfiles();
  if (action==='project-open') return showProject(id);
  if (action==='project-bind') return editProfile('',state.tasks.find(t=>t.key===id));
  if (action==='profile') return editProfile(id);
  if (action==='profile-sub') return editProfile('',{parent_id:id});
  if (action==='story') return editStory(id);
  if (action==='remote-story') {
    const source=projectTasks(projectById(openedProject)).find(t=>t.week && t.story===id);
    if (source) return navigate('tasks',source.key);
    return;
  }
  if (action==='project-task' || action==='project-detail') {
    const profileId=openedProject;
    if (action==='project-detail') return navigate('tasks',id);
    await navigate('tasks','',true);
    return openTask('',profileId,id);
  }
  const story=action.startsWith('story-');
  const p=projectById(story?openedProject:id);
  if (action==='profile-delete' && !confirm(`移除「${p.project}」及项目中的需求？本地代码和禅道数据不受影响。`)) return;
  if (action==='story-delete' && !confirm('确认移除该需求？不会删除任务。')) return;
  const values=action.endsWith('-save') ? formData($('#dialog-body')) : {};
  const result=await post(action,{...values,id:p?.id,revision:p?.revision,story_id:story?id:''});
  if (modal.open) closeModal(true);
  state=await load();
  query='';
  if (action==='profile-delete') showProfiles();
  else showProject(result.id);
}


function taskIdentity(t) {
  const project=projectById(t.profile_id);
  const loose=t.profile_id?'':t.project || '';
  const mains=mainProjects();
  const groups=[['主项目',mains],...mains.map(m=>[m.project,subProjects(m.id)])];
  const orphan=state.profiles.filter(p=>p.parent_id && !projectById(p.parent_id));
  if (orphan.length) groups.push(['未分组',orphan]);
  return `<div id="identity" class="stack small-gap">
    ${t.week?'':`<div class="grid">${input('name','任务名称',t.name,'本周要完成什么？','maxlength="500"')+
      input('task_week','所属周（任选一天）',t.task_week || state.week,'','type="date"')}</div>`}
    <div class="grid"><label>所属项目<select name="profile_id">
        <option value="">${h(loose || (t.week?'自动匹配':'不关联项目'))}</option>
        ${groups.filter(([,items])=>items.length).map(([label,items])=>`<optgroup label="${h(label)}">${options(choiceMap(items,projectLabel),t.profile_id)}</optgroup>`).join('')}</select></label>
      ${select('story_id','关联需求',{'':t.week&& !t.story_id ? t.story || '未关联':'可选',...choiceMap(project?.stories || [],s=>s.title)},t.story_id)}</div>
      <div id="inherited-story"></div></div>`;
}
function updateContext(changedProject=false) {
  const form=$('#task-form'), f=form.elements;
  const p=projectById(f.profile_id.value);
  const stories=p?.stories || [];
  if (changedProject) f.story_id.innerHTML=options({'':'可选',...choiceMap(stories,s=>s.title)},'');
  const story=stories.find(s=>s.id===f.story_id.value);
  $('#inherited-story').innerHTML=story ? `<details class="source"><summary>沿用项目需求 · ${h(story.title)}</summary>
    ${['requirement','acceptance','design'].map(k=>story[k]?`<p>${h(story[k])}</p>`:'').join('')}</details>`:'';
  const base=inherited(p);
  const current=field=>f[field].value.trim() || base[field];
  const tool=current('tool');
  const repo=f.repo?.value.trim();
  $('#effective').textContent=[current('stack'),tools[tool],current('model'),f.local_path.value || repo || base.local_path || '未选择代码目录'].filter(Boolean).join(' · ');
  f.tool.options[0].textContent='沿用 · '+tools[base.tool];
  $('#tool-info',form).textContent=toolHint(tool);
  for (const key of ['stack','model','ide','branch','local_path','rules','gitlab','release','requirement','acceptance','design']) {
    const el=f[key];
    el.dataset.original ??= el.placeholder;
    const value=story?.[key] || base[key];
    el.placeholder=value ? '沿用 · '+value.slice(0,120) : el.dataset.original;
  }
}
function setup(t) {
  const values=t.overrides || {};
  return `<div class="source"><strong>当前开发配置</strong><p id="effective"></p></div>
    <div><div class="between"><h3>${roles[currentRole()][0]} Skills</h3>${button('nav','管理规范','books','text',data('skills'))}</div>
    <div id="checks" class="checks">${skillChecks(t)}</div>
    ${button('reset-skills','恢复个人默认','','text')}</div>
    ${area('routes','页面路由',t.routes.join('\n'),'每行一个路由或完整页面地址',2,3000)}
    <details><summary>调整本任务的配置</summary>
    <div class="stack"><p>仅修改本次例外，清空后恢复项目或个人默认值。</p>
    ${t.week ? `<div class="inline">${input('repo','工时关联仓库（可选）',t.mapping?.repo,'相对代码根目录的仓库名','list="repos"')}<datalist id="repos"></datalist>${button('repos','读取仓库')}</div>` : ''}
    ${configurationFields(values,{},'task')}</div></details>`;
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
