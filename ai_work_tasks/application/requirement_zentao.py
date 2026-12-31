"""Read the bound ZenTao scope and prepare one explicitly confirmed task at a time.

Remote IDs in a snapshot are always strings.  The caller merges the snapshot under
the requirements lock and owns the write intent, confirmation and recovery state.
"""
from datetime import date
from html import escape
from inspect import getattr_static
import re

from ai_work_tasks.domain.requirements import DOC_SECTIONS
from ai_work_tasks.domain.work_index import binding_ids, positive_id
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError, ZenTaoMissingView

MAX_PRODUCTS = 20
MAX_TASK_READS = 20
MAX_STORY_READS = 20
KINDS = {'ui': 'design', 'frontend': 'devel', 'backend': 'devel', 'test': 'test'}
READ_ERRORS = (ZenTaoError, OSError, ValueError, TypeError, KeyError, AttributeError)


def _node_index(nodes):
    """A project can be linked to multiple products. Never pick one by ordering."""
    links = {}
    for (product, project), node in nodes.items():
        if product and node:
            links.setdefault(project, set()).add(product)
    return links


def _task(row, base):
    ident = positive_id(row.get('id'))
    project = positive_id(row.get('execution_id'), row.get('business_project_id'), row.get('project_id'))
    product = positive_id(row.get('product_id'))
    return dict(id=ident, story_id=positive_id(row.get('story_id')), project_id=project,
                product_id=product, status=str(row.get('status') or '')[:40],
                title=str(row.get('name') or '')[:500], owner=str(row.get('assignee_account') or '')[:100],
                url=f'{base}/task-view-{ident}.html')


def _story(row, product, base):
    ident = positive_id(row.get('id'))
    doc = row.get('doc') or {}
    priority = str(row.get('priority') or '')
    return dict(id=ident, product_id=product, project_id=positive_id(row.get('project_id')),
                title=str(row.get('title') or '')[:200], status=str(row.get('status') or '')[:40],
                owner=str(row.get('owner') or '')[:100], priority=int(priority) if priority in ('1', '2', '3', '4') else 3,
                doc={key: doc[key][:20000] for key in DOC_SECTIONS if isinstance(doc.get(key), str)},
                url=f'{base}/story-view-{ident}.html')


def _batch(values, cursors, key, limit, warnings, label):
    """Resume bounded reads on later polls, even if one item repeatedly fails."""
    if len(values) <= limit:
        cursors.pop(key, None)
        return values
    start = cursors.get(key, 0)
    if type(start) is not int or not 0 <= start < len(values):
        start = 0
    batch = values[start:start + limit]
    cursors[key] = (start + len(batch)) % len(values)
    warnings.append(f'{label}分批同步中，本轮查询第 {start + 1}–{start + len(batch)} 项，共 {len(values)} 项。')
    return batch


def _read_tasks(client, data, warnings, cursors, reuse):
    active = {r['id'] for r in data.get('requirements', []) if not r.get('archived')}
    linked = {positive_id(t.get('remote_id')) for t in data.get('tasks', []) if t.get('req_id') in active}
    linked.discard('')
    tasks = {}
    assigned = None
    try:
        rows = list(client.assigned(reuse=reuse))
        assigned = [positive_id(t.get('id')) for t in rows
                    if isinstance(t, dict) and t.get('assignee_account') == client.account and positive_id(t.get('id'))]
        for row in rows:
            if not isinstance(row, dict) or row.get('assignee_account') != client.account:
                continue
            task = _task(row, client.base)
            if task['id'] in linked and not task['status']:
                continue  # Recheck by ID below. A blank status must not erase a saved one.
            # An explicitly detached task clears its old cached story association.
            if task['id']:
                tasks[task['id']] = task
    except READ_ERRORS:
        warnings.append('读取本人禅道任务失败，已保留原有任务关联。')

    # Only explicitly linked remote tasks can be fetched outside the assigned list.
    # They may have been handed off to a different person since the last sync.
    missing = sorted(linked - tasks.keys(), key=int)
    for ident in _batch(missing, cursors, 'tasks', MAX_TASK_READS, warnings, '关联任务'):
        try:
            task = _task(client.details(ident), client.base)
            if task['id'] != ident or not task['status']:
                raise ValueError()
            tasks[ident] = task
        except READ_ERRORS:
            warnings.append(f'禅道任务 #{ident} 的状态无法核对，已保留上次结果。')
    return list(tasks.values()), assigned


