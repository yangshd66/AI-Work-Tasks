"""Requirement workflow rules — the server-side mirror of ``frontend/src/features/requirements/domain.ts``.

A requirement (需求) is the product manager's artefact. It moves through its own stages
independently of the child tasks it is split into; finishing one design / dev / test task never
completes the requirement. Every transition is recorded with who did it, when, from → to, a note
and an optional deliverable.

Pure functions only: no I/O, no ZenTao, no clock (callers pass ``time``). The same stage names,
transition table and task rules as the front end live here so the server can validate what the
browser sends and the front end can be tested against the same expectations.
"""
from __future__ import annotations

STAGES = ('draft', 'review', 'handoff', 'ui', 'dev', 'qa', 'acceptance', 'release', 'done')
LABELS = dict(zip(STAGES, ('草稿', '待评审', '待交接', 'UI 设计', '研发中', '测试中', '待验收', '待发布', '已发布')))
#: Which role owns each stage (the one that moves the requirement forward from it).
OWNER = {'draft': 'product', 'review': 'product', 'handoff': 'product', 'ui': 'ui', 'dev': 'dev', 'qa': 'qa',
         'acceptance': 'product', 'release': 'product', 'done': 'product'}
AFTER_HANDOFF = frozenset(('ui', 'dev', 'qa', 'acceptance', 'release', 'done'))
TASK_KINDS = ('ui', 'frontend', 'backend', 'test')
TASK_STATUSES = ('pending', 'doing', 'done', 'rejected', 'reopened')
#: Stages whose forward transition insists these task kinds are all ``done``.
STAGE_TASKS = {'ui': ('ui',), 'dev': ('frontend', 'backend'), 'qa': ('test',)}
DOC_SECTIONS = ('background', 'goal', 'scenarios', 'features', 'pages', 'rules', 'exceptions', 'acceptance', 'attachments')
MAX_LOGS = 300


class Rejected(ValueError):
    """A transition the rules do not allow; the message is shown to the user as-is."""


ACCEPT_HANDOFF = '确认接手本轮交接'
REVOKE_HANDOFF = '撤销本轮接手'


def _scope_changed(event):
    return (event.get('role') == 'product' and event.get('from') == event.get('to')
            and event.get('note', '').startswith(('需求内容更新为 v', '拆分为 ')))


def latest_transfer(req):
    """A product rejection of work in development can keep the same stage."""
    for event in req.get('logs', []):
        if event.get('from') != event.get('to'):
            return event
        if (event.get('to') == 'dev' and event.get('role') == 'product' and req.get('rejected')
                and event.get('note') not in ('归档', '恢复') and not _scope_changed(event)):
            return event
    return None


def responses(req, sent):
    stage = req['stage']
    for event in req.get('logs', []):
        if event is sent or _scope_changed(event):
            break
        if (event.get('from') == event.get('to') == stage and event.get('role') == OWNER[stage]
                and event.get('note') in (ACCEPT_HANDOFF, REVOKE_HANDOFF)):
            yield event


def prepend_event(req, event):
    """Long test runs must not evict the current handoff and its latest decisions."""
    logs = [event] + (req.get('logs') or [])
    if len(logs) <= MAX_LOGS or not req.get('team_id'):
        return logs[:MAX_LOGS]
    sent = latest_transfer(req)
    if not sent:
        return logs[:MAX_LOGS]
    # Keep the transfer, last scope change and newest decision per recipient,
    # then fill remaining slots with recent activity in its original order.
    keep = {0}
    decisions = set()
    reset = False
    for index, entry in enumerate(logs):
        if entry is sent:
            keep.add(index)
            break
        if reset:
            continue
        if _scope_changed(entry):
            keep.add(index)
            reset = True
        elif entry.get('note') in (ACCEPT_HANDOFF, REVOKE_HANDOFF) and entry.get('actor') not in decisions:
            decisions.add(entry.get('actor'))
            keep.add(index)
    room = MAX_LOGS - len(keep)
    if room < 0:
        raise Rejected('当前交接的接收人数已超过日志容量，请调整分工。')
    keep.update([i for i in range(len(logs)) if i not in keep][:room])
    return [logs[i] for i in sorted(keep)]


def new_document():
    return {key: '' for key in DOC_SECTIONS}


