"""Employee requirement actions on one locked local snapshot. No ZenTao writes."""
from graphlib import CycleError, TopologicalSorter
from urllib.parse import urlsplit

from ai_work_tasks.domain import requirement_handoff as handoff, requirements as rules
from ai_work_tasks.tasks.work_tasks import clean, serial


CHILDREN = ('tasks', 'cases', 'bugs')


def _field(body, key, limit=100):
    return clean(body.get(key, ''), limit, f'请检查 {key}，最多 {limit} 字。')


def _find(rows, ident, label):
    for row in rows:
        if row['id'] == ident:
            return row
    raise FileNotFoundError(f'{label}不存在，请刷新后重试。')


def _children(data, ids):
    return {key: [item for item in data[key] if item['req_id'] in ids] for key in CHILDREN}


def query(data, name, body, today):
    rows = data['requirements']
    if name == 'requirements-get':
        req = _find(rows, _field(body, 'id', 60), '需求')
        return dict(requirement=req, **_children(data, {req['id']}))
    visible = [r for r in rows if (body.get('archived') is True or not r.get('archived'))
               and (not body.get('stage') or r['stage'] == body['stage'])
               and (not body.get('bucket') or rules.bucket_of(r, today) == body['bucket'])]
    return dict(requirements=visible, today=today, **_children(data, {r['id'] for r in visible}))


def _save(rows, req, body, profiles, actor, stamp):
    doc = body.get('doc', {})
    if not isinstance(doc, dict):
        raise ValueError('请检查需求正文。')
    document = dict((req or {}).get('doc') or {})
    document.update({k: _field(doc, k, 20000) for k in rules.DOC_SECTIONS})
    basics = {k: _field(body, k, size) for k, size in (
        ('title', 200), ('owner', 100), ('source', 100), ('due', 10), ('product_id', 60), ('project_id', 60))}
    product, project = basics['product_id'], basics['project_id']
    # Legacy local documents can outlive their project. Allow unchanged references to survive edits.
    if profiles and (not req or (product, project) != (req.get('product_id'), req.get('project_id'))):
        if product and (product not in profiles or profiles[product].get('parent_id')):
            raise ValueError('请从工作台选择所属产品。')
        if project and (not product or profiles.get(project, {}).get('parent_id') != product):
            raise ValueError('请选择该产品下的项目。')
    priority = body.get('priority', 3)
    if type(priority) is not int or priority not in (1, 2, 3, 4):
        raise ValueError('优先级需要是 1–4。')
    basics.update(priority=priority, needs_ui=body.get('needs_ui') is not False)
    if req:
        if req['stage'] in rules.AFTER_HANDOFF and basics['needs_ui'] != req.get('needs_ui', True):
            raise ValueError('交接后不能更改是否需要 UI 设计。')
        merged = dict(req, **basics)
        return rules.edit_after_handoff(merged, document, by=actor, time=stamp)
    return dict(id=_field(body, 'id', 60) or 'r' + serial()[:12], code=rules.next_code(rows), **basics,
                doc=document, stage='draft', version=1, created_at=stamp, revisions=[], logs=[])


def _split(req, children, body):
    if (children['bugs'] or children['cases'] or
            any(t.get('status') != 'pending' or t.get('deliverables') for t in children['tasks'])):
        raise ValueError('任务已有处理记录，不能重新拆分。')
    tasks = rules.validate_split(body.get('tasks', []), req.get('needs_ui', True))
    if not tasks:
        raise ValueError('请至少保留一项任务。')
    ids = set()
    for i, task in enumerate(tasks, 1):
        task.update(id=task['id'] or f"{req['id']}-{i}", req_id=req['id'])
        if task['id'] in ids or len(task['id']) > 100:
            raise ValueError('请检查任务编号是否重复或过长。')
        ids.add(task['id'])
    for task in tasks:
        deps = [d if d in ids else req['id'] + '-' + d for d in task['depends_on']]
        if any(d not in ids or d == task['id'] for d in deps):
            raise ValueError('请检查依赖任务是否属于当前需求且不是任务自身。')
        task['depends_on'] = deps
    try:
        TopologicalSorter({task['id']: task['depends_on'] for task in tasks}).prepare()
    except CycleError:
        raise ValueError('任务之间存在循环依赖，请调整后再提交。') from None
    handoff.validate_dependencies(tasks)
    children['tasks'] = tasks
    return f'拆分为 {len(tasks)} 个任务'


