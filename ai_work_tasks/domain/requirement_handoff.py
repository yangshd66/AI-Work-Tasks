"""Stage handoffs and read-only cross-role summaries for one requirement."""
from ai_work_tasks.domain import requirement_receipts
from ai_work_tasks.domain.requirements import Rejected, STAGE_TASKS


def validate_dependencies(tasks):
    order = {'ui': 0, 'frontend': 1, 'backend': 1, 'test': 2}
    position = {t['id']: order[t.get('kind')] for t in tasks}
    for task in tasks:
        if any(position[k] > position[task['id']] for k in task['depends_on']):
            raise Rejected('上游任务不能依赖下一阶段的任务，请按设计、研发、测试的顺序调整。')


def check_actor(req, tasks, role, actor, task=None):
    """Team records use login accounts. Legacy single-device work may use display names."""
    if not req.get('team_id') or role not in ('ui', 'qa'):
        return
    relevant = [task] if task else [t for t in tasks if t.get('kind') in STAGE_TASKS[role]]
    if relevant and not any(t.get('owner') == actor for t in relevant):
        raise Rejected('该任务未指派给当前禅道账号，请核对需求分工。')


def check_task(req, tasks, task, role, actor, status, delivery):
    check_actor(req, tasks, role, actor, task)
    ready = {t['id'] for t in tasks if t.get('status') == 'done'}
    if any(key not in ready for key in task.get('depends_on', [])):
        raise Rejected('请等待前置任务完成后再处理。')
    if role == 'dev' and status == 'done' and not delivery:
        raise Rejected('请填写本次交付的链接或说明。')


def before_transition(req, children, role, actor, target, note, delivery):
    stage = req['stage']
    check_actor(req, children['tasks'], role, actor)
    if stage == 'dev' and target == 'qa' and role == 'dev':
        if any(b.get('status') == 'active' for b in children['bugs']):
            raise Rejected('请先修复未解决的 Bug，再提交测试。')
        if not (note or delivery):
            raise Rejected('请填写提测说明，包括改动范围和验证方法。')
    if stage == 'qa' and target == 'acceptance' and role == 'qa' and not children['cases']:
        raise Rejected('请先新增或引用禅道用例，执行通过后再提交验收。')


def new_round(req, children, previous_stage):
    """Start a fresh run. A passed result belongs only to the build it verified."""
    if req['stage'] != 'qa' or previous_stage not in ('dev', 'acceptance'):
        return
    cases = children['cases']
    previous = req.get('test_round', 1 if cases or previous_stage == 'acceptance' else 0)
    req['test_round'] = previous + 1
    for case in cases:
        if case.get('status') in ('pass', 'fail') or case.get('actual'):
            history = case.setdefault('results', [])
            history.append(dict(round=case.get('round', previous), status=case['status'],
                                actual=case.get('actual', ''), actor=case.get('actor', ''), time=case.get('time', '')))
        case.update(status='pending', actual='', round=previous + 1, actor='', time='')


def summarize(req, children, role, actor):
    """Compute before filtering personal tasks. Do not disclose unrelated developers' task data."""
    tasks = children['tasks']
    design = []
    for t in tasks:
        if t.get('kind') == 'ui':
            for d in t.get('deliverables', []):
                if d.get('url'):
                    design.append(dict(label=t.get('title') or '设计稿', url=d['url'],
                                       version=d.get('version', ''), time=d.get('time', '')))
    if not design:
        design = [dict(label='设计稿', url=e['deliverable'], version=e.get('note', ''), time=e.get('time', ''))
                  for e in reversed(req.get('logs', [])) if e.get('role') == 'ui' and e.get('to') == 'dev'
                  and e.get('deliverable')]
    dev = [t for t in tasks if t.get('kind') in STAGE_TASKS['dev']]
    latest = next((e for e in req.get('logs', []) if e.get('from') == 'dev' and e.get('to') == 'qa'), {})
    owned = [t for t in tasks if t.get('kind') in STAGE_TASKS.get(role, ())]
    can_work = (role not in ('ui', 'qa') or not req.get('team_id') or not owned
                or any(t.get('owner') == actor for t in owned))
    done = {t['id'] for t in tasks if t.get('status') == 'done'}
    for t in tasks:
        t['waiting'] = sum(k not in done for k in t.get('depends_on', []))
        t['can_work'] = role not in ('ui', 'qa') or not req.get('team_id') or t.get('owner') == actor
    return dict(design=sorted(design, key=lambda d: d['time']), can_work=can_work,
                dev_count=len(dev), dev_done=sum(t['id'] in done for t in dev),
                active_bugs=sum(b.get('status') == 'active' for b in children['bugs']),
                test_round=req.get('test_round', 1 if req.get('stage') == 'qa' else 0),
                submission=latest.get('note') or latest.get('deliverable') or '',
                submitted_by=latest.get('actor', ''), submitted_at=latest.get('time', ''))


def project_response(result, role, actor):
    """Attach computed handoff data only to API responses, never to the shared volume."""
    groups = {}
    for key in ('tasks', 'bugs'):
        for row in result[key]:
            groups.setdefault(row['req_id'], dict(tasks=[], bugs=[]))[key].append(row)
    for req in result.get('requirements', [result.get('requirement')]):
        children = groups.get(req['id'], dict(tasks=[], bugs=[]))
        req['handoff'] = summarize(req, children, role, actor)
        req['receipt'] = requirement_receipts.personal(req, children['tasks'], role, actor)
    return result
