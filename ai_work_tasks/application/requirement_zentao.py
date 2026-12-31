"""Read the bound ZenTao scope and prepare one explicitly confirmed task at a time.

Remote IDs in a snapshot are always strings.  The caller merges the snapshot under
the requirements lock and owns the write intent, confirmation and recovery state.
"""
from datetime import date
from html import escape
import re

from ai_work_tasks.domain.requirements import DOC_SECTIONS
from ai_work_tasks.domain.work_index import positive_id
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError

MAX_PRODUCTS = 20
MAX_TASK_READS = 20
MAX_STORY_READS = 5
KINDS = {'ui': 'design', 'frontend': 'devel', 'backend': 'devel', 'test': 'test'}
READ_ERRORS = (ZenTaoError, OSError, ValueError, TypeError, KeyError, AttributeError)


def _node_index(profiles):
    """A project can be linked to multiple products. Never pick one by ordering."""
    links = {}
    for node in profiles.values():
        project = positive_id(node.get('zentao_id'))
        parent = profiles.get(node.get('parent_id'))
        if not project or not parent or parent.get('parent_id') or node.get('archived') or parent.get('archived'):
            continue
        product = positive_id(parent.get('product_id'))
        if product:
            links.setdefault(project, set()).add(product)
    return links


def _task(row, links, base):
    ident = positive_id(row.get('id'))
    project = positive_id(row.get('execution_id'), row.get('business_project_id'), row.get('project_id'))
    product = positive_id(row.get('product_id'))
    candidates = links.get(project, set())
    if not product and len(candidates) == 1:
        product = next(iter(candidates))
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


def _read_tasks(client, links, data, warnings, reuse):
    active = {r['id'] for r in data.get('requirements', []) if not r.get('archived')}
    linked = {positive_id(t.get('remote_id')) for t in data.get('tasks', []) if t.get('req_id') in active}
    linked.discard('')
    tasks = {}
    try:
        for row in client.assigned(reuse=reuse):
            if not isinstance(row, dict) or row.get('assignee_account') != client.account:
                continue
            task = _task(row, links, client.base)
            if task['id'] in linked and not task['status']:
                continue  # Recheck by ID below. A blank status must not erase a saved one.
            if task['id'] and (task['story_id'] or task['id'] in linked):
                tasks[task['id']] = task
    except READ_ERRORS:
        warnings.append('读取本人禅道任务失败，已保留原有任务关联。')

    # Only explicitly linked remote tasks can be fetched outside the assigned list.
    # They may have been handed off to a different person since the last sync.
    missing = sorted(linked - tasks.keys(), key=int)
    for ident in missing[:MAX_TASK_READS]:
        try:
            task = _task(client.details(ident), links, client.base)
            if task['id'] != ident or not task['status']:
                raise ValueError()
            tasks[ident] = task
        except READ_ERRORS:
            warnings.append(f'禅道任务 #{ident} 的状态无法核对，已保留上次结果。')
    if len(missing) > MAX_TASK_READS:
        warnings.append(f'还有 {len(missing) - MAX_TASK_READS} 条非本人指派的关联任务未查询。')
    return list(tasks.values())


def _assigned_stories(client, tasks, stories, ambiguous, warnings):
    """Some assigned tasks expose only a story ID. Never enumerate unrelated products."""
    missing = dict.fromkeys(t['story_id'] for t in tasks if t['owner'] == client.account and t['story_id']
                            and t['story_id'] not in stories and t['story_id'] not in ambiguous)
    for sid in list(missing)[:MAX_STORY_READS]:
        try:
            row = client.story(sid)
            product = positive_id(row.get('product_id'))
            story = _story(row, product, client.base)
            if story['id'] != sid or not product or not story['title']:
                raise ValueError()
            stories[sid] = story
        except READ_ERRORS:
            warnings.append(f'本人任务关联的需求 #{sid} 暂时无法核对。')
    if len(missing) > MAX_STORY_READS:
        warnings.append(f'另有 {len(missing) - MAX_STORY_READS} 条关联需求超出本次补查上限。')