def transitions_for(stage, role, needs_ui=True):
    """``[{action, to, needs_note, kind}]`` a role may pick from ``stage``; ``kind`` is
    forward / reject / skip. Rejections need a note."""
    if stage not in STAGES:
        return []
    forward = lambda action, to, kind='forward': {'action': action, 'to': to, 'needs_note': False, 'kind': kind}
    reject = lambda action, to: {'action': action, 'to': to, 'needs_note': True, 'kind': 'reject'}
    table = {
        'draft': {'product': [forward('提交评审', 'review')]},
        'review': {'product': [forward('评审通过，进入交接', 'handoff')]},
        'handoff': {'product': [forward('无需设计，直接进入研发', 'dev', 'skip')] if not needs_ui
                                 else [forward('交接 UI 设计', 'ui')]},
        'ui': {'ui': [forward('提交设计', 'dev'), reject('退回产品补充', 'handoff')],
               'product': [reject('退回需求补充', 'handoff')]},
        'dev': {'dev': [forward('提交测试', 'qa'), reject('退回设计补充', 'ui') if needs_ui
                        else reject('退回产品补充', 'handoff')],
                'product': [reject('退回研发', 'dev')]},
        'qa': {'qa': [forward('测试通过', 'acceptance'), reject('退回研发', 'dev')]},
        'acceptance': {'product': [forward('验收通过', 'release'), reject('退回 UI', 'ui'),
                                   reject('退回研发', 'dev'), reject('退回测试', 'qa')]},
        'release': {'product': [forward('确认已发布', 'done')]},
        'done': {},
    }
    return [o for o in table[stage].get(role, []) if needs_ui or o['to'] != 'ui']


def missing_for_submit(requirement, level):
    """Basics (and, for handoff, the document) that must be filled before ``review`` / ``handoff``."""
    missing = []
    if not (requirement.get('title') or '').strip():
        missing.append('需求名称')
    if not requirement.get('product_id'):
        missing.append('所属产品')
    if not (requirement.get('owner') or '').strip():
        missing.append('负责人')
    if level == 'handoff':
        doc = requirement.get('doc') or {}
        # ZenTao provides spec and verify. Design links are produced by UI after handoff.
        for key, label in (('features', '功能说明'), ('acceptance', '验收条件')):
            if not (doc.get(key) or '').strip():
                missing.append(label)
    return missing


def apply_transition(requirement, tasks, option, *, role, actor, time, note='', deliverable=''):
    """Validate and apply ``option``; returns ``(requirement, tasks)`` as new objects (no mutation)."""
    stage = requirement['stage']
    allowed = {o['to']: o for o in transitions_for(stage, role, requirement.get('needs_ui', True))}
    target = option.get('to')
    if target not in allowed:
        raise Rejected('当前阶段不允许该操作，或当前角色无权执行。')
    rule = allowed[target]
    if rule['needs_note'] and not (note or '').strip():
        raise Rejected('请写明退回原因或待补充内容。')
    # Product may edit the document again after review or a downstream rejection.
    if role == 'product' and stage in ('draft', 'review', 'handoff'):
        level = 'review' if target == 'review' else 'handoff'
        missing = missing_for_submit(requirement, level)
        if missing:
            raise Rejected('还不能提交：缺少 ' + '、'.join(missing) + '。')
    # Forward out of ui / dev / qa insists the matching child tasks are done (if any were split).
    if rule['kind'] != 'reject' and stage in STAGE_TASKS:
        kinds = STAGE_TASKS[stage]
        mandatory = [t for t in tasks if t.get('kind') in kinds]
        open_ = [t for t in mandatory if t.get('status') != 'done']
        if mandatory and open_:
            names = '、'.join(sorted({'UI 设计' if t['kind'] == 'ui' else '测试' if t['kind'] == 'test' else '研发'
                                     for t in open_}))
            raise Rejected(f'{names}任务尚未完成，不能进入下一步。')
    if stage == 'dev' and target == 'qa' and option.get('active_bugs'):
        raise Rejected('请先修复未解决的 Bug，再提交测试。')
    if rule['kind'] != 'reject' and stage == 'qa':
        if option.get('open_bugs'):
            raise Rejected('仍有未处理或待回归的 Bug，不能判定测试通过。')
        if option.get('open_cases'):
            raise Rejected('请先执行并通过全部测试用例。')
    logs = [{'time': time, 'role': role, 'actor': actor, 'from': stage, 'to': target, 'note': note,
             'deliverable': deliverable}] + list(requirement.get('logs') or [])
    next_tasks = [dict(t) for t in tasks]
    if target in ('handoff', 'ui', 'dev', 'qa') and rule['kind'] == 'reject':
        # Going back reopens the matching child tasks so the fix / regression is tracked there.
        kinds = {'handoff': TASK_KINDS, 'ui': ('ui', 'frontend', 'backend'),
                 'dev': ('frontend', 'backend'), 'qa': ('test',)}[target]
        for task in next_tasks:
            if task.get('kind') in kinds and task.get('status') == 'done':
                task['status'] = 'reopened'
            if target in ('handoff', 'ui', 'dev') and task.get('kind') == 'test' and task.get('status') != 'pending':
                task['status'] = 'reopened'
    if target == 'acceptance':
        for task in next_tasks:
            if task.get('kind') == 'test':
                task['status'] = 'done'
    if target == 'done':
        for task in next_tasks:
            task['status'] = 'done'
    updated = dict(requirement, stage=target, rejected=rule['kind'] == 'reject', logs=logs[:MAX_LOGS], updated_at=time)
    return updated, next_tasks


