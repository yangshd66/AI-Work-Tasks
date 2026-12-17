"""Admin-level ZenTao project import: one call per project, read-only.

Pulls the project card (name, begin/end dates) and its task list from ZenTao
so the admin can manage periods and swimlanes without hand-entering data.
Nothing here writes back to ZenTao.
"""
import re

from .zentao_tasks import ZenTao, ZenTaoError, plain_text


def project_id(value):
    value = str(value or '').strip()
    if re.fullmatch(r'[1-9]\d{0,8}', value):
        return value
    raise ValueError('请填写禅道项目编号（纯数字）。')


class ZenTaoProjects(ZenTao):
    """Read-only project card + task list. Reuses the task login session."""

    def project(self, ident):
        data = self.view(f'/project-view-{ident}.json')
        card = data.get('project') or {}
        if str(card.get('id', ident)) != str(ident) or str(card.get('deleted')) == '1':
            raise ZenTaoError(f'找不到项目 #{ident}，请确认编号和权限。')
        return {
            'id': str(card.get('id') or ident),
            'name': plain_text(card.get('name'))[:200],
            'begin': str(card.get('begin') or '')[:10],
            'end': str(card.get('end') or '')[:10],
            'status': str(card.get('status') or ''),
        }

    def project_tasks(self, ident):
        """Read execution/task rows for one project. ZenTao splits tasks per
        execution; the project-level list keeps the JSON shape tolerant."""
        rows = []
        seen = set()
        for path in (f'/project-task-{ident}.json', f'/project-execution-{ident}.json'):
            try:
                data = self.view(path)
            except ZenTaoError:
                continue
            groups = data.get('tasks') or data.get('executions') or {}
            items = []
            if isinstance(groups, dict):
                for group in groups.values():
                    if isinstance(group, list):
                        items.extend(group)
                    elif isinstance(group, dict):
                        items.append(group)
            elif isinstance(groups, list):
                items = groups
            for task in items:
                if not isinstance(task, dict):
                    continue
                key = str(task.get('id') or '')
                if not re.fullmatch(r'[1-9]\d{0,9}', key) or key in seen or str(task.get('deleted')) == '1':
                    continue
                seen.add(key)
                rows.append({
                    'id': key,
                    'name': plain_text(task.get('name'))[:300],
                    'assignee': plain_text(task.get('assignedToRealName') or task.get('assignedTo') or '')[:60],
                    'assignee_account': str(task.get('assignedTo') or ''),
                    'status': str(task.get('status') or ''),
                    'pri': str(task.get('pri') or ''),
                    'deadline': str(task.get('deadline') or '')[:10],
                    'estimate': str(task.get('estimate') or ''),
                    'consumed': str(task.get('consumed') or ''),
                    'left': str(task.get('left') or ''),
                })
            if rows:
                break
        return rows

    def import_card(self, ident):
        card = self.project(ident)
        card['tasks'] = self.project_tasks(ident)
        return card