def pull(client, profiles, data, *, reuse=True):
    """Collect read-only snapshots. No company-wide discovery, title matching or inferred transitions."""
    links = _node_index(profiles)
    warnings, stories = [], {}
    tasks = _read_tasks(client, links, data, warnings, reuse)
    products = dict.fromkeys(t['product_id'] for t in tasks if t['owner'] == client.account and t['product_id'])
    for root in profiles.values():
        product = positive_id(root.get('product_id'))
        if product and not root.get('parent_id') and not root.get('archived'):
            products[product] = None

    ambiguous = set()
    for product in list(products)[:MAX_PRODUCTS]:
        try:
            read = getattr(client, 'iter_stories', None) or client.stories
            for row in read(product):
                if positive_id(row.get('product_id'), product) != product:
                    raise ValueError()
                story = _story(row, product, client.base)
                sid = story['id']
                if not sid or not story['title'] or sid in ambiguous:
                    continue
                if sid in stories and stories[sid]['product_id'] != product:
                    ambiguous.add(sid)
                    del stories[sid]
                    warnings.append(f'需求 #{sid} 的归属存在冲突，请核对禅道产品。')
                    continue
                stories[sid] = story
        except READ_ERRORS:
            warnings.append(f'产品 #{product} 的需求未能完整读取，已保留原有数据。')
    if len(products) > MAX_PRODUCTS:
        warnings.append(f'还有 {len(products) - MAX_PRODUCTS} 个产品超出本次查询上限。')
    _assigned_stories(client, tasks, stories, ambiguous, warnings)

    # Older versions may omit the product number on a task. A matching story
    # fills that gap. Never select a project arbitrarily from several matches.
    projects = {}
    for task in tasks:
        sid = task['story_id']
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
    for sid, choices in projects.items():
        story = stories[sid]
        if not story['project_id'] and len(choices) == 1:
            story['project_id'] = next(iter(choices))
    return dict(stories=list(stories.values()), tasks=tasks, warnings=warnings)


def _remote_binding(req, profiles, field, remote_field, parent_id=''):
    """A team record can arrive before the local tree. Require a verified local binding to publish."""
    local = req.get(field)
    remote = req.get('remote_' + field)
    if remote and not positive_id(remote):
        raise ValueError('禅道产品或项目编号无效。')
    matches = [(key, positive_id(row.get(remote_field))) for key, row in profiles.items()
               if (row.get('parent_id') or '') == parent_id and not row.get('archived')
               and positive_id(row.get(remote_field)) and (not local or key == local)
               and (not remote or positive_id(row.get(remote_field)) == str(remote))]
    if not (local or remote) or len(matches) != 1:
        raise ValueError('请先核对本机绑定的禅道产品及其下属项目。')
    return matches[0]


def task_plan(req, task, profiles):
    """Use persisted business fields only. The preview and write use exactly the same values."""
    if req.get('archived') or req.get('stage') == 'done' or task.get('req_id') != req.get('id'):
        raise ValueError('需求已归档、已发布或任务不属于当前需求。')
    if task.get('remote_id'):
        raise ValueError('任务已经关联禅道，请勿重复创建。')
    local_product, product = _remote_binding(req, profiles, 'product_id', 'product_id')
    _, project = _remote_binding(req, profiles, 'project_id', 'zentao_id', local_product)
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
    if not any(positive_id(row.get('id')) == project for row in client.executions(product)):
        raise ValueError('禅道项目不属于当前产品或当前账号没有项目权限。')
    remote = client.story(story)
    if positive_id(remote.get('id')) != story or positive_id(remote.get('product_id')) != product:
        raise ValueError('禅道需求与目标产品不一致。')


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
    remote = _task(details, {}, client.base)
    if (remote['id'] != ident or not remote['status'] or details.get('name') != row['name']
            or details.get('assignee_account') != row['assignedTo'] or remote['project_id'] != plan['project']
            or remote['product_id'] not in ('', plan['product']) or remote['story_id'] != positive_id(row['story'])):
        raise ValueError('任务编号、名称、指派账号、需求或项目与原提交不一致。')
    return remote['status']
