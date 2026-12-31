"""Merge remote metadata without advancing local workflow or deleting unseen work."""
from hashlib import sha256

from ai_work_tasks.application.requirements import CHILDREN, query
from ai_work_tasks.domain.requirements import new_document
from ai_work_tasks.domain.work_index import binding_ids
from ai_work_tasks.tasks.work_tasks import serial


def visible(row, scope, config):
    if row.get('team_id'):
        return row['team_id'] == config.get('team_id')
    return not row.get('sync_scope') or row['sync_scope'] == scope


def scoped(data, scope, config):
    rows = [r for r in data['requirements'] if visible(r, scope, config)]
    ids = {r['id'] for r in rows}
    return dict(requirements=rows, **{k: [t for t in data[k] if t['req_id'] in ids] for k in CHILDREN})


def replace(data, item):
    req = item['requirement']
    data['requirements'] = [req] + [r for r in data['requirements'] if r['id'] != req['id']]
    for k in CHILDREN:
        data[k] = [r for r in data[k] if r['req_id'] != req['id']] + item[k]


def local_ids(profiles, product, project, *, bindings=None):
    """Unambiguous bindings only. Never use a display name as a join key."""
    products, nodes = bindings or binding_ids(profiles)
    if not products.get(product):
        return '', ''
    return products[product], nodes.get((product, project), '')


def remove_seed(data, row):
    if not row.get('remote_seed') or row.get('team_id') or any(
            t['req_id'] == row['id'] for k in CHILDREN for t in data[k]):
        raise ValueError('这条禅道需求已经关联其他有修改的需求，请先核对。')
    data['requirements'].remove(row)


def merge_team(data, scope, config, incoming, before, warnings):
    for item in incoming:
        req = item['requirement']
        ident = req['id']
        old = next((r for r in data['requirements'] if r['id'] == ident), None)
        if old:
            # A concurrent local action or another poll may have won while we were reading.
            if old.get('team_id') != config['team_id']:
                warnings.append('有同编号的本机记录，已保留原记录并跳过冲突项。')
                continue
            if old.get('team_revision') != before.get(ident):
                continue
        if req.get('story_id'):
            related = next((r for r in data['requirements'] if r['id'] != ident
                            and visible(r, scope, config) and r.get('story_id') == req['story_id']), None)
            if related:
                try:
                    remove_seed(data, related)
                except ValueError as error:
                    warnings.append(str(error))
                    continue
        replace(data, item)


def detect_changes(previous, story, stamp):
    """Compare only fields actually present on two reads of this product/story."""
    observed = dict(previous.get('observed') or {})
    changed = []
    fields = [('title', '标题', story.get('title')), ('status', '状态', story.get('status')),
              ('owner', '负责人', story.get('owner'))]
    fields.extend((key, '需求内容', value) for key, value in story.get('doc', {}).items())
    for key, label, value in fields:
        if not value:
            continue  # A brief catalog row omits document sections available on details.
        digest = sha256(str(value).encode()).hexdigest()
        if key in observed and observed[key] != digest and label not in changed:
            changed.append(label)
        observed[key] = digest
    notice = dict(time=stamp, fields=changed) if changed else previous.get('change')
    return dict(observed=observed, change=notice)


