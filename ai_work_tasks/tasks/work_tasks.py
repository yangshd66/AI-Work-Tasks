"""Private weekly ZenTao task lists, editable daily drafts, and confirmed writeback."""
import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import threading
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from ai_work_tasks.runtime import atomic, configuration, default_data_dir, disk_lock, json_text, now, service_url
from ai_work_tasks.integrations.zentao_tasks import Rejected, ZenTao, ZenTaoError, task_id
from ai_work_tasks.tasks.work_task_evidence import git_root, local_project
from ai_work_tasks.tasks.work_task_materials import Materials
from ai_work_tasks.core.project_settings import code_task, read_workspace
from ai_work_tasks.tasks.work_task_plan import (
    DAILY_CEILING, DAILY_EXTENDED, DAILY_TARGET, FINISHABLE, MAX_DRAFT_ROWS, daily_gap, finish_date,
    generation_blockers, gitlab_repositories, has_code_source, hour_units, locked_before, normalize_mapping, project_activity,
    proposals, repo_catalog, supplemental_proposals, versions_for,
    work_content, connect_gitlab, gitlab_project, merge_requests, owned_deliveries,
)

# Keep the page and its API on the same version for the lifetime of this service.
_WEB = Path(__file__).resolve().parent.parent / 'web'
_TASK_ASSETS = {
    route: ((_WEB / filename).read_bytes(),
            mime + ('' if mime.startswith('image/') else '; charset=utf-8'))
    for route, filename, mime in (
        ('/daily/tasks', 'work-tasks.html', 'text/html'),
        ('/daily/tasks/app.js', 'work-tasks.js', 'text/javascript'),
        ('/daily/tasks/style.css', 'work-tasks.css', 'text/css'),
    )
}


def workday(value=None):
    today = now().date()
    if value is None:
        return today
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('请选择有效的工作日期。')
    day = date.fromisoformat(value)
    if day > today:
        raise ValueError('工作日期不能晚于今天。')
    return day


def monday(day):
    return day - timedelta(days=day.weekday())


def serial():
    return uuid.uuid4().hex


def number(value, *, positive=False):
    try:
        amount = Decimal(str(value))
        if (not amount.is_finite() or not 0 <= amount <= 99999
                or amount != amount.quantize(Decimal('.01')) or (positive and not 0 < amount <= 24)):
            raise ValueError
        return float(amount)
    except (ValueError, InvalidOperation) as error:
        raise ValueError('耗时须在 0 至 24 小时之间且大于 0，预计剩余须为非负数，最多两位小数。') from error


def whole_hours(value, label, minimum, maximum):
    try:
        hours = Decimal(str(value))
        if hours.is_finite() and minimum <= hours <= maximum and hours == hours.to_integral_value():
            return int(hours)
    except InvalidOperation:
        pass
    raise ValueError(f'{label}须填写 {minimum} 至 {maximum} 小时之间的整数。')


