"""Rules for classifying and grouping assigned work, independent of ZenTao I/O."""
import re
from typing import Optional, Mapping, Any, Iterable


def positive_id(*values: Any) -> str:
    """Only explicit positive IDs identify business entities."""
    for value in values:
        if isinstance(value, Mapping):
            value = value.get('id')
        value = str(value or '')
        if re.fullmatch(r'[1-9]\d{0,9}', value):
            return value
    return ''


def normalize_work_item(kind: str, row: Mapping[str, Any]) -> Optional[dict]:
    """Adapt a reduced task or Bug row to the stable work-index representation."""
    ident = positive_id(row.get('id'))
    if not ident:
        return None
    key = f'{kind}:{ident}'
    status = row.get('raw_status') or row.get('status') or ''
    closed_reason = str(row.get('closed_reason') or '').lower()
    cancelled = (status in ('cancel', 'cancelled', 'canceled')
                 or (status == 'closed' and closed_reason in ('cancel', 'cancelled', 'canceled')))
    completion = ('cancelled' if cancelled else 'done' if status in
                  ('closed', 'done', 'resolved', 'notrepro') else 'open')
    return {
        'key': key, 'id': ident, 'kind': kind,
        'title': row.get('name') if kind == 'task' else row.get('title'),
        'status': status, 'status_label': row.get('status') or status,
        'completion': completion,
        'closed': completion != 'open',
        'product_id': positive_id(row.get('product_id')),
        'product_name': row.get('product') or '',
        'project_id': positive_id(row.get('business_project_id'), row.get('project_id')),
        'project_name': row.get('project') or '',
        'execution_id': positive_id(row.get('execution_id')),
        'execution_name': row.get('execution_name') or '',
        'execution_begin': str(row.get('execution_begin') or '')[:10],
        'execution_end': str(row.get('execution_end') or '')[:10],
        'url': row.get('url') or '',
        'product_url': row.get('product_url') or '',
        'project_url': row.get('project_url') or '',
        'execution_url': row.get('execution_url') or '',
    }


def ordered_work(rows: Iterable[Mapping[str, Any]]) -> list:
    """Deduplicate by work kind + remote ID, never by project or title."""
    by_key = {row['key']: dict(row) for row in rows}
    return sorted(by_key.values(), key=lambda row: (row['closed'], row['key']))


def group_work(rows: Iterable[Mapping[str, Any]], product_names: Mapping[str, str],
               relations: Mapping[str, dict]) -> tuple:
    """Group one immutable logical work item into its verified affiliations."""
    # Inputs are not mutated; the result may annotate its independent row copies.
    ordered = ordered_work(rows)
    product_names = dict(product_names)
    warnings = []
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
                                                               'name': label, 'item_keys': [],
                                                               'url': row.get('execution_url') or row.get('project_url') or '',
                                                               'begin': row.get('execution_begin') or '',
                                                               'end': row.get('execution_end') or ''})
            child['item_keys'].append(row['key'])
            # Product link: any verified member's product URL (all rows of a group share the product).
            if row.get('product_url') and not group.get('url'):
                group['url'] = row['product_url']

    result_groups = []
    for group in sorted(groups.values(), key=lambda g: (not bool(g['id']), g['name'])):
        children = list(group['projects'].values())
        group['projects'] = sorted(children, key=lambda c: (not bool(c['id'] or c['execution_id']), c['name']))
        group['count'] = len({key for child in children for key in child['item_keys']})
        result_groups.append(group)
    return ordered, result_groups, warnings


AUTO_ORIGIN = 'zentao'
"""``origin`` value of a profile the project sync created; a profile the user created never carries it."""

# Keys of a profile's flat configuration (release / local_path / branch / stack / …). The project
# tree reads the same keys as core.project_settings.PROFILE; spelled out here so the domain layer
# stays free of any storage or core import. Every one starts empty: the user binds repositories,
# stack and branches himself once, and nodes inherit them.
PROFILE_FIELDS = ('release', 'local_path', 'branch', 'gitlab', 'stack', 'ide', 'rules', 'model', 'tool')


def _blank_profile():
    values = {key: '' for key in PROFILE_FIELDS}
    return values


