"""Read-only quality views for a visible requirement or a QA project."""
from ai_work_tasks.application.developer_scope import task_ids
from ai_work_tasks.domain.work_index import binding_ids, positive_id
from ai_work_tasks.integrations import zentao_quality


def _pair(row, profiles, bindings):
    """A remote pair can travel across devices. Never override a conflicting local binding."""
    products, nodes = bindings
    local_product, local_project = row.get('product_id'), row.get('project_id')
    node = profiles.get(local_project, {})
    remote_product, remote_project = row.get('remote_product_id'), row.get('remote_project_id')
    product = positive_id(remote_product or profiles.get(local_product, {}).get('product_id'))
    project = (positive_id(remote_project) if remote_project
               else positive_id(node.get('zentao_id'), node.get('execution_id')))
    pair = product, project
    if (row.get('archived') or not product or not project or products.get(product) == '' or nodes.get(pair) == ''
            or (not nodes.get(pair) and not (remote_product and remote_project))
            or (local_product and products.get(product) != local_product)
            or (local_project and nodes.get(pair) != local_project)):
        return None
    return pair


def _projects(profiles, bindings, rows):
    products, nodes = bindings
    pairs = {pair: {} for pair, key in nodes.items() if key and products.get(pair[0])}
    for row in rows:
        pair = _pair(row, profiles, bindings)
        if pair:
            pairs.setdefault(pair, row)
    projects = {}
    for (product, project), row in pairs.items():
        parent = profiles.get(products.get(product), {})
        node = profiles.get(nodes.get((product, project)), {})
        projects[product, project] = dict(
            product=product, project=project,
            name=node.get('project') or row.get('remote_project_name') or f'项目 #{project}',
            product_name=parent.get('project') or row.get('remote_product_name') or f'产品 #{product}')
    return projects


def _ids(body, *keys):
    values = tuple(body.get(k) for k in keys)
    if any(not isinstance(v, (str, int)) or not positive_id(v) for v in values):
        raise ValueError('缺少有效的禅道编号，请刷新。')
    return tuple(map(str, values))


def _scope(service, name, body):
    service.check(bindings=True)
    ident = body.get('id', '')
    if not isinstance(ident, str) or service.role not in ('dev', 'qa', 'product'):
        raise ValueError('当前角色或需求不支持查看测试与缺陷。')
    if service.role != 'qa' and (not ident or name == 'requirements-quality-options'):
        raise ValueError('仅测试人员可查看项目全量测试与缺陷。')
    listing = service.listing()
    rows = listing['requirements']
    bindings = binding_ids(service.profiles)
    if name == 'requirements-quality-options':
        return dict(projects=list(_projects(service.profiles, bindings, rows).values()))
    if not ident:
        pair = _ids(body, 'product', 'project')
        if pair not in _projects(service.profiles, bindings, rows):
            raise ValueError('未找到有效的项目绑定，请重新同步。')
        return pair, '', None
    matches = [r for r in rows if r['id'] == ident]
    pair = _pair(matches[0], service.profiles, bindings) if len(matches) == 1 else None
    if not pair:
        raise ValueError('需求不可见或产品项目绑定不明确，请重新同步。')
    if name == 'requirements-quality-case' or 'product' in body or 'project' in body:
        if _ids(body, 'product', 'project') != pair:
            raise ValueError('需求所属项目已变化，请刷新。')
    row = matches[0]
    story = positive_id(row.get('story_id'))
    tasks = task_ids(listing, row)
    for task in row.get('remote_tasks', []):
        if any(task.get(k) and positive_id(task[k]) != expected for k, expected in (
                ('product_id', pair[0]), ('project_id', pair[1]), ('story_id', story))):
            tasks.discard(positive_id(task.get('id')))
    if not story and (not tasks or name == 'requirements-quality-case'):
        raise ValueError('请先关联禅道需求。')
    return pair, story, tasks


def _related(data, story, tasks, developer):
    runs = [r for r in data['runs'] if story and r['story_id'] == story]
    test_tasks = {r['test_task_id'] for r in runs}
    cases = {(r['test_task_id'], r['case_id']) for r in runs}
    case_ids = {r['case_id'] for r in runs}

    def related(bug):
        linked = bug['task_id'] in tasks
        if developer and not linked and bug['owner'] != developer:
            return False
        if bug['story_id'] and story:
            return bug['story_id'] == story
        if bug['test_task_id']:
            return linked or (bug['test_task_id'], bug['case_id']) in cases
        return linked or bug['case_id'] in case_ids

    return dict(runs=runs, test_tasks=[t for t in data['test_tasks'] if t['id'] in test_tasks],
                bugs=[b for b in data['bugs'] if related(b)],
                warnings=['部分测试或缺陷记录未能完整读取，请检查权限并刷新。'] if data['warnings'] else [])


def action(service, name, body):
    if name not in ('requirements-quality-options', 'requirements-quality', 'requirements-quality-case'):
        raise ValueError('不支持的测试查询。')
    scope = _scope(service, name, body)
    if name == 'requirements-quality-options':
        return scope
    (product, project), story, tasks = scope
    if name == 'requirements-quality-case':
        ids = _ids(body, 'test_task_id', 'case_id', 'version', 'run_id')
        result = zentao_quality.case_detail(service.client(), product, project, *ids, story_id=story)
    else:
        data = zentao_quality.project_quality(service.client(), product, project)
        if tasks is not None:
            data = _related(data, story, tasks, service.actor if service.role == 'dev' else '')
        result = dict(product=product, project=project, **data)
    if _scope(service, name, body) != scope:
        raise FileExistsError('需求关联已变化，请刷新后重试。')
    return result
