"""Application use cases for development records, delivery links and AI dev context.

The record of a task / Bug is assembled here from facts other modules already own:

* local Git commits (``tasks.work_task_evidence``), read once per repo / version and kept when
  the commit subject names the task (or the Bug bound to it) or the user bound it;
* GitLab merge requests (``tasks.work_task_plan.merge_requests``), owned by a task only when
  they name it (``domain.development.merge_request_targets``) or the user bound them;
* AI sessions bound to the task (``integrations.workspace_chat``);
* work-hour drafts and written ZenTao logs (``tasks.work_tasks``);
* the task's own flow history and the Bug-fix step records.

Nothing here writes to ZenTao or GitLab. Manual links are the only persisted state (top-level
``links`` of ``禅道任务.json``); automatic findings are recomputed on every read and merged with
the manual ones through ``domain.development.merge_links`` so the user's corrections survive.
"""
from datetime import date, timedelta
import re
import subprocess

from ai_work_tasks.domain.development import (DELIVERED, build_record, commit_targets, merge_links,
                                              merge_request_targets, summary_fingerprint)
from ai_work_tasks.runtime import configuration, now, service_url
from ai_work_tasks.tasks.work_task_evidence import identity, local_project, read_repo
from ai_work_tasks.tasks.work_task_plan import (connect_gitlab, gitlab_project, merge_requests,
                                                repo_catalog)

MAX_EVENTS = 400
MAX_COMMITS_PER_READ = 400


def _safe(call, *args, **kwargs):
    """Run an integration read; a failing source yields ``None`` instead of breaking the record."""
    try:
        return call(*args, **kwargs)
    except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError):
        return None


def _settings(root):
    settings = configuration(root)
    return settings, service_url(settings.get('gitlab_url')), settings.get('gitlab_account') or ''


def _git_folder(task, root):
    """``(folder, project_path)`` of the task's code, or ``(None, '')`` when it has none."""
    try:
        if task.get('local_path'):
            _directory, folder, project_path = local_project(task['local_path'])
            return folder, project_path
        repo = (task.get('mapping') or {}).get('repo', '')
        return (repo_catalog(repo, root=root), '') if repo else (None, '')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None, ''


def _version(task):
    return (task.get('mapping') or {}).get('version') or (task.get('workspace') or {}).get('branch') or ''


def _repo_label(task, folder):
    return (task.get('mapping') or {}).get('repo', '') or task.get('local_path', '') or (str(folder) if folder else '')


def commits_of(root, task, start, end, *, folder=None, project_path=''):
    """The author's commits in the task's repo between ``start`` and ``end`` inclusive.

    Returns every commit the author made in that window (not only the ones naming the task):
    the caller decides which ones belong to the task through ``commit_targets``. One ``git log``
    per day, capped at ``MAX_COMMITS_PER_READ``.
    """
    folder = folder or _git_folder(task, root)[0]
    if not folder:
        return [], ''
    label = _repo_label(task, folder)
    owner = _safe(identity, root, folder)
    if not owner:
        return [], label
    rows = []
    day = end
    # read_repo() reads one day at a time (``--since-as-filter`` starts two days earlier and
    # filters by exact date); walk the window from its end so the newest days come first.
    while day >= start and len(rows) < MAX_COMMITS_PER_READ:
        chunk = _safe(read_repo, folder, folder, *owner, day, None, project_path=project_path)
        if not chunk:
            day -= timedelta(days=1)
            continue
        rows.extend(chunk['commits'])
        day -= timedelta(days=1)
    unique = {}
    for row in rows:
        unique.setdefault(row['commit'], row)
    return list(unique.values())[:MAX_COMMITS_PER_READ], label


def merge_requests_of(root, task, day, *, folder=None, project_path='', api=None):
    """Merge requests of the author on the task's version up to ``day`` (read-only GitLab)."""
    folder = folder or _git_folder(task, root)[0]
    if not folder:
        return [], ''
    settings, gitlab, author = _settings(root)
    if not author:
        return [], ''
    try:
        project = project_path or gitlab_project(folder, root)
        api = api or connect_gitlab(root, folder)
    except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError):
        return [], ''
    suffixes = settings.get('branch_suffixes', ['dev'])
    rows = _safe(merge_requests, api, project, _version(task), day, gitlab=gitlab, author=author,
                 suffixes=suffixes, limit=60) or []
    for row in rows:
        row['repo'] = project
    return rows, project