def merge_work_into_profiles(profiles, groups, serial, *, create=True):
    """Mirror the verified ZenTao hierarchy into the local project tree.

    A ZenTao *product* (an entry of ``groups``) becomes a main project; the *project /
    execution* a work item belongs to (``projects`` inside the group) becomes a sub project
    under it. Matching is by remote ID only — ``product_id`` on a main project, ``zentao_id``
    on a sub project — so nothing is ever bound twice and a renamed local project keeps its
    binding. Existing profiles are never rewritten apart from the remote names and links
    (``zentao_name`` / ``zentao_url``), which the local tree does not own; repositories,
    stack, branches and conventions stay exactly as the user configured them.

    Returns ``(created_products, created_executions, skipped)``. Entries that the grouping
    could not verify (no product, conflicting product / project, placeholder groups such as
    待归类 / 待确认项目) are skipped instead of being guessed into a project.
    """
    created_products, created_executions, skipped = [], [], []
    products = {str(p.get('product_id') or ''): p for p in profiles.values()
                if not p.get('parent_id') and p.get('product_id')}
    executions = {str(p.get('zentao_id') or ''): p for p in profiles.values()
                  if p.get('parent_id') and p.get('zentao_id')}
    for group in groups:
        product_id = str(group.get('id') or '')
        if not product_id:
            skipped.extend(key for child in group.get('projects', []) for key in child.get('item_keys', []))
            continue
        product = products.get(product_id)
        if product is None:
            if not create:
                skipped.extend(key for child in group.get('projects', []) for key in child.get('item_keys', []))
                continue
            ident = serial()
            product = {'id': ident, 'project': group.get('name') or f'产品 #{product_id}',
                       'product_id': product_id, 'parent_id': '', 'zentao_id': '', 'execution_id': '',
                       'release': '', 'start': '', 'end': '', 'status': '', 'stories': [],
                       'sides': ['frontend'], 'repositories': [], 'backend': {}, 'revision': serial(),
                       'origin': AUTO_ORIGIN, 'auto': True, 'zentao_name': group.get('name') or '',
                       'zentao_url': group.get('url') or ''}
            product.update(_blank_profile())
            profiles[ident] = product
            products[product_id] = product
            created_products.append(ident)
        _refresh_remote(product, group.get('name'), group.get('url'))
        for child in group.get('projects', []):
            execution_id = str(child.get('execution_id') or '')
            # A child keyed by ``id`` alone is the ZenTao *project* (pre-execution builds). Sub
            # projects bind executions; a project with no execution is still a usable node.
            node_id = execution_id or str(child.get('id') or '')
            if not node_id:
                skipped.extend(child.get('item_keys', []))
                continue
            node = executions.get(node_id)
            if node is None:
                if not create:
                    skipped.extend(child.get('item_keys', []))
                    continue
                ident = serial()
                node = {'id': ident, 'project': child.get('name') or f'节点 #{node_id}', 'release': '',
                        'parent_id': product['id'], 'zentao_id': node_id, 'execution_id': execution_id,
                        'product_id': '', 'start': child.get('begin') or '', 'end': child.get('end') or '',
                        'status': '', 'stories': [], 'sides': list(product.get('sides') or ['frontend']),
                        'repositories': [], 'backend': {}, 'revision': serial(), 'origin': AUTO_ORIGIN,
                        'auto': True, 'zentao_name': child.get('name') or '', 'zentao_url': child.get('url') or '',
                        'zentao_kind': 'execution' if execution_id else 'project'}
                node.update(_blank_profile())
                profiles[ident] = node
                executions[node_id] = node
                created_executions.append(ident)
            else:
                # Keep pointing at the product ZenTao says this execution belongs to. A node the user
                # moved on purpose (different parent) is left where it is.
                if not node.get('parent_id') or node.get('auto'):
                    node['parent_id'] = product['id']
            _refresh_remote(node, child.get('name'), child.get('url'))
    return created_products, created_executions, skipped


def _refresh_remote(profile, name, url):
    """Record the remote names / links the local tree does not own; never touch local fields."""
    if name and profile.get('zentao_name') != name:
        profile['zentao_name'] = name
        if profile.get('auto') and profile.get('project') != name:
            profile['project'] = name
    if url and profile.get('zentao_url') != url:
        profile['zentao_url'] = url
