"""Personal pipeline. ZenTao fields stay upstream-owned; decisions stay on this device."""
from datetime import date
import re
from urllib.parse import urlsplit

from . import pipeline, workspace_ai as ai, workspace_connections as connections, workspace_skills as skills
from .runtime import atomic, json_text, now
from .work_tasks import TaskStore, clean, monday, parse_resources, parse_routes, serial, task_configuration
from .work_task_evidence import local_project
from .work_task_plan import repo_catalog
from .project_settings import PROFILE, STORY, read_workspace, resolve, code_task
from .zentao_projects import project_id as zentao_project_id, ZenTaoProjects
from .workspace_auth import user_directory

ROLES = tuple(ai.INSTRUCTIONS) + ('admin',)
STAGES = ('product', 'ui', 'dev', 'qa', 'release', 'done')
LABELS = dict(zip(STAGES, ('需求', '设计', '研发', '测试', '待发布', '已发布')))
FIELDS = {**PROFILE, **STORY,
          'environment': 1000, 'evidence': 10000, 'feedback': 6000, 'name': 500, 'project': 200}
ASSETS = {'/workspace': ('workspace.html', 'text/html'),
          '/workspace.js': ('workspace.js', 'text/javascript'),
          '/workspace-projects.js': ('workspace-projects.js', 'text/javascript'),
          '/workspace.css': ('workspace.css', 'text/css'),
          '/theme.js': ('theme.js', 'text/javascript'),
          '/pwa.js': ('pwa.js', 'text/javascript'),
          '/sw.js': ('sw.js', 'text/javascript'),
          '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
          '/icons/icon-192.png': ('icons/icon-192.png', 'image/png'),
          '/icons/icon-512.png': ('icons/icon-512.png', 'image/png'),
          '/icons/icon-maskable-512.png': ('icons/icon-maskable-512.png', 'image/png')}


def field(body, key, size):
    return clean(body.get(key, ''), size, f'请检查 {key}，最多 {size} 字。')


def verify_url(value):
    url = urlsplit(value)
    if value and (url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password):
        raise ValueError('请填写有效的网页链接，地址中不要包含凭据。')


def profile(body):
    values = {k: field(body, k, size) for k, size in PROFILE.items()}
    if values['tool'] and values['tool'] not in ai.TOOLS:
        raise ValueError('请选择有效的 AI 工具。')
    verify_url(values['gitlab'])
    if values['branch'] and not re.fullmatch(r'[\w./-]+', values['branch']):
        raise ValueError('请检查分支名称。')
    return values


def steps(body):
    cases = body.get('cases', [])
    if not isinstance(cases, list) or len(cases) > 80:
        raise ValueError('每个任务最多支持 80 个验收项。')
    result = []
    for item in cases:
        if not isinstance(item, dict) or item.get('status') not in ('pending', 'pass', 'fail'):
            raise ValueError('请检查验收结果。')
        title = field(item, 'title', 1500)
        if not title:
            raise ValueError('请填写用例内容或移除空行。')
        result.append(dict(title=title, status=item['status'], actual=field(item, 'actual', 2000)))
    return result


def history(work, role, text):
    records = work.setdefault('history', [])
    records.insert(0, {'role': role, 'text': text, 'time': now().isoformat(timespec='seconds')})
    del records[150:]


def requirements_ready(item):
    return ((item.get('acceptance') or item.get('story_verify'))
            and (item.get('requirement') or item.get('description') or item.get('story_spec')))