def _product_page(client, product, pages, warnings):
    """An explicit sync can import one page per unscoped product without draining the entire site."""
    if getattr_static(client, 'product_story_page', None) is None:
        # Older adapters may only support reading a whole product.
        return (getattr(client, 'iter_stories', None) or client.stories)(product)
    state = pages.get(product) or {}
    page = state.get('page', 1)
    rows, pager = client.product_story_page(product, page, state.get('total', 0), state.get('size', 0))
    ids = {positive_id(row.get('id')) for row in rows} - {''}
    seen = set(state.get('seen_ids', []))
    if (pager['pageID'] != page or (page > 1 and not ids.difference(seen))
            or pager['pageTotal'] < state.get('pages', 0)):
        raise ValueError()
    seen.update(ids)
    if page < pager['pageTotal']:
        pages[product] = dict(page=page + 1, total=pager['recTotal'], size=pager['recPerPage'],
                              pages=pager['pageTotal'], seen_ids=sorted(seen))
        warnings.append(f'产品 #{product} 已同步第 {page}/{pager["pageTotal"]} 页，下次手动同步时继续。')
    else:
        if len(seen) < max(state.get('total', 0), pager['recTotal']):
            raise ValueError()
        pages.pop(product, None)
    return rows


def _catalog(client, bindings, links, cursors, warnings, background, health):
    """Prefer project scopes. A failed project read must not silently widen scope to its whole product."""
    products, nodes = bindings
    roots = {pid for pid, local in products.items() if local}
    scopes = []
    if getattr_static(client, 'iter_project_stories', None) is not None:
        scopes = [(pid, project) for project, products in links.items() for pid in products]
        # Archived or duplicated nodes cannot turn a narrow sync into a product-wide read.
        roots.difference_update(product for product, _ in nodes)
    pages = {k: v for k, v in cursors.get('pages', {}).items() if k in roots}
    cursors['pages'] = pages
    if not background or getattr_static(client, 'product_story_page', None) is None:
        scopes.extend((pid, '') for pid in roots)
    cursor = 'background_catalog' if background else 'manual_catalog'
    for product, project in _batch(sorted(scopes), cursors, cursor, MAX_PRODUCTS, warnings, '需求目录'):
        last_page = pages.get(product)
        health['attempts'] += 1
        try:
            # Keep earlier verified pages if a later one fails. No missing row
            # on an incomplete pull is evidence that its remote record was removed.
            records = (client.iter_project_stories(project, product) if project else
                       _product_page(client, product, pages, warnings))
            for row in records:
                if positive_id(row.get('product_id'), product) != product:
                    raise ValueError()
                story = _story(row, product, client.base)
                if project and story['project_id'] != project:
                    raise ValueError()
                if story['id'] and story['title']:
                    yield story
        except READ_ERRORS:
            health['failed'] += 1
            if not project:
                # Retry a transient failure on the same page. A changed or stale
                # pager must not leave this product stuck there permanently.
                if last_page and not last_page.get('retry'):
                    pages[product] = dict(last_page, retry=True)
                else:
                    pages.pop(product, None)
            label = f'项目 #{project}' if project else f'产品 #{product}'
            warnings.append(f'{label} 的需求未能完整读取，已保留原有数据。')


def _collect(stories, projects, conflicts, warnings, story):
    sid = story['id']
    if sid in conflicts:
        return
    previous = stories.get(sid)
    if previous and story['product_id'] != previous['product_id']:
        conflicts.add(sid)
        del stories[sid]
        warnings.append(f'需求 #{sid} 的归属存在冲突，请核对禅道产品。')
        return
    if previous:
        story['doc'] = {**previous['doc'], **story['doc']}
        for key in ('status', 'owner'):
            story[key] = story[key] or previous[key]
    stories[sid] = story
    if story['project_id']:
        projects.setdefault(sid, set()).add(story['project_id'])