def sessions_of(root, key):
    """AI sessions bound to ``key`` (task key), newest first, as timeline events."""
    try:
        from ai_work_tasks.integrations import workspace_chat as chat
        sessions = chat._read(root)
    except (OSError, ValueError, AttributeError):
        return []
    rows = []
    for session in sessions:
        if session.get('task_key') != key:
            continue
        rows.append({'id': session['id'], 'kind': 'session', 'source': 'chat', 'origin': 'auto',
                     'at': session.get('updated') or session.get('created') or '', 'title': session.get('title') or '',
                     'agent': session.get('agent') or '', 'model': session.get('model') or '',
                     'count': len(session.get('messages') or []), 'cwd': session.get('cwd') or ''})
    rows.sort(key=lambda r: r['at'], reverse=True)
    return rows


def hours_of(data, task_id):
    """Hour rows (draft + written) of ``task_id`` across every week."""
    rows = []
    for week in data.values():
        if not isinstance(week, dict):
            continue
        for day, draft in (week.get('days') or {}).items():
            for row in (draft.get('rows') or []):
                if row.get('task_id') == task_id:
                    rows.append(dict(row, date=day, kind='hours', source='hours',
                                     id=row.get('id') or f'{day}:{row.get("task_id")}',
                                     origin='manual' if row.get('status') == 'draft' else 'auto'))
        for log in (week.get('logs') or {}).values():
            if log.get('task_id') == task_id:
                rows.append(dict(log, kind='hours', source='hours', origin='auto', status='written'))
    return rows


def transitions_of(task):
    """Flow history of the task (stage changes, Bug-fix step records) as timeline events."""
    work = task.get('workspace') or {}
    rows = []
    for index, item in enumerate(work.get('history') or ()):
        rows.append({'id': f'h{index}', 'kind': 'zentao', 'source': 'user', 'origin': 'auto',
                     'at': item.get('time') or item.get('at', ''), 'title': item.get('text', ''), 'role': item.get('role', '')})
    progress = work.get('bugfix') or {}
    for index, item in enumerate(progress.get('records') or ()):
        step = item.get('step', '')
        rows.append({'id': f'bug{index}', 'kind': 'verification', 'source': 'user', 'origin': 'auto',
                     'at': item.get('time') or item.get('at', ''),
                     'title': f'{step}：{(item.get("summary") or "")[:80]}',
                     # A triage / fix report is analysis, not a test run; only ``commit`` is a fact.
                     'result': 'done' if step == 'commit' else 'analysis', 'commit': item.get('commit', '')})
    return rows


def _pending(mrs, commits, links, task, bug):
    """What could not be attributed automatically and needs the user's confirmation."""
    rows = []
    linked_mrs = {str(x['value']) for x in links.get('mrs', ())}
    linked_commits = {str(x['value']) for x in links.get('commits', ())}
    for row in mrs:
        state = row.get('delivery', '')
        if str(row['iid']) in linked_mrs:
            continue
        if state == DELIVERED:
            # Merged but names no task of this record: ask instead of guessing.
            targets = merge_request_targets(row['title'], row.get('description', ''), row.get('commits', ()))
            if not targets['tasks'] and not targets['bugs']:
                rows.append({'kind': 'mr', 'id': row['iid'], 'title': row['title'], 'url': row['url'],
                             'state': row.get('state', ''), 'delivery': state, 'reason': '已合并但未引用任务编号，请确认是否属于本任务'})
        elif state == 'rejected':
            rows.append({'kind': 'mr', 'id': row['iid'], 'title': row['title'], 'url': row['url'],
                         'state': row.get('state', ''), 'delivery': state, 'reason': '已关闭未合并，不作为交付依据'})
        else:
            rows.append({'kind': 'mr', 'id': row['iid'], 'title': row['title'], 'url': row['url'],
                         'state': row.get('state', ''), 'delivery': state, 'reason': '待审阅，尚未合并'})
    for row in commits:
        if str(row['id']) in linked_commits:
            continue
        targets = commit_targets(row.get('subject', ''))
        if targets['hashes'] and not targets['tasks'] and not targets['bugs']:
            rows.append({'kind': 'commit', 'id': row['id'], 'title': row['subject'], 'delivery': '',
                         'reason': '提交只写了 #编号，未注明是任务还是 Bug'})
        elif not targets['tasks'] and not targets['bugs']:
            rows.append({'kind': 'commit', 'id': row['id'], 'title': row['subject'], 'delivery': '',
                         'reason': '提交未引用任务编号'})
    return rows


