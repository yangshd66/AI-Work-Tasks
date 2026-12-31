"""Application use case for the signed-in developer's read-only work index."""
from pathlib import Path
from typing import Callable, Protocol

from ai_work_tasks.domain.work_index import group_work, member_ids, normalize_work_item, ordered_work, positive_id
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import now, configuration

MAX_PROJECT_LOOKUPS = 40


class WorkSource(Protocol):
    account: str
    def assigned(self, *, reuse: bool = False) -> list: ...
    def bugs(self, *, reuse: bool = False) -> list: ...
    def products(self) -> list: ...
    def project_relation(self, ident: str) -> dict: ...
    def story(self, ident: str) -> dict: ...


def _group_assigned(client, ordered, warnings, offset):
    """Look up only the projects and ambiguous stories in this personal snapshot."""
    projects = list(dict.fromkeys(row['project_id'] for row in ordered if row['project_id']))
    product_names = {r['product_id']: r['product_name'] for r in ordered if r['product_id'] and r['product_name']}
    relations = {}
    if type(offset) is not int or not 0 <= offset < len(projects) or len(projects) <= MAX_PROJECT_LOOKUPS:
        offset = 0
    batch = projects[offset:offset + MAX_PROJECT_LOOKUPS]
    next_offset = offset + len(batch)
    for ident in batch:
        try:
            relation = client.project_relation(ident)
        except (ZenTaoError, OSError, ValueError):
            warnings.append(f'项目 #{ident} 归属读取失败，保留待核对。')
            continue
        if not relation or positive_id(relation.get('id')) != ident or not member_ids(relation):
            warnings.append(f'项目 #{ident} 未返回可核实的产品关系。')
            continue
        relations[ident] = relation
        for product in relation['products']:
            product_id = positive_id(product.get('id'))
            if product_id and product.get('name'):
                product_names[product_id] = product['name']
    if len(projects) > MAX_PROJECT_LOOKUPS:
        warnings.append(f'项目归属分批核对，本轮第 {offset + 1}–{next_offset} 个，共 {len(projects)} 个。')

    stories = {}
    ambiguous = {pid for pid, rel in relations.items() if len(member_ids(rel)) > 1}
    story_ids = dict.fromkeys(r['story_id'] for r in ordered if r['project_id'] in ambiguous
                              and not r['product_id'] and r['story_id'])
    for ident in story_ids:
        try:
            stories[ident] = client.story(ident)
        except (ZenTaoError, OSError, ValueError):
            warnings.append(f'需求 #{ident} 读取失败，未确认其所属产品。')

    items, groups, grouping_warnings = group_work(ordered, product_names, relations, stories)
    warnings.extend(grouping_warnings)
    # Only look up labels for products we actually display, not every candidate
    # on a shared project. Catalogue entries never determine the binding.
    missing = {group['id']: group for group in groups if group['id'] and group['id'] not in product_names}
    if missing:
        try:
            for product in client.products():
                ident = positive_id(product.get('id'))
                if ident in missing and product.get('name'):
                    missing[ident]['name'] = product['name']
            groups.sort(key=lambda g: (not bool(g['id']), g['name']))
        except (ZenTaoError, OSError, ValueError):
            warnings.append('部分产品名称读取失败，暂时显示编号。')
    labels = {group['id']: group['name'] for group in groups if group['id']}
    for row in items:
        row['product_name'] = labels.get(row['product_id'], '')
    return items, groups, next_offset if next_offset < len(projects) else 0


def assigned_work(client: WorkSource, *, reuse=False, offset=0) -> dict:
    warnings, rows, sources = [], {}, {}
    readers = (('task', client.assigned), ('bug', client.bugs))
    for kind, read in readers:
        try:
            assigned = read(reuse=reuse)
        except (ZenTaoError, OSError, ValueError):
            sources[kind] = False
            warnings.append(f'读取禅道{"任务" if kind == "task" else "Bug"}失败，请检查连接和读取权限。')
            continue
        sources[kind] = True
        for raw in assigned:
            row = normalize_work_item(kind, raw)
            if row is not None:
                if kind == 'task':
                    row.update(finished_at=str(raw.get('finished_at') or '')[:10],
                               deadline=str(raw.get('deadline') or '')[:10])
                rows[row['key']] = row
    if not any(sources.values()):
        raise ZenTaoError('；'.join(warnings))

    ordered, groups, next_offset = _group_assigned(client, ordered_work(rows.values()), warnings, offset)
    base = str(getattr(client, 'base', '') or '').rstrip('/')
    for row in ordered:
        # Remote links for the project tree: built from the configured origin, never from row text.
        if base:
            if row.get('product_id') and not row.get('product_url'):
                row['product_url'] = f'{base}/product-browse-{row["product_id"]}.html'
            if row.get('project_id') and not row.get('project_url'):
                row['project_url'] = f'{base}/project-view-{row["project_id"]}.html'
            if row.get('execution_id') and not row.get('execution_url'):
                row['execution_url'] = f'{base}/execution-task-{row["execution_id"]}.html'
    for group in groups:
        if not group.get('url') and base and group.get('id'):
            group['url'] = f'{base}/product-browse-{group["id"]}.html'
        for child in group['projects']:
            if not child.get('url') and base:
                if child.get('execution_id'):
                    child['url'] = f'{base}/execution-task-{child["execution_id"]}.html'
                elif child.get('id'):
                    child['url'] = f'{base}/project-view-{child["id"]}.html'
    return {'items': ordered, 'groups': groups, 'sources': sources, 'warnings': warnings, 'next_offset': next_offset,
            'account': client.account, 'fetched_at': now().isoformat(timespec='seconds'),
            'counts': {'tasks': sum(row['kind'] == 'task' for row in ordered),
                       'bugs': sum(row['kind'] == 'bug' for row in ordered),
                       'unclassified': sum(not row['product_ids'] for row in ordered)}}


def read_work_index(root: Path, role: str, requested_role: str, source: Callable[[Path], WorkSource]) -> dict:
    """Verify role and connection identity around the remote read; never write."""
    if role != 'dev' or requested_role != 'dev':
        raise FileExistsError('研发试点工作归类仅供研发角色本人使用。')
    before = configuration(root)
    try:
        result = assigned_work(source(root))
    except ZenTaoError as error:
        raise ValueError(str(error)) from error
    if before != configuration(root):
        raise FileExistsError('连接设置已变化，请重新同步工作归类。')
    return result