def edit_after_handoff(requirement, document, *, by, time):
    """Document edited after handoff: bump the version, keep the previous one as a revision and
    log a「请下游重新确认」entry. Draft / review edits do not version."""
    stage = requirement['stage']
    doc = requirement.get('doc') or {}
    changed = any((document.get(k) or '') != (doc.get(k) or '') for k in DOC_SECTIONS)
    if not changed:
        return requirement
    if stage not in AFTER_HANDOFF:
        return dict(requirement, doc=dict(document), updated_at=time)
    version = int(requirement.get('version') or 1) + 1
    previous = int(requirement.get('version') or 1)
    revision = {'version': previous, 'time': requirement.get('updated_at') or time, 'by': by,
                'summary': f'交接后修改（v{previous} → v{version}）', 'doc': dict(doc)}
    log = {'time': time, 'role': 'product', 'actor': by, 'from': stage, 'to': stage,
           'note': f'需求内容更新为 v{version}，请下游重新确认', 'deliverable': ''}
    return dict(requirement, doc=dict(document), version=version, updated_at=time,
                revisions=[revision] + list(requirement.get('revisions') or []), logs=prepend_event(requirement, log))


def bucket_of(requirement, today):
    """The dashboard bucket a requirement falls into ('' when none)."""
    if requirement.get('archived'):
        return ''
    if requirement.get('rejected'):
        return 'rejected'
    stage = requirement['stage']
    if stage == 'draft':
        return 'incomplete'
    if stage == 'review':
        return 'review'
    if stage == 'handoff':
        return 'handoff'
    if stage == 'acceptance':
        return 'acceptance'
    if (requirement.get('due') or '') and requirement['due'] <= today and stage != 'done':
        return 'due'
    return ''


def next_code(existing, prefix='REQ'):
    """``REQ-004`` after the highest existing number."""
    highest = 0
    for item in existing:
        digits = ''.join(ch for ch in str(item.get('code') or '') if ch.isdigit())
        highest = max(highest, int(digits) if digits else 0)
    return f'{prefix}-{highest + 1:03d}'


def validate_split(tasks, needs_ui):
    """Normalise the split rows sent by the browser: known kind, non-empty title, owner, numbers."""
    rows = []
    if not isinstance(tasks, list):
        raise Rejected('请检查拆分任务列表。')
    for raw in tasks:
        if not isinstance(raw, dict) or raw.get('kind') not in TASK_KINDS:
            raise Rejected('任务类型无效。')
        kind = raw['kind']
        if kind == 'ui' and not needs_ui:
            continue
        title = str(raw.get('title') or '').strip()
        owner = str(raw.get('owner') or '').strip()
        if not title or not owner:
            raise Rejected('每个任务都需要名称和负责人。')
        try:
            estimate = max(0, min(1000, int(raw.get('estimate') or 0)))
        except (TypeError, ValueError, OverflowError):
            raise Rejected('预估工时需要是数字。')
        depends = raw.get('dependsOn') or raw.get('depends_on') or []
        if not isinstance(depends, list) or any(not isinstance(d, str) for d in depends):
            raise Rejected('请检查任务依赖。')
        rows.append({'id': str(raw.get('id') or ''), 'kind': kind, 'title': title[:200], 'note': str(raw.get('note') or '')[:2000],
                     'owner': owner[:100], 'estimate': estimate, 'start': str(raw.get('start') or '')[:10],
                     'end': str(raw.get('end') or '')[:10], 'depends_on': depends, 'acceptance': str(raw.get('acceptance') or '')[:2000],
                     'status': 'pending', 'deliverables': []})
    return rows


def require_stage(requirement, role, stage):
    if role != stage or requirement['stage'] != stage:
        raise Rejected('当前阶段不允许该操作，或当前角色无权执行。')


def task_progress(requirement, role, task, status, delivery):
    """Child work and the parent's handoff are separate actions."""
    if role != requirement['stage'] or task['kind'] not in STAGE_TASKS.get(role, ()):
        raise Rejected('当前角色不能修改此任务。')
    if status not in ('doing', 'done') or task.get('status') == 'done':
        raise Rejected('请检查任务状态，已完成的任务需退回后再处理。')
    if role == 'ui' and status == 'done' and not delivery:
        raise Rejected('请填写设计稿链接。')
    if delivery:
        task.setdefault('deliverables', []).append(delivery)
    task['status'] = status
    return task['title'] + (' 已完成' if status == 'done' else ' 进行中')


def bug_progress(requirement, role, bug, op):
    """A fix and its regression check are performed by different roles."""
    if op == 'resolve':
        require_stage(requirement, role, 'dev')
        if bug['status'] != 'active':
            raise Rejected('该 Bug 不在待修复状态。')
        bug.update(status='resolved', regression='pending')
        return '修复 Bug ' + bug['title']
    require_stage(requirement, role, 'qa')
    if op not in ('pass', 'fail') or bug['status'] != 'resolved':
        raise Rejected('请对已修复的 Bug 进行回归。')
    bug.update(status='closed' if op == 'pass' else 'active', regression=op)
    return ('回归通过 ' if op == 'pass' else '回归失败 ') + bug['title']