def _day(value, fallback):
    """Accept an ISO date (``2026-12-29``) or ``None`` from the request body."""
    if not value:
        return fallback
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return fallback


def record(root, key, task, data, *, start=None, end=None):
    """The development record of one task: timeline + link state + roll-ups.

    ``key`` is the workbench task key (``zt-<id>`` / ``local-…``); ``task`` the stored task;
    ``data`` the whole store. Automatic links are refreshed on every call and merged with the
    stored manual ones. Items that cannot be attributed go to ``pending`` for the user to confirm.
    """
    end = _day(end, now().date())
    start = _day(start, end - timedelta(days=30))
    if start > end:
        start, end = end, start
    folder, project_path = _git_folder(task, root)
    label = _repo_label(task, folder)
    commits, _label = commits_of(root, task, start, end, folder=folder, project_path=project_path)
    mrs, project = merge_requests_of(root, task, end, folder=folder, project_path=project_path)
    stored = (data.get('links') or {}).get(task['id']) or {}
    bug = str(((task.get('workspace') or {}).get('bugfix') or {}).get('bug') or '')
    found = {'commits': [], 'mrs': []}
    for row in commits:
        targets = commit_targets(row.get('subject', ''))
        if task['id'] in targets['tasks'] or (bug and bug in targets['bugs']):
            found['commits'].append({'kind': 'commit', 'value': row['commit'], 'repo': label, 'targets': targets})
    for row in mrs:
        targets = merge_request_targets(row['title'], row.get('description', ''), row.get('commits', ()))
        # A closed-but-unmerged request names the task but is not a delivery of it: keep it out of
        # the linked set (it shows under ``pending`` as 已关闭未合并).
        if row.get('delivery') == 'rejected':
            continue
        if task['id'] in targets['tasks'] or (bug and bug in targets['bugs']):
            found['mrs'].append({'kind': 'mr', 'value': row['iid'], 'repo': project, 'targets': targets})
    links = merge_links(stored, found, repo=label)
    owned_commits = {str(x['value']) for x in links['commits']}
    owned_mrs = {str(x['value']) for x in links['mrs']}
    all_mrs, all_commits = mrs, commits
    commits = [c for c in commits if str(c['commit']) in owned_commits]
    mrs = [m for m in mrs if str(m['iid']) in owned_mrs]
    built = build_record(task, commits=commits, mrs=mrs, sessions=sessions_of(root, key),
                         hours=hours_of(data, task['id']), transitions=transitions_of(task),
                         notes=(task.get('workspace') or {}).get('notes') or ())
    return {'key': key, 'task_id': task['id'], 'name': task.get('name', ''), 'bug': bug,
            'repo': label, 'version': _version(task), 'project': project,
            'events': built['events'][:MAX_EVENTS], 'counts': built['counts'],
            'delivered': built['delivered'], 'pending_delivery': built['pending_delivery'],
            'files': built['files'][:200], 'links': links,
            'pending': _pending(all_mrs, all_commits, links, task, bug),
            'fingerprint': summary_fingerprint(built, scope=key, day=end.isoformat()),
            'window': {'start': start.isoformat(), 'end': end.isoformat()}}


def link(root, data, key, kind, value, *, remove=False, **extra):
    """Bind / unbind a commit or merge request to a task on the user's request (stored in ``links``)."""
    from ai_work_tasks.domain.development import add_link, remove_link
    task_id = key[3:] if key.startswith('zt-') else key
    current = (data.get('links') or {}).get(task_id) or {}
    links = (remove_link(current, kind, value, **extra) if remove
             else add_link(current, kind, value, **extra))
    data.setdefault('links', {})[task_id] = links
    return links


