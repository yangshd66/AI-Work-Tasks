"""Read-only project quality data. A test task, a run and a case have different IDs."""

from ai_work_tasks.domain.work_index import member_ids, positive_id
from ai_work_tasks.integrations.zentao_tasks import (
    ZenTaoError, _catalog_rows, _check_owner, _pager, _required_id, _unique_pages, plain_text,
)

READ_ERRORS = (ZenTaoError, OSError, ValueError, TypeError, AttributeError)


def _scope(client, product, project):
    product, project = _required_id(product), _required_id(project)
    try:
        relation = client.project_relation(project)
        if positive_id(relation.get('id')) == project and product in member_ids(relation):
            return product, project
    except READ_ERRORS:
        pass
    raise ZenTaoError('无法核对禅道项目与产品的关联，请刷新并检查读取权限。')


def _text(value, limit=100):
    return plain_text(value)[:limit] if isinstance(value, (str, int, float)) else ''


def _date(value):
    stamp = _text(value, 19)
    return '' if stamp.startswith('0000') else stamp


def _test_groups(block, depth=0):
    """project-testtask groups test tasks by build. Group keys are not task IDs."""
    if isinstance(block, dict) and 'id' in block:
        yield block
    elif depth < 3 and isinstance(block, (dict, list)):
        for child in block.values() if isinstance(block, dict) else block:
            yield from _test_groups(child, depth + 1)
    else:
        raise ZenTaoError('禅道测试单列表格式异常。')


def _pages(client, path, field, product, project, task=''):
    def fetch(page, total, size):
        suffix = ''
        if page > 1:
            order = {'tasks': 'id_desc', 'runs': 'all-0-id_desc',
                     'bugs': 'status,id_desc-0-all-0'}[field]
            suffix = f'-{order}-{total}-{size}-{page}'
        data = client.view(f'/{path}{suffix}.json')
        _check_owner(data, 'project', project)
        _check_owner(data, 'product', product)
        if task:
            _check_owner(data, 'task', task)
        block = data.get(field)
        rows = _test_groups(block) if field == 'tasks' else _catalog_rows(block)
        return [dict(row, id=_required_id(row.get('id'))) for row in rows], _pager(data, page, 20)

    # The pager counts the raw project rows, including other products and deleted records.
    for row in _unique_pages(fetch):
        if str(row.get('deleted')) == '1':
            continue
        if _required_id(positive_id(row.get('product'), row.get('productID'))) != product:
            continue
        _check_owner(row, 'product', product, required=True)
        _check_owner(row, 'project', project, required=not task)
        if task:
            _check_owner(row, 'task', task, required=True)
        yield row


def _test_tasks(client, product, project):
    for task in _pages(client, f'project-testtask-{project}', 'tasks', product, project):
        yield dict(id=task['id'], name=_text(task.get('name'), 300), owner=_text(task.get('owner')),
                   status=_text(task.get('status')), begin=_date(task.get('begin')), end=_date(task.get('end')))


def _runs(client, product, project, task):
    for run in _pages(client, f'testtask-cases-{task}', 'runs', product, project, task):
        yield dict(id=run['id'], test_task_id=task, case_id=_required_id(run.get('case')),
                   version=_required_id(positive_id(run.get('caseVersion'), run.get('version'))),
                   story_id=positive_id(run.get('story')), title=_text(run.get('title'), 300),
                   result=_text(run.get('lastRunResult')), last_run=_date(run.get('lastRunDate')))


def _bugs(client, product, project):
    for bug in _pages(client, f'project-bug-{project}', 'bugs', product, project):
        yield dict(id=bug['id'], title=_text(bug.get('title'), 500), status=_text(bug.get('status')),
                   owner=_text(bug.get('assignedTo')), severity=_text(bug.get('severity')),
                   story_id=positive_id(bug.get('story')), task_id=positive_id(bug.get('task')),
                   case_id=positive_id(bug.get('case')), test_task_id=positive_id(bug.get('testtask')))


def project_bugs(client, product, project):
    """Read one complete Bug list without depending on access to test tasks."""
    product, project = _scope(client, product, project)
    try:
        return list(_bugs(client, product, project))
    except READ_ERRORS:
        raise ZenTaoError('项目 Bug 未能完整读取，请刷新并检查读取权限。') from None


def project_quality(client, product, project):
    """A denied or incomplete test task does not hide successful reads from other sources."""
    product, project = _scope(client, product, project)
    warnings = []

    def collect(rows, label):
        try:
            yield from rows
        except READ_ERRORS:
            warnings.append(f'{label}未能完整读取，请刷新并检查读取权限。')

    tasks = list(collect(_test_tasks(client, product, project), '禅道测试单'))
    runs = {}
    for task in tasks:
        task_id = task['id']
        for run in collect(_runs(client, product, project, task_id), f'测试单 #{task_id} 的执行记录'):
            runs.setdefault(run['id'], run)
    bugs = list(collect(_bugs(client, product, project), '项目 Bug'))
    return dict(test_tasks=tasks, runs=list(runs.values()), bugs=bugs, warnings=warnings)


def case_detail(client, product, project, test_task_id, case_id, version, run_id, *, story_id=''):
    """Recheck the selected run on the server before requesting its versioned steps."""
    task, case_id, version, run_id = map(_required_id, (test_task_id, case_id, version, run_id))
    product, project = _scope(client, product, project)
    try:
        if not any(t['id'] == task for t in _test_tasks(client, product, project)):
            raise ValueError()
        run = next((r for r in _runs(client, product, project, task) if r['id'] == run_id), None)
        if (not run or run['case_id'] != case_id or run['version'] != version
                or (story_id and run['story_id'] != story_id)):
            raise ValueError()
        data = client.view(f'/testcase-view-{case_id}-{version}-testtask-{task}.json')
        _check_owner(data, 'task', task, required=True)
        _check_owner(data, 'run', run_id, required=True)
        case = data.get('case')
        _check_owner(case, 'product', product, required=True)
        _check_owner(case, 'project', project)
        if story_id:
            _check_owner(case, 'story', story_id, required=True)
        if (positive_id(case.get('id')) != case_id or str(case.get('deleted')) == '1'
                or positive_id(data.get('version'), case.get('currentVersion'), case.get('version')) != version):
            raise ValueError()
        steps = [dict(desc=_text(step.get('desc'), 8000), expect=_text(step.get('expect'), 8000))
                 for step in _catalog_rows(case.get('steps') or [])]
        return dict(id=case_id, title=_text(case.get('title'), 300), version=version, run_id=run_id,
                    precondition=_text(case.get('precondition'), 12000), steps=steps,
                    result=run['result'] or _text(case.get('lastRunResult')))
    except READ_ERRORS:
        raise ZenTaoError('无法核对用例、版本或执行记录，请刷新测试单并检查读取权限。') from None