class Workspace:
    def __init__(self, root, runs):
        self.root = root
        self.path = root / 'workspace.json'
        self.store = TaskStore(root)
        self.runs = runs

    def read(self, user=None):
        """Read the caller's workspace. In legacy local mode (no users yet)
        everything stays in <root>/workspace.json; after signup each user
        gets an isolated directory, while company-level profiles remain shared."""
        if user and user.get('role') != 'admin' and user.get('id'):
            folder = user_directory(self.root, user['id'])
            local = read_workspace(folder)
            local.setdefault('profiles', {})
            # Company projects come from the shared admin workspace so every
            # execution role sees the same project list.
            company = read_workspace(self.root)
            local['profiles'] = company.get('profiles', {})
            return local
        return read_workspace(self.root)

    def write_path(self, user=None):
        if user and user.get('role') != 'admin' and user.get('id'):
            return user_directory(self.root, user['id']) / 'workspace.json'
        return self.path

    def records(self, local, data):
        records = {key: ('', task) for key, task in local['tasks'].items()}
        for week, bucket in sorted(data.items()):
            for key, task in bucket['tasks'].items():
                ident = 'zt-' + key
                if task.get('active', True):
                    records[ident] = week, task
                else:
                    records.pop(ident, None)
        return records

    def view(self, local, data, key, week, task):
        work = task.get('workspace', {})
        item = {k: '' for k in FIELDS}
        item.update(stage='dev', tool='codex', resources=[], routes=[], skills={}, cases=[],
                    archived=False, history=[], attachments=[])
        item.update({k: v for k, v in task.items() if k != 'workspace'})
        item.update(work)
        item.update(self.summary(local, key, week, task))
        item.update(resolve(local, task))
        item['skills'] = {**local.get('defaults', {}).get('skills', {}), **item['skills']}
        if work.get('git_source') and work['git_source'] != self.git_source(item):
            item.pop('baseline', None)
            item.pop('inspection', None)
        files = self.store.attachments(data, task['id']) if week else item['attachments']
        item['attachments'] = [dict(file, path=str(self.store.materials.file(task['id'], file))) for file in files]
        item['revision'] = ai.digest(item)
        item['inherit_skills'] = local['role'] not in work.get('skills', {})
        return item

    @staticmethod
    def git_source(item):
        return [item['local_path'], item['branch'], item['release'], item.get('mapping')]

    @staticmethod
    def summary(local, key, week, task):
        work = task.get('workspace', {})
        config = resolve(local, task)
        return dict(key=key, id=task['id'], week=week, task_week=week or work.get('task_week', ''),
                    name=task.get('name', ''), project_id=task.get('project_id', ''),
                    profile_id=config['profile_id'], story_id=config['story_id'], story=config['story'],
                    project=config.get('project', task.get('project', '')), deadline=task.get('deadline', ''),
                    status=task.get('status', ''), stage=work.get('stage', 'dev'),
                    release=config['release'], archived=work.get('archived', False),
                    updated=work.get('updated', ''))

    def state(self, summary=False, user=None):
        local = self.read(user)
        role = local['role'] if not user else user['role']
        data = self.store.read() if role or not summary else {}
        records = self.records(local, data) if role or not summary else {}
        tasks = [self.summary(local, key, *record) if summary else self.view(local, data, key, *record)
                 for key, record in records.items()]
        # Keep a single editable task while making earlier weeks discoverable in its project.
        if summary:
            by_key = {item['key']: item for item in tasks}
            for week, bucket in sorted(data.items()):
                for key, stored in bucket['tasks'].items():
                    item = by_key.get('zt-' + key)
                    if item and stored.get('active', True) and item['profile_id'] == resolve(local, stored)['profile_id']:
                        item.setdefault('weeks', []).append(week)
        tasks.sort(key=lambda t: (t.get('updated', '')[:10] or t['week'], t.get('updated', ''),
                                  t['id'].zfill(10)), reverse=True)
        library = None
        if role and role in ai.INSTRUCTIONS and not summary:
            try:
                library = skills.skills_state(self.root, role)
            except (ValueError, OSError) as error:
                library = dict(role=role, directory='', shared=True, skills=[], deleted=[], error=str(error))
        return dict(today=now().date().isoformat(), week=monday(now().date()).isoformat(),
                    tasks=tasks, role=role, defaults=local.get('defaults', {}),
                    profiles=list(local['profiles'].values()), library=library,
                    connections=connections.settings(self.root), directory=str(self.root), runs=self.runs.state(summary),
                    user=dict(id=user['id'], account=user['account'], name=user['name'], role=user['role']) if user else None)

    def record(self, local, data, key):
        record = self.records(local, data).get(key)
        if not record:
            raise ValueError('任务已移出工作台，请刷新。')
        return record

    def board_tasks(self):
        """Flatten task + weekly worklog numbers for the home dashboard."""
        local = self.read()
        data = self.store.read()
        rows = []
        for key, (week, task) in self.records(local, data).items():
            work = task.get('workspace', {})
            if work.get('archived'):
                continue
            stage = work.get('stage', 'dev')
            rows.append({'key': key, 'name': task.get('name', '') or work.get('name', ''),
                         'stage': stage, 'week': week, 'updated': work.get('updated', '')[:10],
                         'status': task.get('status', '')})
        hours = {}
        for start, bucket in data.items():
            for log in bucket['logs'].values():
                hours[log['date']] = round(hours.get(log['date'], 0) + log['hours'], 2)
            for day, draft in bucket['days'].items():
                pending = sum(row['status'] != 'written' for row in draft['rows'])
                if pending:
                    hours[day] = hours.get(day, 0)
        return {'rows': rows[:200], 'hours': hours}

    def attachment(self, key, ident):
        data = self.store.read()
        week, task = self.record(self.read(), data, key)
        files = self.store.attachments(data, task['id']) if week else task.get('attachments', [])
        item = next((row for row in files if row['id'] == ident), None)
        if not item:
            raise ValueError('该附件已移除。')
        return self.store.materials.file(task['id'], item)

    def upload(self, body, stream, length, filename):
        with self.store.materials.stage(stream, length, filename) as staged:
            return self.action('attachment-add', body, staged=staged)

    def save_task(self, local, data, task, item, body, role):
        fields = profile(body)
        for key in ('requirement', 'acceptance', 'design', 'evidence', 'feedback', 'environment'):
            fields[key] = field(body, key, FIELDS[key])
        fields['cases'] = steps(body)
        ids = body.get('selected', [])
        fields['skills'] = dict(task.get('workspace', {}).get('skills', {}))
        if body.get('inherit_skills') or 'selected' not in body:
            fields['skills'].pop(role, None)
        else:
            fields['skills'][role] = [s['id'] for s in skills.selected_skills(self.root, role, ids)]
        fields['profile_id'] = field(body, 'profile_id', 64) if 'profile_id' in body else item['profile_id']
        fields['story_id'] = field(body, 'story_id', 64)
        project = local['profiles'].get(fields['profile_id'], {})
        if fields['profile_id'] and not project:
            raise ValueError('项目已被移除，请重新选择。')
        if fields['story_id'] and not any(s['id'] == fields['story_id'] for s in project.get('stories', [])):
            raise ValueError('该需求不属于当前项目，请重新选择。')
        path = fields.pop('local_path')
        resources = parse_resources(body.get('resources', []))
        routes = field(body, 'routes', 3000)
        if item['week']:
            week = data[item['week']]
            repo = field(body, 'repo', 450)
            self.store.save_configuration(week, task['id'], {
                'expected': task_configuration(task), 'repo': repo, 'local_path': path,
                'code_version': fields['branch'] if repo else '', 'resources': resources, 'routes': routes,
            })
            if repo:
                fields.pop('branch')
        else:
            if path and path != task.get('local_path'):
                path = str(local_project(path)[0])
            name = field(body, 'name', FIELDS['name'])
            if not name:
                raise ValueError('请填写任务名称。')
            day = date.fromisoformat(body['task_week']) if body.get('task_week') else now().date()
            fields['task_week'] = monday(day).isoformat()
            task.update(name=name, project=project.get('project') or field(body, 'project', FIELDS['project']),
                        local_path=path, resources=resources, routes=parse_routes(routes))
        work = task.setdefault('workspace', {})
        if not item['week'] and not work:
            work['stage'] = role
            history(work, role, '创建本机任务')
        work.update(fields)
        current = resolve(local, task)
        current['mapping'] = task.get('mapping')
        if self.git_source(current) != self.git_source(item):
            if item['week']:
                self.store.check_finish_source(week, task['id'])
            work.pop('baseline', None)
            work.pop('inspection', None)

    def transition(self, work, item, role, body):
        note = field(body, 'note', 1500)
        target = body.get('target')
        current = item['stage']
        if target not in STAGES or current == target:
            raise ValueError('请选择下一步。')
        back = STAGES.index(target) < STAGES.index(current)
        if not back and STAGES.index(target) != STAGES.index(current) + 1:
            raise ValueError('请按顺序审核各阶段。')
        if back and not note:
            raise ValueError('请写明退回原因或待补充内容。')
        if not back:
            if role != ('qa' if current == 'release' else current):
                raise ValueError('请切换到当前阶段的角色后再审核。')
            if current in ('product', 'dev') and not requirements_ready(item):
                raise ValueError('请补齐需求说明和验收条件。')
            figma = any((urlsplit(link).hostname or '').lower() in ('figma.com', 'www.figma.com')
                        for link in item.get('upstream_links', []))
            if current == 'ui' and not (item['design'] or figma or any(r['label'] == 'Figma' for r in item['resources'])):
                raise ValueError('请补充 Figma 链接或设计说明。')
            if current == 'dev':
                if not item['evidence']:
                    raise ValueError('提测前请记录开发变更和自测结果。')
                if item['local_path'] or item.get('mapping'):
                    proof = self.inspect(item)
                    if proof['issue']:
                        raise ValueError('Git 检查发现问题，请查看变更检查并修正后提测。')
                    work['inspection'] = proof
            if current in ('qa', 'release'):
                if not item['cases'] or any(c['status'] != 'pass' or not c['actual'] for c in item['cases']):
                    raise ValueError('请逐条执行验收用例，填写实际结果并确认全部通过。')
                if current == 'release' and not note:
                    raise ValueError('请填写实际发布版本或发布记录。')
        else:
            work['feedback'] = note
            work['cases'] = [dict(c, status='pending') for c in item['cases']]
        work['stage'] = target
        text = f"{LABELS[current]} → {LABELS[target]}"
        history(work, role, text + (' · ' + note if note else ''))

    def resolve_folder(self, item):
        if not item['local_path'] and item.get('mapping'):
            item['local_path'] = str(repo_catalog(item['mapping']['repo'], root=self.root))

    def inspect(self, item):
        self.resolve_folder(item)
        return ai.inspect_git(item, item.get('baseline', ''))

    def run(self, name, work, item, role, body):
        if role == 'dev':
            self.resolve_folder(item)
        text = ai.prompt(self.root, item, role)
        seal = ai.digest([text, role, item['revision']])
        if name == 'preview':
            return {'prompt': text, 'seal': seal}
        if body.get('seal') != seal:
            raise FileExistsError('任务或规范已更新，请重新预览。')
        if item['tool'] == 'copy':
            raise ValueError('请选择实际运行工具。')
        if role == 'dev':
            if item['stage'] != 'dev':
                raise ValueError('任务当前不在研发阶段，请先完成交接或退回研发。')
            if not requirements_ready(item):
                raise ValueError('启动开发前请补齐需求说明和验收条件。')
            if not item['local_path']:
                raise ValueError('请先在个人配置、项目或任务中选择本地代码目录，或复制任务说明。')
            check = self.inspect(item)
            work.setdefault('baseline', check['head'])
        if item['tool'] == 'cli':
            self.runs.start(item, role, text)
            message = '已启动本机 Codex CLI。'
        else:
            message = ai.launch_desktop(self.root, item, role, text)
        history(work, role, message)
        return {'message': message}

    def check_pending_sources(self, before, after):
        for week in self.store.read().values():
            for draft in week['days'].values():
                for row in draft['rows']:
                    if row.get('mode') != 'finish' or row['status'] not in ('draft', 'sending'):
                        continue
                    task = week['tasks'][row['task_id']]
                    old, new = resolve(before, task), resolve(after, task)
                    if (old['local_path'], old['branch']) != (new['local_path'], new['branch']):
                        self.store.check_finish_source(week, task['id'])

    def admin_overview(self):
        """Company-wide view: every project's period, task flow and overdue risk."""
        local = self.read()
        data = self.store.read()
        today = now().date().isoformat()
        projects = []
        for ident, profile in local['profiles'].items():
            rows = [self.summary(local, key, week, task)
                    for key, (week, task) in self.records(local, data).items()
                    if resolve(local, task)['profile_id'] == ident and not task.get('workspace', {}).get('archived')]
            stages = {stage: 0 for stage in STAGES}
            for row in rows:
                stages[row['stage']] = stages.get(row['stage'], 0) + 1
            done = stages['done']
            start, end = profile.get('start', ''), profile.get('end', '')
            overdue = bool(end and end < today)
            week_logs = [log for bucket in data.values() if isinstance(bucket, dict)
                         for log in bucket.get('logs', {}).values()
                         if log.get('task_id') in {r['id'] for r in rows}]
            invested = round(sum(log.get('hours', 0) for log in week_logs), 1)
            projects.append({'id': ident, 'name': profile.get('project', ''), 'release': profile.get('release', ''),
                             'revision': profile.get('revision', ''), 'budget': profile.get('budget'),
                             'zentao_id': profile.get('zentao_id', ''),
                             'start': start, 'end': end, 'overdue': overdue,
                             'tasks': len(rows), 'done': done,
                             'progress': round(done / len(rows) * 100) if rows else 0,
                             'stages': stages, 'hours': invested,
                             'deadline': (date.fromisoformat(end) - date.fromisoformat(today)).days
                                         if end and end >= today else None})
        projects.sort(key=lambda item: (not item['overdue'], item['end'] or '9999'))
        tasks = [self.summary(local, key, week, task) for key, (week, task) in self.records(local, data).items()
                 if not task.get('workspace', {}).get('archived')]
        tasks.sort(key=lambda t: (t['stage'] != 'release', t.get('updated', '')), reverse=True)
        today_date = date.fromisoformat(today)
        assigned = {t.get('workspace', {}).get('upstream_task_id')
                    for t in local['tasks'].values()
                    if t.get('workspace', {}).get('upstream_task_id')}
        flow = []
        for project in projects:
            rows = [t for t in tasks if t['profile_id'] == project['id']]
            profile = local['profiles'].get(project['id'], {})
            upstream = [dict(t, assigned=str(t.get('id')) in assigned)
                        for t in profile.get('upstream_tasks', [])]
            ages = []
            for t in rows:
                updated = t.get('updated', '')[:10]
                ages.append((today_date - date.fromisoformat(updated)).days if updated else None)
            stuck = next((t for t, age in zip(rows, ages)
                          if (age is not None and age >= 3) or (t['deadline'] and t['deadline'] < today)), None)
            flow.append({'id': project['id'], 'name': project['name'], 'end': project['end'],
                         'overdue': project['overdue'], 'progress': project['progress'],
                         'lanes': {stage: [dict(key=t['key'], name=t['name'], stage=t['stage'],
                                                owner=t.get('owner', ''), deadline=t['deadline'],
                                                age=age, updated=t.get('updated', '')[:10])
                                           for t, age in zip(rows, ages) if t['stage'] == stage]
                                   for stage in STAGES},
                         'stuck': dict(key=stuck['key'], name=stuck['name'], stage=stuck['stage'],
                                       deadline=stuck['deadline'],
                                       age=ages[rows.index(stuck)]) if stuck else None,
                         'upstream': upstream[:80]})
        return {'projects': projects, 'tasks': tasks[:60], 'today': today, 'flow': flow,
                'connections': connections.settings(self.root)}

    def admin_schedule(self, local, body):
        """Admin-only project period adjustment. Non-admin roles never reach here
        because the action dispatcher checks role membership above."""
        ident = field(body, 'id', 64)
        profile = local['profiles'].get(ident)
        if not profile:
            raise ValueError('项目不存在，可能已被移除。')
        if profile.get('revision') != body.get('revision'):
            raise FileExistsError('项目已在其他窗口修改，请刷新。')
        start, end = (field(body, k, 10) for k in ('start', 'end'))
        if any(v and date.fromisoformat(v).isoformat() != v for v in [start, end]) or (start and end and start > end):
            raise ValueError('请检查项目起止日期。')
        budget = field(body, 'budget', 9)
        if budget and (not budget.replace('.', '', 1).isdigit() or float(budget) < 0 or float(budget) > 99999):
            raise ValueError('预算总工时请填写 0 至 99999 的数字。')
        local['profiles'][ident] = dict(profile, start=start, end=end,
                                        budget=float(budget) if budget else None, revision=serial())

    def admin_assign(self, local, body):
        """Admin assigns one ZenTao upstream task to an execution role. Creates a
        local task card owned by that role; never touches the ZenTao assignee."""
        profile_id = field(body, 'profile_id', 64)
        project = local['profiles'].get(profile_id)
        if not project:
            raise ValueError('项目不存在，可能已被移除。')
        if project.get('revision') != body.get('revision'):
            raise FileExistsError('项目已在其他窗口修改，请刷新。')
        target = body.get('stage')
        if target not in ('product', 'ui', 'dev', 'qa'):
            raise ValueError('请选择承接角色（产品 / 设计 / 研发 / 测试）。')
        zt_id = str(body.get('task_id') or '')
        upstream = next((t for t in project.get('upstream_tasks', [])
                         if str(t.get('id')) == zt_id), None)
        if not upstream:
            raise ValueError('未找到该禅道任务，请重新同步项目。')
        existing = next((key for key, task in local['tasks'].items()
                         if task.get('workspace', {}).get('upstream_task_id') == zt_id
                         and task.get('workspace', {}).get('profile_id') == profile_id), None)
        if existing:
            raise ValueError(f'该禅道任务已分配（任务 {existing}）。')
        name = clean(upstream.get('name') or f'禅道任务 #{zt_id}', 500, '任务名过长。')
        key = 'local-' + serial()
        work = {'stage': target, 'profile_id': profile_id,
                'upstream_task_id': zt_id, 'upstream_status': upstream.get('status', ''),
                'updated': now().isoformat(timespec='microseconds')}
        history(work, 'admin', f'管理员分配自禅道任务 #{zt_id}（{upstream.get("assignee") or "未指派"}）')
        estimate = upstream.get('estimate') or ''
        local['tasks'][key] = dict(
            id=key, name=name, project=project['project'],
            deadline=upstream.get('deadline') or '', resources=[], routes=[],
            workspace=work)
        local['profiles'][profile_id] = dict(project, revision=serial())
        return {'key': key, 'name': name, 'stage': target,
                'estimate': estimate}

    def profile_action(self, local, name, body):
        profiles = local['profiles']
        ident = field(body, 'id', 64)
        old = profiles.get(ident, {})
        if name == 'defaults-save':
            previous = local.get('defaults', {})
            if body.get('revision') != previous.get('revision'):
                raise FileExistsError('个人配置已更新，请刷新后重试。')
            values = profile(body)
            values['tool'] = values['tool'] or 'codex'
            values['skills'] = dict(previous.get('skills', {}))
            if 'selected' in body:
                role = local['role']
                values['skills'][role] = [s['id'] for s in skills.selected_skills(self.root, role, body['selected'])]
            if values['local_path']:
                values['local_path'] = str(local_project(values['local_path'])[0])
            local['defaults'] = dict(values, revision=serial())
            return {}
        if ident and (not old or old['revision'] != body.get('revision')):
            raise FileExistsError('项目已在其他窗口修改，请刷新。')
        if name == 'profile-save':
            values = profile(body)
            project = field(body, 'project', 200)
            if not project:
                raise ValueError('请填写项目名称。')
            zt = field(body, 'zentao_id', 32)
            if zt and not zt.isdigit():
                raise ValueError('请填写禅道项目编号。')
            for key, p in profiles.items():
                if key == ident:
                    continue
                if zt and p.get('zentao_id') == zt:
                    raise ValueError('该禅道项目已绑定其他项目。')
                if p['project'] == project and p['release'] == values['release'] and p.get('zentao_id', '') == zt:
                    raise ValueError('已有同名同版本的项目。')
            start, end = (field(body, k, 10) for k in ('start', 'end'))
            if any(v and date.fromisoformat(v).isoformat() != v for v in [start, end]) or (start and end and start > end):
                raise ValueError('请检查项目起止日期。')
            if values['local_path']:
                values['local_path'] = str(local_project(values['local_path'])[0])
            ident = ident or serial()
            profiles[ident] = dict(values, id=ident, project=project, zentao_id=zt, start=start, end=end,
                                   stories=old.get('stories', []), revision=serial())
        elif not old:
            raise ValueError('项目不存在。')
        elif name == 'profile-delete':
            if any(resolve(local, t)['profile_id'] == ident for _, t in self.records(local, self.store.read()).values()):
                raise ValueError('项目仍有关联任务，请先调整所属项目。')
            local.setdefault('removed_profiles', []).append(profiles.pop(ident))
        else:
            stories = list(old.get('stories', []))
            sid = field(body, 'story_id', 64)
            current = next((s for s in stories if s['id'] == sid), None)
            if sid and not current:
                raise ValueError('需求不存在。')
            if name == 'story-save':
                title = field(body, 'title', 300)
                if not title or any(s['title'] == title and s['id'] != sid for s in stories):
                    raise ValueError('请填写项目内唯一的需求名称。')
                record = dict(id=sid or serial(), title=title, **{k: field(body, k, n) for k, n in STORY.items()})
                if current:
                    stories[stories.index(current)] = record
                else:
                    stories.append(record)
            elif name == 'story-delete' and current:
                if any(t.get('workspace', {}).get('story_id') == sid for _, t in self.records(local, self.store.read()).values()):
                    raise ValueError('需求仍有关联任务，请先调整任务关联。')
                local.setdefault('removed_stories', []).append(dict(current, profile_id=ident))
                stories.remove(current)
            else:
                raise ValueError('请选择需求。')
            profiles[ident] = dict(old, stories=stories, revision=serial())
        return {'id': ident}

    def action(self, name, body, *, staged=None, user=None):
        # In login mode the role comes from the session, never from the request
        # body: the client cannot pick or switch roles.
        if user is not None:
            body = dict(body, role=user['role'])
        if name == 'pipeline-state':
            state = pipeline.read_state(self.root)
            counts = pipeline.digest_tasks(self)
            return {'webhook': bool(pipeline.webhook_of(self.root)),
                    'history': state['history'][:30], 'counts': counts,
                    'tasks': self.board_tasks()}
        if name == 'pipeline-draft':
            lines = pipeline.draft_lines(self, now().date().isoformat())
            state = pipeline.read_state(self.root)
            pipeline.record(state, 'ai', f'按本机工时与任务生成日报草稿（{len(lines)} 行），等待人工审核')
            pipeline.save_state(self.root, state)
            return {'lines': lines, 'history': state['history'][:30]}
        if name == 'pipeline-webhook':
            pipeline.save_webhook(self.root, body.get('webhook', ''))
            return {'message': '已保存飞书 Webhook 设置。' if pipeline.webhook_of(self.root)
                    else '已清除飞书 Webhook 设置。'}
        if name == 'pipeline-publish':
            local = self.read(user)
            role = local['role'] if not user else user['role']
            if role not in ROLES or body.get('role') != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            if not body.get('confirmed'):
                raise ValueError('发布前请先在页面上确认审核结论。')
            title = field(body, 'title', 60) or '工作台日报'
            lines = body.get('lines', [])
            if not isinstance(lines, list) or not lines or len(lines) > 12:
                raise ValueError('请填写要发布的 1 至 12 行内容。')
            lines = [clean(str(line), 800, '发布内容单行过长。') for line in lines]
            state = pipeline.read_state(self.root)
            pipeline.publish(self.root, title, lines, str(body.get('color') or 'green'))
            pipeline.record(state, 'publish', f'{role} 发布「{title}」到飞书',
                            {'title': title, 'lines': len(lines)})
            pipeline.save_state(self.root, state)
            return {'message': '已发布到飞书。'}
        if name == 'admin-overview':
            if user is not None and user['role'] != 'admin':
                raise PermissionError('仅管理员可查看项目总览。')
            return self.admin_overview()
        if name in ('connections-save', 'connections-test', 'sync'):
            return connections.action(self.root, name, body)
        if name == 'stop':
            self.runs.cancel(field(body, 'id', 40))
            return {}
        if name == 'runs':
            return {'runs': self.runs.state()}
        if name == 'detail':
            local, data = self.read(user), self.store.read()
            key = field(body, 'key', 60)
            role = local['role'] if not user else user['role']
            if not role or body.get('role') != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            return {'task': self.view(local, data, key, *self.record(local, data, key))}
        if name == 'skills':
            return skills.skills_state(self.root, body.get('role'))
        if name.startswith(('skill-', 'skills-')):
            return skills.action(self.root, name, body)
        with self.store.lock():
            local = self.read(user)
            if user is None and name == 'role' and body.get('role') in ROLES:
                local['role'] = body['role']
                atomic(self.path, json_text(local))
                return {}
            role = local['role'] if user is None else user['role']
            if role not in ROLES or body.get('role') != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            if name == 'admin-import-project':
                ident = zentao_project_id(body.get('project', ''))
                card = ZenTaoProjects(self.root).import_card(ident)
                existing = next((pid for pid, p in local['profiles'].items()
                                 if p.get('zentao_id') == ident), None)
                if existing:
                    profile = local['profiles'][existing]
                    if profile.get('revision') != body.get('revision'):
                        raise FileExistsError('项目已在其他窗口修改，请刷新。')
                    local['profiles'][existing] = dict(
                        profile, project=card['name'],
                        start=profile.get('start') or card['begin'],
                        end=profile.get('end') or card['end'],
                        upstream_tasks=card['tasks'], revision=serial())
                    result_id = existing
                else:
                    result_id = serial()
                    local['profiles'][result_id] = dict(
                        id=result_id, project=card['name'], zentao_id=ident,
                        start=card['begin'], end=card['end'], stories=[],
                        upstream_tasks=card['tasks'], revision=serial(),
                        **{k: '' for k in PROFILE if k != 'release'})
                pipeline_state = pipeline.read_state(self.root)
                pipeline.record(pipeline_state, 'sync',
                                f'管理员导入禅道项目 #{ident}「{card["name"]}」，含 {len(card["tasks"])} 项任务')
                pipeline.save_state(self.root, pipeline_state)
                atomic(self.write_path(user), json_text(local))
                return {'id': result_id, 'card': card,
                        'message': f'已导入「{card["name"]}」，禅道上有 {len(card["tasks"])} 项任务。'}
            if name == 'admin-schedule':
                self.admin_schedule(local, body)
                atomic(self.write_path(user), json_text(local))
                return {}
            if name == 'admin-assign-task':
                result = self.admin_assign(local, body)
                atomic(self.write_path(user), json_text(local))
                pipeline_state = pipeline.read_state(self.root)
                pipeline.record(pipeline_state, 'sync',
                                f'管理员把禅道任务「{result["name"]}」分配给{LABELS[result["stage"]]}角色')
                pipeline.save_state(self.root, pipeline_state)
                return result
            if name in ('defaults-save', 'profile-save', 'profile-delete', 'story-save', 'story-delete'):
                before = {**local, 'profiles': dict(local['profiles'])}
                result = self.profile_action(local, name, body)
                self.check_pending_sources(before, local)
                atomic(self.write_path(user), json_text(local))
                return result
            data = self.store.read()
            key = field(body, 'key', 60)
            if not key and name == 'save':
                key = 'local-' + serial()
                task = local['tasks'][key] = {'id': key}
                week = ''
            else:
                week, task = self.record(local, data, key)
            item = self.view(local, data, key, week, task)
            if body.get('key') and item['revision'] != body.get('revision'):
                raise FileExistsError('任务或禅道数据已更新，请刷新后再操作。')
            result = {'key': key}
            work = task.setdefault('workspace', {})
            source = self.git_source(item)
            if work.get('git_source') and work['git_source'] != source:
                work.pop('baseline', None)
                work.pop('inspection', None)
            if name == 'preview':
                return self.run(name, work, item, role, body)
            if name in ('transition', 'archive', 'launch') and any(
                    job['task'] == key and job['state'] == 'running' for job in self.runs.state(summary=True)):
                raise ValueError('当前任务的 AI 仍在运行，请等待结束或先停止运行。')

            def persist():
                work['updated'] = now().isoformat(timespec='microseconds')
                if week:
                    self.store.write(data)
                else:
                    atomic(self.write_path(user), json_text(local))

            if name in ('archive', 'restore'):
                work['archived'] = name == 'archive'
                history(work, role, '归档到本机' if work['archived'] else '恢复任务')
            elif item['archived']:
                raise ValueError('请先恢复已归档的任务。')
            elif name == 'save':
                self.save_task(local, data, task, item, body, role)
            elif name == 'transition':
                self.transition(work, item, role, body)
            elif name == 'inspect':
                work['inspection'] = self.inspect(item)
            elif name == 'launch':
                result.update(self.run(name, work, item, role, body))
            elif name == 'attachment-add' and staged:
                file, pending = staged
                with self.store.materials.install(task['id'], file, pending):
                    task.setdefault('attachments', []).append(file)
                    persist()
            elif name == 'attachment-remove':
                ident = field(body, 'id', 32)
                file = next((row for row in item['attachments'] if row['id'] == ident), None)
                if not file:
                    raise ValueError('该附件已移除。')
                directory = self.store.materials.file(task['id'], file).parent
                moves = [(directory, f"开发资料/{task['id']}/附件/{ident}")]
                with self.store.materials.recycle(moves, {'task_id': task['id'], 'attachment': file}):
                    copies = self.store.copies(data, task['id']).values() if week else [task]
                    for copy in copies:
                        copy['attachments'] = [f for f in copy.get('attachments', []) if f['id'] != ident]
                    persist()
            else:
                raise ValueError('工作台操作不存在。')
            if name not in ('attachment-add', 'attachment-remove'):
                if name in ('inspect', 'launch', 'transition') and ('inspection' in work or 'baseline' in work):
                    work['git_source'] = source
                persist()
            if week and name in ('save', 'attachment-add', 'attachment-remove'):
                result['warning'] = self.store.update_reference(data, task)
            result['task'] = self.view(local, data, key, week, task)
            return result
