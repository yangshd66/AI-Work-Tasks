"""Personal pipeline. ZenTao fields stay upstream-owned; decisions stay on this device."""
import json
import re
from urllib.parse import urlsplit

from . import workspace_ai as ai, workspace_connections as connections, workspace_skills as skills
from .runtime import atomic, json_text, now
from .work_tasks import TaskStore, clean, monday, parse_resources, parse_routes, serial, task_configuration
from .work_task_evidence import local_project
from .work_task_plan import repo_catalog

ROLES = tuple(ai.INSTRUCTIONS)
STAGES = ('product', 'ui', 'dev', 'qa', 'release', 'done')
LABELS = dict(zip(STAGES, ('需求', '设计', '研发', '测试', '待发布', '已发布')))
PROFILE = {'release': 100, 'local_path': 2000, 'branch': 180, 'gitlab': 1500, 'stack': 200,
           'ide': 100, 'rules': 6000, 'model': 100, 'tool': 20}
FIELDS = {**PROFILE, 'requirement': 24000, 'design': 8000, 'acceptance': 8000,
          'environment': 1000, 'evidence': 10000, 'feedback': 6000, 'name': 500, 'project': 200}
ASSETS = {'/workspace': ('workspace.html', 'text/html'),
          '/workspace.js': ('workspace.js', 'text/javascript'),
          '/workspace.css': ('workspace.css', 'text/css')}


def field(body, key, size):
    return clean(body.get(key, ''), size, f'请检查 {key}，最多 {size} 字。')


def verify_url(value):
    url = urlsplit(value)
    if value and (url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password):
        raise ValueError('请填写有效的网页链接，地址中不要包含凭据。')


