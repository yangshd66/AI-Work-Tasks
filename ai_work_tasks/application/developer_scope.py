"""Personal projections of local work and collaboration. Never prune shared records."""
from datetime import date, timedelta

from ai_work_tasks.domain.requirements import STAGE_TASKS
from ai_work_tasks.domain.work_index import positive_id
from ai_work_tasks.runtime import now

FINISHED = ('done', 'closed', 'cancel', 'cancelled', 'canceled')


def mine(task, actor, week, removed=()):
    # Local tasks and pre-account weekly records were added by the user on this device.
    if not week or 'assignee_account' not in task:
        return True
    return bool(actor and ((task.get('assignee_account') == actor and str(task.get('id')) not in removed) or
                           task.get('status') in FINISHED and task.get('finished_by') == actor))


def group(task, week, profile):
    work = task.get('workspace') or {}
    if work.get('archived') or task.get('status') in FINISHED or not week and work.get('stage') == 'done':
        return 'history'
    if task.get('status') in ('pause', 'paused'):
        return 'paused'
    if work.get('ownership_pending') or not profile:
        return 'pending'
    return 'active'


def personal(result, actor, state, bug_stories=()):
    """Filter the response only. Transitions and team updates still check all dependencies."""
    assigned = set(state['assigned_ids']) if 'assigned_ids' in state else None
    remote = {t['id']: t for t in state.get('remote_tasks', [])}

    def belongs(task):
        return task.get('owner') == actor and (assigned is None or task['id'] in assigned
                                              or task.get('status') in FINISHED)

    def own_split(task):
        linked = remote.get(task.get('remote_id'))
        return belongs(linked) if linked else task.get('owner') == actor

    all_tasks = result['tasks']
    tasks = [t for t in all_tasks if own_split(t)]
    related = {t['req_id'] for t in tasks}
    assigned_dev = {t['req_id'] for t in tasks if t.get('kind') in STAGE_TASKS['dev'] and t.get('owner') == actor}
    rows = []
    for row in result.get('requirements', [result.get('requirement')]):
        linked = [t for t in row.get('remote_tasks', []) if belongs(t)]
        bug_link = (row.get('remote_product_id'), row.get('story_id')) in bug_stories
        if linked or row['id'] in related or row.get('owner') == actor or bug_link:
            # A story or Bug can remain visible after ZenTao has reassigned the task.
            if row.get('receipt') and row['id'] not in assigned_dev:
                row = dict(row, receipt=dict(row['receipt'], mine='', accepted_at=''))
            rows.append(dict(row, remote_tasks=linked))
    if 'requirement' in result:
        if not rows:
            raise FileNotFoundError('需求不在我的工作范围内，请刷新。')
        result['requirement'] = rows[0]
    else:
        result['requirements'] = rows
        stories = {r.get('story_id') for r in rows}
        result['sync']['stories'] = [s for s in result['sync']['stories'] if s['id'] in stories]
    result['tasks'] = tasks
    task_keys = {(t['req_id'], t['id']) for t in tasks}
    visible = {r['id'] for r in rows}
    # A defect without a development task is shared by this requirement's developers.
    # A specific frontend/backend assignment must never leak to its siblings.
    shared = {(t['req_id'], t['id']) for t in all_tasks if t.get('kind') in ('test', 'ui')}
    developers = related | {r['id'] for r in rows if r.get('remote_tasks')}
    result['bugs'] = [b for b in result['bugs'] if b['req_id'] in visible and (
        (b['req_id'], b.get('task_id')) in task_keys or b.get('owner') == actor or
        (not b.get('owner') and b['req_id'] in developers
         and (not b.get('task_id') or (b['req_id'], b['task_id']) in shared)))]
    result['cases'] = [c for c in result['cases'] if c['req_id'] in visible]
    return result


def task_ids(snapshot, row):
    return ({positive_id(t.get('remote_id')) for t in snapshot['tasks'] if t['req_id'] == row['id']}
            | {positive_id(t.get('id')) for t in row.get('remote_tasks', [])}) - {''}


def requirement_for(snapshot, task):
    tid, sid = positive_id(task.get('id')), positive_id(task.get('story_id'))
    product = positive_id(task.get('product_id'))
    direct, stories = [], []
    for row in snapshot['requirements']:
        if product and row.get('remote_product_id') and product != row['remote_product_id']:
            continue
        if sid and row.get('story_id') and row['story_id'] != sid:
            continue
        if tid in task_ids(snapshot, row):
            direct.append(row['id'])
        elif sid and row.get('story_id') == sid:
            stories.append(row['id'])
    matches = direct or stories
    if len(matches) > 1:
        raise ValueError('存在多个关联需求，请先核对绑定。')
    return matches[0] if matches else ''


def removed_ids(local, config):
    cache = local.get('personal_index', {})
    if cache.get('account') == config.get('zentao_account') and cache.get('site') == config.get('zentao_url'):
        return set(cache.get('removed', []))
    return set()


def bug_links(local, config):
    cache = local.get('personal_bugs', {})
    if cache.get('account') == config.get('zentao_account') and cache.get('site') == config.get('zentao_url'):
        return {(b['product_id'], b['story_id']) for b in cache.get('links', [])}
    return set()