def pending_deliveries(root, data, tasks, day=None):
    """Workbench roll-up: merge requests awaiting review, rejection or the user's confirmation."""
    end = day or now().date()
    rows = []
    seen = set()
    for key, task in tasks.items():
        folder, project_path = _git_folder(task, root)
        if not folder:
            continue
        mrs, project = merge_requests_of(root, task, end, folder=folder, project_path=project_path)
        for row in mrs:
            if row['iid'] in seen:
                continue
            seen.add(row['iid'])
            if row.get('delivery') != DELIVERED:
                rows.append({'kind': 'mr', 'id': row['iid'], 'title': row['title'], 'url': row['url'],
                             'task': key, 'task_id': task['id'], 'delivery': row.get('delivery', ''),
                             'reason': '已关闭未合并' if row.get('delivery') == 'rejected' else '待审阅'})
    return rows


def context(root, key, task, data, *, full=True, role='dev'):
    """The AI development context of a task, assembled from what the systems already hold.

    ``full=False`` keeps the prompt short (task, acceptance, branch, recent record); ``full``
    adds stories, design, specs, sessions, commits, merge requests and the hour state. Missing
    material is listed under ``missing`` instead of being invented; no credential enters it.
    Returns ``{'text', 'missing', 'record', 'sections'}``: ``text`` is what gets pasted into
    the tool, ``record`` the development record the text was built from.
    """
    from ai_work_tasks.integrations.workspace_ai import INSTRUCTIONS, prompt
    work = task.get('workspace') or {}
    missing = []
    if not (task.get('local_path') or (task.get('mapping') or {}).get('repo')):
        missing.append('未关联本地代码目录或仓库')
    if not (task.get('story_spec') or task.get('description')):
        missing.append('缺少需求描述或任务说明')
    if not task.get('acceptance'):
        missing.append('缺少验收条件')
    if not (work.get('branch') or (task.get('mapping') or {}).get('version')):
        missing.append('未指定目标分支')
    record_ = record(root, key, task, data) if (task.get('local_path') or (task.get('mapping') or {}).get('repo')) else None
    sections = []
    if full:
        # The reviewed prompt builder already lays out stories, design, specs, skills and routes.
        view = dict(task)
        view.setdefault('resources', [])
        view.setdefault('routes', [])
        view.setdefault('skills', {})
        view.setdefault('labels', [])
        view['routes'] = list(view['routes'])
        try:
            sections.append(('任务说明', prompt(root, view, role)))
        except (ValueError, KeyError, TypeError, OSError):
            sections.append(('任务说明', f"# {task.get('name', '')}\n{INSTRUCTIONS[role]}"))
        if record_:
            recent = [e for e in record_['events'] if e['kind'] in ('commit', 'merge_request', 'session')][:12]
            if recent:
                sections.append(('近期研发记录', '\n'.join(
                    f"- {e['at'][:16]} {e['kind']} {e.get('id', '')} {e.get('title', '')}" for e in recent)))
            linked = [e for e in record_['events'] if e['kind'] == 'merge_request']
            if linked:
                sections.append(('合并请求', '\n'.join(f"- !{e['id']} {e.get('state', '')} {e.get('url', '')}" for e in linked[:10])))
    else:
        lines = [f"# {task.get('name', '')}", INSTRUCTIONS[role]]
        for label, field_name in (('禅道', 'url'), ('目标分支', 'branch'), ('版本', 'release'), ('技术栈', 'stack')):
            value = task.get(field_name) or ''
            if value:
                lines.append(f'## {label}\n{value}')
        if task.get('acceptance'):
            lines.append('## 验收条件\n' + task['acceptance'])
        sections.append(('任务说明', '\n\n'.join(lines)))
    missing_lines = ['## 缺失资料（请补充）\n' + '\n'.join(f'- {m}' for m in missing)] if missing else []
    text = '\n\n'.join([body for _name, body in sections] + missing_lines)
    if len(text) > 12000:
        text = text[:12000] + '\n\n（上下文已截断，请按需缩小范围）'
    return {'text': text, 'missing': missing, 'record': record_, 'sections': [name for name, _ in sections],
            'fingerprint': record_['fingerprint'] if record_ else ''}
