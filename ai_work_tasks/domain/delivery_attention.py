"""Read-only follow-up suggestions from a single shared requirement."""
from ai_work_tasks.domain.requirements import OWNER, STAGE_TASKS


def _owners(rows):
    names = ((t.get('owner') or '').strip() for t in rows)
    return list(dict.fromkeys(name for name in names if name))


def _signal(kind, role, owners, detail, action):
    return dict(kind=kind, role=role, owners=owners, detail=detail, action=action)


def _assigned(kind, role, rows, detail, action):
    owners = _owners(rows)
    missing = sum(not (t.get('owner') or '').strip() for t in rows)
    if owners and missing:
        detail += f'，其中 {missing} 项未明确负责人'
    return _signal(kind, role, owners, detail, action)


def _by_role(tasks):
    for role, kinds in STAGE_TASKS.items():
        group = [t for t in tasks if t['kind'] in kinds]
        if group:
            yield role, group


def _deadlines(item, role, owners, today, limit):
    late = item['overdue']
    kind = 'overdue' if late else 'soon'
    action = '确认延期原因和新的交付日期' if late else '核对剩余工作，确认能否按期交付'
    tasks = [t for t in item['tasks'] if t['status'] != 'done' and
             (t['overdue'] if late else today <= t['end'] <= limit)]
    for target, group in _by_role(tasks):
        date = min(t['end'] for t in group)
        status = '已延期' if late else '临期'
        detail = f'{len(group)} 项任务{status}，最早截止日 {date}'
        yield _assigned(kind, target, group, detail, action)
    due = item['due']
    relevant = '' < due < today if late else today <= due <= limit
    if relevant:
        yield _signal(kind, role, owners, f'需求截止日为 {due}', action)


def _quality(bugs, cases, tasks):
    # There is no assignee on shared bugs. A linked test task cannot identify a developer.
    def linked(role, keys):
        return [tasks[k] if k in tasks and tasks[k]['kind'] in STAGE_TASKS[role] else {} for k in keys]

    active = [b for b in bugs if b['status'] == 'active']
    if active:
        rows = linked('dev', (b.get('task_id') for b in active))
        yield _assigned('quality', 'dev', rows, f'{len(active)} 个缺陷待修复', '定位并修复缺陷，补充验证结果后重新提测')
    resolved = [b for b in bugs if b['status'] == 'resolved']
    if resolved:
        by_case = {c['id']: c.get('task_id') for c in cases if c.get('id')}
        rows = linked('qa', (by_case.get(b.get('case_id')) or b.get('task_id') for b in resolved))
        yield _assigned('quality', 'qa', rows, f'{len(resolved)} 个缺陷待回归', '复测关联用例，记录回归结果')
    failed = [c for c in cases if c['status'] == 'fail']
    if failed:
        rows = linked('qa', (c.get('task_id') for c in failed))
        yield _assigned('quality', 'qa', rows, f'本轮 {len(failed)} 条用例失败', '核对失败用例，关联缺陷并安排复测')


def describe(item, snapshot, cases, today, limit):
    stage = item['stage']
    role = OWNER[stage]
    tasks = {t['id']: t for t in item['tasks']}
    current = [t for t in tasks.values() if t['kind'] in STAGE_TASKS.get(stage, ())]
    remaining = [t for t in current if t['status'] != 'done']
    responsible = [item] if role == 'product' else (remaining or current)
    owners = _owners(responsible)
    signals = []
    result = dict(role=role, owners=owners, signals=signals)
    if stage == 'done':
        return result

    if item['overdue']:
        signals.extend(_deadlines(item, role, owners, today, limit))
    signals.extend(_quality(snapshot['bugs'], cases, tasks))
    if item['rejected']:
        signals.append(_signal('returned', role, owners, '1 项需求已退回，等待重新交付', '核对退回意见，补齐交付内容后重新交接'))

    # Dependencies of future stages are expected to be open. Count a shared prerequisite once.
    active_ids = {t['id'] for t in remaining}
    waiting = {key for task in snapshot['tasks'] if task['id'] in active_ids for key in task.get('depends_on', [])}
    upstream = [t for key, t in tasks.items() if key in waiting and t['status'] != 'done']
    for target, group in _by_role(upstream):
        signals.append(_assigned('dependency', target, group, f'{len(group)} 项前置任务未完成',
                                 '优先完成前置任务并通知下游负责人'))

    missing = sum(not (t.get('owner') or '').strip() for t in responsible)
    if not owners or missing:
        detail = f'{missing} 项当前任务未指派' if missing and role != 'product' else '1 项需求未明确当前负责人'
        signals.append(_signal('unassigned', role, [], detail, '请产品经理补充当前阶段的分工'))
    receipt = item.get('receipt')
    if receipt and receipt['status'] in ('pending', 'partial'):
        pending = [p['actor'] for p in receipt['people'] if not p['accepted_at']]
        signals.append(_signal('pending', role, pending, f"{len(receipt['people'])} 人中还有 {len(pending)} 人未接手",
                               '请未接手人员核对交接内容并确认接手'))
    if item['due_soon']:
        signals.extend(_deadlines(item, role, owners, today, limit))
    if stage == 'acceptance':
        signals.append(_signal('acceptance', role, owners, '1 项需求待验收', '按验收标准核对交付和测试结果，确认通过或退回'))
    return result
