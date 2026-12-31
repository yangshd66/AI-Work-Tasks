"""Requirements on this device, a mounted team share and a replaceable ZenTao adapter."""
from ai_work_tasks.application import developer_scope, requirements, requirement_merge as merge, requirement_team, requirement_zentao
from ai_work_tasks.core import workspace_connections
from ai_work_tasks.domain import requirement_receipts
from ai_work_tasks.domain.requirement_handoff import project_response
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import atomic, configuration, disk_lock, json_text, now, service_url


def stamp():
    return now().isoformat(timespec='microseconds')


def record_health(state, name, status, count, at):
    health = state.setdefault('source_health', {})
    success = at if status == 'ok' else health.get(name, {}).get('last_success', '')
    health[name] = dict(status=status, count=count, at=at, last_success=success)


def require_confirm(body):
    if body.get('confirm') is not True:
        raise ValueError('请先核对并明确确认本次操作。')


def mutable(row):
    if row.get('archived') or row.get('stage') == 'done':
        raise ValueError('已归档或已发布的需求不可修改。')


def tasks_locked(item):
    return any(t.get('remote_id') or t.get('publish_id') for t in item['tasks'])


def read_item(data, ident):
    return requirements.query(data, 'requirements-get', {'id': ident}, '')


class Collaboration:
    """One request. Keep site/account identity and profile bindings stable across slow operations."""
    def __init__(self, workspace, body):
        self.ws = workspace
        self.root = workspace.root
        self.role = body.get('role')
        self.adapter = workspace.requirement_adapter or requirement_zentao
        self.cfg = configuration(self.root)
        self.actor = self.cfg.get('zentao_account')
        if not self.actor:
            raise FileExistsError('请先完成禅道账号设置。')
        self.profiles = self.check()['profiles']
        self.base = service_url(self.cfg['zentao_url'], service='zentao')
        self.scope = self.base + '|' + self.actor

    def client(self):
        # Only the application can install an adapter. Never load modules or hosts from team data.
        client = getattr(self.adapter, 'connect', workspace_connections.ZenTao)(self.root)
        if client.account != self.actor or service_url(client.base, service='zentao') != self.base:
            raise ZenTaoError('禅道站点或登录账号与当前工作台不匹配。')
        return client

    def check(self, *, bindings=False):
        local = self.ws.read()
        if not local.get('role') or self.role != local['role'] or configuration(self.root) != self.cfg:
            raise FileExistsError('角色或连接已变化，请刷新工作台。')
        if self.role not in self.ws.roles or self.role not in ('product', 'dev', 'ui', 'qa'):
            raise FileExistsError('需求协作仅对员工开放。')
        if bindings and local['profiles'] != self.profiles:
            raise FileExistsError('产品项目配置已变化，请刷新后重试。')
        return local

    def read(self):
        data = self.ws.requirements_read()
        state = data.setdefault('sync_states', {}).setdefault(self.scope, {})
        return data, state, state.get('team') or {}

    def commit(self, data):
        self.check(bindings=True)
        atomic(self.ws.requirements_path, json_text(data))

    def listing(self, name='requirements-list', body=None):
        data, state, _ = self.read()
        local = self.check()
        return self.project(data, state, local, name, body)

    def project(self, data, state, local, name, body):
        """Project a disposable snapshot using the same visibility rules as the workspace."""
        result = merge.response(data, self.scope, state, name, body or {'archived': True}, now().date().isoformat())
        project_response(result, self.role, self.actor)
        if self.role == 'dev':
            return developer_scope.personal(result, self.actor, state, developer_scope.bug_links(local, self.cfg))
        return result

    def configure(self, body):
        require_confirm(body)
        directory = body.get('directory')
        if not isinstance(directory, str):
            raise ValueError('请选择共享目录。')
        _, _, previous = self.read()
        config = requirement_team.configure(directory, self.base) if directory.strip() else {}
        with disk_lock(self.root, 'requirements.lock'):
            data, state, current = self.read()
            if previous != current:
                raise FileExistsError('协作目录已变化，请刷新。')
            state.get('source_health', {}).pop('team', None)
            state.update(team=config, online=False, warnings=[])
            self.commit(data)
        return self.sync(team_only=True)

    def sync(self, *, team_only=False, background=False):
        data, state, config = self.read()
        active = merge.scoped(data, self.scope, config)
        before = {r['id']: r.get('team_revision') for r in active['requirements']}
        previous = state.get('last_pull')
        previous_remote = state.get('last_remote_pull')
        team_rows, warnings, online = [], [], False
        if config:
            try:
                team_rows, warnings = requirement_team.Team(config, self.base, self.profiles).pull()
                online = True
            except (ValueError, OSError):
                warnings.append('共享目录不可用或已变更。保留本机缓存，请核对挂载后刷新。')
        remote, issues = None, []
        if not team_only:
            try:
                client = self.client()
                active['pull_cursors'] = state.get('pull_cursors', {})
                remote = self.adapter.pull(client, self.profiles, active, reuse=background)
                issues = remote['warnings']
            except (ZenTaoError, OSError, ValueError):
                issues = ['禅道暂时不可用，已保留上次成功读取的数据。']
        with disk_lock(self.root, 'requirements.lock'):
            current, state, latest = self.read()
            if latest != config:
                raise FileExistsError('团队目录已切换，请重新同步。')
            # A fast team-only poll may finish while a slow ZenTao read is
            # in flight. Keep that newer team result, but still merge the remote data.
            ts = stamp()
            if state.get('last_pull') == previous:
                merge.merge_team(current, self.scope, config, team_rows, before, warnings)
                if config:
                    status = 'error' if not online else 'partial' if warnings else 'ok'
                    record_health(state, 'team', status, len(team_rows), ts)
                state.update(last_pull=ts, online=online, team_warnings=warnings)
            elif team_only or state.get('last_remote_pull') != previous_remote:
                return self.listing()
            if not team_only:
                state.update(remote_warnings=issues, last_remote_pull=ts)
                if remote is None:
                    for name in ('assigned', 'stories'):
                        record_health(state, name, 'error', 0, ts)
                else:
                    merge.merge_remote(current, self.scope, config, state, remote, self.profiles, ts)
                    statuses = remote.get('source_status', {'assigned': 'ok', 'stories': 'ok'})
                    if any(status != 'error' for status in statuses.values()):
                        state['synced_at'] = ts
                    for name, status in statuses.items():
                        count = len(remote['stories']) if name == 'stories' else len(remote.get('assigned_ids') or [])
                        record_health(state, name, status, count, ts)
            state['warnings'] = state.get('team_warnings', []) + state.get('remote_warnings', [])
            self.commit(current)
        return self.listing()

    def checked(self, data, config, body):
        ident = body.get('id')
        req = next((r for r in data['requirements'] if r['id'] == ident), None)
        if not req or not merge.visible(req, self.scope, config):
            raise FileNotFoundError('需求不存在或已切换协作目录。')
        if body.get('expected_updated_at') != req.get('updated_at'):
            raise FileExistsError('需求已更新，请刷新后重试。')
        return read_item(data, ident)

    def change(self, body, apply, *, share=False):
        """Local atomic update, or compare-and-swap on the team share before caching the result."""
        with disk_lock(self.root, 'requirements.lock'):
            self.check(bindings=True)
            data, state, config = self.read()
            item = self.checked(data, config, body)
            req = item['requirement']
            revision = req.get('team_revision', '')
            if share and (revision or not config):
                raise ValueError('请先连接团队目录，已共享的需求无需重复共享。')
            changed = apply(data, state, item) is not False
            req = item['requirement']
            if changed:
                req.pop('remote_seed', None)
                req['updated_at'] = stamp()
            if not revision and not share:
                if changed:
                    merge.replace(data, item)
                    self.commit(data)
                return item
        # No remote access while holding the local requirements lock.
        peer = requirement_team.Team(config, self.base, self.profiles)
        self.check(bindings=True)
        if not changed:
            # A repeated decision is a no-op only if it is still current on the share.
            if peer.revision(req['id']) != revision:
                raise FileExistsError('团队需求已变化，请刷新后重试。')
            return item
        new_revision, bindings = peer.push(item, revision)
        req.pop('sync_scope', None)
        req.update(bindings)
        req.update(team_id=config['team_id'], team_revision=new_revision)
        with disk_lock(self.root, 'requirements.lock'):
            current, state, latest = self.read()
            if config != latest:
                raise FileExistsError('共享目录已切换，请重新同步。')
            stored = read_item(current, req['id'])['requirement']
            if stored.get('team_revision') == new_revision:
                return read_item(current, req['id'])
            self.checked(current, config, body)
            if stored.get('team_revision', '') != revision:
                raise FileExistsError('团队版本已改变，请重新同步。')
            if req.get('story_id'):
                self.dedup(current, config, req, req['story_id'])
            merge.replace(current, item)
            state['online'] = True
            self.commit(current)
        return item

    def dedup(self, data, config, req, story_id):
        for other in list(data['requirements']):
            if (other['id'] != req['id'] and other.get('story_id') == story_id
                    and merge.visible(other, self.scope, config)):
                merge.remove_seed(data, other)

    def bind(self, data, state, item, story_id):
        req = item['requirement']
        mutable(req)
        if tasks_locked(item):
            raise ValueError('已关联或等待核对禅道任务的需求不能更换绑定。')
        if story_id != '':
            product = self.profiles.get(req.get('product_id'), {}).get('product_id') or req.get('remote_product_id')
            if not any(s['id'] == story_id and s['product_id'] == str(product) for s in state.get('stories', [])):
                raise ValueError('请选择该产品下已同步的禅道需求。')
            self.dedup(data, state.get('team') or {}, req, story_id)
            req['sync_scope'] = self.scope
            req['remote_product_id'] = str(product)
            project = self.profiles.get(req.get('project_id'), {})
            if project.get('zentao_id') and project.get('parent_id') == req.get('product_id'):
                req['remote_project_id'] = str(project['zentao_id'])
        req.update(story_id=story_id, story_status='')

    def mutate(self, name, body):
        # Existing single-device clients need no new fields. Shared/synced records require a version.
        body = dict(body, id=requirements._field(body, 'id', 60))
        with disk_lock(self.root, 'requirements.lock'):
            local = self.check(bindings=True)
            data, _, config = self.read()
            old = next((r for r in data['requirements'] if r['id'] == body.get('id')), None)
            if old and not merge.visible(old, self.scope, config):
                raise FileNotFoundError('未找到该需求。')
            if self.role == 'dev' and name in ('requirements-task', 'requirements-bug', 'requirements-transition'):
                try:
                    visible = self.listing('requirements-get', body)
                except FileNotFoundError as exc:
                    raise ValueError('该需求不在我的工作范围内。') from exc
                for action, key, rows in (('requirements-task', 'task_id', 'tasks'),
                                          ('requirements-bug', 'bug_id', 'bugs')):
                    if name == action and not any(t['id'] == body.get(key) for t in visible[rows]):
                        raise ValueError('该工作项不在我的工作范围内。')
            if not old or not (old.get('sync_scope') or old.get('team_id')):
                saved = requirements.mutate(data, name, body, local, self.actor, stamp())
                self.commit(data)
                return self.listing('requirements-get', {'id': saved['requirement']['id']})

        def edit(data, state, item):
            req = item['requirement']
            if any(t.get('publish_id') for t in item['tasks']):
                raise ValueError('有任务的创建结果待核对，请先关联禅道编号。')
            if name == 'requirements-split' and tasks_locked(item):
                raise ValueError('已关联禅道任务，不能重新拆分。')
            if name == 'requirements-save':
                pid, eid = body.get('product_id', ''), body.get('project_id', '')
                if req.get('story_id') and pid != req.get('product_id', ''):
                    raise ValueError('请先解除禅道需求绑定再更换产品。')
                if tasks_locked(item) and eid != req.get('project_id', ''):
                    raise ValueError('已关联禅道任务，不能更换项目。')
                if eid != req.get('project_id', ''):
                    req.pop('remote_project_id', None)
                    req.pop('remote_project_name', None)
                if pid != req.get('product_id', ''):
                    req.pop('remote_product_id', None)
                    req.pop('remote_product_name', None)
            item.update(requirements.mutate(data, name, body, local, self.actor, stamp()))
        self.change(body, edit)
        return self.listing('requirements-get', body)

    def receipt(self, body):
        require_confirm(body)
        if type(body.get('accepted')) is not bool:
            raise ValueError('请明确选择确认接手或撤销接手。')

        def edit(data, state, item):
            req = item['requirement']
            mutable(req)
            if (not state.get('online') or not req.get('team_revision')
                    or req.get('team_id') != (state.get('team') or {}).get('team_id')):
                raise ValueError('请先连接并刷新当前团队目录，只能对已共享的需求确认接手。')
            if any(t.get('publish_id') for t in item['tasks']):
                raise ValueError('有任务的创建结果待核对，请先关联禅道编号。')
            if self.role == 'dev':
                try:
                    visible = self.listing('requirements-get', body)['requirement']
                except FileNotFoundError as exc:
                    raise ValueError('该需求不在我的工作范围内。') from exc
                if not (visible.get('receipt') or {}).get('mine'):
                    raise ValueError('请核对本人当前的研发分工。')
            return requirement_receipts.record(item, self.role, self.actor, body['accepted'], stamp())

        self.change(body, edit)
        return self.listing('requirements-get', body)

    def work_link(self, name, body):
        from ai_work_tasks.domain.work_index import positive_id
        tid = positive_id(body.get('task_id'))
        if self.role != 'dev' or not tid:
            raise ValueError('请选择我的禅道任务。')
        key = 'zt-' + tid
        local = self.check(bindings=True)
        record = self.ws.records(local, self.ws.store.read()).get(key)
        removed = developer_scope.removed_ids(local, self.cfg)
        if record and not developer_scope.mine(record[1], self.actor, record[0], removed):
            raise FileNotFoundError('任务已改派，请刷新我的任务。')
        if name == 'requirements-for-task':
            if not record:
                raise FileNotFoundError('任务已移除，请刷新。')
            task = record[1]
            ident = developer_scope.requirement_for(self.listing(), task)
            if not ident and positive_id(task.get('story_id')):
                ident = developer_scope.requirement_for(self.sync(), task)
            if not ident:
                raise ValueError('未找到关联需求，任务和会话仍可独立使用。')
            return dict(id=ident)
        detail = self.listing('requirements-get', body)
        row = detail['requirement']
        if tid not in developer_scope.task_ids(detail, row):
            raise ValueError('当前需求未关联这项个人任务，请刷新。')
        if not record:
            developer_scope.import_task(self.root, local, self.cfg, tid, row)
            self.check(bindings=True)
        elif developer_scope.requirement_for(dict(detail, requirements=[row]), record[1]) != row['id']:
            raise ValueError('任务与需求归属已变化，请重新同步。')
        return dict(key=key)

    def run(self, name, body):
        if name in ('requirements-preflight', 'requirements-preflight-ai', 'requirements-preflight-quality'):
            from ai_work_tasks.application import requirement_preflight
            return requirement_preflight.action(self, name, body)
        if name == 'requirements-receipt':
            return self.receipt(body)
        if name == 'requirements-inbox-advice':
            from ai_work_tasks.application import inbox_advice
            return inbox_advice.action(self, body)
        if name in ('requirements-inbox', 'requirements-inbox-read'):
            from ai_work_tasks.application import work_inbox
            return work_inbox.action(self, name, body)
        if name in ('requirements-experience-list', 'requirements-experience-save', 'requirements-experience-archive'):
            from ai_work_tasks.application import requirement_experience
            return requirement_experience.action(self, name, body)
        if name in ('requirements-assist-plan', 'requirements-assist-run', 'requirements-workflow-save'):
            from ai_work_tasks.application import requirement_assist
            return requirement_assist.action(self, name, body)
        if name == 'requirements-case-import':
            from ai_work_tasks.application import requirement_case_import
            return requirement_case_import.action(self, body)
        if name.startswith('requirements-quality'):
            from ai_work_tasks.application import requirement_quality
            return requirement_quality.action(self, name, body)
        if name in ('requirements-for-task', 'requirements-open-task'):
            return self.work_link(name, body)
        if name in ('requirements-list', 'requirements-get'):
            return self.listing(name, body)
        if name == 'requirements-team-set':
            return self.configure(body)
        if name in ('requirements-sync', 'requirements-team-refresh'):
            return self.sync(team_only=name.endswith('refresh'), background=body.get('background') is True)
        if name in ('requirements-team-share', 'requirements-story-bind') or name.startswith('requirements-publish-'):
            if self.role != 'product':
                raise ValueError('仅产品经理可以共享、关联需求或创建禅道任务。')
            if name == 'requirements-team-share':
                require_confirm(body)
                self.change(body, lambda data, state, item: mutable(item['requirement']), share=True)
            elif name == 'requirements-story-bind':
                self.change(body, lambda data, state, item: self.bind(data, state, item, body.get('story_id')))
            else:
                from ai_work_tasks.application.requirement_publish import publish
                preview = publish(self, name, body)
                if preview:
                    return preview
            return self.listing()
        return self.mutate(name, body)
