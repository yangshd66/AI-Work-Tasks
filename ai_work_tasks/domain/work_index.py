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
        'story_id': positive_id(row.get('story_id'), row.get('storyID')),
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


def member_ids(relation):
    """A project's product list is a set of candidates, not multiple assignments."""
    return {positive_id(p.get('id')) for p in (relation or {}).get('products', [])} - {''}


def resolve_ownership(row, members, story=None):
    """Return at most one product and only affirm a project if membership is verified."""
    direct = positive_id(row.get('product_id'))
    pid = positive_id(row.get('business_project_id'), row.get('project_id'))
    if direct:
        if members:
            return direct, 'confirmed' if direct in members else 'conflict'
        return direct, 'product-only'
    if len(members) == 1:
        return next(iter(members)), 'confirmed'
    if len(members) > 1 and story:
        product = positive_id(story.get('product_id'))
        projects = {positive_id(i) for i in story.get('project_ids') or []} - {''}
        if not projects:
            projects = {positive_id(story.get('project_id'))} - {''}
        story_id = positive_id(row.get('story_id'), row.get('storyID'))
        if (not story_id or positive_id(story.get('id')) != story_id or product not in members
                or (projects and not projects.intersection((pid, positive_id(row.get('execution_id')))))):
            return '', 'conflict'
        return product, 'confirmed'
    return '', 'unknown'


def group_work(rows: Iterable[Mapping[str, Any]], product_names: Mapping[str, str],
               relations: Mapping[str, dict], stories=None) -> tuple:
    """Place each object exactly once, retaining conflicts for review."""
    # Inputs are not mutated; the result may annotate its independent row copies.
    ordered = ordered_work(rows)
    product_names = dict(product_names)
    warnings = []
    groups = {}
    for row in ordered:
        pid = row['project_id']
        rel = relations.get(pid)
        members = member_ids(rel)
        story = (stories or {}).get(row.get('story_id'))
        product_id, relationship = resolve_ownership(row, members, story)
        if row['product_id'] and row['product_name']:
            product_names.setdefault(row['product_id'], row['product_name'])
        row.update(product_id=product_id, product_ids=[product_id] if product_id else [],
                   relationship=relationship)
        if rel and rel.get('name'):
            row['project_name'] = rel['name']
        if relationship == 'conflict':
            warnings.append(f'{row["kind"]} #{row["id"]} 的产品与项目关系不一致，暂置待确认项目。')
        elif not product_id and len(members) > 1:
            warnings.append(f'{row["kind"]} #{row["id"]} 对应多个产品，暂放待归类。')
        group = groups.setdefault(product_id, {
            'id': product_id,
            'name': product_names.get(product_id) or (f'产品 #{product_id}' if product_id else '待归类'),
            'projects': {},
        })
        # A product supplied on the item stays visible even if its project could not be checked.
        # Never install such a pair as an automatic node.
        blocked = relationship == 'conflict' or (relationship == 'product-only' and bool(pid or row['execution_id']))
        group_pid = '' if blocked else pid
        execution_id = '' if blocked else row['execution_id']
        child_key = (group_pid, execution_id, blocked)
        suffix = (row['execution_name'] or f'执行 #{execution_id}') if execution_id else ''
        label = '' if blocked else (row['project_name'] or (f'项目 #{group_pid}' if group_pid else ''))
        label = ' / '.join(p for p in (label, suffix) if p)
        if not label:
            label = '待确认项目' if blocked else '未关联项目'
        child = group['projects'].setdefault(child_key, {
            'id': group_pid, 'execution_id': execution_id, 'name': label, 'item_keys': [],
            'url': '' if blocked else row.get('execution_url') or row.get('project_url') or '',
            'begin': row.get('execution_begin') or '', 'end': row.get('execution_end') or ''})
        child['item_keys'].append(row['key'])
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


def profile_bindings(profiles):
    """Resolve a node only inside its product, reserving archived or ambiguous keys."""
    products, nodes = {}, {}

    def archived(profile):
        return profile.get('archived') or profile.get('status') == 'archived'

    def bind(index, key, profile):
        index[key] = None if archived(profile) or key in index else profile

    for profile in profiles.values():
        if profile.get('parent_id'):
            continue
        product_id = positive_id(profile.get('product_id'))
        if product_id:
            bind(products, product_id, profile)
        else:
            # Older local projects pointed straight to a ZenTao project. They can only
            # resolve an unscoped lookup, never claim a newly verified product.
            remote = positive_id(profile.get('zentao_id'), profile.get('execution_id'))
            if remote:
                bind(nodes, ('', remote), profile)
    for profile in profiles.values():
        parent = profiles.get(profile.get('parent_id'))
        if not parent or parent.get('parent_id'):
            continue
        product_id = positive_id(parent.get('product_id'))
        node_id = positive_id(profile.get('zentao_id'), profile.get('execution_id'))
        if node_id:
            key = (product_id, node_id)
            if archived(parent) or (product_id and products.get(product_id) is None):
                nodes[key] = None
            else:
                bind(nodes, key, profile)
    return products, nodes


def binding_ids(profiles):
    """Local keys for requirement records, including profiles saved without an embedded ID."""
    indexed = profile_bindings({key: dict(row, id=key) for key, row in profiles.items()})
    return tuple({key: row['id'] if row else '' for key, row in index.items()} for index in indexed)


def merge_work_into_profiles(profiles, groups, serial, *, create=True):
    """Mirror the verified ZenTao hierarchy into the local project tree.

    A ZenTao *product* (an entry of ``groups``) becomes a main project; the *project /
    execution* a work item belongs to (``projects`` inside the group) becomes a sub project
    under it. Matching is by remote ID only — ``product_id`` on a main project and
    ``zentao_id`` within that product on a sub project. A shared project never changes
    parents and a renamed local project keeps its binding. Only the remote names and links
    (``zentao_name`` / ``zentao_url``) and unchanged automatic labels are refreshed. Repositories,
    stack, branches and conventions stay exactly as the user configured them.

    Returns ``(created_products, created_executions, skipped)``. Entries that the grouping
    could not verify (no product, conflicting product / project, placeholder groups such as
    待归类 / 待确认项目) are skipped instead of being guessed into a project.
    """
    created_products, created_executions, skipped = [], [], []
    products, executions = profile_bindings(profiles)
    for group in groups:
        product_id = positive_id(group.get('id'))
        product = products.get(product_id)
        if not product_id or (product is None and (not create or product_id in products)):
            skipped.extend(key for child in group.get('projects', []) for key in child.get('item_keys', []))
            continue
        if product is None:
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
            execution_id = positive_id(child.get('execution_id'))
            # A child keyed by ``id`` alone is the ZenTao *project* (pre-execution builds). Sub
            # projects bind executions; a project with no execution is still a usable node.
            node_id = execution_id or positive_id(child.get('id'))
            key = (product_id, node_id)
            node = executions.get(key)
            if not node_id or (node is None and (not create or key in executions)):
                skipped.extend(child.get('item_keys', []))
                continue
            if node is None:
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
                executions[key] = node
                created_executions.append(ident)
            _refresh_remote(node, child.get('name'), child.get('url'))
    return created_products, created_executions, skipped


def _refresh_remote(profile, name, url):
    """Record the remote names / links the local tree does not own; never touch local fields."""
    if name and profile.get('zentao_name') != name:
        if profile.get('auto') and profile.get('project') == profile.get('zentao_name'):
            profile['project'] = name
        profile['zentao_name'] = name
    if url and profile.get('zentao_url') != url:
        profile['zentao_url'] = url
