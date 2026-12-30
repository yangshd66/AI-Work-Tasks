"""Development-work linkage rules: commits, merge requests, sessions, hours and records.

Pure functions over plain mappings. Nothing here touches Git, GitLab, ZenTao, the store or the
clock; callers collect the raw rows and pass them in. Every rule answers one question:

* which task / Bug does a commit talk about (:func:`commit_targets`);
* which task / Bug does a merge request belong to, and may it count as a delivery
  (:func:`merge_request_targets`, :func:`delivery_state`);
* how automatic findings and manual corrections combine without overwriting the user
  (:func:`merge_links`);
* which facts make up the development record of a task and how they are de-duplicated
  (:func:`build_record`, :func:`dedupe_events`).
"""
import re
from typing import Any, Iterable, Mapping, Optional

# Commit subjects the team already writes: ``task 摘要``, ``fix 摘要``, ``fix bug #143963 摘要``,
# with optional scope / bang (``fix(api)!: …``) and ``:`` or whitespace after the keyword.
COMMIT_PREFIX = re.compile(r'^(?:task|fix)(?:\([^()\r\n]+\))?!?(?:\s*[:：]\s*|[ \t]+)', re.I)
# An explicit work item anywhere in the subject: ``任务 #18`` / ``task 18`` / ``#18`` / ``bug #7``.
TASK_REFERENCE = re.compile(r'(?:禅道\s*)?(?:任务|task)\s*[:：#]?\s*#?\s*(?P<id>\d{1,10})', re.I)
BUG_REFERENCE = re.compile(r'(?:禅道\s*)?(?:bug|缺陷|问题)\s*[:：#]?\s*#?\s*(?P<id>\d{1,10})', re.I)
HASH_REFERENCE = re.compile(r'(?<![\w#])#(?P<id>\d{1,10})(?![\w])')
# Follow-up commits that carry no item of their own: ``fix: 优化上一次改动`` / ``task 调整样式``.
CONTINUATION = re.compile(r'^(?:task|fix)(?:\([^()\r\n]+\))?!?(?:\s*[:：]\s*|[ \t]+)(?:上一次|上次|上一版|补充|继续|调整|优化|修正|微调|完善|修复上|跟随)', re.I)

MERGED = 'merged'
OPEN = 'open'
CLOSED = 'closed'
LOCKED = 'locked'
# ``delivery_state`` buckets: a merge request only counts as a delivery once it was merged.
DELIVERED = 'delivered'
PENDING = 'pending'
REJECTED = 'rejected'
UNKNOWN = 'unknown'

AUTO = 'auto'
MANUAL = 'manual'
PENDING_CONFIRM = 'pending'

EVENT_KINDS = ('session', 'commit', 'merge_request', 'verification', 'zentao', 'hours', 'note', 'summary')


def _positive(value: Any) -> str:
    text = str(value or '').strip()
    return text if re.fullmatch(r'[1-9]\d{0,9}', text) else ''


def _ids(pattern: re.Pattern, text: str) -> list:
    seen = []
    for match in pattern.finditer(text or ''):
        ident = _positive(match['id'])
        if ident and ident not in seen:
            seen.append(ident)
    return seen


def commit_targets(subject: str) -> dict:
    """The task / Bug numbers a commit subject names explicitly.

    ``fix bug #143963 某节点异常`` → ``{'bugs': ['143963'], 'tasks': []}``. A bare ``#18`` after
    the ``task`` / ``fix`` keyword is a task number (the team's existing format); a bare ``#18``
    elsewhere is reported under ``hashes`` so the caller can decide (task and Bug numbers are two
    different namespaces in ZenTao, so the keyword is what disambiguates them).
    """
    text = (subject or '').strip()
    bugs = _ids(BUG_REFERENCE, text)
    tasks = [ident for ident in _ids(TASK_REFERENCE, text) if ident not in bugs]
    stripped = BUG_REFERENCE.sub('', TASK_REFERENCE.sub('', text))
    hashes = [ident for ident in _ids(HASH_REFERENCE, stripped) if ident not in bugs and ident not in tasks]
    return {'tasks': tasks, 'bugs': bugs, 'hashes': hashes}


def is_continuation(subject: str) -> bool:
    """True for a follow-up commit that belongs to the previous commit of the same author / branch."""
    return bool(CONTINUATION.match((subject or '').strip()))


