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
        'url': row.get('url') or '',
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
                                                               'name': label, 'item_keys': []})
            child['item_keys'].append(row['key'])

    result_groups = []
    for group in sorted(groups.values(), key=lambda g: (not bool(g['id']), g['name'])):
        children = list(group['projects'].values())
        group['projects'] = sorted(children, key=lambda c: (not bool(c['id'] or c['execution_id']), c['name']))
        group['count'] = len({key for child in children for key in child['item_keys']})
        result_groups.append(group)
    return ordered, result_groups, warnings
