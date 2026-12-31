"""Small reporting projections. No bodies, links, history texts or credential-bearing objects."""
from datetime import date, timedelta

from ai_work_tasks.domain import delivery_attention, requirement_receipts
from ai_work_tasks.domain.work_index import normalize_work_item, resolve_ownership


def _day(value):
    try:
        return date.fromisoformat((value or '')[:10]).isoformat()
    except (TypeError, ValueError):
        return ''


def _fields(source, keys):
    return {key: source.get(key, '') for key in keys}


def requirement(snapshot, today):
    row = snapshot['requirement']
    tasks = []
    due = _day(row.get('due'))
    open_ = row['stage'] != 'done'
    for task in snapshot['tasks']:
        end = _day(task.get('end'))
        tasks.append(dict(_fields(task, ('id', 'kind', 'title', 'owner', 'status', 'remote_id')),
                          end=end, overdue=open_ and task['status'] != 'done' and '' < end < today))
    bugs = [_fields(b, ('id', 'title', 'status', 'severity', 'task_id')) for b in snapshot['bugs']]
    test_round = row.get('test_round', int(row['stage'] == 'qa' or bool(snapshot['cases'])))
    # Older shares store only the latest result, without a round number.
    cases = [c for c in snapshot['cases'] if c.get('round', test_round) == test_round]
    overdue = (open_ and '' < due < today) or any(t['overdue'] for t in tasks)
    limit = (date.fromisoformat(today) + timedelta(days=2)).isoformat()
    remaining = [due] + [t['end'] for t in tasks if t['status'] != 'done']
    soon = open_ and not overdue and any(today <= end <= limit for end in remaining)
    item = dict(
        _fields(row, ('id', 'code', 'title', 'story_id', 'owner', 'stage', 'updated_at')),
        product=row['remote_product_id'], product_name=row.get('remote_product_name', ''),
        project=row.get('remote_project_id', ''), project_name=row.get('remote_project_name', ''),
        due=due, overdue=overdue, due_soon=soon, receipt=requirement_receipts.describe(row, tasks),
        needs_ui=row.get('needs_ui', True), rejected=row.get('rejected', False),
        test_round=test_round,
        tasks=tasks, bugs=bugs, cases=dict(total=len(cases),
                                         passed=sum(c['status'] == 'pass' for c in cases),
                                         failed=sum(c['status'] == 'fail' for c in cases)))
    item['attention'] = delivery_attention.describe(item, snapshot, cases, today, limit)
    return item


def task_counts(rows, product, project, members, today):
    # A ZenTao project can span products. Exclude rows without enough evidence for this pair.
    done = total = overdue = omitted = 0
    for row in rows:
        item = normalize_work_item('task', row)
        if not item or item['project_id'] != project:
            omitted += 1
            continue
        parent, status = resolve_ownership(item, members)
        if status != 'confirmed':
            omitted += 1
            continue
        if parent != product or item['completion'] == 'cancelled':
            continue
        total += 1
        done += item['closed']
        overdue += not item['closed'] and '' < _day(row.get('deadline')) < today
    return dict(total=total, done=done, overdue=overdue), omitted


def bug_counts(rows):
    return dict(total=len(rows), active=sum(b['status'] == 'active' for b in rows),
                resolved=sum(b['status'] == 'resolved' for b in rows),
                closed=sum(b['status'] == 'closed' for b in rows),
                unlinked=sum(not any(b.get(k) for k in ('story_id', 'task_id', 'case_id', 'test_task_id'))
                             for b in rows))