def merge_request_targets(title: str, description: str, commits: Iterable[Mapping[str, Any]]) -> dict:
    """Task / Bug numbers a merge request names, in its title, description or any commit subject."""
    found = {'tasks': [], 'bugs': [], 'hashes': []}
    for text in (title, description):
        targets = commit_targets(text or '')
        for key in found:
            found[key] += [v for v in targets[key] if v not in found[key]]
    for commit in commits or ():
        targets = commit_targets(commit.get('subject', ''))
        for key in ('tasks', 'bugs'):
            found[key] += [v for v in targets[key] if v not in found[key]]
    return found


def delivery_state(state: str, merged_at: Any = None) -> str:
    """Bucket a GitLab merge-request state for the「交付物」rules.

    Only ``merged`` counts as delivered. ``closed`` without a merge is a rejected delivery (the
    work went in through another MR or not at all) and must never complete a task. ``opened`` /
    ``locked`` are pending review. Anything else is unknown.
    """
    value = str(state or '').strip().lower()
    if value == MERGED or (merged_at and str(merged_at).strip()):
        return DELIVERED
    if value in (OPEN, 'opened', LOCKED):
        return PENDING
    if value == CLOSED:
        return REJECTED
    return UNKNOWN


def eligible_delivery(state: str, merged_at: Any = None) -> bool:
    return delivery_state(state, merged_at) == DELIVERED


def _relation_key(kind: str, ident: str, repo: str, value: str) -> str:
    return f'{kind}:{ident}|{repo}|{value}'


def merge_links(existing: Mapping[str, Any], found: Mapping[str, Any], *, repo: str = '') -> dict:
    """Combine automatically found links with the user's manual corrections.

    ``existing`` is what is stored (``{'commits': [...], 'mrs': [...], 'removed': [...]}``);
    ``found`` is the fresh automatic reading (``{'commits': [...], 'mrs': [...]}``, each a list of
    ``{'kind', 'id', 'targets'}``). Manual additions (``source == 'manual'``) always survive;
    automatic entries are refreshed; anything the user removed (``removed``) stays removed even if
    the automatic reading still sees it. Returns the new stored shape.
    """
    existing = existing or {}
    removed = set(existing.get('removed') or [])
    kept_manual = {}
    for group in ('commits', 'mrs'):
        for row in existing.get(group) or ():
            if row.get('source') != MANUAL:
                continue
            key = _relation_key(group, row.get('kind', ''), row.get('repo', repo), row.get('value', ''))
            if key not in removed:
                kept_manual[key] = dict(row)
    merged = {'commits': [], 'mrs': [], 'removed': sorted(removed)}
    for group in ('commits', 'mrs'):
        seen = set()
        for row in found.get(group) or ():
            key = _relation_key(group, row.get('kind', ''), row.get('repo', repo), row.get('value', ''))
            if key in removed or key in seen:
                continue
            seen.add(key)
            merged[group].append(dict(row, source=AUTO))
        for key, row in kept_manual.items():
            if key.startswith(group + ':') and key not in seen and key not in removed:
                merged[group].append(row)
    return merged


def _group(kind: str) -> str:
    return 'mrs' if kind in ('mr', 'mrs') else 'commits'


def remove_link(existing: Mapping[str, Any], kind: str, value: str, *, repo: str = '') -> dict:
    """Record that the user unlinked ``value`` from a task / Bug; later automatic readings skip it."""
    existing = existing or {}
    removed = set(existing.get('removed') or [])
    # Store manual rows with their own kind (``mr`` / ``commit``); the key must match either way.
    removed.add(_relation_key(_group(kind), 'mr', repo, value))
    removed.add(_relation_key(_group(kind), 'commit', repo, value))
    return merge_links({**existing, 'removed': sorted(removed)}, {'commits': [], 'mrs': []}, repo=repo)


def add_link(existing: Mapping[str, Any], kind: str, value: str, *, repo: str = '', **extra) -> dict:
    """Record a manual link the user made; it survives every later automatic refresh.

    Binding something the user had removed earlier undoes that removal (an explicit action beats
    an older one).
    """
    existing = existing or {}
    group = _group(kind)
    row = {'kind': kind, 'value': value, 'repo': repo, 'source': MANUAL, **extra}
    stale = {_relation_key(group, k, repo, value) for k in ('mr', 'commit', kind)}
    removed = [r for r in existing.get('removed') or () if r not in stale]
    current = {**existing, 'removed': removed, group: [*(existing.get(group) or []), row]}
    return merge_links(current, {'commits': [], 'mrs': []}, repo=repo)


