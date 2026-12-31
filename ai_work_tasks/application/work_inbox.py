"""Local employee inbox over existing projections; no team volume or ZenTao I/O."""
from contextlib import nullcontext

from ai_work_tasks.application import developer_scope
from ai_work_tasks.domain import personal_plan, work_inbox as inbox
from ai_work_tasks.domain.work_index import positive_id
from ai_work_tasks.integrations import workspace_chat
from ai_work_tasks.runtime import disk_lock


def _personal(service, local, health):
    """Use the same personal assignment rules and lightweight stubs as the task list."""
    bugs = []
    cache = local.get('personal_bugs', {})
    if (service.role in ('dev', 'qa') and cache.get('account') == service.actor
            and cache.get('site') == service.cfg.get('zentao_url')):
        if isinstance(cache.get('health'), dict):
            health['bugs'] = cache['health']
        bugs = [bug for bug in cache.get('rows', []) if positive_id(bug.get('id'))
                and bug.get('status') not in ('closed', 'deleted')
                and (service.role == 'qa' or bug.get('status') != 'resolved')]
    if service.role != 'dev':
        return dict(bugs=bugs)
    data = service.ws.store.read()
    records = service.ws.records(local, data)
    developer_scope.preview_records(local, service.cfg, records)
    removed = developer_scope.removed_ids(local, service.cfg)
    tasks = {}
    for key, (week, row) in records.items():
        if not developer_scope.mine(row, service.actor, week, removed):
            continue
        work = row.get('workspace') or {}
        if work.get('archived') or service.ws._task_closed(row, work) or row.get('status') in (
                *developer_scope.FINISHED, 'pause', 'paused'):
            continue
        tasks[key] = dict(name=row.get('name') or work.get('name') or '我的任务', deadline=row.get('deadline'),
                          updated=work.get('updated'), pending=bool(work.get('ownership_pending')))
    for bucket in service.ws.store.weeks(data).values():
        for day, log in bucket.get('days', {}).items():
            for row in log.get('rows', []):
                key = 'zt-' + str(row.get('task_id'))
                if key not in tasks or row.get('status') not in ('draft', 'sending'):
                    continue
                pending = tasks[key].setdefault('drafts', {})
                draft = pending.setdefault(day, dict(sending=False, finish=False))
                draft['sending'] |= row['status'] == 'sending'
                draft['finish'] |= row.get('mode') == 'finish'
    chats = []
    if tasks:
        try:
            chats = [{k: s[k] for k in ('id', 'updated', 'task_key')}
                     for s in workspace_chat.brief(service.root)['recent']
                     if s.get('task_key') in tasks and s.get('count')]
        except (OSError, ValueError):
            pass
    return dict(tasks=tasks, bugs=bugs, chats=chats)


def action(service, name, body):
    if name not in ('requirements-inbox', 'requirements-inbox-read'):
        raise FileNotFoundError('未知的待办操作。')
    write = name == 'requirements-inbox-read'
    ids = body.get('ids')
    if write and (not isinstance(ids, list) or not 1 <= len(ids) <= inbox.MESSAGE_LIMIT or
                  any(not isinstance(key, str) or len(key) != 64 for key in ids)):
        raise ValueError('请选择当前收件箱中的消息。')
    # File writes share the lock with normal synchronization. Reads and mark-read
    # never call the remote sync adapter or modify the shared snapshots.
    with disk_lock(service.root, 'requirements.lock') if write else nullcontext():
        local = service.check(bindings=True)
        if not service.ws.setup(local)['ready']:
            raise ValueError('请完成工作台连接配置。')
        data, state, config = service.read()
        token = inbox.fingerprint(service.scope, service.role, config.get('team_id', ''))
        if write and body.get('token') != token:
            raise FileExistsError('当前账号或团队已切换，请刷新。')
        snapshot = service.listing('requirements-list', {'archived': False})
        # Only project changes onto the employee's already authorized requirements.
        changes = {(s['id'], s['product_id']): s['change'] for s in state.get('stories', []) if s.get('change')}
        for req in snapshot['requirements']:
            req['remote_change'] = changes.get((req.get('story_id'), req.get('remote_product_id')))
        health = dict(state.get('source_health') or {})
        personal = _personal(service, local, health)
        items = inbox.build(snapshot, service.role, service.actor, token, personal, health)
        plan = personal_plan.build(items, snapshot['today'])
        read = state.get('inbox_read', {}).get(token, [])
        if write:
            visible = {item['id'] for item in items if item['kind'] == 'message'}
            if not set(ids) <= visible:
                raise FileExistsError('消息已变化，请刷新后重试。')
            # Keep enough history across temporary filtering, without growing forever.
            merged = list(dict.fromkeys(ids + read))[:inbox.MESSAGE_LIMIT * 10]
            if merged != read:
                state.setdefault('inbox_read', {})[token] = merged
                service.commit(data)
                read = merged
        receipts = set(read)
        for item in items:
            if item['kind'] == 'message':
                item['unread'] = item['id'] not in receipts
        service.check(bindings=True)
        if not write and service.read()[2] != config:
            raise FileExistsError('团队目录已切换，请刷新。')
        sync = snapshot['sync']
        warnings = list(sync['warnings'])
        if health.get('bugs', {}).get('status') == 'error':
            warnings.append('指派 Bug 读取失败，已保留之前的记录。')
        return dict(items=items, plan=plan, role=service.role,
                    online=sync['online'], team_enabled=sync['enabled'], synced_at=sync['synced_at'],
                    warnings=warnings, today=snapshot['today'], token=token, source_health=health)
