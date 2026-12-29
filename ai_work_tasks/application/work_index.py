"""Application use case for the signed-in developer's read-only work index."""
from pathlib import Path
from typing import Callable, Protocol

from ai_work_tasks.domain.work_index import (positive_id, normalize_work_item, ordered_work, group_work,
                                              merge_work_into_profiles)
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import now, configuration

MAX_PROJECT_LOOKUPS = 40


class WorkSource(Protocol):
    account: str
    def assigned(self, *, reuse: bool = False) -> list: ...
    def bugs(self, *, reuse: bool = False) -> list: ...
    def products(self) -> list: ...
    def project_relation(self, ident: str) -> dict: ...


def assigned_work(client: WorkSource, *, reuse=False) -> dict:
    warnings, rows, sources = [], {}, {}
    readers = (('task', client.assigned), ('bug', client.bugs))
    for kind, read in readers:
        try:
            assigned = read(reuse=reuse)
        except ZenTaoError as error:
            sources[kind] = False
            warnings.append(f'读取禅道{"任务" if kind == "task" else "Bug"}失败：{error}')
            continue
        sources[kind] = True
        for raw in assigned:
            row = normalize_work_item(kind, raw)
            if row is not None:
                rows[row['key']] = row
    if not any(sources.values()):
        raise ZenTaoError('；'.join(warnings))

    # Fetch only relation data, never other people's tasks. Domain receives
    # verified affiliations as input and keeps ambiguous work unclassified.
    product_names = {}
    try:
        for row in client.products():
            ident = positive_id(row.get('id'))
            if ident:
                product_names[ident] = row.get('name') or ''
    except ZenTaoError as error:
        warnings.append(f'产品名称读取失败：{error}')

    ordered = ordered_work(rows.values())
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

    ordered, groups, grouping_warnings = group_work(ordered, product_names, relations)
    warnings.extend(grouping_warnings)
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
    return {'items': ordered, 'groups': groups, 'sources': sources, 'warnings': warnings,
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