def _delivery(text, version, design):
    if not text:
        return None
    if design or text.lower().startswith(('http:', 'https:')):
        link = urlsplit(text)
        if link.scheme not in ('http', 'https') or not link.hostname or link.username or link.password:
            raise ValueError('请填写有效的网页链接，地址中不要包含凭据。')
        return dict(label='设计稿' if design else '交付链接', url=text, version=version)
    return dict(label=text, url='', version=version)


def _case(req, role, children, body, actor, stamp):
    rules.require_stage(req, role, 'qa')
    case_id = _field(body, 'case_id')
    cases = children['cases']
    row = _find(cases, case_id, '测试用例') if case_id else dict(id='c' + serial()[:12], req_id=req['id'])
    task_id = _field(body, 'task_id') if 'task_id' in body else row.get('task_id', '')
    if task_id:
        task = _find(children['tasks'], task_id, '测试任务')
        if task['kind'] != 'test':
            raise ValueError('用例只能关联当前需求的测试任务。')
        handoff.check_actor(req, children['tasks'], role, actor, task)
    if row.get('task_id'):
        handoff.check_actor(req, children['tasks'], role, actor,
                            _find(children['tasks'], row['task_id'], '测试任务'))
    status = body.get('status', row.get('status', 'pending'))
    if status not in ('pending', 'pass', 'fail'):
        raise ValueError('用例状态无效。')
    fields = {k: _field(body, k, 200 if k == 'title' else 5000) if k in body else row.get(k, '')
              for k in ('title', 'precondition', 'steps', 'expected', 'actual')}
    if not fields['title']:
        raise ValueError('请填写用例名称。')
    row.update(task_id=task_id, status=status, actor=actor, time=stamp,
               round=req.get('test_round', 1), **fields)
    if not case_id:
        cases.insert(0, row)
    return ('更新用例 ' if case_id else '新增用例 ') + row['title']


def _bug(req, role, children, body, actor, stamp):
    bugs, op = children['bugs'], body.get('op')
    if op != 'add':
        bug = _find(bugs, _field(body, 'bug_id'), 'Bug')
        case = None
        if op in ('pass', 'fail') and bug.get('case_id'):
            case = _find(children['cases'], bug['case_id'], '关联用例')
            if case.get('task_id'):
                handoff.check_actor(req, children['tasks'], role, actor,
                                    _find(children['tasks'], case['task_id'], '测试任务'))
            if op == 'pass' and (case['status'] != 'pass' or case.get('round', 1) != req.get('test_round', 1)):
                raise ValueError('请先重新执行关联用例并确认通过，再关闭 Bug。')
        note = rules.bug_progress(req, role, bug, op)
        if op == 'fail' and case and case['status'] != 'fail':
            case.update(status='fail', actor=actor, time=stamp, round=req.get('test_round', 1),
                        actual='关联 Bug 回归失败 · ' + bug['title'])
        return note
    rules.require_stage(req, role, 'qa')
    task_id = _field(body, 'task_id')
    if task_id:
        _find(children['tasks'], task_id, '关联任务')
    case_id = _field(body, 'case_id')
    if case_id:
        case = _find(children['cases'], case_id, '关联用例')
        if case.get('task_id'):
            handoff.check_actor(req, children['tasks'], role, actor,
                                _find(children['tasks'], case['task_id'], '测试任务'))
    severity = body.get('severity', 3)
    title = _field(body, 'title', 200)
    if not title or type(severity) is not int or severity not in (1, 2, 3, 4):
        raise ValueError('请填写 Bug 标题并选择 1–4 级严重程度。')
    bugs.insert(0, dict(id='B-' + serial()[:12], req_id=req['id'], task_id=task_id, case_id=case_id, title=title,
                        steps=_field(body, 'steps', 5000), severity=severity, status='active', regression='pending'))
    return '登记 Bug ' + title


