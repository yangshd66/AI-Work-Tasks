"""Scoped read models for the task wizard. No writes to ZenTao or the workspace."""
from ai_work_tasks.domain.work_index import (member_ids, normalize_work_item, positive_id,
                                              profile_bindings, resolve_ownership)
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError, ZenTaoMissingView

READ_ERRORS = (ZenTaoError, OSError, ValueError)


def _id(value, label):
    value = str(value or '').strip()
    if value and not positive_id(value):
        raise ValueError(label + '无效。')
    return value


def tree(api, profiles, body):
    """New clients request the catalogue first. Preserve the complete legacy response on demand."""
    selected = _id(body.get('product'), '禅道产品编号')
    products, nodes = profile_bindings(profiles)

    def executions(pid):
        return [dict(row, profile_id=(nodes.get((pid, row['id'])) or {}).get('id', ''))
                for row in api.executions(pid)]

    if selected:
        return {'product': selected, 'executions': executions(selected)}
    lazy = body.get('catalog_only') is True
    rows, warnings, seen = [], [], set()
    for row in api.products():
        pid = row['id']
        if pid in seen:
            continue
        seen.add(pid)
        entry = dict(row, profile_id=(products.get(pid) or {}).get('id', ''), error='', lazy=lazy)
        if not lazy:
            try:
                entry['executions'] = executions(pid)
            except READ_ERRORS:
                entry.update(executions=[], error=f'产品 #{pid} 的项目列表读取失败。')
                warnings.append(entry['error'])
        rows.append(entry)
    for pid, profile in products.items():
        if not profile or pid in seen:
            continue
        local = [dict(id=nid, name=node['project'], profile_id=node['id'], status='', begin='', end='',
                      tasks=0, done=0, hours=0, url='', project_style=False)
                 for (product, nid), node in nodes.items() if product == pid and node]
        rows.append(dict(id=pid, name=profile['project'], status='', url='', profile_id=profile['id'],
                         error='当前账号无法读取该产品，仅列出已绑定的项目。', executions=local))
    return {'products': rows, 'warnings': warnings}


def _relation(api, node):
    try:
        return api.project_relation(node)
    except ZenTaoMissingView:
        pass
    except READ_ERRORS:
        return {'id': node, 'products': []}
    try:
        block = api.view(f'/execution-view-{node}.json').get('execution')
        if isinstance(block, dict) and positive_id(block.get('id')) == node:
            return {'id': positive_id(block.get('project'), block.get('projectID')) or node,
                    'products': [{'id': positive_id(block.get('product'), block.get('productID'))}]}
    except READ_ERRORS:
        pass
    return {'id': node, 'products': []}


def matching_tasks(api, rows, product, execution):
    """Only inspect projects of matching tasks. One lookup per project and ambiguous story."""
    selected = _relation(api, execution) if execution else {}
    projects = {execution, selected.get('id')} - {'', None}
    relations, stories = {}, {}
    for raw in rows:
        row = normalize_work_item('task', raw)
        if not row or row['closed']:
            continue
        pid, eid = row['project_id'], row['execution_id']
        if execution and (eid != execution if eid else pid not in projects):
            continue
        if not product:
            yield raw
            continue
        if row['product_id'] and row['product_id'] != product:
            continue
        relation = selected
        if not execution and (pid or eid):
            remote = pid or eid
            if remote not in relations:
                relations[remote] = _relation(api, remote)
            relation = relations[remote]
        members = member_ids(relation)
        story = row['story_id']
        if len(members) > 1 and not row['product_id'] and story and story not in stories:
            try:
                stories[story] = api.story(story)
            except READ_ERRORS:
                stories[story] = None
        owner, status = resolve_ownership(row, members, stories.get(story))
        if owner == product and status != 'conflict':
            yield dict(raw, product_id=owner)


def my_open(api, body):
    execution = _id(body.get('execution'), '禅道项目编号')
    project = _id(body.get('project'), '禅道项目编号')
    product = _id(body.get('product'), '禅道产品编号')
    rows = api.assigned(reuse=body.get('background') is not True)
    fields = ('id', 'name', 'status', 'priority', 'deadline', 'estimate', 'consumed', 'story',
              'product_id', 'execution_id', 'execution_name', 'project_id', 'business_project_id', 'url')
    tasks = [{k: row.get(k, '') for k in fields}
             for row in matching_tasks(api, rows, product, execution or project)]
    tasks.sort(key=lambda r: (r.get('deadline') or '9999-99-99', r['id']))
    return {'tasks': tasks}