def bug_rows(items):
    # This projection only accepts rows from the authenticated my-bug-assignedTo list.
    return [dict(id=positive_id(row.get('id')), title=str(row.get('title') or '')[:500],
                 status=str(row.get('raw_status') or row.get('status') or '')[:40],
                 deadline=str(row.get('deadline') or '')[:10])
            for row in items if positive_id(row.get('id'))]


def remember_bugs(local, config, rows, links=None):
    # Refreshing a Bug list may fail independently of task sync. Never turn failure
    # into an empty successful list or transfer a previous account's assignments.
    actor, site = config.get('zentao_account'), config.get('zentao_url')
    if not actor or not site or local.get('role') not in ('dev', 'qa'):
        return
    previous = local.get('personal_bugs') or {}
    if previous.get('account') != actor or previous.get('site') != site:
        previous = {}
    at = now().isoformat(timespec='seconds')
    snapshot = dict(previous, account=actor, site=site)
    if rows is None:
        health = dict(status='error', at=at, count=0, last_success=previous.get('health', {}).get('last_success', ''))
    else:
        if links is None:
            # Raw assignment pages may omit product. Keep only previously verified
            # links still present, including legacy links that lack a Bug number.
            current = {}
            for row in rows:
                bug = positive_id(row.get('id'))
                story = positive_id(row.get('story_id'))
                if bug and story:
                    current.setdefault(story, set()).add((bug, positive_id(row.get('product_id'))))
            links = [link for link in previous.get('links', [])
                     if any((not link.get('bug_id') or link['bug_id'] == bug)
                            and (not product or product == link['product_id'])
                            for bug, product in current.get(link['story_id'], ()))]
        snapshot['rows'] = bug_rows(rows)
        snapshot['links'] = links
        health = dict(status='ok', at=at, count=len(snapshot['rows']), last_success=at)
    local['personal_bugs'] = dict(snapshot, health=health)


def remember(local, config, result, assigned):
    # A failed task pull must not replace the last complete list with an empty one.
    actor = config.get('zentao_account')
    if not actor or result.get('account') != actor:
        return
    if result.get('sources', {}).get('bug'):
        links = [dict(bug_id=positive_id(b.get('id')), product_id=b['product_id'], story_id=b['story_id']) for b in result['items']
                 if b['kind'] == 'bug' and b.get('relationship') == 'confirmed'
                 and positive_id(b.get('product_id')) and positive_id(b.get('story_id'))]
        remember_bugs(local, config, (b for b in result['items'] if b['kind'] == 'bug'), links)
    elif 'bug' in result.get('sources', {}):
        remember_bugs(local, config, None)
    if local.get('role') != 'dev' or not result.get('sources', {}).get('task'):
        return
    removed = (removed_ids(local, config) | set(index(local, config))) - set(assigned)
    fields = ('id', 'title', 'project_id', 'project_name', 'execution_id', 'product_id',
              'relationship', 'story_id', 'status', 'finished_at', 'deadline')
    local['personal_index'] = dict(account=actor, site=config.get('zentao_url'), removed=sorted(removed),
                                   rows={k: {f: t.get(f, '') for f in fields} for k, t in assigned.items()})


def index(local, config):
    snapshot = local.get('personal_index', {})
    if (local.get('role') == 'dev' and snapshot.get('account') == config.get('zentao_account')
            and snapshot.get('site') == config.get('zentao_url')):
        return snapshot.get('rows', {})
    return {}


def period(row):
    today = now().date()
    if row.get('status') in FINISHED:
        for key in ('finished_at', 'deadline'):
            try:
                day = date.fromisoformat(row.get(key, '')[:10])
            except ValueError:
                continue
            if day <= today:
                return day
    return today


def preview_records(local, config, records):
    # The weekly worklog deliberately omits older assignments. Merge lightweight rows only for
    # display. An explicit open fetches details once, using the original ID and reporting week.
    dismissed = set(local.get('dismissed', []))
    for tid, row in index(local, config).items():
        key = 'zt-' + tid
        if tid in dismissed or key in records:
            continue
        day = period(row)
        work = dict(ownership_pending=row['relationship'] != 'confirmed')
        task = dict(row, id=tid, name=row['title'], project=row['project_name'], workspace=work,
                    assignee_account=config['zentao_account'], personal_stub=True)
        records[key] = (day - timedelta(days=day.weekday())).isoformat(), task


def import_task(root, local, config, tid, requirement=None):
    from ai_work_tasks.core import workspace_connections
    if tid in local.get('dismissed', []):
        raise ValueError('该任务已在本机移除，请从新增任务重新关联。')
    row = index(local, config).get(tid)
    if not row and requirement is None:
        raise ValueError('任务不在我的指派列表，请刷新。')
    link = dict(config=config, row=row, story=(requirement or {}).get('story_id'),
                product=(requirement or {}).get('remote_product_id'))
    result = workspace_connections.sync(root, period(row or {}), tid, personal_link=link)
    if 'zt-' + tid not in result['keys']:
        raise ValueError('未能读取任务，请检查连接和指派状态后重试。')