def normalize_pending_draft(draft, day, tasks):
    groups = defaultdict(list)
    day_id = day.isoformat()
    for row in draft['rows']:
        if row['status'] == 'draft':
            hours = hour_units(row['hours'])
            minimum = 0 if row.get('mode') == 'finish' else 1
            date_key = (row.get('finished_at') or day_id)[:10]
            groups[date_key].append((row, hours, max(minimum, hours // 100)))
    changed = False
    legacy_activities = ('需求细节讨论与功能范围确认', '代码实现细节讨论、数据完善与优化', '页面布局与样式整理、相关逻辑优化')
    for group in groups.values():
        # Round the group total and give the leftover hours to the largest fractional parts.
        extra = (sum(hours for _, hours, _ in group) + 50) // 100 - sum(base for _, _, base in group)
        remainders = sorted((entry for entry in group if entry[1] > entry[2] * 100),
                            key=lambda item: item[1] % 100, reverse=True)
        rounded_up = {row['id'] for row, _, _ in remainders[:max(0, extra)]}
        for row, original, base in group:
            hours = base + int(row['id'] in rounded_up)
            remaining = (math.ceil(max(0, row['base_remaining'] - hours))
                         if row.get('automatic_remaining') else math.ceil(row['remaining']))
            basis = row.get('basis', '')
            work = work_content([row['work']]) if basis.startswith(('Git：', 'Git:')) else row['work']
            if not work or len(work) > 600:
                work = row['work']
            updates = {'hours': hours, 'remaining': remaining, 'work': work}
            if row.get('supplement_hours'):
                estimated_code = max(0, original - hour_units(row['supplement_hours']))
                extra_hours = max(0, hours - (estimated_code + 50) // 100)
                label = f'建议补充 {extra_hours} 小时' if extra_hours else '补充内容建议'
                basis = re.sub(r'建议补充 [\d.]+ 小时', label, basis, count=1)
                for old in legacy_activities:
                    if f' · {old}。请核对' in basis:
                        activity = project_activity(tasks.get(row['task_id'], row), day)
                        basis = basis.replace(old, activity, 1)
                        if work == old or work.endswith('；' + old):
                            revised = work[:-len(old)] + activity
                            if len(revised) <= 600:
                                updates['work'] = revised
                        break
                updates.update(supplement_hours=extra_hours, basis=basis)
            elif '建议补充 ' in basis:
                updates['basis'] = re.sub(r'建议补充 [\d.]+ 小时', '补充内容建议', basis, count=1)
            if any(row.get(key) != value for key, value in updates.items()):
                row.update(updates)
                changed = True
    if changed:
        # Bind approval to the normalized content displayed on the page.
        draft['version'] = hashlib.sha256(json_text(draft).encode('utf-8')).hexdigest()
    return draft


def clean(value, size, message):
    if not isinstance(value, str) or len(value.strip()) > size:
        raise ValueError(message)
    return value.strip()


def parse_routes(value):
    raw = clean(value, 3000, '页面路由最多 3000 字。')
    routes = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        url = urlsplit(line)
        if url.scheme:
            valid = url.scheme in ('http', 'https') and bool(url.hostname)
        else:
            valid = not url.netloc and line.startswith(('/', '#/'))
        route = url.fragment.split('?', 1)[0] if url.fragment.startswith('/') else url.path or '/'
        if not valid or not route.startswith('/') or route.startswith('//') or re.search(r'\s', route):
            raise ValueError('每行填写一个以 / 开头的页面路由，或粘贴完整页面地址。')
        route = route.rstrip('/') or '/'
        if route not in routes:
            routes.append(route)
    return routes


def task_configuration(task):
    return {'mapping': task.get('mapping'), 'local_path': task.get('local_path', ''),
            'routes': task.get('routes', []), 'resources': task.get('resources', [])}


def same_project(first, second):
    if urlsplit(first.get('url', '')).netloc != urlsplit(second.get('url', '')).netloc:
        return False
    first_id, second_id = first.get('project_id'), second.get('project_id')
    if first_id and second_id:
        return first_id == second_id
    return first.get('project') == second.get('project')


def parse_resources(value):
    if not isinstance(value, list) or len(value) > 30:
        raise ValueError('请检查资料格式，单项任务最多保存 24 条资料。')
    resources = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError('资料格式不正确。')
        text = clean(item.get('value'), 3000, '每条资料内容最多 3000 字。')
        if not text:
            continue
        label = clean(item.get('label'), 60, '资料名称最多 60 字。')
        if not label or len(label.splitlines()) != 1:
            raise ValueError('有内容的资料需要填写一行名称。')
        resources.append({'label': label, 'value': text})
    if len(resources) > 24:
        raise ValueError('单项任务最多保存 24 条资料。')
    return resources


class TaskStore:
    def __init__(self, root, connect=ZenTao):
        self.root = Path(root)
        self.path = Path(root) / '禅道任务.json'
        self.connect = connect
        self.materials = Materials(root)

    def lock(self):
        return disk_lock(self.root, 'work-tasks.lock')

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}

    def write(self, data):
        atomic(self.path, json_text(data))

    @staticmethod
    def week(data, day):
        return data.setdefault(monday(day).isoformat(), {'tasks': {}, 'days': {}, 'logs': {}})

    @staticmethod
    def weeks(data):
        """``{monday: bucket}`` for the real week buckets of ``data``, newest first.

        7.0 stores task-level state at the top level too (``links`` / ``summaries`` / ``reports``);
        those keys are not weeks and must never be walked as such.
        """
        return {start: bucket for start, bucket in sorted(data.items(), reverse=True)
                if isinstance(bucket, dict) and isinstance(bucket.get('tasks'), dict)}

    @staticmethod
    def draft(week, day):
        draft = week['days'].get(day.isoformat(), {'rows': [], 'note': '', 'version': ''})
        return normalize_pending_draft(draft, day, week['tasks'])

    @staticmethod
    def copies(data, key):
        return {start: week['tasks'][key] for start, week in TaskStore.weeks(data).items() if key in week['tasks']}

    @staticmethod
    def history(data):
        """Every written ZenTao entry across all weeks, keyed by log id.

        The weekly files only keep their own days, so "has this task already been written on a
        later day?" can only be answered by looking at all of them.
        """
        return {ident: log for week in TaskStore.weeks(data).values() for ident, log in week.get('logs', {}).items()}

    def attachments(self, data, key):
        attachments = {item['id']: item for task in self.copies(data, key).values()
                       for item in task.get('attachments', [])}
        return sorted(attachments.values(), key=lambda item: (item['uploaded_at'], item['id']))

    def task_for(self, data, day, key):
        task = self.week(data, day)['tasks'].get(key)
        if task is None:
            raise ValueError('该任务不在本周清单中。')
        return task

    def update_reference(self, data, task):
        try:
            self.materials.update_reference(dict(task, attachments=self.attachments(data, task['id'])))
        except OSError:
            return '已保存，任务资料清单将在下次打开「开发」时刷新。'
        return ''

    # Development links (manual commit / merge-request bindings) live at the top level of the
    # store: they are facts about a task, not about a week, so no weekly bucket owns them.
    @staticmethod
    def links(data):
        return data.get('links') or {}

    def save_links(self, data, key, links):
        data.setdefault('links', {})[key] = links
        self.write(data)
        return links

    def link(self, data, key, kind, value, *, repo='', remove=False, **extra):
        """Bind / unbind a commit or merge request to a task on the user's request.

        Manual bindings survive every later automatic refresh; a removed link is remembered so
        the automatic reading stops proposing it. Rules live in ``domain.development``.
        """
        from ai_work_tasks.domain.development import add_link, remove_link
        current = self.links(data).get(key) or {}
        links = remove_link(current, kind, value, repo=repo) if remove else add_link(current, kind, value, repo=repo, **extra)
        return self.save_links(data, key, links)

    def task_links(self, data, keys):
        return {key: self.links(data).get(key) or {} for key in keys}

    def upload(self, day, key, stream, length, name):
        self.task_for(self.read(), day, key)
        with self.materials.stage(stream, length, name) as (item, pending), self.lock():
            data = self.read()
            task = self.task_for(data, day, key)
            with self.materials.install(key, item, pending):
                task.setdefault('attachments', []).append(item)
                self.write(data)
            warning = self.update_reference(data, task)
            return {'attachments': self.attachments(data, key), 'warning': warning}

    def remove_attachment(self, day, key, ident):
        with self.lock():
            data = self.read()
            task = self.task_for(data, day, key)
            item = next((item for item in self.attachments(data, key) if item['id'] == ident), None)
            if not item:
                raise ValueError('该附件已移除，请重新打开任务配置。')
            directory = self.materials.file(key, item).parent
            moves = [(directory, f'开发资料/{key}/附件/{ident}')]
            with self.materials.recycle(moves, {'task_id': key, 'attachment': item}):
                for record in self.copies(data, key).values():
                    if 'attachments' in record:
                        record['attachments'] = [file for file in record['attachments'] if file['id'] != ident]
                self.write(data)
            warning = self.update_reference(data, task)
            return {'attachments': self.attachments(data, key), 'warning': warning}

    def cleanup(self, day, key, body, *, preview):
        from ai_work_tasks.tasks.work_task_development import DevelopmentChats

        chats = DevelopmentChats(self.root)
        with self.lock(), disk_lock(self.root, 'work-tasks-development.lock'):
            data, bindings = self.read(), chats.read()
            task = self.task_for(data, day, key)
            project = task.get('project', '')
            scope = body.get('scope')
            keys = {key}
            if scope == 'project' and project:
                latest = {item['id']: item for _, week in sorted(data.items()) for item in week.get('tasks', {}).values()}
                selected = latest[key]
                if not same_project(task, selected):
                    raise ValueError('这项任务已转到其他项目，请从最近一周打开任务配置。')
                keys.update(item['id'] for item in latest.values() if same_project(selected, item))
            elif scope != 'task':
                raise ValueError('没有所属项目，请按单个任务清理。')

            snapshot, summary = {}, []
            for ident in sorted(keys, key=int):
                copies = self.copies(data, ident)
                config = {
                    start: dict(task_configuration(item), attachments=item.get('attachments', []),
                                workspace=item.get('workspace', {}))
                    for start, item in copies.items()
                }
                attachment_names = [item['name'] for item in self.attachments(data, ident)]
                binding = bindings.get(ident)
                snapshot[ident] = {'weeks': config, 'codex': binding}
                latest = next(reversed(copies.values()))
                configured = any(any(item.values()) for item in config.values()) or bool(binding)
                summary.append({'id': ident, 'name': latest['name'], 'files': attachment_names,
                                'configured': configured})
            expected = hashlib.sha256(json.dumps([scope, key, snapshot], sort_keys=True).encode()).hexdigest()
            if preview:
                return {'tasks': summary, 'expected': expected}
            if body.get('expected') != expected:
                raise FileExistsError('资料已变化，请重新预览清理范围。')
            for ident, record in snapshot.items():
                for start, config in record['weeks'].items():
                    if config['mapping'] or config['local_path']:
                        self.check_finish_source(data[start], ident)
            moves = [(self.materials.task_directory(ident), f'开发资料/{ident}') for ident in snapshot]
            with self.materials.recycle(moves, {'project': project, 'tasks': snapshot}):
                for ident in snapshot:
                    for item in self.copies(data, ident).values():
                        for field in (*task_configuration(item), 'attachments', 'workspace'):
                            item.pop(field, None)
                remaining = {ident: binding for ident, binding in bindings.items() if ident not in keys}
                if remaining != bindings:
                    atomic(chats.path, json_text(remaining))
                try:
                    self.write(data)
                except BaseException:
                    if remaining != bindings:
                        atomic(chats.path, json_text(bindings))
                    raise
            return dict(self.state(day.isoformat(), data), warnings=[])

    @staticmethod
    def task_summary(week, start):
        """Per-day and per-week totals. Hours include drafts that are saved but not
        yet written to ZenTao, so the week view reflects today's work in real time."""
        totals = {}
        logs = week.get('logs', {})
        for log in logs.values():
            day = totals.setdefault(log['date'], {'hours': 0, 'pending': 0, 'draft_hours': 0})
            day['hours'] = round(day['hours'] + log['hours'], 2)
        for key, draft in week.get('days', {}).items():
            for row in draft['rows']:
                stamp = (row.get('finished_at') or key)[:10]
                day = totals.setdefault(stamp, {'hours': 0, 'pending': 0, 'draft_hours': 0})
                if row['status'] == 'written':
                    # Completing a task can be verified by the task itself before a log appears.
                    if row.get('log_id') in logs or (row.get('mode') == 'finish' and any(
                            log['date'] == stamp and log['task_id'] == row['task_id']
                            and log['hours'] == row['hours'] and log['work'] == row['work']
                            for log in logs.values())):
                        continue
                    day['hours'] = round(day['hours'] + row['hours'], 2)
                else:
                    day['pending'] += 1
                    day['draft_hours'] = round(day['draft_hours'] + row.get('hours', 0), 2)
        logged = sum(day['hours'] for day in totals.values())
        drafted = sum(day['draft_hours'] for day in totals.values())
        return {
            'start': start, 'end': (date.fromisoformat(start) + timedelta(days=6)).isoformat(),
            # Total = already written to ZenTao + saved drafts pending write.
            'hours': round(logged + drafted, 2),
            'logged_hours': round(logged, 2),
            'draft_hours': round(drafted, 2),
            'logged_days': sum(day['hours'] > 0 or day['draft_hours'] > 0 for day in totals.values()),
            'pending': sum(day['pending'] for day in totals.values()),
            'days': totals,
        }

    def state(self, day=None, data=None):
        day = workday(day)
        if data is None:
            data = self.read()
        start = monday(day)
        week = self.week(data, day)
        tasks = []
        local = read_workspace(self.root)
        for raw in week['tasks'].values():
            task = code_task(local, raw)
            planned = finish_date(task)
            tasks.append(dict(task, **task_configuration(task),
                              attachments=self.attachments(data, task['id']),
                              finish_date=planned.isoformat() if planned else None))
        return {
            'today': now().date().isoformat(), 'date': day.isoformat(),
            'start': start.isoformat(), 'end': (start + timedelta(days=6)).isoformat(),
            'tasks': tasks,
            'generation_blockers': generation_blockers(tasks),
            'draft': self.draft(week, day),
            'logs': sorted((log for log in week['logs'].values() if log['date'] == day.isoformat()),
                           key=lambda log: (log['task_id'], log['id'])),
            # Tasks that already have written hours on a later day: no draft may be added for them
            # on this day (the remaining time recorded then would no longer add up).
            'locked_tasks': sorted(locked_before(day, self.history(data).values())),
            # What "补充工时" may still add today: room up to the ceiling, and how much the tasks
            # can actually take (so the picker never offers hours that cannot be placed).
            'supplement': self.supplement_room(day, tasks, week, data),
            'weeks': [self.task_summary(value, key) for key, value in TaskStore.weeks(data).items()],
        }

    def supplement_room(self, day, tasks, week, data=None):
        """How many whole hours ``补充工时`` can still place on ``day`` and where the limits are."""
        logs = [log for log in week['logs'].values() if log['date'] == day.isoformat()]
        draft = self.draft(week, day)
        history = self.history(data).values() if data is not None else ()
        locked = locked_before(day, history)
        capacity = 0
        for task in tasks:
            if task['id'] in locked or task.get('status') not in FINISHABLE:
                continue
            if (task.get('start') or '') > day.isoformat():
                continue
            pending = [row for row in draft['rows'] if row['task_id'] == task['id'] and row['status'] == 'draft']
            capacity += max(0, hour_units(task.get('remaining')) // 100 - sum(row['hours'] for row in pending))
        total = sum(hour_units(log['hours']) for log in logs)
        total += sum(hour_units(row['hours']) for row in draft['rows']
                     if row['status'] in ('draft', 'sending')
                     and (not row.get('finished_at') or row['finished_at'].startswith(day.isoformat())))
        return {'total': total / 100, 'ceiling': DAILY_CEILING, 'extended': DAILY_EXTENDED,
                'capacity': int(capacity)}

    @staticmethod
    def store_logs(week, key, day, entries):
        start = monday(day).isoformat()
        end = (monday(day) + timedelta(days=6)).isoformat()
        logs = {}
        for line in entries:
            if not start <= line['date'] <= end:
                continue
            ident = str(line['id'])
            logs[ident] = {
                'id': ident, 'task_id': key, 'date': line['date'],
                'hours': number(line['consumed']), 'remaining': number(line['left'] or 0),
                'work': str(line['work']),
            }
        week['logs'] = {i: log for i, log in week['logs'].items() if log['task_id'] != key}
        week['logs'].update(logs)

    def sync(self, client, week, day, key, *, data=None):
        detail = client.details(key)
        entries = client.worklog(key)
        self.merge_remote(week, day, key, detail, entries, data=data)

    def merge_remote(self, week, day, key, detail, entries, *, data=None):
        previous = week['tasks'].get(key, {})
        if not previous and data:
            earlier = [item for start, item in self.copies(data, key).items()
                       if start < monday(day).isoformat() and same_project(item, detail)]
            if earlier:
                previous = dict(earlier[-1], active=True, attachments=[])
        if 'workspace' in previous:
            detail['workspace'] = previous['workspace']
        detail.update(task_configuration(previous), active=previous.get('active', True),
                      attachments=previous.get('attachments', []))
        self.store_logs(week, key, day, entries)
        week['tasks'][key] = detail

    def update_tasks(self, action, week, day, body, *, data=None):
        tasks = week['tasks']
        if action in ('remove', 'map', 'routes', 'config'):
            key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
            if key not in tasks or not tasks[key]['active']:
                raise ValueError('该任务不在本周清单中。')
            if action == 'map':
                self.map_task(week, key, body)
                return []
            if action == 'config':
                # The daily form shows the effective path. Saving other fields must
                # not convert an inherited project directory into a task override.
                current = code_task(read_workspace(self.root), tasks[key])
                if body.get('expected') == task_configuration(current):
                    body = dict(body, expected=task_configuration(tasks[key]))
                    if body.get('local_path') == current['local_path'] and not body.get('repo'):
                        body['local_path'] = tasks[key].get('local_path', '')
                self.save_configuration(week, key, body)
                return []
            if action == 'routes':
                if body.get('expected_routes') != tasks[key].get('routes', []):
                    raise FileExistsError('页面路由已在其他地方修改，请核对后重新打开编辑。')
                tasks[key]['routes'] = parse_routes(body.get('routes'))
                return []
            if any(row['task_id'] == key and row['status'] != 'written'
                   for draft in week['days'].values() for row in draft['rows']):
                raise ValueError('该任务还有待处理的草稿。请先处理草稿，再移出清单。')
            tasks[key]['active'] = False
            return []
        if action == 'import':
            raw = clean(body.get('links'), 6000, '请填入禅道任务链接。')
            keys = list(dict.fromkeys(task_id(item, self.root) for item in re.split(r'[\s,，]+', raw) if item))
            if not 1 <= len(keys) <= 20:
                raise ValueError('每次可导入 1 至 20 个禅道任务。')
        else:
            keys = [key for key, task in tasks.items() if task['active']]
        if not keys:
            return []
        client = self.connect(self.root)
        warnings = []
        for key in keys:
            try:
                self.sync(client, week, day, key, data=data)
                tasks[key]['active'] = True
            except ZenTaoError as error:
                warnings.append(f'#{key}：{error}')
        return warnings

    def save_configuration(self, week, key, body):
        task = week['tasks'][key]
        expected = body.get('expected')
        if isinstance(expected, dict) and 'local_path' not in expected:
            expected = dict(expected, local_path='')
        if expected != task_configuration(task):
            raise FileExistsError('任务配置已在其他地方修改，请重新打开后核对。')
        routes = parse_routes(body.get('routes'))
        resources = parse_resources(body.get('resources'))
        repo = clean(body.get('repo', ''), 450, '请检查仓库名称。')
        version = clean(body.get('code_version', ''), 180, '请检查版本分支。')
        previous_path = task.get('local_path', '')
        path = clean(body.get('local_path', previous_path), 2000, '请检查本地项目目录。')
        if path and path != previous_path:
            path = str(local_project(path)[0])
        mapping = task.get('mapping') or {}
        if (repo, version) != (mapping.get('repo', ''), mapping.get('version') or ''):
            self.map_task(week, key, {'repo': repo, 'code_version': version}, local_path=path)
        elif version and path != previous_path:
            normalize_mapping(repo, version, path, root=self.root)
        if not repo and path != previous_path:
            self.check_finish_source(week, key)
        if path != previous_path or task.get('mapping'):
            task.get('workspace', {}).pop('branch', None)
        task.update(local_path=path, routes=routes, resources=resources)

    @staticmethod
    def check_finish_source(week, key):
        if any(row['task_id'] == key and row.get('mode') == 'finish' and row['status'] in ('draft', 'sending')
               for draft in week['days'].values() for row in draft['rows']):
            raise ValueError('该任务有待处理的完成草稿。请先移除草稿或核对写入结果，再调整代码来源。')

    def map_task(self, week, key, body, *, local_path=None):
        task = week['tasks'][key]
        path = task.get('local_path', '') if local_path is None else local_path
        new_mapping = (normalize_mapping(body.get('repo'), body.get('code_version', ''), path, root=self.root)
                       if body.get('repo') or body.get('code_version') else None)
        if task.get('mapping') != new_mapping:
            TaskStore.check_finish_source(week, key)
        task['mapping'] = new_mapping

    @staticmethod
    def check_version(draft, body):
        if body.get('version') != draft['version']:
            raise FileExistsError('草稿已更新。请保留你的输入，刷新页面后核对最新版本。')

    def save_draft(self, week, day, body, *, scheduled=False, append=False, finish_any_day=False, replace_task=None,
                   history=()):
        old = self.draft(week, day)
        self.check_version(old, body)
        if scheduled and (old['version'] or not any(task['active'] for task in week['tasks'].values())):
            raise FileExistsError('已有草稿或本周尚无任务，保留当前记录。')
        incoming = body.get('rows')
        if not isinstance(incoming, list) or len(incoming) > MAX_DRAFT_ROWS:
            raise ValueError(f'单日最多保存 {MAX_DRAFT_ROWS} 条工时草稿。')
        # Hours already written on a later day fix the task's remaining time there; an entry for
        # this earlier day would be recorded against a stale value and corrupt the totals.
        locked = locked_before(day, history)
        old_rows = {row['id']: row for row in old['rows']}
        # replace_task: keep every other task's draft rows, replace only this task's (task page).
        rows = [row for row in old['rows'] if append or row['status'] in ('written', 'sending')
                or (replace_task is not None and row['task_id'] != replace_task)]
        row_ids = {row['id'] for row in rows}
        if sum(row['status'] == 'draft' for row in rows) + len(incoming) > MAX_DRAFT_ROWS:
            raise ValueError(f'单日最多保存 {MAX_DRAFT_ROWS} 条工时草稿。')
        for item in incoming:
            if not isinstance(item, dict):
                raise ValueError('草稿格式错误。')
            ident = item.get('id') or serial()
            if not isinstance(ident, str) or ident in row_ids:
                raise ValueError('草稿标识无效、重复或已锁定。')
            ident = ident if ident in old_rows else serial()
            row_ids.add(ident)
            key = task_id(clean(item.get('task_id'), 200, '请选择任务。'), self.root)
            if key in locked:
                raise ValueError(f'#{key} 在更晚的日期已写入工时，不能再补录之前的工时，否则剩余工时会错乱。')
            task = week['tasks'].get(key)
            if not task or not task['active']:
                raise ValueError('请选择本周任务。')
            mode = item.get('mode') or 'log'
            if mode not in ('log', 'finish'):
                raise ValueError('草稿类型无效。')
            same_task = [current for current in rows if current['task_id'] == key]
            pending = [current for current in same_task if current['status'] == 'draft']
            if any(current.get('mode') == 'finish' for current in same_task) or (mode == 'finish' and pending):
                raise ValueError('请先处理该任务的其他工时，再单独确认完成任务。')
            if any(current['status'] == 'sending' for current in same_task) and ident not in old_rows:
                raise ValueError('该任务有待核对的写入结果，请核对后再添加工时。')
            work = clean(item.get('work'), 600, '工作内容最多 600 字。')
            if not work and mode == 'log':
                raise ValueError('请填写每条草稿的实际工作内容。')
            hours = whole_hours(item.get('hours'), '本次耗时', int(mode == 'log'), 24)
            if any(current['hours'] == hours and ' '.join(current['work'].split()) == ' '.join(work.split())
                   for current in pending):
                raise ValueError(f'#{key} 有工作内容和耗时相同的草稿，请核对。')
            before = pending[-1]['remaining'] if pending else number(task['remaining'] or 0)
            remaining = item.get('remaining')
            row = {
                'id': ident, 'task_id': key, 'status': 'draft', 'mode': mode,
                'work': work or '完成', 'hours': hours, 'base_remaining': before,
                'remaining': (math.ceil(max(0, before - hours)) if remaining in ('', None)
                              else whole_hours(remaining, '预计剩余', 0, 99999)),
                'automatic_remaining': remaining in ('', None),
                'basis': clean(item.get('basis', ''), 900, '草稿依据最多 900 字。'),
            }
            previous = old_rows.get(ident, {})
            code_size = item.get('code_size', 0) if append else (
                previous.get('code_size', 0) if previous.get('task_id') == key else 0)
            if code_size:
                row['code_size'] = code_size
            supplemental = item.get('supplement_hours', 0) if append else previous.get('supplement_hours', 0)
            if supplemental and (append or previous.get('task_id') == key and previous['hours'] == hours):
                row['supplement_hours'] = supplemental
            if mode == 'finish':
                self.add_finish_fields(day, task, row, item, previous, append, any_day=finish_any_day)
            rows.append(row)
        week['days'][day.isoformat()] = {
            'rows': rows, 'version': serial(),
            'note': clean(body.get('note', ''), 1800, '核对事项最多 1800 字。'),
        }
        if 'base_note' in old:
            week['days'][day.isoformat()]['base_note'] = old['base_note']

    def add_finish_fields(self, day, task, row, item, previous, generated, *, any_day=False):
        task = code_task(read_workspace(self.root), task)
        # Only the explicit finish action may choose an actual date outside the planned day.
        manual = any_day or (previous.get('manual_finish') is True and previous.get('task_id') == task['id'])
        if not has_code_source(task) or (not manual and finish_date(task) != day) \
                or task.get('status') not in FINISHABLE:
            raise ValueError('完成草稿需有代码来源和暂定完成日期，且任务仍可完成。')
        link = clean(item.get('review_url'), 350, '缺少可核验的 GitLab 合并请求链接。')
        gitlab = service_url(configuration(self.root).get('gitlab_url'))
        suffix = re.fullmatch(re.escape(gitlab) + r'/[\w./-]+/-/merge_requests/([1-9]\d*)', link)
        if not suffix or (not generated and (not previous or previous.get('review_url') != link
                               or previous['task_id'] != task['id'])):
            raise ValueError('请先生成该任务的完成草稿，读取对应版本的交付物。')
        value = clean(item.get('finished_at'), 20, '请填写实际完成时间。').replace('T', ' ')
        try:
            moment = datetime.strptime(value, '%Y-%m-%d %H:%M')
        except ValueError as error:
            raise ValueError('请输入实际完成日期和时刻。') from error
        if monday(moment.date()) != monday(day):
            raise ValueError('请选择该任务所属周的实际完成日期。')
        if manual:
            if moment.date() != day or moment > now().replace(tzinfo=None):
                raise ValueError('实际完成时间须在工作日当天，且不能晚于现在。')
            row['manual_finish'] = True
        ai = int(item.get('ai', 80))
        if ai not in (70, 80):
            raise ValueError('AI 辅助比例请选择 70% 或 80%。')
        row.update(finished_at=moment.strftime('%Y-%m-%d %H:%M'), review_url=link,
                   review_id=suffix[1], ai=ai, base_consumed=number(task['consumed'] or 0), remaining=0)

    @staticmethod
    def matched_finish(task, row):
        return (task.get('status') in ('done', 'closed')
                and task.get('finished_at', '')[:16] == row['finished_at']
                and task.get('review_url') == row['review_url']
                and task.get('review_id') == row['review_id']
                and task.get('ai') in (str(row['ai']), f'A{row["ai"]}')
                and number(task['consumed'] or 0) >= round(row['base_consumed'] + row['hours'], 2))

    def receipt(self, week, day, row):
        if row.get('mode') != 'finish':
            return self.match(week, day, row)
        if self.matched_finish(week['tasks'][row['task_id']], row):
            return {'id': 'finish:' + row['task_id']}
        return None

    @staticmethod
    def match(week, day, row):
        existing = set(row.get('seen_log_ids', []))
        for log in week['logs'].values():
            if (log['id'] not in existing and log['date'] == day.isoformat()
                    and log['task_id'] == row['task_id'] and log['hours'] == row['hours']
                    and log['remaining'] == row['remaining']
                    and ' '.join(log['work'].split()) == ' '.join(row['work'].split())):
                return log
        return None

    def task_week(self, day, body, data=None):
        """Read-only: this week's draft rows and written logs for one task, grouped by day.

        Used by the task page's "本周工时" panel. No network, no writes.
        """
        key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
        data = self.read() if data is None else data
        week = self.week(data, day)
        if key not in week['tasks']:
            raise ValueError('该任务不在本周清单中。')
        start = monday(day)
        days, versions = [], {}
        for offset in range(7):
            current = start + timedelta(days=offset)
            draft = self.draft(week, current)
            # A day shared with other tasks has its own version even if this task has no rows.
            if draft.get('version'):
                versions[current.isoformat()] = draft['version']
            rows = [dict(row, day=current.isoformat()) for row in draft['rows'] if row['task_id'] == key]
            logs = sorted((log for log in week['logs'].values()
                           if log['task_id'] == key and log['date'] == current.isoformat()),
                          key=lambda log: log['id'])
            if rows or logs:
                days.append({'day': current.isoformat(), 'version': draft['version'], 'rows': rows, 'logs': logs})
        task = week['tasks'][key]
        # Days before the latest written day cannot take new hours for this task (see locked_before).
        latest = max((log['date'] for log in self.history(data).values() if log['task_id'] == key), default='')
        return {'task_id': key, 'status': task.get('status', ''), 'consumed': number(task.get('consumed') or 0),
                'remaining': number(task.get('remaining') or 0), 'days': days, 'versions': versions,
                'latest_written': latest}

    def task_save(self, week, day, body, data=None):
        """Replace only this task's draft rows for one day; other tasks' rows stay untouched.

        body: {task_id, day, version, rows:[...]} — rows without an id are new; rows with an id
        must already belong to this task on that day.
        """
        key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
        target = workday(body.get('day'))
        if monday(target) != monday(day):
            raise ValueError('只能记录本周的工时。')
        incoming = body.get('rows')
        if not isinstance(incoming, list) or len(incoming) > MAX_DRAFT_ROWS:
            raise ValueError(f'单日最多保存 {MAX_DRAFT_ROWS} 条工时草稿。')
        current = self.draft(week, target)
        allowed = {row['id'] for row in current['rows'] if row['task_id'] == key and row['status'] == 'draft'}
        rows = []
        for item in incoming:
            if not isinstance(item, dict) or task_id(item.get('task_id'), self.root) != key:
                raise ValueError('草稿任务与当前任务不一致。')
            ident = item.get('id') or ''
            if ident and ident not in allowed:
                raise ValueError('草稿已变化，请刷新后重试。')
            rows.append(dict(item, id=ident or None))
        self.save_draft(week, target, {'version': body.get('version', ''), 'rows': rows, 'note': current['note']},
                        replace_task=key, history=self.history(data).values() if data is not None else ())

    def task_submit(self, data, week, day, body):
        """Write every draft row of one task (any day this week) to ZenTao, one day at a time."""
        key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
        if body.get('confirmed') is not True:
            raise ValueError('请先核对并确认要写入禅道的草稿。')
        start = monday(day)
        warnings = []
        versions = body.get('versions')
        actual = {stamp: draft['version'] for stamp, draft in week['days'].items()
                  if any(r['task_id'] == key and r['status'] == 'draft' for r in draft['rows'])}
        if versions is not None and versions != actual:
            raise ValueError('本周草稿已变化，请刷新并重新核对。')
        for offset in range(7):
            current = start + timedelta(days=offset)
            draft = self.draft(week, current)
            if not any(row['task_id'] == key and row['status'] == 'draft' for row in draft['rows']):
                continue
            warnings += self.submit(data, week, current, {'version': draft['version'], 'confirmed': True},
                                    recheck=False, task=key)
        return warnings

    def submit(self, data, week, day, body, *, recheck, only=None, task=None):
        draft = self.draft(week, day)
        self.check_version(draft, body)
        status = 'sending' if recheck else 'draft'
        reset_id = body.get('row_id') if recheck and body.get('confirmed_missing') is True else None
        rows = [row for row in draft['rows']
                if row['status'] == status and (reset_id is None or row['id'] == reset_id)
                and (only is None or row['id'] == only)
                and (task is None or row['task_id'] == task)]
        if not rows:
            return []
        if not recheck and body.get('confirmed') is not True:
            raise ValueError('请先核对并确认要写入禅道的草稿。')
        client = self.connect(self.root)
        warnings = []
        blocked = {row['task_id'] for row in draft['rows'] if row['status'] == 'sending'} if not recheck else set()
        for row in rows:
            key = row['task_id']
            if key in blocked:
                warnings.append(f'#{key}：请先核对前一条工时，后续工时已保留。')
                continue
            try:
                self.sync(client, week, day, key)
                if not recheck:
                    self.send_row(data, week, day, draft, row, client)
                if row['status'] == 'sending':
                    log = self.receipt(week, day, row)
                    if log:
                        row.update(status='written', log_id=log['id'])
                    elif reset_id == row['id']:
                        row['status'] = 'draft'
                    else:
                        warnings.append(f'#{key}：禅道尚无可核验的写入结果。请稍后核对任务。')
            except ZenTaoError as error:
                suffix = ' 已保留待核对状态。' if row['status'] == 'sending' else ''
                warnings.append(f'#{key}：{error}{suffix}')
            if row['status'] != 'written':
                blocked.add(key)
            draft['version'] = serial()
            self.write(data)
        return warnings

    def send_row(self, data, week, day, draft, row, client):
        key = row['task_id']
        task = week['tasks'][key]
        finishing = row.get('mode') == 'finish'
        same_day = [log for log in week['logs'].values() if log['task_id'] == key and log['date'] == day.isoformat()]
        if finishing:
            task = code_task(read_workspace(self.root), task)
            if (task.get('status') not in FINISHABLE or not has_code_source(task)
                    or (not row.get('manual_finish') and finish_date(task) != day)):
                raise ZenTaoError('任务的状态、仓库关联或完结日期已变化，请刷新任务核对。')
            if number(task['consumed'] or 0) != row['base_consumed']:
                raise ZenTaoError('禅道累计耗时已变化，请核对本次耗时并重新保存草稿。')
            form = client.verify_finish_form(key)
        else:
            if number(task['remaining'] or 0) != row['base_remaining']:
                raise ZenTaoError('禅道的预计剩余已变化，请核对工时和预计剩余，重新保存草稿。')
            if any(log['hours'] == row['hours'] and ' '.join(log['work'].split()) == ' '.join(row['work'].split())
                   for log in same_day):
                raise ZenTaoError('禅道当天已存在耗时和工作内容相同的日志，请核对后调整草稿。')
            form = client.verify_form(key)
        row.update(status='sending', seen_log_ids=[log['id'] for log in same_day])
        draft['version'] = serial()
        self.write(data)
        try:
            if finishing:
                client.finish(form, row)
            else:
                client.record(form, key, day.isoformat(), row)
        except Rejected:
            self.sync(client, week, day, key)
            if self.receipt(week, day, row) is None:
                row['status'] = 'draft'
                raise
        else:
            self.sync(client, week, day, key)

    def finish_preview(self, day, body):
        """Prefill the finish dialog: latest consumed, suggested hours and the delivery merge request.

        Network IO (ZenTao + GitLab) runs outside the disk lock so the single-threaded server stays responsive.
        """
        key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
        with self.lock():
            data = self.read()
            week = self.week(data, day)
            task = self.task_for(data, day, key)
            if not task['active']:
                raise ValueError('该任务不在本周清单中。')
            if task.get('status') not in FINISHABLE:
                raise ValueError('该任务已完成或已取消，请刷新任务后核对。')
        client = self.connect(self.root)
        try:
            detail = client.details(key)
            entries = client.worklog(key)
        except ZenTaoError as error:
            raise ValueError(f'无法读取禅道任务，请稍后重试：{error}') from error
        with self.lock():
            data = self.read()
            week = self.week(data, day)
            self.merge_remote(week, day, key, detail, entries, data=data)
            self.write(data)
            task = self.task_for(data, day, key)
            draft = self.draft(week, day)
            hours = self.finish_hours(task, day, draft['rows'], week)
            snapshot = dict(task)
            if snapshot.get('status') not in FINISHABLE:
                raise ValueError('该任务在禅道已完成或已取消，请刷新后核对。')
            self.check_unwritten(week, key)
        delivery = self.delivery_for(snapshot, day)
        instant = now()
        return {
            'task_id': key, 'name': snapshot['name'],
            'consumed': number(snapshot['consumed'] or 0),
            'remaining': number(snapshot['remaining'] or 0),
            'hours': hours,
            'delivery': delivery,
            'finished_at': instant.strftime('%Y-%m-%d %H:%M') if day == instant.date() else day.isoformat() + ' 19:00',
            'latest_at': day.isoformat() + ' 23:59',
            'warning': '' if delivery else '未找到本人合并请求，请手动粘贴交付物链接。',
        }

    @staticmethod
    def check_unwritten(week, key):
        for stamp, draft in sorted(week['days'].items()):
            for row in draft['rows']:
                if row['task_id'] == key and row['status'] in ('draft', 'sending'):
                    action = '核对写入结果' if row['status'] == 'sending' else '处理工时草稿'
                    raise ValueError(f'请先在 {stamp} 的工时里{action}，避免重复登记。')

    def finish(self, day, body):
        """Complete one task end to end: refresh, fetch delivery, save a finish draft, submit to ZenTao.

        Network IO happens outside the disk lock; the lock is only taken for short read/write sections.
        Never call ``mutate`` here: it would re-acquire the same flock and deadlock the single-threaded server.
        """
        day_id = day.isoformat()
        if body.get('confirmed') is not True:
            raise ValueError('请先核对并确认完成任务。')
        hours = whole_hours(body.get('hours'), '本次耗时', 0, 24)
        finished_at = clean(body.get('finished_at'), 20, '请填写实际完成时间。').replace('T', ' ')
        try:
            moment = datetime.strptime(finished_at, '%Y-%m-%d %H:%M')
        except ValueError as error:
            raise ValueError('请输入实际完成日期和时刻。') from error
        if moment.date() != day or moment > now().replace(tzinfo=None):
            raise ValueError('实际完成时间须在工作日当天，且不能晚于现在。')
        key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
        with self.lock():
            data = self.read()
            week = self.week(data, day)
            task = self.task_for(data, day, key)
            if not task['active']:
                raise ValueError('该任务不在本周清单中。')
            if task.get('status') not in FINISHABLE:
                raise ValueError('该任务已完成或已取消，请刷新任务后核对。')
            self.check_unwritten(week, key)
        # Refresh from ZenTao without holding the lock (sync does network IO).
        client = self.connect(self.root)
        try:
            detail = client.details(key)
            entries = client.worklog(key)
        except ZenTaoError as error:
            raise ValueError(f'无法读取禅道任务，请稍后重试：{error}') from error
        with self.lock():
            data = self.read()
            week = self.week(data, day)
            self.merge_remote(week, day, key, detail, entries, data=data)
            self.write(data)
            task = self.task_for(data, day, key)
            if task.get('status') not in FINISHABLE:
                raise ValueError('该任务在禅道已完成或已取消，请刷新后核对。')
            self.check_unwritten(week, key)
            if number(task['consumed'] or 0) != body.get('expected_consumed'):
                raise ValueError('禅道累计耗时已变化，请重新打开完成任务并核对。')
        # Resolve the delivery merge request outside the lock (GitLab API call). The store snapshot
        # taken under the lock supplies the sibling tasks sharing this repo / version, so only a
        # request that names this task can complete it.
        delivery = self.delivery_for(task, day, data=data)
        manual = clean(body.get('review_url', ''), 350, '交付物链接最多 350 字。')
        if manual:
            gitlab = service_url(configuration(self.root).get('gitlab_url'))
            suffix = re.fullmatch(re.escape(gitlab) + r'/[\w./-]+/-/merge_requests/([1-9]\d*)', manual)
            if not suffix:
                raise ValueError('交付物链接须为本人 GitLab 的合并请求地址。')
            delivery = {'url': manual, 'id': suffix[1]}
        if not delivery:
            raise ValueError('未找到明确属于该任务的已合并请求。请在 GitLab 核对合并请求是否引用了任务编号，'
                             '或在任务详情中人工绑定交付物。')
        item = {
            'id': serial(), 'task_id': key, 'mode': 'finish',
            'work': clean(body.get('work', ''), 600, '完成备注最多 600 字。') or '完成',
            'hours': hours, 'finished_at': finished_at,
            'review_url': delivery['url'], 'review_id': delivery['id'],
            'ai': int(body.get('ai') or 80),
        }
        with self.lock():
            data = self.read()
            week = self.week(data, day)
            draft = self.draft(week, day)
            self.check_unwritten(week, key)
            if number(week['tasks'][key]['consumed'] or 0) != body.get('expected_consumed'):
                raise ValueError('禅道累计耗时已变化，请重新打开完成任务并核对。')
            self.save_draft(week, day, {'version': draft['version'], 'rows': [item], 'note': draft['note']},
                            append=True, finish_any_day=True, history=self.history(data).values())
            draft = self.draft(week, day)
            # save_draft() assigns a fresh id to new rows, so look the finish row up instead of
            # trusting the id we generated above.
            targets = [row for row in draft['rows']
                       if row['task_id'] == key and row.get('mode') == 'finish' and row['status'] == 'draft']
            if not targets:
                raise ValueError('完成草稿未能保存，请重试。')
            target = targets[-1]['id']
            # submit() is designed to run under the caller's lock; pass only this row.
            warnings = self.submit(data, week, day, {
                'version': draft['version'], 'confirmed': True,
            }, recheck=False, only=target)
            self.write(data)
            row = next((item for item in self.draft(week, day)['rows'] if item['id'] == target), {})
            if row.get('status') != 'written':
                # Never report success when ZenTao has not confirmed the write.
                detail = '；'.join(warnings) or '禅道未确认写入结果，请到禅道核对任务状态。'
                raise ValueError(f'任务未完成：{detail}')
            result = dict(self.state(day_id, data), warnings=warnings, finished=task['name'],
                          hours=hours, review_url=delivery['url'])
        return result

    def finish_hours(self, task, day, rows, week):
        """Suggest today's hours so the day total lands in the 8-10 band, capped by what is left."""
        logged_today = sum(number(log['hours']) for log in week['logs'].values()
                           if log['date'] == day.isoformat())
        planned = sum(number(row['hours']) for row in rows if row['status'] == 'draft'
                      and (not row.get('finished_at') or row['finished_at'].startswith(day.isoformat())))
        remaining = number(task.get('remaining') or 0)
        gap = max(0, math.ceil(8 - logged_today - planned))
        return min(24, gap, math.ceil(remaining))

    def delivery_for(self, task, day, data=None):
        """The merged request that *this* task owns, or ``None`` when it must be confirmed by hand.

        The same branch usually carries several tasks, so "the newest merged request on the
        branch" is not a delivery for every one of them. Only a request that names this task
        (or a Bug bound to it) counts; manual bindings win; anything ambiguous is left to the
        user and reported as「待核对」by the caller.
        """
        from ai_work_tasks.tasks.work_task_plan import owned_deliveries
        settings = configuration(self.root)
        version = (task.get('mapping') or {}).get('version') or task.get('workspace', {}).get('branch') or ''
        repo = (task.get('mapping') or {}).get('repo', '')
        local_path = task.get('local_path', '')
        if not repo and not local_path:
            return None
        try:
            if local_path:
                _directory, folder, project_path = local_project(local_path)
            else:
                folder, project_path = repo_catalog(repo, root=self.root), ''
            api = connect_gitlab(root=self.root, folder=folder)
            project = project_path or gitlab_project(folder, self.root)
            siblings = [task]
            if data is not None:
                week = self.week(data, day)
                siblings = [row for row in week['tasks'].values()
                            if self._same_delivery_scope(row, task, version)]
            candidates = merge_requests(api, project, version, day,
                                        gitlab=service_url(settings.get('gitlab_url')),
                                        author=settings.get('gitlab_account'),
                                        suffixes=settings.get('branch_suffixes', ['dev']), limit=40)
            manual = self.task_links(data, [row['id'] for row in siblings]) if data is not None else {}
            found, _pending = owned_deliveries(candidates, siblings, manual=manual)
            return found.get(task['id'])
        except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError):
            return None

    @staticmethod
    def _same_delivery_scope(row, task, version):
        mapping = task.get('mapping') or {}
        other = row.get('mapping') or {}
        return (other.get('repo', '') == mapping.get('repo', '')
                and (other.get('version') or row.get('workspace', {}).get('branch') or '') == version
                and (row.get('local_path') or '') == (task.get('local_path') or ''))

    def supplement(self, week, day, tasks, logs, history=(), hours=None, ceiling=DAILY_CEILING):
        draft = self.draft(week, day)
        # ``history``: written entries of every week, so a task that already has hours on a later
        # day is never proposed for this (earlier) day.
        suggestions = supplemental_proposals(day, tasks, logs, draft['rows'], history=history,
                                             hours=hours, ceiling=ceiling)
        if not suggestions:
            return 0
        existing = defaultdict(list)
        for row in draft['rows']:
            if row['status'] == 'draft':
                existing[row['task_id']].append(row)
        incoming = []
        for item in suggestions:
            activity = item['work']
            pending = existing[item['task_id']]
            if not pending:
                basis = f"建议补充 {item['hours']} 小时 · {activity}。请核对实际工作内容和时长。"
                incoming.append(dict(item, basis=basis, supplement_hours=item['hours']))
                continue
            # Balance additions across the same task without moving already entered hours.
            additions = [0] * len(pending)
            for _ in range(item['hours']):
                index = min(reversed(range(len(pending))), key=lambda i: pending[i]['hours'] + additions[i])
                additions[index] += 1
            for index, row in enumerate(pending):
                extra = additions[index]
                row['hours'] += extra
                if row.get('mode') != 'finish':
                    if index:
                        row['base_remaining'] = pending[index - 1]['remaining']
                    if row.get('automatic_remaining'):
                        row['remaining'] = math.ceil(max(0, row['base_remaining'] - row['hours']))
                if not extra:
                    continue
                if len(pending) == 1 and row.get('mode') != 'finish':
                    work = row['work'].rstrip('； \n') + '；' + activity
                    if activity not in row['work'] and len(work) <= 600:
                        row['work'] = work
                supplemental = row.get('supplement_hours', 0) + extra
                detail = f' · {activity}' if len(pending) == 1 else ''
                basis = f'建议补充 {supplemental:g} 小时{detail}。请核对实际工作内容和时长。'
                source = re.split(r'建议补充 |补充内容建议', row.get('basis', ''), maxsplit=1)[0].strip()
                row['supplement_hours'] = supplemental
                row['basis'] = ' '.join(filter(None, (source[:899 - len(basis)], basis)))
        self.save_draft(week, day, {'version': draft['version'], 'rows': incoming, 'note': draft['note']}, append=True)
        return sum(item['hours'] for item in suggestions)

    def supplement_manually(self, day, body):
        day_id = day.isoformat()
        with self.lock():
            data = self.read()
            week = self.week(data, day)
            previous = self.draft(week, day)
            if body.get('version') is not None:
                self.check_version(previous, body)
            tasks = [task for task in week['tasks'].values() if task['active']]
            logs = [log for log in week['logs'].values() if log['date'] == day_id]
            # The user picks how much to add (whole hours); the day's ceiling is 10h, or 12h only
            # when they explicitly opt in. Anything beyond the ceiling is refused, never silently cut.
            ceiling = DAILY_EXTENDED if body.get('extend') is True else DAILY_CEILING
            wanted = body.get('hours')
            if wanted is not None:
                wanted = whole_hours(wanted, '补充工时', 1, DAILY_EXTENDED)
                if wanted < 1:
                    raise ValueError('补充工时至少 1 小时。')
            room = daily_gap(day, logs, self.draft(week, day)['rows'], target=ceiling) // 100
            if wanted is not None and wanted > room:
                raise ValueError(f'当天最多还能补充 {room} 小时（上限 {ceiling} 小时）。')
            if 'rows' in body:
                self.save_draft(week, day, {'version': previous['version'], 'rows': body['rows'],
                                            'note': previous['note']}, history=self.history(data).values())
            extra = self.supplement(week, day, tasks, logs, history=self.history(data).values(),
                                    hours=wanted, ceiling=ceiling)
            if extra or 'rows' in body:
                self.write(data)
            # ``hours_gap`` stays relative to the 8h reference for the page's hint; supplementing itself
            # may continue up to the ceiling (see daily_gap's default).
            gap = daily_gap(day, logs, self.draft(week, day)['rows'], target=DAILY_TARGET) / 100
            warnings = [] if tasks else ['本周还没有可记工时的任务，请先在「我的任务」里同步禅道任务。']
            return dict(self.state(day_id, data), warnings=warnings, supplemented=extra, hours_gap=gap,
                        ceiling=ceiling)

    def suggest(self, day, body):
        """Smart hour suggestions for ``day`` from the development records (read-only).

        Suggestions are not drafts: nothing is written until the user accepts one through
        ``task-accept``. A task with no facts on the day gets no suggestion (no padding), and a
        task with written hours on a later day is never proposed (``locked_before``).
        """
        from ai_work_tasks.tasks.work_hour_suggest import suggest
        day_id = day.isoformat()
        initial = self.state(day_id)
        tasks = [task for task in initial['tasks'] if task.get('active')]
        requested = {}
        for key, value in (body.get('hours') or {}).items():
            if str(value).strip():
                requested[str(key)] = int(value)
        records = body.get('_records') or {}
        rows = suggest(self.root, day, tasks, records, initial['logs'], initial['draft']['rows'],
                       hours=requested or None, ceiling=int(body.get('ceiling') or DAILY_TARGET),
                       history=self.history(self.read()).values())
        return dict(initial, suggestions=rows, suggested=sum(row['hours'] for row in rows))

    def accept_suggestion(self, week, day, body, *, data=None):
        """Move one accepted suggestion into the draft (user action; the draft is still not sent)."""
        from ai_work_tasks.tasks.work_hour_suggest import accept
        task_key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
        rows = body.get('rows') or []
        if not isinstance(rows, list):
            raise ValueError('建议内容无效。')
        picked = [row for row in rows if isinstance(row, dict) and row.get('task_id') == task_key and row.get('status') == 'suggested']
        if not picked:
            raise ValueError('该建议已处理，请刷新。')
        row = accept(picked, task_key, work=body.get('work'), hours=body.get('hours'))
        draft = self.draft(week, day)
        # The same suggestion must never land twice (double click, stale list): a task that already
        # has a draft row or a written log on the day is refused, and the user edits that row instead.
        if any(r.get('task_id') == task_key and r.get('status') == 'draft' for r in draft['rows']):
            raise ValueError(f'#{task_key} 当天已有工时草稿，请直接修改那一行，不要重复添加。')
        if any(log.get('task_id') == task_key for log in week['logs'].values()):
            raise ValueError(f'#{task_key} 当天已写入禅道，不能再添加草稿。')
        self.save_draft(week, day, {'version': draft['version'], 'rows': [row], 'note': draft['note']}, append=True,
                        history=self.history(data if data is not None else {}).values())
        return self.draft(week, day)

    def generate(self, day, body):
        day_id = day.isoformat()
        moment = now()
        top_up = day == moment.date() and moment.hour >= 17
        initial = self.state(day_id)
        if body.get('version') is not None:
            self.check_version(initial['draft'], body)
        blockers = initial['generation_blockers']
        if blockers:
            return dict(initial, warnings=blockers)
        refreshed = self.mutate('refresh', {'date': day_id})
        self.check_version(refreshed['draft'], {'version': initial['draft']['version']})
        warnings = refreshed['warnings'] + refreshed['generation_blockers']
        unavailable = {message.partition('：')[0].lstrip('#') for message in refreshed['warnings']}
        if refreshed['generation_blockers']:
            return dict(refreshed, warnings=warnings)
        tasks = [task for task in refreshed['tasks'] if task['active'] and task['id'] not in unavailable]
        rows, note = proposals(self.root, day, tasks, refreshed['logs'], refreshed['draft']['rows'])
        with disk_lock(self.root, 'work-tasks.lock'):
            data = self.read()
            week = self.week(data, day)
            previous = self.draft(week, day)
            self.check_version(previous, {'version': initial['draft']['version']})
            local = read_workspace(self.root)
            current = {key: code_task(local, task) for key, task in week['tasks'].items()}
            if (generation_blockers(current.values())
                    or any(not current.get(task['id'], {}).get('active')
                           or task_configuration(current[task['id']]) != task_configuration(task)
                           or current[task['id']]['workspace']['branch'] != task['workspace']['branch']
                           for task in tasks)):
                raise FileExistsError('任务配置已更新，请重新生成草稿。')
            base_note = previous.get('base_note', previous['note'])
            text = '\n'.join(dict.fromkeys(filter(None, (base_note, note))))[:1800]
            if rows or text != previous['note']:
                self.save_draft(week, day, {'version': previous['version'], 'rows': rows, 'note': text}, append=True,
                                history=self.history(data).values())
                self.draft(week, day)['base_note'] = base_note
            extra = self.supplement(week, day, tasks, refreshed['logs'],
                                   history=self.history(data).values()) if top_up else 0
            if rows or text != previous['note'] or extra:
                self.write(data)
            draft = self.draft(week, day)
            gap = daily_gap(day, refreshed['logs'], draft['rows'], target=DAILY_TARGET) / 100
            return dict(self.state(day_id, data), warnings=warnings, generated=len(rows), supplemented=extra,
                        hours_gap=gap)

    def mutate(self, action, body, *, scheduled=False):
        day = workday(body.get('date'))
        if action == 'generate':
            return self.generate(day, body)
        if action == 'suggest':
            return self.suggest(day, body)
        if action == 'task-accept':
            with disk_lock(self.root, 'work-tasks.lock'):
                data = self.read()
                week = self.week(data, day)
                self.accept_suggestion(week, day, body, data=data)
                self.write(data)
            return dict(self.state(day.isoformat(), data), task=self.task_week(day, {'task_id': body.get('task_id')}, data))
        if action == 'supplement':
            return self.supplement_manually(day, body)
        if action == 'finish':
            return self.finish(day, body)
        if action == 'finish-preview':
            return self.finish_preview(day, body)
        if action == 'task-week':
            return self.task_week(day, body)
        if action in ('task-save', 'task-submit'):
            # Lock-free network rule: save is disk-only; submit talks to ZenTao while holding the
            # lock only between rows (submit() writes after each row and does its own IO outside).
            with disk_lock(self.root, 'work-tasks.lock'):
                data = self.read()
                week = self.week(data, day)
                key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), self.root)
                if action == 'task-save':
                    self.task_save(week, day, body, data=data)
                    self.write(data)
                    return dict(self.state(day.isoformat(), data), task=self.task_week(day, {'task_id': key}, data))
                if not isinstance(body.get('versions'), dict):
                    raise ValueError('请刷新工时记录并核对后重新提交。')
                warnings = self.task_submit(data, week, day, body)
                self.write(data)
                return dict(self.state(day.isoformat(), data), task=self.task_week(day, {'task_id': key}, data), warnings=warnings)
        with disk_lock(self.root, 'work-tasks.lock'):
            data = self.read()
            week = self.week(data, day)
            warnings = []
            if action in ('import', 'refresh', 'remove', 'map', 'routes', 'config'):
                warnings = self.update_tasks(action, week, day, body, data=data)
            elif action == 'save':
                self.save_draft(week, day, body, scheduled=scheduled, history=self.history(data).values())
            elif action in ('submit', 'recheck'):
                warnings = self.submit(data, week, day, body, recheck=action == 'recheck')
            else:
                raise ValueError('每日任务操作不存在。')
            self.write(data)
            if action in ('map', 'routes', 'config'):
                task = week['tasks'][task_id(body['task_id'], self.root)]
                warning = self.update_reference(data, task)
                if warning:
                    warnings.append(warning)
            return dict(self.state(day.isoformat(), data), warnings=warnings)


def handle_get(handler, url, root, token, query):
    if url.path in _TASK_ASSETS:
        content, mime = _TASK_ASSETS[url.path]
        handler.send(200, content, mime)
    elif url.path == '/api/work-tasks/repos':
        repo = query.get('repo', [None])[0]
        local_path = query.get('local_path', [''])[0]
        handler.send(200, versions_for(repo, local_path, root=root) if repo or local_path else repo_catalog(root=root))
    elif url.path == '/api/work-tasks/gitlab-projects':
        # Every GitLab repository the account can see, so a project binds repositories by picking
        # from a list instead of typing paths and URLs.
        handler.send(200, gitlab_repositories(root))
    elif url.path == '/api/work-tasks':
        handler.send(200, dict(TaskStore(root).state(query.get('date', [None])[0]), token=token))
    elif url.path == '/api/work-tasks/attachment':
        store = TaskStore(root)
        day = workday(query.get('date', [None])[0])
        key = task_id(query.get('task_id', [''])[0], root)
        ident = query.get('id', [''])[0]
        with store.lock():
            data = store.read()
            store.task_for(data, day, key)
            item = next((file for file in store.attachments(data, key) if file['id'] == ident), None)
            path = store.materials.file(key, item) if item else None
            if path and path.is_file():
                handler.send_attachment(path)
            else:
                handler.send(404, {'error': '找不到该任务附件。'})
    else:
        return False
    return True


FOLDER_PICKER_LOCK = threading.Lock()


def choose_directory(start, root):
    directory = Path(start).expanduser() if start else git_root(root) or Path.home()
    if not directory.is_absolute() or not directory.is_dir():
        directory = Path.home()
    if sys.platform == 'darwin':
        program = """on run argv
try
    activate
    set startFolder to POSIX file (item 1 of argv) as alias
    set chosen to choose folder with prompt "选择本地项目目录" default location startFolder
    return POSIX path of chosen
on error number -128
    return ""
end try
end run"""
        command = ['osascript', '-e', program, str(directory)]
    else:
        program = """import sys
from tkinter import Tk, filedialog
app = Tk()
app.withdraw()
try:
    print(filedialog.askdirectory(parent=app, initialdir=sys.argv[1], title='选择本地项目目录', mustexist=True) or '')
finally:
    app.destroy()
"""
        command = [sys.executable, '-X', 'utf8', '-c', program, str(directory)]
    if not FOLDER_PICKER_LOCK.acquire(blocking=False):
        raise ValueError('请先完成已经打开的文件夹选择。')
    try:
        result = subprocess.run(command, capture_output=True, encoding='utf-8', timeout=180)
        if result.returncode:
            raise ValueError('系统文件夹选择器未能打开，可以直接粘贴本地目录。')
        selected = result.stdout.rstrip('\r\n')
        return str(Path(selected)) if selected else ''
    except OSError as error:
        raise ValueError('系统文件夹选择器不可用，可以直接粘贴本地目录。') from error
    except subprocess.TimeoutExpired as error:
        raise ValueError('选择文件夹超时，可以重新打开选择器或直接粘贴本地目录。') from error
    finally:
        FOLDER_PICKER_LOCK.release()


def handle_post(handler, path, body, root):
    if not path.startswith('/api/work-tasks/'):
        return False
    try:
        store = TaskStore(root)
        if path == '/api/work-tasks/choose-directory':
            picker = getattr(handler.server, 'choose_directory', choose_directory)
            handler.send(200, {'path': picker(clean(body.get('start', ''), 2000, '请检查本地项目目录。'), root)})
        elif path == '/api/work-tasks/development':
            from ai_work_tasks.tasks.work_task_development import DevelopmentChats
            key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), root)
            with store.lock():
                data = store.read()
                task = store.task_for(data, workday(body.get('date')), key)
                if not task['active']:
                    raise ValueError('该任务不在本周清单中。')
                task = dict(code_task(read_workspace(root), task), attachments=store.attachments(data, key))
                reference = (store.materials.reference(task)
                             if task['attachments'] or any(task_configuration(task).values()) else '')
                result = DevelopmentChats(root).handle(task, body, reference)
            handler.send(200, result)
        elif path in ('/api/work-tasks/attachment-remove', '/api/work-tasks/cleanup-preview', '/api/work-tasks/cleanup'):
            key = task_id(clean(body.get('task_id'), 200, '请选择任务。'), root)
            day = workday(body.get('date'))
            if path.endswith('/attachment-remove'):
                result = store.remove_attachment(day, key, body.get('id'))
            else:
                result = store.cleanup(day, key, body, preview=path.endswith('/cleanup-preview'))
            handler.send(200, result)
        else:
            handler.send(200, store.mutate(path.rsplit('/', 1)[1], body))
    except ZenTaoError as error:
        handler.send(502, {'error': str(error)})
    return True


def handle_upload(handler, root, query, length):
    store = TaskStore(root)
    day = workday(query.get('date', [None])[0])
    key = task_id(query.get('task_id', [''])[0], root)
    name = query.get('name', [''])[0]
    handler.send(200, store.upload(day, key, handler.rfile, length, name))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read code activity and stage reviewable worklog drafts.')
    parser.add_argument('command', choices=('evidence', 'stage', 'generate'))
    parser.add_argument('--date')
    parser.add_argument('--data-dir', type=Path, default=default_data_dir())
    args = parser.parse_args(argv)
    store = TaskStore(args.data_dir.expanduser().resolve())
    try:
        if args.command == 'generate':
            state = store.mutate('generate', {'date': args.date})
        elif args.command == 'evidence':
            from ai_work_tasks.tasks.work_task_evidence import collect
            state = store.state()
            if any(task['active'] for task in state['tasks']) and not state['draft']['version']:
                state = store.mutate('refresh', {'date': state['date']})
                state['code'] = collect(workday(state['date']), store.root)
        else:
            body = json.load(sys.stdin)
            state = store.mutate('save', body, scheduled=True)
        print(json.dumps(state, ensure_ascii=False))
    except (ValueError, OSError, ZenTaoError) as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == '__main__':
    main()