def profile(body):
    values = {k: field(body, k, size) for k, size in PROFILE.items()}
    values['tool'] = values['tool'] or 'codex'
    if values['tool'] not in ai.TOOLS:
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

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'role': '', 'tasks': {}, 'profiles': {}}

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

    def view(self, data, key, week, task):
        work = task.get('workspace', {})
        source = task.get('mapping') or {}
        item = {k: '' for k in FIELDS}
        item.update(stage='dev', tool='codex', resources=[], routes=[], skills={}, cases=[],
                    archived=False, history=[], attachments=[])
        item.update({k: v for k, v in task.items() if k != 'workspace'})
        item.update(work)
        item.update(key=key, week=week, local_path=task.get('local_path', ''))
        item['branch'] = source.get('version', '') if source else work.get('branch', '')
        files = self.store.attachments(data, task['id']) if week else item['attachments']
        item['attachments'] = [dict(file, path=str(self.store.materials.file(task['id'], file))) for file in files]
        item['revision'] = ai.digest(item)
        return item

    @staticmethod
    def summary(key, week, task):
        work = task.get('workspace', {})
        return dict(key=key, id=task['id'], week=week, name=task.get('name', ''),
                    project=task.get('project', ''), deadline=task.get('deadline', ''),
                    status=task.get('status', ''), stage=work.get('stage', 'dev'),
                    release=work.get('release', ''), archived=work.get('archived', False),
                    updated=work.get('updated', ''))

    def state(self, summary=False):
        local = self.read()
        role = local['role']
        data = self.store.read() if role or not summary else {}
        records = self.records(local, data) if role or not summary else {}
        tasks = [self.summary(key, *record) if summary else self.view(data, key, *record)
                 for key, record in records.items()]
        tasks.sort(key=lambda t: (t.get('updated', '')[:10] or t['week'], t.get('updated', ''),
                                  t['id'].zfill(10)), reverse=True)
        library = None
        if role and not summary:
            try:
                library = skills.skills_state(self.root, role)
            except (ValueError, OSError) as error:
                library = dict(role=role, directory='', shared=True, skills=[], deleted=[], error=str(error))
        return dict(today=now().date().isoformat(), week=monday(now().date()).isoformat(),
                    tasks=tasks, role=role, profiles=list(local['profiles'].values()), library=library,
                    connections=connections.settings(self.root), directory=str(self.root), runs=self.runs.state(summary))

    def record(self, local, data, key):
        record = self.records(local, data).get(key)
        if not record:
            raise ValueError('任务已移出工作台，请刷新。')
        return record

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

    def save_task(self, data, task, item, body, role):
        fields = profile(body)
        for key in ('requirement', 'acceptance', 'design', 'evidence', 'feedback', 'environment'):
            fields[key] = field(body, key, FIELDS[key])
        fields['cases'] = steps(body)
        ids = body.get('selected', [])
        fields['skills'] = dict(item['skills'], **{role: [s['id'] for s in skills.selected_skills(self.root, role, ids)]})
        branch = fields['branch']
        path = fields.pop('local_path')
        resources = parse_resources(body.get('resources', []))
        routes = field(body, 'routes', 3000)
        if item['week']:
            week = data[item['week']]
            repo = field(body, 'repo', 450)
            if fields['branch'] != item['branch']:
                self.store.check_finish_source(week, task['id'])
            self.store.save_configuration(week, task['id'], {
                'expected': task_configuration(task), 'repo': repo, 'local_path': path,
                'code_version': fields['branch'] if repo else '', 'resources': resources, 'routes': routes,
            })
            if repo:
                fields.pop('branch')
        else:
            if path and path != item['local_path']:
                path = str(local_project(path)[0])
            name = field(body, 'name', FIELDS['name'])
            if not name:
                raise ValueError('请填写任务名称。')
            task.update(name=name, project=field(body, 'project', FIELDS['project']),
                        local_path=path, resources=resources, routes=parse_routes(routes))
        work = task.setdefault('workspace', {})
        if (item['local_path'] != task.get('local_path', '') or item['branch'] != branch
                or item['release'] != fields['release'] or item.get('mapping') != task.get('mapping')):
            work.pop('baseline', None)
            work.pop('inspection', None)
        if not item['week'] and not work:
            work['stage'] = role
            history(work, role, '创建本机任务')
        work.update(fields)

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
                raise ValueError('请在「研发配置」中选择本地代码目录，或复制任务说明。')
            check = self.inspect(item)
            work.setdefault('baseline', check['head'])
        if item['tool'] == 'cli':
            self.runs.start(item, role, text)
            message = '已启动本机 Codex CLI。'
        else:
            message = ai.launch_desktop(self.root, item, role, text)
        history(work, role, message)
        return {'message': message}

    def profile_action(self, local, name, body):
        ident = body.get('id')
        profiles = local['profiles']
        if ident:
            if ident not in profiles or body.get('revision') != profiles[ident]['revision']:
                raise FileExistsError('项目配置已在其他窗口修改。')
        if name == 'profile-save':
            values = profile(body)
            project = field(body, 'project', 200)
            if not project or not values['release']:
                raise ValueError('请填写项目和版本。')
            if any(v['project'] == project and v['release'] == values['release'] and k != ident for k, v in profiles.items()):
                raise ValueError('这个项目版本已有配置。')
            if values['local_path']:
                values['local_path'] = str(local_project(values['local_path'])[0])
            ident = ident or serial()
            profiles[ident] = dict(values, id=ident, project=project, revision=serial())
        elif name == 'profile-delete' and ident:
            local.setdefault('removed_profiles', []).append(profiles.pop(ident))
        else:
            raise ValueError('项目版本不存在。')

    def action(self, name, body, *, staged=None):
        if name in ('connections-save', 'connections-test', 'sync'):
            return connections.action(self.root, name, body)
        if name == 'stop':
            self.runs.cancel(field(body, 'id', 40))
            return {}
        if name == 'runs':
            return {'runs': self.runs.state()}
        if name == 'detail':
            local, data = self.read(), self.store.read()
            key = field(body, 'key', 60)
            if not local['role'] or body.get('role') != local['role']:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            return {'task': self.view(data, key, *self.record(local, data, key))}
        if name == 'skills':
            return skills.skills_state(self.root, body.get('role'))
        if name.startswith(('skill-', 'skills-')):
            return skills.action(self.root, name, body)
        with self.store.lock():
            local = self.read()
            if name == 'role' and body.get('role') in ROLES:
                local['role'] = body['role']
                atomic(self.path, json_text(local))
                return {}
            role = local['role']
            if role not in ROLES or body.get('role') != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            if name in ('profile-save', 'profile-delete'):
                self.profile_action(local, name, body)
                atomic(self.path, json_text(local))
                return {}
            data = self.store.read()
            key = field(body, 'key', 60)
            if not key and name == 'save':
                key = 'local-' + serial()
                task = local['tasks'][key] = {'id': key}
                week = ''
            else:
                week, task = self.record(local, data, key)
            item = self.view(data, key, week, task)
            if body.get('key') and item['revision'] != body.get('revision'):
                raise FileExistsError('任务或禅道数据已更新，请刷新后再操作。')
            result = {'key': key}
            work = task.setdefault('workspace', {})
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
                    atomic(self.path, json_text(local))

            if name in ('archive', 'restore'):
                work['archived'] = name == 'archive'
                history(work, role, '归档到本机' if work['archived'] else '恢复任务')
            elif item['archived']:
                raise ValueError('请先恢复已归档的任务。')
            elif name == 'save':
                self.save_task(data, task, item, body, role)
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
                persist()
            if week and name in ('save', 'attachment-add', 'attachment-remove'):
                result['warning'] = self.store.update_reference(data, task)
            result['task'] = self.view(data, key, week, task)
            return result