def mutate(data, name, body, local, actor, stamp):
    """Only the caller holds the requirements file lock. Validate before its one atomic write."""
    role, rows = local['role'], data['requirements']
    if name in ('requirements-save', 'requirements-split', 'requirements-archive') and role != 'product':
        raise rules.Rejected('仅产品经理可以编辑、拆分或归档需求。')
    ident = _field(body, 'id', 60)
    req = next((r for r in rows if r['id'] == ident), None)
    if not req and name != 'requirements-save':
        raise FileNotFoundError('需求不存在。')
    if 'expected_updated_at' in body and body['expected_updated_at'] != (req or {}).get('updated_at', ''):
        raise FileExistsError('需求已更新，请刷新后重试。')
    if req and req.get('archived') and name != 'requirements-archive':
        raise rules.Rejected('需求已归档，请先恢复。')
    if req and req['stage'] == 'done' and name != 'requirements-archive':
        raise rules.Rejected('已发布的需求不能再修改。')
    note = ''
    delivery = _field(body, 'deliverable', 2000)
    if name == 'requirements-save':
        note = '' if req else '创建需求草稿'
        req = _save(rows, req, body, local.get('profiles', {}), actor, stamp)
        ident = req['id']
    children = _children(data, {ident})
    if name == 'requirements-save' and not req['needs_ui'] and any(t['kind'] == 'ui' for t in children['tasks']):
        raise ValueError('请先在拆分任务中移除 UI 任务，再取消 UI 设计。')
    if name == 'requirements-transition':
        if role == 'ui' and body.get('to') == 'dev':
            if delivery:
                _delivery(delivery, '', True)
            elif not any(t.get('deliverables') for t in children['tasks'] if t['kind'] == 'ui'):
                raise ValueError('请先提交设计稿链接。')
        option = dict(to=_field(body, 'to'), active_bugs=any(b['status'] == 'active' for b in children['bugs']),
                      open_bugs=any(b['status'] != 'closed' for b in children['bugs']),
                      open_cases=any(c['status'] != 'pass' for c in children['cases']))
        previous_stage = req['stage']
        reason = _field(body, 'note', 2000)
        brief = _field(body, 'brief', 4000)
        if brief and body.get('confirm_brief') is not True:
            raise ValueError('请核对并确认要传给下一环节的交接说明。')
        handoff.before_transition(req, children, role, actor, option['to'], reason, delivery)
        req, children['tasks'] = rules.apply_transition(req, children['tasks'], option, role=role, actor=actor,
                                                        time=stamp, note=reason, deliverable=delivery)
        if brief:
            req['logs'][0]['brief'] = brief
        handoff.new_round(req, children, previous_stage)
    elif name == 'requirements-split':
        note = _split(req, children, body)
    elif name == 'requirements-archive':
        req['archived'] = body.get('archived') is True
        note = '归档' if req['archived'] else '恢复'
    elif name == 'requirements-task':
        task = _find(children['tasks'], _field(body, 'task_id'), '任务')
        record = _delivery(delivery, _field(body, 'version'), task['kind'] == 'ui')
        handoff.check_task(req, children['tasks'], task, role, actor, body.get('status'), record)
        if record:
            record.update(time=stamp, actor=actor)
        note = rules.task_progress(req, role, task, body.get('status'), record)
    elif name == 'requirements-case':
        handoff.check_actor(req, children['tasks'], role, actor)
        note = _case(req, role, children, body, actor, stamp)
    elif name == 'requirements-bug':
        handoff.check_actor(req, children['tasks'], role, actor)
        note = _bug(req, role, children, body, actor, stamp)
    elif name != 'requirements-save':
        raise FileNotFoundError('未知的需求操作。')
    if note:
        log = {'time': stamp, 'role': role, 'actor': actor, 'from': req['stage'], 'to': req['stage'],
               'note': note, 'deliverable': delivery}
        req['logs'] = [log] + req.get('logs', [])[:rules.MAX_LOGS - 1]
    req['updated_at'] = stamp
    data['requirements'] = [req] + [r for r in rows if r['id'] != ident]
    for key in CHILDREN:
        data[key] = [r for r in data[key] if r['req_id'] != ident] + children[key]
    return dict(requirement=req, **children)
