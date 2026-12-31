"""Daily queue derived only from the employee's existing authorized inbox."""
from collections import defaultdict
from datetime import date

FLAGS = ('urgent', 'today', 'handoff', 'waiting')


def _entry(actions, references, today):
    # A pending receipt must open the handoff, not the assistant for the following stage.
    order = {'verify': 0, 'receipt': 1}
    primary = min(actions, key=lambda i: order.get(i['intent'], 2))
    intents = {i['intent'] for i in actions}
    hours = primary['target'] == 'hours'
    # A worklog day identifies a draft. The task's deadline does not make the draft overdue.
    due = '' if hours else min((i['due'] for i in references if i['due']), default='')
    days = (date.fromisoformat(due) - today).days if due else None
    overdue = days is not None and days < 0
    handoff = 'receipt' in intents
    blocked = 'blocked' in intents
    flags = []
    if overdue or intents.intersection(('verify', 'returned', 'quality')):
        flags.append('urgent')
    if days == 0:
        flags.append('today')
    if handoff:
        flags.append('handoff')
    if blocked:
        flags.append('waiting')

    # Sort by the decision that is possible now. Preserve other facts on the same row.
    if 'verify' in intents:
        rank, why = 0, '先核验上次操作'
    elif overdue:
        rank, why = 1, f'已逾期 {-days} 天'
    elif 'returned' in intents:
        rank, why = 2, '已退回，需重新交付'
    elif 'quality' in intents:
        rank, why = 2, '需处理质量问题'
    elif handoff:
        rank, why = 3, '等待本人接手'
    elif days == 0:
        rank, why = 4, '今天到期'
    elif blocked:
        rank, why = 9, '等待协作'
    elif 'assign' in intents:
        rank, why = 5, '需核对分工或归属'
    elif days in (1, 2):
        rank, why = 6, '明天到期' if days == 1 else '后天到期'
    elif primary['kind'] == 'confirm':
        rank, why = 7, '待本人确认'
    else:
        rank, why = 8, '按计划推进'

    if days == 0 and rank < 4:
        why += ' · 今天到期'
    if handoff and blocked:
        why += ' · 存在阻塞'
    # Within the same urgency and deadline, handle older receipts and drafts first.
    pending_since = primary['time'] if handoff or hours else ''
    return ((rank, due or '9999', pending_since or '9999', primary['id']),
            dict(id=primary['id'], due=due, flags=flags, why=why))


def build(items, today):
    """Return references, never additional navigation targets or raw work data."""
    current = date.fromisoformat(today)
    groups = defaultdict(list)
    linked = defaultdict(set)
    for item in items:
        if item['kind'] not in ('todo', 'confirm', 'risk') or item['target'] in ('sync', 'chat'):
            continue
        target = item['target']
        key = (target, item['key'], item['time'] if target == 'hours' else '')
        groups[key].append(item)
        if target == 'requirement' and item['intent'] != 'deadline':
            for task in item.get('linked_tasks', []):
                linked[task].add(key)

    # Merge only confirmed one-to-one references. Never equate two objects by title.
    for task, owners in linked.items():
        key = ('task', task, '')
        if len(owners) == 1 and key in groups and all(i['intent'] in ('normal', 'deadline') for i in groups[key]):
            groups[next(iter(owners))].extend(groups.pop(key))

    ranked = []
    for key, rows in groups.items():
        # A deadline warning alone can refer to another stage or an offline shared item.
        actions = [r for r in rows if r['target'] == key[0] and r['intent'] != 'deadline']
        if actions:
            ranked.append(_entry(actions, rows, current))
    return [entry for _, entry in sorted(ranked, key=lambda pair: pair[0])]