def _event_key(event: Mapping[str, Any]) -> tuple:
    kind = event.get('kind', '')
    ident = event.get('id') or event.get('value') or ''
    source = event.get('source', '')
    return (kind, str(ident), source, str(event.get('at', ''))[:19])


def dedupe_events(events: Iterable[Mapping[str, Any]]) -> list:
    """Drop repeated facts of the same kind / object / source; keep the first (richest) copy."""
    seen, result = set(), []
    for event in sorted(events, key=lambda e: str(e.get('at', ''))):
        key = _event_key(event)
        if key in seen:
            continue
        seen.add(key)
        result.append(dict(event))
    return result


def build_record(task: Mapping[str, Any], *, commits: Iterable[Mapping[str, Any]] = (),
                 mrs: Iterable[Mapping[str, Any]] = (), sessions: Iterable[Mapping[str, Any]] = (),
                 hours: Iterable[Mapping[str, Any]] = (), transitions: Iterable[Mapping[str, Any]] = (),
                 notes: Iterable[Mapping[str, Any]] = (), verifications: Iterable[Mapping[str, Any]] = ()) -> dict:
    """The development record of one task / Bug: a de-duplicated timeline plus roll-ups.

    Every event carries ``source`` (``git`` / ``gitlab`` / ``chat`` / ``zentao`` / ``hours`` /
    ``user``) and ``origin`` (``auto`` for facts read from a system, ``manual`` for what the user
    wrote). Automatic facts and manual notes never share a row, so one can be refreshed while
    the other is kept.
    """
    events = []
    for row in commits or ():
        events.append({'kind': 'commit', 'id': row.get('commit', ''), 'source': 'git', 'origin': 'auto',
                       'at': row.get('time', ''), 'title': row.get('subject', ''), 'repo': row.get('repo', ''),
                       'files': list(row.get('files') or [])[:50], 'changes': dict(row.get('changes') or {}),
                       'origin_link': row.get('source', 'auto')})
    for row in mrs or ():
        events.append({'kind': 'merge_request', 'id': str(row.get('iid', '')), 'source': 'gitlab', 'origin': 'auto',
                       'at': row.get('updated_at') or row.get('created_at', ''), 'title': row.get('title', ''),
                       'url': row.get('url', ''), 'state': row.get('state', ''), 'delivery': row.get('delivery', ''),
                       'source_branch': row.get('source_branch', ''), 'target_branch': row.get('target_branch', ''),
                       'commits': [str(c) for c in row.get('commits', ())][:40], 'repo': row.get('repo', ''),
                       'origin_link': row.get('source', 'auto')})
    for row in sessions or ():
        events.append({'kind': 'session', 'id': row.get('id', ''), 'source': 'chat', 'origin': 'auto',
                       'at': row.get('updated') or row.get('created', ''), 'title': row.get('title', ''),
                       'agent': row.get('agent', ''), 'model': row.get('model', ''), 'count': row.get('count', 0)})
    for row in verifications or ():
        events.append({'kind': 'verification', 'id': row.get('id', '') or row.get('commit', ''), 'source': 'git',
                       'origin': 'auto', 'at': row.get('time', ''), 'title': row.get('summary', ''),
                       'result': row.get('result', ''), 'commit': row.get('commit', '')})
    for row in transitions or ():
        events.append({'kind': 'zentao', 'id': str(row.get('id', '')), 'source': 'zentao', 'origin': 'auto',
                       'at': row.get('time', ''), 'title': row.get('text', ''), 'status': row.get('status', '')})
    for row in hours or ():
        events.append({'kind': 'hours', 'id': row.get('id', '') or row.get('log_id', ''), 'source': 'hours',
                       'origin': 'manual' if row.get('status') == 'draft' else 'auto',
                       'at': row.get('date', '') or row.get('written_at', ''), 'title': row.get('work', ''),
                       'hours': row.get('hours', 0), 'status': row.get('status', 'written')})
    for row in notes or ():
        events.append({'kind': 'note', 'id': row.get('id', ''), 'source': 'user', 'origin': 'manual',
                       'at': row.get('at', ''), 'title': row.get('text', '')})
    timeline = dedupe_events(events)
    delivered = [e for e in timeline if e['kind'] == 'merge_request' and e.get('delivery') == DELIVERED]
    return {
        'events': timeline,
        'counts': {kind: sum(1 for e in timeline if e['kind'] == kind) for kind in EVENT_KINDS},
        'delivered': bool(delivered),
        'pending_delivery': any(e['kind'] == 'merge_request' and e.get('delivery') == PENDING for e in timeline),
        'files': sorted({f for e in timeline if e['kind'] == 'commit' for f in e['files']}),
    }