def pull(client, profiles, data, *, reuse=True):
    """Collect read-only snapshots. No company-wide discovery, title matching or inferred transitions."""
    bindings = binding_ids(profiles)
    links = _node_index(bindings[1])
    cursors = dict(data.get('pull_cursors') or {})
    warnings, stories, projects, conflicts = [], {}, {}, set()
    tasks, assigned = _read_tasks(client, data, warnings, cursors, reuse)
    probe = dict(attempts=0, failed=0)
    task_warnings = len(warnings)
    for story in _catalog(client, bindings, links, cursors, warnings, reuse, probe):
        _collect(stories, projects, conflicts, warnings, story)

    # Project list rows on the company build omit spec/verify. Only supplement
    # IDs explicitly associated with this account, never every row in a product.
    needed = dict.fromkeys(t['story_id'] for t in tasks if t['owner'] == client.account and t['story_id']
                           and t['story_id'] not in conflicts
                           and not stories.get(t['story_id'], {}).get('doc', {}).get('features'))
    for sid in _batch(list(needed), cursors, 'stories', MAX_STORY_READS, warnings, '关联需求'):
        probe['attempts'] += 1
        try:
            row = client.story(sid)
            product = positive_id(row.get('product_id'))
            story = _story(row, product, client.base)
            if story['id'] != sid or not product or not story['title']:
                raise ValueError()
            _collect(stories, projects, conflicts, warnings, story)
            explicit = {positive_id(pid) for pid in row.get('project_ids') or []} - {''}
            if explicit:
                story['project_ids'] = sorted(explicit)
                projects.setdefault(sid, set()).update(explicit)
        except READ_ERRORS:
            probe['failed'] += 1
            warnings.append(f'本人任务关联的需求 #{sid} 暂时无法核对。')

    for task in tasks:
        sid = task['story_id']
        if sid in conflicts:
            task['story_id'] = ''
        if sid not in stories:
            continue
        product = stories[sid]['product_id']
        project = task['project_id']
        if ((task['product_id'] and task['product_id'] != product)
                or (project in links and product not in links[project])):
            warnings.append(f'任务 #{task["id"]} 与需求 #{sid} 的产品归属不一致，已跳过关联。')
            task['story_id'] = ''
            continue
        task['product_id'] = product
        if project:
            projects.setdefault(sid, set()).add(project)
    for sid, story in stories.items():
        choices = projects.get(sid, set())
        story['project_id'] = next(iter(choices)) if len(choices) == 1 else ''
        if len(choices) > 1:
            story['project_ids'] = sorted(choices)
    status = {'assigned': 'error' if assigned is None else 'partial' if task_warnings else 'ok'}
    if probe['attempts']:
        status['stories'] = ('error' if not stories and probe['failed'] == probe['attempts'] else
                             'partial' if len(warnings) > task_warnings else 'ok')
    return dict(stories=list(stories.values()), tasks=tasks, assigned_ids=assigned, warnings=warnings,
                pull_cursors=cursors, source_status=status)


def _remote_binding(req, field, candidates):
    """A team record can arrive before the local tree. Require a verified local binding to publish."""
    local = req.get(field)
    remote = req.get('remote_' + field)
    if remote and not positive_id(remote):
        raise ValueError('禅道产品或项目编号无效。')
    matches = [ident for ident, key in candidates.items() if key and (not local or key == local)
               and (not remote or ident == str(remote))]
    if not (local or remote) or len(matches) != 1:
        raise ValueError('请先核对本机绑定的禅道产品及其下属项目。')
    return matches[0]