def merge_remote(data, scope, config, state, remote, profiles, stamp):
    """Refresh untouched imports only. Changed drafts, team workflow and remote state stay separate."""
    if isinstance(remote.get('assigned_ids'), list):
        state['assigned_ids'] = remote['assigned_ids']
    if isinstance(remote.get('pull_cursors'), dict):
        state['pull_cursors'] = remote['pull_cursors']
    stories = {r['id']: r for r in state.get('stories', [])}
    tasks = {t['id']: t for t in state.get('remote_tasks', [])}
    for task in remote['tasks']:
        old = tasks.get(task['id'], {})
        if not task.get('status') and old.get('status'):
            task = dict(task, status=old['status'])
        tasks[task['id']] = task
    state['remote_tasks'] = list(tasks.values())
    by_story = {r['story_id']: r for r in data['requirements']
                if r.get('story_id') and visible(r, scope, config)}
    bindings = binding_ids(profiles)
    for story in remote['stories']:
        sid = story['id']
        row = by_story.get(sid)
        known = (row or {}).get('remote_product_id') or stories.get(sid, {}).get('product_id')
        if known and known != story['product_id']:
            remote['warnings'].append(f'需求 #{sid} 的禅道产品已变化，保留原绑定，请核对归属。')
            continue
        # A later batch may show only one of several projects for this story.
        # Only an explicit list from story detail can resolve prior ambiguity.
        projects = set(story.get('project_ids', []))
        if not projects:
            projects.update(stories.get(sid, {}).get('project_ids', []))
            if (row or {}).get('remote_project_id'):
                projects.add(row['remote_project_id'])
        if story.get('project_id'):
            projects.add(story['project_id'])
        stories[sid] = dict(id=sid, product_id=story['product_id'], title=story['title'],
                            project_ids=sorted(projects),
                            status=story.get('status') or stories.get(sid, {}).get('status', ''),
                            **detect_changes(stories.get(sid, {}), story, stamp))
        if row and not row.get('remote_seed'):
            continue
        remote_project = next(iter(projects)) if len(projects) == 1 else ''
        product, project = local_ids(profiles, story['product_id'], remote_project, bindings=bindings)
        if not row:
            row = dict(id='r' + serial()[:12], code='ZT-' + sid, stage='draft', created_at=stamp,
                       updated_at=stamp, story_id=sid, sync_scope=scope, remote_seed=True, needs_ui=True,
                       version=1, revisions=[], logs=[], due='', source='禅道')
            data['requirements'].append(row)
            by_story[sid] = row
        doc = dict(row.get('doc') or new_document())
        doc.update({k: v for k, v in story.get('doc', {}).items() if k in doc and v})
        update = dict(title=story.get('title') or row.get('title') or '禅道需求 #' + sid,
                      product_id=product, project_id=project,
                      remote_product_id=story['product_id'], remote_project_id=remote_project,
                      owner=story.get('owner') or row.get('owner', ''), priority=story.get('priority') or 3, doc=doc)
        if any(row.get(k) != v for k, v in update.items()):
            row.update(update, updated_at=stamp)
    state['stories'] = list(stories.values())


def response(data, scope, state, name, body, today):
    config = state.get('team') or {}
    result = query(scoped(data, scope, config), name, body, today)
    catalog = {s['id']: s for s in state.get('stories', [])}
    tasks = {t['id']: t for t in state.get('remote_tasks', [])}
    by_story = {}
    for task in tasks.values():
        if task.get('story_id'):
            by_story.setdefault(task['story_id'], []).append(task)
    for row in result.get('requirements', [result.get('requirement')]):
        story_id = row.get('story_id')
        if story_id:
            story = catalog.get(story_id, {})
            product = row.get('remote_product_id')
            if not product or story.get('product_id') == product:
                row['story_status'] = story.get('status') or row.get('story_status', '')
            row['remote_tasks'] = [t for t in by_story.get(story_id, [])
                                   if not product or not t.get('product_id') or t['product_id'] == product]
        row.pop('sync_scope', None)
    for task in result['tasks']:
        if task.get('remote_id') in tasks:
            task['remote_status'] = tasks[task['remote_id']]['status']
    if name == 'requirements-list':
        result['sync'] = dict(directory=config.get('directory', ''), enabled=bool(config),
                              online=bool(config and state.get('online')), synced_at=state.get('synced_at', ''),
                              warnings=state.get('warnings', []),
                              stories=[{k: s.get(k, '') for k in ('id', 'product_id', 'title', 'status')}
                                       for s in catalog.values()])
    return result
