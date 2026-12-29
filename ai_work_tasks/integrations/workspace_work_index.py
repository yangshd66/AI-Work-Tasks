"""Read-only index of the signed-in developer's ZenTao work.

Business ownership is independent of local project/repository settings. Item IDs
remain stable across weeks or repeated syncs; a multi-product project references
one item from multiple groups. No worklog, task, profile or Bug is written here.
"""
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError, ZenTao
from ai_work_tasks.runtime import now

MAX_PROJECT_LOOKUPS = 40


def assigned_work(client):
    warnings, rows, sources = [], {}, {}
    for kind, read in (('task', client.assigned), ('bug', client.bugs)):
        try:
            assigned = read()
        except ZenTaoError as error:
            sources[kind] = False
            warnings.append(f'读取禅道{"任务" if kind == "task" else "Bug"}失败：{error}')
            continue
        sources[kind] = True
        for row in assigned:
            ident = ZenTao.remote_id(row.get('id'))
            if not ident:
                continue
            key = f'{kind}:{ident}'
            status = row.get('raw_status') or row.get('status') or ''
            closed_reason = str(row.get('closed_reason') or '').lower()
            cancelled = (status in ('cancel', 'cancelled', 'canceled')
                         or (status == 'closed' and closed_reason in ('cancel', 'cancelled', 'canceled')))
            completion = ('cancelled' if cancelled else 'done' if status in
                          ('closed', 'done', 'resolved', 'notrepro') else 'open')
            rows[key] = {
                'key': key, 'id': ident, 'kind': kind,
                'title': row.get('name') if kind == 'task' else row.get('title'),
                'status': status, 'status_label': row.get('status') or status,
                'completion': completion,
                'closed': completion != 'open',
                'product_id': ZenTao.remote_id(row.get('product_id')),
                'product_name': row.get('product') or '',
                'project_id': ZenTao.remote_id(row.get('business_project_id'), row.get('project_id')),
                'project_name': row.get('project') or '',
                'execution_id': ZenTao.remote_id(row.get('execution_id')),
                'execution_name': row.get('execution_name') or '',
                'url': row.get('url') or '',
            }
    if not any(sources.values()):
        raise ZenTaoError('；'.join(warnings))

    # Product list only provides names. Never return unrelated products or fetch
    # other people's tasks. Project ownership comes from the verified project view.
    product_names = {}
    try:
        for row in client.products():
            ident = ZenTao.remote_id(row.get('id'))
            if ident:
                product_names[ident] = row.get('name') or ''
    except ZenTaoError as error:
        warnings.append(f'产品名称读取失败：{error}')

    ordered = sorted(rows.values(), key=lambda row: (row['closed'], row['key']))
    projects = list(dict.fromkeys(row['project_id'] for row in ordered if row['project_id']))
    relations = {}
    for ident in projects[:MAX_PROJECT_LOOKUPS]:
        try:
            relation = client.project_relation(ident)
        except ZenTaoError as error:
            warnings.append(f'项目 #{ident} 归属待核对：{error}')
            continue
        relations[ident] = relation
        for product in relation['products']:
            if product['name']:
                product_names[product['id']] = product['name']
    if len(projects) > MAX_PROJECT_LOOKUPS:
        warnings.append(f'还有 {len(projects)-MAX_PROJECT_LOOKUPS} 个项目未查询，暂放待归类。')

    groups = {}
    for row in ordered:
        pid = row['project_id']
        rel = relations.get(pid)
        membership = [p['id'] for p in rel['products']] if rel else []
        direct = row['product_id']
        # Work item's explicit product is more precise than project-level
        # membership. If the two disagree, do not invent a project association.
        conflict = bool(direct and membership and direct not in membership)
        if direct and row['product_name']:
            product_names.setdefault(direct, row['product_name'])
        product_ids = [direct] if direct else list(dict.fromkeys(membership))
        row['product_ids'] = product_ids
        if rel and rel.get('name'):
            row['project_name'] = rel['name']
        row['relationship'] = ('conflict' if conflict else 'confirmed' if product_ids and pid and rel and membership
                               else 'product-only' if product_ids else 'unknown')
        if conflict:
            warnings.append(f'{row["kind"]} #{row["id"]} 的产品与项目关系不一致，暂置待确认项目。')
        for product_id in (product_ids or ['']):
            group = groups.setdefault(product_id, {
                'id': product_id,
                'name': product_names.get(product_id) or (f'产品 #{product_id}' if product_id else '待归类'),
                'projects': {},
            })
            # Keep explicit project id even when the product is unresolved. For
            # a mismatch, the direct product is valid but its project link is not.
            group_pid = pid if not conflict else ''
            execution_id = row['execution_id'] if not conflict else ''
            child_key = (group_pid, execution_id)
            suffix = (row['execution_name'] or f'执行 #{execution_id}') if execution_id else ''
            label = '' if conflict else (row['project_name'] or (f'项目 #{group_pid}' if group_pid else ''))
            label = ' / '.join(p for p in (label, suffix) if p)
            if not label:
                label = '待确认项目' if conflict else '未关联项目'
            child = group['projects'].setdefault(child_key, {'id': group_pid, 'execution_id': execution_id,
                                                               'name': label, 'item_keys': []})
            child['item_keys'].append(row['key'])

    result_groups = []
    for group in sorted(groups.values(), key=lambda g: (not bool(g['id']), g['name'])):
        children = list(group['projects'].values())
        group['projects'] = sorted(children, key=lambda c: (not bool(c['id'] or c['execution_id']), c['name']))
        group['count'] = len({key for child in children for key in child['item_keys']})
        result_groups.append(group)
    return {'items': ordered, 'groups': result_groups, 'sources': sources, 'warnings': warnings,
            'account': client.account, 'fetched_at': now().isoformat(timespec='seconds'),
            'counts': {'tasks': sum(row['kind'] == 'task' for row in ordered),
                       'bugs': sum(row['kind'] == 'bug' for row in ordered),
                       'unclassified': sum(not row['product_ids'] for row in ordered)}}
