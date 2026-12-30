"""Smart work-hour suggestions built from the development record (7.0).

A suggestion is only ever made for a task that has *facts* on the day: commits, AI sessions,
verification records or the user's own notes. Nothing here invents work or pads the day to the
8h reference. The output is a list of proposed rows; the user accepts, edits or dismisses each
one in the「今日工时」dialog, and only then does it become a draft row in ``TaskStore``.

Rules (pure, no IO):

* facts come from ``domain.development.build_record`` (already de-duplicated);
* the description is what the facts say (``work_content_from_record`` + sessions + notes);
* hours are an *estimate* derived from change size, capped by the task's remaining capacity and
  the room left in the day; the row says so under ``basis`` and the user may change it;
* tasks with written hours on a later day are locked out (``locked_before``); tasks already in
  the draft or the logs for the day are not proposed again;
* the AI ratio is left empty unless the task carries an explicit ``ai`` value: there is no
  evidence in Git for "80 % AI".
"""
import math

from ai_work_tasks.domain.development import hours_basis, work_content_from_record
from ai_work_tasks.tasks.work_task_plan import DAILY_TARGET, hour_units, locked_before

SUGGESTED = 'suggested'
MIN_HOURS, MAX_HOURS = 1, 8


def _fact_count(record, day):
    events = [e for e in record.get('events', ()) if str(e.get('at', ''))[:10] == day.isoformat()]
    return {kind: sum(1 for e in events if e['kind'] == kind) for kind in ('commit', 'session', 'verification', 'note')}


def estimate_hours(record, day, *, capacity, room):
    """A conservative estimate from the day's change size; never above capacity or room."""
    events = [e for e in record.get('events', ()) if e['kind'] == 'commit' and str(e.get('at', ''))[:10] == day.isoformat()]
    size = sum(sum((e.get('changes') or {}).values()) for e in events) + 12 * sum(len(e.get('files') or ()) for e in events)
    sessions = sum(1 for e in record.get('events', ()) if e['kind'] == 'session' and str(e.get('at', ''))[:10] == day.isoformat())
    if size:
        guess = min(MAX_HOURS, max(MIN_HOURS, math.ceil(size / 80)))
    elif sessions:
        guess = MIN_HOURS + min(2, sessions - 1)
    else:
        guess = MIN_HOURS
    return max(0, min(guess, int(capacity), int(room)))


def suggest(root, day, tasks, records, logs, drafts, *, hours=None, ceiling=DAILY_TARGET, history=()):
    """Suggested rows for ``day``.

    ``records`` maps ``task_id -> record`` (from ``application.development.record``). ``hours`` is
    an explicit per-task request ``{task_id: hours}`` from the user; when given, it replaces the
    estimate for that task (still capped, and a request above the cap is rejected by the caller).
    """
    locked = locked_before(day, list(history) or list(logs))
    taken = {row['task_id'] for row in drafts} | {log['task_id'] for log in logs}
    used = sum(int(row.get('hours') or 0) for row in drafts) + sum(int(log.get('hours') or log.get('consumed') or 0) for log in logs)
    room = max(0, int(ceiling) - used)
    rows = []
    for task in tasks:
        key = task['id']
        if key in locked or key in taken or task.get('status') not in ('wait', 'doing', 'pause', 'suspend'):
            continue
        record = records.get(key)
        if not record:
            continue
        facts = _fact_count(record, day)
        if not any(facts.values()):
            continue
        capacity = max(0, hour_units(task.get('remaining')) // 100)
        if not capacity:
            continue
        if hours and key in hours:
            wanted = int(hours[key])
            if wanted <= 0 or wanted > min(ceiling, capacity):
                raise ValueError(f'任务 {key} 的小时数须在 1 到 {min(ceiling, capacity)} 之间。')
            amount = min(wanted, room)
        else:
            amount = estimate_hours(record, day, capacity=capacity, room=room)
        if amount <= 0:
            continue
        work = work_content_from_record(record, day.isoformat())
        sessions = [e for e in record['events'] if e['kind'] == 'session' and str(e.get('at', ''))[:10] == day.isoformat()]
        if not work and sessions:
            work = 'AI 辅助：' + '；'.join(e.get('title') or e['id'] for e in sessions[:3])
        if not work:
            continue
        basis = '；'.join(hours_basis(task, record, day.isoformat()))
        rows.append({'task_id': key, 'work': work[:600], 'hours': amount, 'status': SUGGESTED, 'mode': 'code',
                     'basis': (basis + '。' if basis else '') + '工时为估算，请核对。', 'ai': task.get('ai') if task.get('ai') is not None else ''})
    rows.sort(key=lambda row: (-row['hours'], row['task_id']))
    return rows


def accept(rows, task_id, *, work=None, hours=None):
    """Turn a suggestion into a draft row (user accepted, maybe edited).

    The row is reduced to what ``TaskStore.save_draft`` accepts: ``mode='log'`` (a plain
    work log, never ``finish`` — completing a task stays an explicit step), and the
    suggestion-only fields (``basis`` / ``ai`` / suggestion ``mode``) are dropped so the stored
    draft keeps the same shape as hand-written rows.
    """
    row = next((r for r in rows if r['task_id'] == task_id), None)
    if not row:
        raise ValueError('该建议已不存在，请刷新。')
    accepted = {k: v for k, v in row.items() if k not in ('basis', 'ai', 'mode', 'status')}
    accepted['status'] = 'draft'
    accepted['mode'] = 'log'
    if work is not None:
        accepted['work'] = str(work).strip()[:600]
    if hours is not None:
        accepted['hours'] = int(hours)
    return accepted
