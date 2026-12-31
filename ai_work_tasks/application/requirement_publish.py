"""One reviewed task per write. Reserve before POST, never repeat an ambiguous POST."""
from datetime import datetime, timedelta
from time import monotonic
from uuid import uuid4

from ai_work_tasks.application import requirements
from ai_work_tasks.application.requirement_merge import visible
from ai_work_tasks.application.requirement_sync import mutable, require_confirm
from ai_work_tasks.domain.work_index import positive_id
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import disk_lock, now


def _task(item, ident):
    return requirements._find(item['tasks'], ident, '拆分任务')


def _preview(service, body, plan):
    ticket = uuid4().hex
    with disk_lock(service.root, 'requirements.lock'):
        service.check(bindings=True)
        data, _, config = service.read()
        service.checked(data, config, body)
        tickets = service.ws.requirement_tickets
        for key, (expiry, _) in list(tickets.items()):
            if expiry <= monotonic():
                del tickets[key]
        if len(tickets) >= 100:
            del tickets[next(iter(tickets))]
        tickets[ticket] = monotonic() + 300, _key(service, body, plan, config)
    return dict(ticket=ticket, story=plan['row']['story'], **plan)


def _key(service, body, plan, config):
    return (service.scope, config.get('team_id'), body['id'], body['expected_updated_at'], body['task_id'], plan)


def _attach(service, body, ident, status, reservation):
    def attach(data, state, item):
        task = _task(item, body['task_id'])
        if task.get('publish_id', '') != reservation or task.get('remote_id'):
            raise FileExistsError('任务绑定已变化，请刷新后核对。')
        ids = {r['id'] for r in data['requirements'] if visible(r, service.scope, state.get('team') or {})}
        if any(t.get('remote_id') == ident and t['req_id'] in ids for t in data['tasks']):
            raise ValueError('该禅道编号已关联其他任务，请勿重复绑定。')
        task.pop('publish_id', None)
        task.pop('publish_at', None)
        task.update(remote_id=ident, remote_status=status)
    service.change(body, attach)


def _clear(service, body, pending):
    if not pending or body.get('checked_absent') is not True:
        raise ValueError('请先到禅道确认任务确实没有创建。')

    def release(data, state, item):
        task = _task(item, body['task_id'])
        if task.get('publish_id') != pending or task.get('remote_id'):
            raise FileExistsError('待核验记录已变化，请刷新后核对。')
        started = datetime.fromisoformat(task.get('publish_at') or item['requirement']['updated_at'])
        if started.tzinfo is None or now() - started < timedelta(minutes=5):
            raise ValueError('创建请求可能仍在处理，提交满 5 分钟后才能解除待核验状态。')
        task.pop('publish_id')
        task.pop('publish_at', None)
    service.change(body, release)


def publish(service, name, body):
    if name not in ('requirements-publish-preview', 'requirements-publish-confirm',
                    'requirements-publish-reconcile', 'requirements-publish-clear'):
        raise FileNotFoundError('未知的任务发布操作。')
    if name != 'requirements-publish-preview':
        require_confirm(body)
    data, _, config = service.read()
    item = service.checked(data, config, body)
    req = item['requirement']
    mutable(req)
    if not positive_id(req.get('story_id')):
        raise ValueError('请先关联禅道需求。')
    task = _task(item, body.get('task_id'))
    pending = task.get('publish_id', '')
    if name == 'requirements-publish-clear':
        return _clear(service, body, pending)
    adapter = service.adapter
    plan = adapter.task_plan(req, task, service.profiles)
    reconcile = name == 'requirements-publish-reconcile'
    if pending and not reconcile:
        raise FileExistsError('这项任务已提交过创建请求，请核对禅道编号。')
    if name == 'requirements-publish-confirm':
        with disk_lock(service.root, 'requirements.lock'):
            ticket = body.get('ticket')
            entry = service.ws.requirement_tickets.pop(ticket, None) if isinstance(ticket, str) else None
            if not entry or entry[0] <= monotonic() or entry[1] != _key(service, body, plan, config):
                raise FileExistsError('预览已失效或内容发生变化，请重新预览。')
    try:
        client = service.client()
        if reconcile:
            ident = positive_id(body.get('remote_id'))
            status = adapter.verify_created(client, plan, ident)
            _attach(service, body, ident, status, pending)
            return
        adapter.verify_plan(client, plan)
    except (ZenTaoError, OSError) as exc:
        if isinstance(exc, FileExistsError):
            raise
        raise ValueError('无法核实禅道项目或任务，请检查连接和权限。') from None
    if name == 'requirements-publish-preview':
        return _preview(service, body, plan)

    reservation = uuid4().hex

    def reserve(data, state, snapshot):
        row = _task(snapshot, task['id'])
        if row.get('remote_id') or row.get('publish_id') or adapter.task_plan(
                snapshot['requirement'], row, service.profiles) != plan:
            raise FileExistsError('该任务已变更，请核对后重新预览。')
        row['publish_id'] = reservation
        row['publish_at'] = now().isoformat()

    saved = service.change(body, reserve)
    version = saved['requirement']['updated_at']
    try:
        service.check(bindings=True)
        ident = adapter.create_task(client, plan, verified=True)
    except (ZenTaoError, OSError, ValueError):
        raise ValueError('创建结果待核对。请到禅道查看，并按任务编号核验关联，系统不会自动重试。') from None
    try:
        _attach(service, dict(body, expected_updated_at=version), ident, 'wait', reservation)
    except (OSError, ValueError):
        raise ValueError(f'禅道任务 #{ident} 已创建，关联未保存。请刷新后按此编号核验，不要重复创建。') from None