def hours_basis(task: Mapping[str, Any], record: Mapping[str, Any], day: str) -> list:
    """Evidence lines for a work-hour suggestion of ``task`` on ``day``: what was actually done.

    Only facts dated ``day`` count. The output is what the user sees under each suggested row
    (``Git：…`` / ``会话：…`` / ``验证：…``); it never invents hours.
    """
    lines = []
    commits = [e for e in record.get('events', ()) if e['kind'] == 'commit' and str(e.get('at', ''))[:10] == day]
    if commits:
        files = {f for e in commits for f in e['files']}
        lines.append(f'Git：{len(files)} 个文件，{len(commits)} 条提交（' + '、'.join(e['id'] for e in commits[:6]) + '）')
    sessions = [e for e in record.get('events', ()) if e['kind'] == 'session' and str(e.get('at', ''))[:10] == day]
    if sessions:
        lines.append('会话：' + '、'.join(e['title'] or e['id'] for e in sessions[:3]))
    verified = [e for e in record.get('events', ()) if e['kind'] == 'verification' and str(e.get('at', ''))[:10] == day]
    if verified:
        lines.append('验证：' + '；'.join(e['title'] for e in verified[:3]))
    return lines


def work_content_from_record(record: Mapping[str, Any], day: str) -> str:
    """A plain-language description of the day's work for the hour draft (commits + notes).

    Task / Bug numbers are removed: the hour entry is bound to the task already, so the number
    would only be noise in the ZenTao worklog. Falls back to '' when the day has no facts.
    """
    subjects = []
    for event in record.get('events', ()):
        if event['kind'] == 'commit' and str(event.get('at', ''))[:10] == day and event.get('title'):
            text = BUG_REFERENCE.sub('', TASK_REFERENCE.sub('', event['title']))
            text = COMMIT_PREFIX.sub('', text).strip(' #：:，,')
            if text and text not in subjects:
                subjects.append(text)
    for event in record.get('events', ()):
        if event['kind'] == 'note' and str(event.get('at', ''))[:10] == day and event.get('title'):
            if event['title'] not in subjects:
                subjects.append(event['title'])
    return '；'.join(subjects)[:600]


def summary_fingerprint(record: Mapping[str, Any], *, scope: str, day: str, extra: Any = None) -> str:
    """A cheap fingerprint of everything a summary would read; equal fingerprints mean "reuse"."""
    import hashlib, json
    payload = {'scope': scope, 'day': day, 'extra': extra,
               'events': [[e.get('kind'), e.get('id'), e.get('at'), e.get('title'), e.get('hours'), e.get('state')]
                          for e in record.get('events', ())]}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:32]


def is_verified(verification: Mapping[str, Any]) -> bool:
    """Only an executed check with a recorded outcome may be reported as verified."""
    result = str(verification.get('result', '')).strip().lower()
    return bool(result) and result not in ('', 'unknown', '未验证', '未执行', 'skipped', 'analysis')


def report_sections(kind: str) -> list:
    """Section order for a daily / weekly report; the generator fills them from real records."""
    daily = ['今日完成工作', 'Bug 处理情况', '代码提交及 MR', '实际工时', '未完成事项', '明日计划']
    weekly = ['本周重点工作', '按产品和子项目分类的成果', '需求及任务完成情况', 'Bug 修复及验证情况',
              '代码交付情况', '工时统计', '风险及待协调事项', '下周计划']
    return list(weekly if kind == 'weekly' else daily)


def empty_summary(kind: str) -> dict:
    """A summary with every section present but empty: the UI shows "no evidence" instead of text."""
    return {'kind': kind, 'sections': {name: {'text': '', 'sources': [], 'state': 'empty'} for name in report_sections(kind)},
            'warnings': ['没有可整理的研发记录。请先同步禅道、关联代码目录，或人工补充工作说明。']}