def task_plan(req, task, profiles):
    """Use persisted business fields only. The preview and write use exactly the same values."""
    if req.get('archived') or req.get('stage') == 'done' or task.get('req_id') != req.get('id'):
        raise ValueError('需求已归档、已发布或任务不属于当前需求。')
    if task.get('remote_id'):
        raise ValueError('任务已经关联禅道，请勿重复创建。')
    products, nodes = binding_ids(profiles)
    product = _remote_binding(req, 'product_id', products)
    project = _remote_binding(req, 'project_id', {nid: key for (pid, nid), key in nodes.items() if pid == product})
    story = positive_id(req.get('story_id'))
    if not story:
        raise ValueError('关联的禅道需求编号无效。')
    owner = str(task.get('owner') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+@-]{0,99}', owner):
        raise ValueError('请将任务负责人填写为禅道账号。')
    title = str(task.get('title') or '').strip()
    kind, priority = KINDS.get(task.get('kind')), req.get('priority', 3)
    if not title or len(title) > 500 or not kind or type(priority) is not int or not 1 <= priority <= 4:
        raise ValueError('请检查任务名称、类型与优先级。')
    estimate = task.get('estimate', 0)
    if type(estimate) not in (int, float) or not 0 <= estimate <= 1000:
        raise ValueError('预计工时应在 0 至 1000 小时之间。')
    start, end = task.get('start') or '', task.get('end') or req.get('due') or ''
    try:
        if any(value and date.fromisoformat(value).isoformat() != value for value in (start, end)) or (start and end and start > end):
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError('请检查任务起止日期。') from None
    parts = [str(task.get('note') or '').strip()]
    if task.get('acceptance'):
        parts.append('验收条件\n' + str(task['acceptance']).strip())
    description = '\n\n'.join(part for part in parts if part)
    if len(description) > 20000:
        raise ValueError('任务说明过长。')
    return dict(product=product, project=project,
                row=dict(name=title, type=kind, pri=priority, module='0', story=story,
                         assignedTo=owner, estimate=estimate, estStarted=start, deadline=end, desc=description))


def verify_plan(client, plan):
    """Refuse stale project or product links even when the IDs are locally consistent."""
    project, product, story = plan['project'], plan['product'], plan['row']['story']
    if any(not value or positive_id(value) != value for value in (project, product, story)):
        raise ValueError('请先核对禅道产品、项目和需求编号。')
    relation = None
    if getattr_static(client, 'project_relation', None) is not None:
        try:
            relation = client.project_relation(project)
        except ZenTaoMissingView:
            pass  # Older installations expose executions only on the scoped product list.
    if relation is not None:
        belongs = (positive_id(relation.get('id')) == project
                   and any(positive_id(p.get('id')) == product for p in relation.get('products') or []))
    else:
        belongs = any(positive_id(row.get('id')) == project for row in client.executions(product))
    if not belongs:
        raise ValueError('禅道项目不属于当前产品或当前账号没有项目权限。')
    remote = client.story(story)
    if positive_id(remote.get('id')) != story or positive_id(remote.get('product_id')) != product:
        raise ValueError('禅道需求与目标产品不一致。')
    projects = remote.get('project_ids') or [remote.get('project_id')]
    choices = {positive_id(p) for p in projects} - {''}
    if choices and project not in choices:
        raise ValueError('禅道需求与目标项目不一致。')


def create_task(client, plan, *, verified=False):
    if not verified:
        verify_plan(client, plan)
    row = plan['row']
    # ZenTao renders desc in a rich-text editor. Keep user-supplied markup literal.
    payload = dict(row, desc=escape(row['desc']).replace('\n', '<br>'))
    ident = positive_id(client.create_task(plan['project'], payload))
    if not ident:
        raise ValueError('未能读取新任务编号，请到禅道核对。')
    return ident


def verify_created(client, plan, ident):
    """Reconcile an uncertain POST by explicit ID and a fresh ownership check, never by title search."""
    ident = positive_id(ident)
    if not ident:
        raise ValueError('请填写禅道任务编号。')
    verify_plan(client, plan)
    details, row = client.details(ident), plan['row']
    remote = _task(details, client.base)
    if (remote['id'] != ident or not remote['status'] or details.get('name') != row['name']
            or details.get('assignee_account') != row['assignedTo'] or remote['project_id'] != plan['project']
            or remote['product_id'] not in ('', plan['product']) or remote['story_id'] != positive_id(row['story'])):
        raise ValueError('任务编号、名称、指派账号、需求或项目与原提交不一致。')
    return remote['status']
