"""Personal pipeline. ZenTao fields stay upstream-owned; decisions stay on this device."""
from datetime import date, timedelta
import json
import re
import shutil
import uuid
from urllib.parse import urlsplit

from ai_work_tasks.integrations import workspace_agents as agents, workspace_ai as ai, workspace_skills as skills, workspace_accounts as accounts, workspace_chat as chat
from ai_work_tasks.core import workspace_connections as connections
from ai_work_tasks.runtime import atomic, configuration, disk_lock, json_text, now
from pathlib import Path
from ai_work_tasks.tasks.work_tasks import TaskStore, clean, monday, parse_resources, parse_routes, serial, task_configuration
from ai_work_tasks.tasks.work_task_evidence import local_project
from ai_work_tasks.tasks.work_task_plan import repo_catalog
from ai_work_tasks.core.project_settings import (PROFILE, STORY, REPO, BACKEND, SIDES, DRIFT_FIELDS, read_workspace, resolve,
                               code_task, sides_of, side_repos, normalize_repositories, profile_missing,
                               inherited_snapshot)
from ai_work_tasks.core.workspace_labels import LABEL_NAMES, LABEL_RULES
from ai_work_tasks.integrations.zentao_tasks import bug_id, ZenTaoError, Rejected as BugRejected

ROLES = tuple(ai.INSTRUCTIONS)
# Which roles a product offers. ``tasks`` is the personal workbench; ``manage`` is the admin console.
# The role is chosen once per data directory and then locked (see ``role_locked``).
APP_ROLES = {'tasks': ('product', 'ui', 'dev', 'qa'), 'manage': ('admin',)}
# Actions allowed before the first-run setup (role → ZenTao + GitLab) is complete.
SETUP_ACTIONS = frozenset(('role', 'connections-save', 'connections-test', 'setup-state', 'zentao-form'))
STAGES = ('product', 'ui', 'dev', 'qa', 'release', 'done')
LABELS = dict(zip(STAGES, ('需求', '设计', '研发', '测试', '待发布', '已发布')))
FIELDS = {**PROFILE, **STORY,
          'environment': 1000, 'evidence': 10000, 'feedback': 6000, 'name': 500, 'project': 200}
# Bug-fix tasks run through these steps in order. ``triage`` and ``fix`` let the local AI read / edit
# the code; ``commit`` hands the step's changes to Git from this program (the AI itself never commits);
# ``resolve`` writes the handling record back to the ZenTao Bug. Each step leaves a record.
BUG_STEPS = ('triage', 'fix', 'commit', 'resolve')
BUG_STEP_NAMES = dict(zip(BUG_STEPS, ('定位分析', '修复代码', '提交改动', '回写禅道')))
BUG_STEP_HINTS = {
    'triage': '阅读 Bug 复现步骤，定位相关代码并说明根因。只读分析，不改代码。',
    'fix': '按根因做最小修复，不顺手重构无关代码。运行本地检查并记录结果。',
    'commit': '把本步修复的改动提交到当前分支，提交信息带 Bug 编号。',
    'resolve': '把根因、改动和验证步骤写回禅道 Bug 备注并标记为已解决；勾选记录日志时同时写入禅道任务备注。',
}
# Steps the local AI performs; the others are done by this program.
BUG_AI_STEPS = ('triage', 'fix')
WEB = Path(__file__).resolve().parent.parent / 'web'
# URL -> asset path relative to the web folder. Everything the browser loads is defined here.
ASSETS = {'/workspace': ('workspace.html', 'text/html'),
          '/workspace.js': ('workspace.js', 'text/javascript'),
          '/workspace-projects.js': ('workspace-projects.js', 'text/javascript'),
          '/aiw-frontend.js': ('aiw-frontend.js', 'text/javascript'),
          '/aiw-frontend-licenses.txt': ('aiw-frontend-licenses.txt', 'text/plain'),
          '/workspace.css': ('workspace.css', 'text/css'),
          '/components.js': ('components.js', 'text/javascript'),
          '/components.css': ('components.css', 'text/css'),
          '/theme.js': ('theme.js', 'text/javascript'),
          '/task-scope.js': ('task-scope.js', 'text/javascript'),
          '/pwa.js': ('pwa.js', 'text/javascript'),
          '/sw.js': ('sw.js', 'text/javascript'),
          '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
          '/icons/icon-192.png': ('icons/icon-192.png', 'image/png'),
          '/icons/icon-512.png': ('icons/icon-512.png', 'image/png'),
          '/icons/icon-maskable-512.png': ('icons/icon-maskable-512.png', 'image/png')}


def read_asset(relative):
    """Resolve a path inside the web folder; refuse anything escaping it."""
    path = (WEB / relative).resolve()
    if not path.is_relative_to(WEB.resolve()):
        raise ValueError('资源路径无效。')
    # Source-only Python runs keep the legacy renderer if a frontend build has
    # not been generated yet. Packaged desktop builds always include the bundle.
    if relative == 'aiw-frontend.js' and not path.is_file():
        return b'/* Frontend not built; using the legacy renderer. */'
    return path.read_bytes()


# Third-party libraries kept under web/vendor (see docs/components.md). Unlike ASSETS, these are
# many files with relative imports between them, so they are served by prefix instead of by name.
VENDOR = WEB / 'vendor'
VENDOR_MIME = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
               '.svg': 'image/svg+xml', '.json': 'application/json', '.woff2': 'font/woff2',
               '.woff': 'font/woff', '.map': 'application/json', '.txt': 'text/plain'}


def vendor_asset(url_path):
    """Map ``/vendor/<lib>/<file>`` to a file under web/vendor; refuse anything outside it.

    Returns ``(bytes, mime)`` or ``None`` when the path is not a vendor path / does not exist.
    Only this folder is exposed: the rest of the web folder still goes through ASSETS.
    """
    if not url_path.startswith('/vendor/'):
        return None
    relative = url_path[len('/vendor/'):]
    if not relative or '..' in relative.split('/'):
        raise ValueError('资源路径无效。')
    path = (VENDOR / relative).resolve()
    if not path.is_relative_to(VENDOR.resolve()) or not path.is_file():
        return None
    mime = VENDOR_MIME.get(path.suffix.lower(), 'application/octet-stream')
    charset = '' if mime.startswith('image/') or mime.startswith('font/') else '; charset=utf-8'
    return path.read_bytes(), mime + charset


def field(body, key, size):
    return clean(body.get(key, ''), size, f'请检查 {key}，最多 {size} 字。')


def verify_url(value):
    url = urlsplit(value)
    if value and (url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password):
        raise ValueError('请填写有效的网页链接，地址中不要包含凭据。')


def profile(body):
    values = {k: field(body, k, size) for k, size in PROFILE.items()}
    if values['tool'] and values['tool'] not in ai.TOOLS:
        raise ValueError('请选择有效的 AI 工具。')
    verify_url(values['gitlab'])
    if values['branch'] and not re.fullmatch(r'[\w./-]+', values['branch']):
        raise ValueError('请检查分支名称。')
    return values


def backend_profile(body):
    """Validate the backend side: shared stack/rules plus one entry per repository."""
    if not isinstance(body, dict):
        raise ValueError('请检查后端配置。')
    values = {k: field(body, k, size) for k, size in BACKEND.items()}
    raw = body.get('repos', [])
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError('后端最多登记 12 个仓库。')
    repos, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError('请检查后端仓库配置。')
        repo = {k: field(item, k, size) for k, size in REPO.items()}
        # A row with nothing but a name is a placeholder the user has not filled in yet; keep it so it is not lost.
        if not any(repo.values()):
            continue
        verify_url(repo['gitlab'])
        if repo['local_path']:
            repo['local_path'] = str(local_project(repo['local_path'])[0])
            if repo['local_path'] in seen:
                raise ValueError(f'仓库 {repo["local_path"]} 重复登记。')
            seen.add(repo['local_path'])
        repos.append(repo)
    values['repos'] = repos
    return values


def sides(body):
    raw = body.get('sides', ['frontend'])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not raw or any(s not in SIDES for s in raw):
        raise ValueError('请至少选择一个涉及端（前端或后端）。')
    return [s for s in SIDES if s in raw]


def task_labels(body):
    """Validate the label set: ``dev`` and ``bug`` never together; ``optimize`` combines freely."""
    raw = body.get('labels', [])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or any(x not in LABEL_NAMES for x in raw):
        raise ValueError('请选择有效的任务标签。')
    chosen = [x for x in LABEL_NAMES if x in raw]
    if 'dev' in chosen and 'bug' in chosen:
        raise ValueError('「开发」和「修 Bug」不能同时选择：一个任务要么是新功能，要么是修复。')
    return chosen


def task_missing(item, task, work):
    """Required task fields that are still empty, as short labels.

    Opening a task should be: a label, a start and an end, a project. A 修 Bug task also needs the
    ZenTao Bug. Archived and finished tasks are complete by definition. The UI marks the task with a
    red dot wherever this list is not empty.
    """
    if item.get('archived') or task.get('status') in ('done', 'closed', 'cancel'):
        return []
    missing = []
    if not item.get('profile_id'):
        missing.append('所属项目')
    if not work.get('labels'):
        missing.append('任务标签')
    if not (work.get('start') or (task.get('start') or '')[:10]):
        missing.append('开始日期')
    if not (work.get('end') or (task.get('deadline') or '')[:10]):
        missing.append('结束日期')
    if 'bug' in (work.get('labels') or []) and not (work.get('bugfix') or {}).get('bug'):
        missing.append('禅道 Bug')
    return missing


def commit_step(repo, baseline, message):
    """Commit what changed since ``baseline`` (the HEAD recorded before the AI step ran).

    The AI works inside the repository but never touches Git; this program owns the commit so the
    message follows one format and the task record and the Git log stay in step. Only files that
    differ from ``baseline`` (plus new untracked files) are staged, so unrelated work that was
    already uncommitted before the step stays untouched. Returns the short hash, or ``''`` when
    there was nothing to commit.
    """
    import subprocess
    from ai_work_tasks.tasks.work_task_evidence import git
    root = Path(git(repo, 'rev-parse', '--show-toplevel').strip()).resolve()
    changed = git(root, '-c', 'core.quotePath=false', 'diff', '--name-only', '-z', baseline).split('\0')
    untracked = git(root, '-c', 'core.quotePath=false', 'ls-files', '--others', '--exclude-standard', '-z').split('\0')
    files = sorted({f for f in changed + untracked if f})
    if not files:
        return ''
    # Fall back to a neutral identity only when the repository has none, so the commit never fails
    # on "Please tell me who you are" — the user's own config always wins.
    def configured(key):
        try:
            return git(root, 'config', '--get', key).strip()
        except subprocess.SubprocessError:
            return ''
    identity = ['-c', 'user.name=' + (configured('user.name') or 'AI Work'),
                '-c', 'user.email=' + (configured('user.email') or 'ai@local')]
    git(root, 'add', '-A', '--', *files)
    git(root, *identity, 'commit', '-q', '-m', message)
    return git(root, 'rev-parse', '--short', 'HEAD').strip()


def steps(body):
    cases = body.get('cases', [])
    if not isinstance(cases, list) or len(cases) > 80:
        raise ValueError('每个任务最多支持 80 个验收项。')
    result = []
    for item in cases:
        if not isinstance(item, dict) or item.get('status') not in ('pending', 'pass', 'fail'):
            raise ValueError('请检查验收结果。')
        title = field(item, 'title', 1500)
        if not title:
            raise ValueError('请填写用例内容或移除空行。')
        result.append(dict(title=title, status=item['status'], actual=field(item, 'actual', 2000)))
    return result


def history(work, role, text):
    records = work.setdefault('history', [])
    records.insert(0, {'role': role, 'text': text, 'time': now().isoformat(timespec='seconds')})
    del records[150:]


def flag(value, default=True):
    """Checkbox-style boolean: missing means the default, explicit falsy strings mean off."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ('', '0', 'false', 'off', 'no')


BUG_RESOLUTION = {'fixed': '已解决', 'notrepro': '无法重现', 'duplicate': '重复 Bug', 'external': '外部原因'}


def task_note(bug, text, resolution='fixed', build='trunk', commits=()):
    """The record appended to the bound ZenTao task after a Bug is resolved (still active)."""
    lines = [f'【Bug #{bug} 修复记录】{BUG_RESOLUTION.get(resolution, resolution)}', text.strip()]
    if build and build != 'trunk':
        lines.append('解决版本：' + build)
    if commits:
        lines.append('提交：' + '、'.join(commits))
    return '\n'.join(line for line in lines if line)[:6000]


def usage_summary(data, today):
    """Work-hour totals for the status bar: today / this week / this month (written + drafts)."""
    day = date.fromisoformat(today)
    week_start = monday(day)
    month_start = day.replace(day=1)
    totals = {'today': 0.0, 'week': 0.0, 'month': 0.0}

    def add(stamp, hours):
        value = float(hours or 0)
        if not value or not stamp:
            return
        when = date.fromisoformat(str(stamp)[:10])
        if when == day:
            totals['today'] += value
        if week_start <= when <= week_start.fromordinal(week_start.toordinal() + 6):
            totals['week'] += value
        if when.year == day.year and when.month == day.month:
            totals['month'] += value

    for bucket in (data or {}).values():
        if not isinstance(bucket, dict):
            continue
        for log in (bucket.get('logs') or {}).values():
            add(log.get('date'), log.get('hours'))
        for day_key, draft in (bucket.get('days') or {}).items():
            for row in draft.get('rows', []):
                if row.get('status') in ('draft', 'sending') and (not row.get('finished_at') or str(row['finished_at'])[:10] == day_key):
                    add(day_key, float(row.get('hours', 0)) / 100)
    return {key: round(value, 1) for key, value in totals.items()}


def requirements_ready(item):
    return ((item.get('acceptance') or item.get('story_verify'))
            and (item.get('requirement') or item.get('description') or item.get('story_spec')))


class Workspace:
    def __init__(self, root, runs, app='tasks'):
        self.root = root
        self.path = root / 'workspace.json'
        self.store = TaskStore(root)
        self.runs = runs
        self.app = app if app in APP_ROLES else 'tasks'
        self.roles = tuple(r for r in ROLES if r in APP_ROLES[self.app])

    def read(self):
        return read_workspace(self.root)

    def role_locked(self, local=None):
        """True once a role has been chosen for this directory. The UI offers no switch afterwards."""
        local = local if local is not None else self.read()
        return bool(local.get('role'))

    def setup(self, local=None):
        """First-run progress: role first, then ZenTao and GitLab. Everything else stays locked.

        Reads the configuration file directly (no vault access, no network), so the gate can be
        evaluated on every request cheaply and even while a credential is being replaced.
        """
        local = local if local is not None else self.read()
        cfg = configuration(self.root)
        role = local.get('role') or ''
        ready = {}
        for service in ('zentao', 'gitlab'):
            known = bool(cfg.get(service + '_keyring')) or connections.external(cfg, service)
            ready[service] = bool(known and cfg.get(service + '_url') and cfg.get(service + '_account'))
        return dict(role=role, role_locked=bool(role), roles=list(self.roles),
                    zentao=ready['zentao'], gitlab=ready['gitlab'],
                    ready=bool(role and ready['zentao'] and ready['gitlab']))

    def records(self, local, data):
        records = {key: ('', task) for key, task in local['tasks'].items()}
        # ``data`` also carries 7.0 top-level buckets (``links`` / ``summaries`` / ``reports``) that
        # are not weeks: only buckets with a ``tasks`` mapping are scanned.
        for week, bucket in sorted(data.items()):
            if not isinstance(bucket, dict) or not isinstance(bucket.get('tasks'), dict):
                continue
            for key, task in bucket['tasks'].items():
                ident = 'zt-' + key
                if task.get('active', True):
                    records[ident] = week, task
                else:
                    records.pop(ident, None)
        return records

    def view(self, local, data, key, week, task):
        work = task.get('workspace', {})
        item = {k: '' for k in FIELDS}
        item.update(stage='dev', tool='codex', resources=[], routes=[], skills={}, cases=[], labels=[],
                    archived=False, history=[], attachments=[])
        item.update({k: v for k, v in task.items() if k != 'workspace'})
        item.update(work)
        # Bug-fix progress is shown as its own block; keep the raw records out of the form fields.
        item['bugfix'] = work.get('bugfix') or {'bug': '', 'step': BUG_STEPS[0], 'records': []}
        item['bug_steps'] = [{'id': s, 'name': BUG_STEP_NAMES[s], 'hint': BUG_STEP_HINTS[s],
                             'ai': s in BUG_AI_STEPS} for s in BUG_STEPS]
        item['bug_step_done'] = BUG_STEPS.index(item['bugfix'].get('step') or BUG_STEPS[0]) \
            if item['bugfix'].get('step') in BUG_STEPS else len(BUG_STEPS)
        # ``bug_step_done`` = number of steps already completed (the current step's index).
        item.update(self.summary(local, key, week, task))
        item.update(resolve(local, task))
        # Schedule: the ZenTao window (estStarted / deadline) unless the user set a local view.
        item['zentao_start'] = (task.get('start') or '')[:10]
        item['zentao_end'] = (task.get('deadline') or '')[:10]
        item['start'] = work.get('start') or item['zentao_start']
        item['end'] = work.get('end') or item['zentao_end']
        item['skills'] = {**local.get('defaults', {}).get('skills', {}), **item['skills']}
        if work.get('git_source') and work['git_source'] != self.git_source(item):
            item.pop('baseline', None)
            item.pop('inspection', None)
        files = self.store.attachments(data, task['id']) if week else item['attachments']
        item['attachments'] = [dict(file, path=str(self.store.materials.file(task['id'], file))) for file in files]
        item['revision'] = ai.digest(item)
        item['inherit_skills'] = local['role'] not in work.get('skills', {})
        return item

    @staticmethod
    def git_source(item):
        return [item['local_path'], item['branch'], item['release'], item.get('mapping')]

    @staticmethod
    def summary(local, key, week, task):
        work = task.get('workspace', {})
        config = resolve(local, task)
        item = dict(key=key, id=task['id'], week=week, task_week=week or work.get('task_week', ''),
                    name=task.get('name', ''), project_id=task.get('project_id', ''),
                    profile_id=config['profile_id'], story_id=config['story_id'], story=config['story'],
                    local_path=config.get('local_path', ''), repo_name=config.get('repo_name', ''),
                    # Which slice of the project the task works on: the side, the repository index and
                    # the repositories offered for that side (same chain as the task form), so the
                    # session page can open the conversation in the checkout the user actually picked.
                    side=config.get('side', ''), repo_index=config.get('repo_index', 0),
                    repos=[{k: r.get(k) for k in ('name', 'local_path', 'gitlab', 'url', 'branch')}
                           for r in config.get('repos', []) if isinstance(r, dict)],
                    project=config.get('project', task.get('project', '')), deadline=task.get('deadline', ''),
                    status=task.get('status', ''), closed_reason=task.get('closed_reason', ''),
                    stage=work.get('stage', 'dev'), labels=work.get('labels', []),
                    bug=(work.get('bugfix') or {}).get('bug', ''),
                    estimate=task.get('estimate') or 0, consumed=task.get('consumed') or 0,
                    remaining=task.get('remaining') or 0,
                    release=config['release'], archived=work.get('archived', False),
                    updated=work.get('updated', ''))
        item['missing'] = task_missing(item, task, work)
        return item

    def state(self, summary=False):
        local = self.read()
        role = local['role']
        data = self.store.read() if role or not summary else {}
        records = self.records(local, data) if role or not summary else {}
        tasks = [self.summary(local, key, *record) if summary else self.view(local, data, key, *record)
                 for key, record in records.items()]
        # Keep a single editable task while making earlier weeks discoverable in its project.
        if summary:
            by_key = {item['key']: item for item in tasks}
            for week, bucket in sorted(data.items()):
                if not isinstance(bucket, dict) or not isinstance(bucket.get('tasks'), dict):
                    continue
                for key, stored in bucket['tasks'].items():
                    item = by_key.get('zt-' + key)
                    if item and stored.get('active', True) and item['profile_id'] == resolve(local, stored)['profile_id']:
                        item.setdefault('weeks', []).append(week)
        tasks.sort(key=lambda t: (t.get('updated', '')[:10] or t['week'], t.get('updated', ''),
                                  t['id'].zfill(10)), reverse=True)
        library = None
        if role and not summary:
            try:
                library = skills.skills_state(self.root, role)
            except (ValueError, OSError) as error:
                library = dict(role=role, directory='', shared=True, skills=[], deleted=[], error=str(error))
        result = dict(today=now().date().isoformat(), week=monday(now().date()).isoformat(),
                      tasks=tasks, role=role, defaults=local.get('defaults', {}),
                      profiles=[dict(p, missing=profile_missing(p, local)) for p in local['profiles'].values()],
                      library=library, connections=connections.settings(self.root), directory=str(self.root),
                      runs=self.runs.state(summary), setup=self.setup(local), app=self.app,
                      accounts=accounts.state(self.root), agents_brief=agents.brief(self.root),
                      usage=usage_summary(data, now().date().isoformat()), sync=local.get('sync') or {})
        try:
            result['chats'] = chat.brief(self.root)
        except (ValueError, OSError):
            result['chats'] = dict(count=0, recent=[], running=0)
        return result

    def record(self, local, data, key):
        record = self.records(local, data).get(key)
        if not record:
            raise ValueError('任务已移出工作台，请刷新。')
        return record

    def chat_image(self, sid, name):
        from ai_work_tasks.integrations import workspace_chat as chat
        return chat.image_file(self.root, sid, name)

    def attachment(self, key, ident):
        data = self.store.read()
        week, task = self.record(self.read(), data, key)
        files = self.store.attachments(data, task['id']) if week else task.get('attachments', [])
        item = next((row for row in files if row['id'] == ident), None)
        if not item:
            raise ValueError('该附件已移除。')
        return self.store.materials.file(task['id'], item)

    def board_tasks(self):
        """Flatten task rows and per-day worklog hours for the personal dashboard."""
        local = self.read()
        data = self.store.read()
        rows = []
        for key, (week, task) in self.records(local, data).items():
            work = task.get('workspace', {})
            if work.get('archived'):
                continue
            config = resolve(local, task)
            rows.append({'key': key, 'name': task.get('name', '') or work.get('name', ''),
                         'stage': work.get('stage', 'dev'), 'week': week,
                         'status': task.get('status', ''), 'closed_reason': task.get('closed_reason', ''),
                         'updated': work.get('updated', '')[:10],
                         'estimate': task.get('estimate') or 0, 'consumed': task.get('consumed') or 0,
                         'remaining': task.get('remaining') or 0,
                         'project': config.get('project', task.get('project', '')),
                         'deadline': task.get('deadline', '')})
        hours = {}
        for start, bucket in data.items():
            if not isinstance(bucket, dict):
                continue
            for log in bucket.get('logs', {}).values():
                hours[log['date']] = round(hours.get(log['date'], 0) + log['hours'], 2)
            # Saved-but-unwritten drafts count as today's investment, same as the weekly stats page.
            for day, draft in bucket.get('days', {}).items():
                pending = sum(row.get('hours', 0) for row in draft['rows'] if row['status'] != 'written') / 100
                if pending:
                    hours[day] = round(hours.get(day, 0) + pending, 2)
        return {'rows': rows[:200], 'hours': hours}

    def admin_overview(self, product=None):
        """Company-wide workflow, following ZenTao's own hierarchy: product -> execution -> tasks.

        Without ``product`` this lists every ZenTao product with the executions under it and
        which of them this workbench has bound locally. With ``product`` it also reads every
        execution's tasks and lays them out as flow lanes (the six stages the task page uses),
        so the admin sees at a glance where each execution is stuck. Only the admin role calls
        this. Execution roles never see other people's flow details.
        """
        from ai_work_tasks.integrations.zentao_tasks import ZenTao, ZenTaoError
        local = self.read()
        today = now().date().isoformat()
        today_date = date.fromisoformat(today)
        api = ZenTao(self.root)
        bound = {}
        for ident, profile in local['profiles'].items():
            if profile.get('parent_id') and profile.get('zentao_id'):
                bound[str(profile['zentao_id'])] = ident
        products = []
        for row in api.products():
            ident = row['id']
            # One product whose browse page is unavailable (permissions, odd build) must not
            # take the whole tree down: show it with an empty execution list and the reason.
            try:
                executions = api.executions(ident)
                error = ''
            except ZenTaoError as failure:
                executions, error = [], str(failure)
            for execution in executions:
                execution['bound'] = bound.get(execution['id'], '')
            bound_here = [p for p in local['profiles'].values() if str(p.get('product_id', '')) == ident]
            products.append(dict(row, executions=executions, error=error,
                                 bound_profile=bound_here[0]['id'] if bound_here else '',
                                 open=sum(1 for e in executions if e['status'] not in ('closed', 'done', 'suspended')),
                                 overdue=sum(1 for e in executions if e['end'] and e['end'] < today
                                             and e['status'] not in ('closed', 'done'))))
        products.sort(key=lambda p: (-p['overdue'], -p['open'], p['name']))
        selected = next((p for p in products if p['id'] == str(product or '')), None)
        flow = []
        if selected:
            for execution in selected['executions']:
                rows = api.execution_tasks(execution['id'], project_style=execution.get('project_style'))
                lanes = {stage: [] for stage in STAGES}
                for row in rows:
                    lanes[admin_stage(row)].append(row)
                stuck = next((t for t in rows if admin_stuck(t, today, today_date)), None)
                flow.append(dict(execution, lanes=lanes, total=len(rows),
                                 done=len(lanes['done']),
                                 progress=round(len(lanes['done']) / len(rows) * 100) if rows else 0,
                                 hours=round(sum(float(t.get('consumed') or 0) for t in rows), 1),
                                 stuck=dict(name=stuck['name'], id=stuck['id'], stage=admin_stage(stuck),
                                            deadline=stuck.get('deadline', ''), owner=stuck.get('assignee', ''))
                                 if stuck else None))
        return {'products': products, 'today': today, 'product': selected,
                'flow': flow, 'connections': connections.settings(self.root)}

    def upload(self, body, stream, length, filename):
        with self.store.materials.stage(stream, length, filename) as staged:
            return self.action('attachment-add', body, staged=staged)

    def save_task(self, local, data, task, item, body, role):
        fields = profile(body)
        for key in ('requirement', 'acceptance', 'design', 'evidence', 'feedback', 'environment'):
            fields[key] = field(body, key, FIELDS[key])
        fields['cases'] = steps(body)
        fields['labels'] = task_labels(body) if 'labels' in body else task.get('workspace', {}).get('labels', [])
        ids = body.get('selected', [])
        fields['skills'] = dict(task.get('workspace', {}).get('skills', {}))
        if body.get('inherit_skills') or 'selected' not in body:
            fields['skills'].pop(role, None)
        else:
            fields['skills'][role] = [s['id'] for s in skills.selected_skills(self.root, role, ids)]
        fields['profile_id'] = field(body, 'profile_id', 64) if 'profile_id' in body else item['profile_id']
        fields['story_id'] = field(body, 'story_id', 64)
        # Scheduled window. ZenTao carries its own; a value stored here is the local view the user wants to see.
        for key in ('start', 'end'):
            value = field(body, key, 10) if key in body else task.get('workspace', {}).get(key, '')
            if value and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                raise ValueError('请检查开始或结束日期。')
            fields[key] = value
        if fields['start'] and fields['end'] and fields['start'] > fields['end']:
            raise ValueError('结束日期不能早于开始日期。')
        project = local['profiles'].get(fields['profile_id'], {})
        if fields['profile_id'] and not project:
            raise ValueError('项目已被移除，请重新选择。')
        if fields['story_id'] and not any(s['id'] == fields['story_id'] for s in project.get('stories', [])):
            raise ValueError('该需求不属于当前项目，请重新选择。')
        path = fields.pop('local_path')
        resources = parse_resources(body.get('resources', []))
        routes = field(body, 'routes', 3000)
        if item['week']:
            week = data[item['week']]
            repo = field(body, 'repo', 450)
            self.store.save_configuration(week, task['id'], {
                'expected': task_configuration(task), 'repo': repo, 'local_path': path,
                'code_version': fields['branch'] if repo else '', 'resources': resources, 'routes': routes,
            })
            if repo:
                fields.pop('branch')
        else:
            if path and path != task.get('local_path'):
                path = str(local_project(path)[0])
            name = field(body, 'name', FIELDS['name'])
            if not name:
                raise ValueError('请填写任务名称。')
            day = date.fromisoformat(body['task_week']) if body.get('task_week') else now().date()
            fields['task_week'] = monday(day).isoformat()
            task.update(name=name, project=project.get('project') or field(body, 'project', FIELDS['project']),
                        local_path=path, resources=resources, routes=parse_routes(routes))
        work = task.setdefault('workspace', {})
        if not item['week'] and not work:
            work['stage'] = role
            history(work, role, '创建本机任务')
        # Which side of the project this task touches; must be one the project actually configures.
        project_sides = sides_of(project, local)
        wanted = body.get('side', work.get('side'))
        fields['side'] = wanted if wanted in project_sides else project_sides[0]
        try:
            index = int(body.get('repo_index', work.get('repo_index', 0)))
        except (TypeError, ValueError):
            index = 0
        count = len(resolve(local, dict(task, workspace=dict(work, side=fields['side'])))['repos'])
        fields['repo_index'] = min(max(index, 0), max(count - 1, 0))
        work.update(fields)
        current = resolve(local, task)
        current['mapping'] = task.get('mapping')
        if self.git_source(current) != self.git_source(item):
            if item['week']:
                self.store.check_finish_source(week, task['id'])
            work.pop('baseline', None)
            work.pop('inspection', None)
        # Remember what the task inherited, so a later change on the project can be reported as
        # 「旧值 → 新值」 instead of silently moving the task onto the new value. A field the user
        # emptied on the form goes back to inheriting, so its 保留 mark is no longer meaningful.
        for key in list((work.get('kept') or {})):
            if not (work.get(key) or '').strip():
                work['kept'].pop(key, None)
        work['inherited'] = inherited_snapshot(current, work, task)

    def accept_project(self, local, task, item, body):
        """Resolve one「项目值 → 任务值」difference the way the user chose.

        ``accept`` drops the task's own value so it follows the project from now on; ``keep`` leaves
        the value and only marks the difference as seen. Either way the snapshot is refreshed.
        """
        field_name = field(body, 'field', 32)
        if field_name not in {k for k, _ in DRIFT_FIELDS}:
            raise ValueError('请选择要处理的配置项。')
        work = task.setdefault('workspace', {})
        row = next((d for d in item.get('drift', []) if d['field'] == field_name), None)
        if not row or row['followed']:
            raise ValueError('该项与项目配置已一致，无需处理。')
        if body.get('choice') == 'accept':
            # The checkout lives on the task itself; every other field is in ``workspace``.
            if field_name == 'local_path':
                task['local_path'] = ''
            else:
                work.pop(field_name, None)
            work.setdefault('kept', {}).pop(field_name, None)
        elif body.get('choice') == 'keep':
            # Remember which project value was declined; the row returns when the project moves again.
            work.setdefault('kept', {})[field_name] = row['project']
        else:
            raise ValueError('请选择接受项目配置或保留任务配置。')
        current = resolve(local, task)
        current['mapping'] = task.get('mapping')
        # Accepting a different checkout or branch invalidates the Git baseline, exactly like a save.
        if self.git_source(current) != self.git_source(item):
            if item['week']:
                self.store.check_finish_source(item['week'], task['id'])
            work.pop('baseline', None)
            work.pop('inspection', None)
        work['inherited'] = inherited_snapshot(current, work, task)

    def transition(self, work, item, role, body):
        note = field(body, 'note', 1500)
        target = body.get('target')
        current = item['stage']
        if target not in STAGES or current == target:
            raise ValueError('请选择下一步。')
        back = STAGES.index(target) < STAGES.index(current)
        if not back and STAGES.index(target) != STAGES.index(current) + 1:
            raise ValueError('请按顺序审核各阶段。')
        if back and not note:
            raise ValueError('请写明退回原因或待补充内容。')
        if not back:
            if role != ('qa' if current == 'release' else current):
                raise ValueError('请切换到当前阶段的角色后再审核。')
            if current in ('product', 'dev') and not requirements_ready(item):
                raise ValueError('请补齐需求说明和验收条件。')
            figma = any((urlsplit(link).hostname or '').lower() in ('figma.com', 'www.figma.com')
                        for link in item.get('upstream_links', []))
            if current == 'ui' and not (item['design'] or figma or any(r['label'] == 'Figma' for r in item['resources'])):
                raise ValueError('请补充 Figma 链接或设计说明。')
            if current == 'dev':
                if not item['evidence']:
                    raise ValueError('提测前请记录开发变更和自测结果。')
                if item['local_path'] or item.get('mapping'):
                    proof = self.inspect(item)
                    if proof['issue']:
                        raise ValueError('Git 检查发现问题，请查看变更检查并修正后提测。')
                    work['inspection'] = proof
            if current in ('qa', 'release'):
                if not item['cases'] or any(c['status'] != 'pass' or not c['actual'] for c in item['cases']):
                    raise ValueError('请逐条执行验收用例，填写实际结果并确认全部通过。')
                if current == 'release' and not note:
                    raise ValueError('请填写实际发布版本或发布记录。')
        else:
            work['feedback'] = note
            work['cases'] = [dict(c, status='pending') for c in item['cases']]
        work['stage'] = target
        text = f"{LABELS[current]} → {LABELS[target]}"
        history(work, role, text + (' · ' + note if note else ''))

    def resolve_folder(self, item):
        if not item['local_path'] and item.get('mapping'):
            item['local_path'] = str(repo_catalog(item['mapping']['repo'], root=self.root))

    def inspect(self, item):
        self.resolve_folder(item)
        return ai.inspect_git(item, item.get('baseline', ''))

    # ---- bug-fix tasks ------------------------------------------------------------
    @staticmethod
    def bugfix(work):
        """Bug-fix progress: which Bug, which step is next, and the record of every step."""
        return work.setdefault('bugfix', {'bug': '', 'step': BUG_STEPS[0], 'records': []})

    def bug_bind(self, work, task, body):
        """Read the ZenTao Bug the user pointed at and attach it to the task. Resets progress."""
        key = clean(body.get('bug', ''), 2000, 'Bug 链接过长。')
        key = bug_id(key, self.root) if key else ''
        if not key:
            raise ValueError('请填写禅道 Bug 编号或详情链接。')
        detail = connections.ZenTao(self.root).bug_details(key)
        progress = self.bugfix(work)
        # A different Bug starts the steps over. The same Bug keeps its progress, unless the progress
        # is inconsistent (no records yet already past the first step) — then start clean too.
        broken = not progress.get('records') and progress.get('step', BUG_STEPS[0]) != BUG_STEPS[0]
        if progress['bug'] != key or broken:
            progress.update(step=BUG_STEPS[0], records=[])
            progress.pop('baseline', None)
        progress.update(bug=key, detail=detail)
        # A still-unnamed task (or the placeholder) takes the Bug's title.
        if not task.get('name') or task['name'] in ('本机任务', '新建任务', ''):
            task['name'] = f"修复 Bug #{key}：{detail['title'][:80]}"
        history(work, 'dev', f'已关联禅道 Bug #{key}「{detail["title"][:60]}」')
        return detail

    def bug_step(self, work, item, role, body):
        """Run one step of the fix. ``triage`` / ``fix`` start the local AI (after recording the
        HEAD as this step's baseline); ``commit`` commits what changed since that baseline."""
        progress = self.bugfix(work)
        if not progress.get('bug'):
            raise ValueError('请先关联禅道 Bug。')
        target = body.get('step')
        if target not in BUG_STEPS:
            raise ValueError('请选择有效的修复步骤。')
        if progress['step'] not in BUG_STEPS:
            raise ValueError('这个 Bug 的修复步骤已全部完成，无需再执行。')
        current = BUG_STEPS.index(progress['step'])
        if BUG_STEPS.index(target) != current:
            raise ValueError(f'请先完成「{BUG_STEP_NAMES[progress["step"]]}」。')
        if role != 'dev':
            raise ValueError('修 Bug 在研发阶段进行，请切换到研发角色。')
        if target not in BUG_AI_STEPS:
            message = self.bug_commit(item, progress, role)
            history(work, role, message)
            return message
        if not item['local_path']:
            raise ValueError('请先选择本地代码目录。')
        # Remember where this step started so the commit only picks up what the AI changed.
        check = self.inspect(item)
        progress['baseline'] = check['head']
        text = ai.bug_prompt(self.root, item, progress, target)
        # The external agent must be installed, explicitly enabled by the user, and signed in.
        ready = agents.require_ready(self.root, 'codex' if item['tool'] in ('cli', 'codex') else 'cursor')
        if item['tool'] == 'cli':
            self.runs.start(item, 'dev', text, kind='bug:' + target)
            message = f'已启动本机 {ready["name"]} CLI 执行「{BUG_STEP_NAMES[target]}」。'
        else:
            message = ai.launch_desktop(self.root, item, 'dev', text)
            message = message.replace('此次任务说明', f'「{BUG_STEP_NAMES[target]}」说明')
        history(work, role, message)
        return message

    def bug_accept(self, work, item, body):
        """Store the AI's report for the current step (after the user reviewed it) and move on."""
        progress = self.bugfix(work)
        step = progress['step']
        if step not in BUG_AI_STEPS:
            raise ValueError(f'「{BUG_STEP_NAMES[step]}」不需要采纳 AI 结果。')
        result = clean(body.get('result', ''), 20000, '结果过长，请精简后再采纳。')
        if not result.strip():
            raise ValueError('AI 没有返回可采纳的结果。')
        progress['records'].append({'step': step, 'time': now().isoformat(timespec='seconds'),
                                    'summary': result[:20000]})
        # Triage findings become the task's own evidence so the fix prompt and the ZenTao record can use them.
        if step == 'triage':
            work['evidence'] = (work.get('evidence', '') + '\n\n' if work.get('evidence') else '') + result[:10000]
        progress['step'] = BUG_STEPS[BUG_STEPS.index(step) + 1]
        history(work, 'dev', f'已采纳「{BUG_STEP_NAMES[step]}」结果。')
        return f'已采纳「{BUG_STEP_NAMES[step]}」结果，下一步：{BUG_STEP_NAMES[progress["step"]]}。'

    def bug_commit(self, item, progress, role):
        """Commit the fix produced by the ``fix`` step and advance to ``resolve``."""
        baseline = progress.get('baseline') or item.get('baseline', '')
        if not baseline:
            raise ValueError('还没有记录修复前的代码位置，请先执行「修复代码」。')
        title = progress['detail']['title'][:72]
        message = commit_step(item['local_path'], baseline, f'fix(bug #{progress["bug"]}): {title}')
        if not message:
            raise ValueError('自修复步骤开始以来没有代码改动，无需提交。')
        record = {'step': 'commit', 'time': now().isoformat(timespec='seconds'), 'commit': message,
                  'summary': f'fix(bug #{progress["bug"]}): {title}'}
        progress['records'].append(record)
        progress['step'] = 'resolve'
        return f'已提交改动 {message}，提交信息：fix(bug #{progress["bug"]}): {title}'

    def bug_resolve(self, work, progress, body, task=None):
        """Write the handling record back to the ZenTao Bug, mark it resolved, and optionally
        append the same record as a note on the bound ZenTao task."""
        commits = [r['commit'] for r in progress['records'] if r.get('commit')]
        comment = clean(body.get('comment', ''), 6000, '处理记录过长。')
        if not comment and not commits:
            raise ValueError('请填写处理记录（根因、改动、验证）后再回写禅道。')
        text = comment or '已修复并提交。'
        if commits:
            text += '\n\n提交：' + '、'.join(commits)
        resolution = body.get('resolution') or 'fixed'
        build = clean(body.get('resolvedBuild', ''), 100, '解决版本过长。') or 'trunk'
        row = {'resolution': resolution, 'resolvedBuild': build,
               'assignedTo': clean(body.get('assignedTo', ''), 64, '指派人过长。'),
               'comment': text}
        log_task = flag(body.get('log_task'), True)
        task_id = str((task or {}).get('id') or '')
        warning = ''
        try:
            api = connections.ZenTao(self.root)
            api.bug_resolve(progress['bug'], row)
            if log_task:
                if re.fullmatch(r'[1-9]\d{0,9}', task_id):
                    try:
                        api.task_comment(task_id, task_note(progress['bug'], comment or text,
                                                            resolution, build, commits))
                    except ZenTaoError as error:
                        warning = f' Bug 已解决，但任务 #{task_id} 备注未写入：{error}'
                else:
                    warning = ' 当前任务不是禅道任务，未写入任务备注。'
        except BugRejected as error:
            raise ValueError(str(error)) from error
        except ZenTaoError as error:
            raise ValueError(str(error)) from error
        record = {'step': 'resolve', 'time': now().isoformat(timespec='seconds'), 'comment': text}
        progress['records'].append(record)
        progress['step'] = 'done'
        wrote = log_task and re.fullmatch(r'[1-9]\d{0,9}', task_id) and not warning
        history(work, 'dev', f'已回写禅道 Bug #{progress["bug"]} 并标记为已解决。'
                + (f' 已把处理记录写入禅道任务 #{task_id} 备注。' if wrote else ''))
        message = f'已回写禅道 Bug #{progress["bug"]}。' + (
            f' 已把处理记录写入禅道任务 #{task_id} 备注。' if wrote else '')
        return message + (warning if warning else '')

    def run(self, name, work, item, role, body):
        if role == 'dev':
            self.resolve_folder(item)
        text = ai.prompt(self.root, item, role)
        seal = ai.digest([text, role, item['revision']])
        if name == 'preview':
            return {'prompt': text, 'seal': seal}
        if body.get('seal') != seal:
            raise FileExistsError('任务或规范已更新，请重新预览。')
        if item['tool'] == 'copy':
            raise ValueError('请选择实际运行工具。')
        if role == 'dev':
            if item['stage'] != 'dev':
                raise ValueError('任务当前不在研发阶段，请先完成交接或退回研发。')
            if not requirements_ready(item):
                raise ValueError('启动开发前请补齐需求说明和验收条件。')
            if not item['local_path']:
                raise ValueError('请先在个人配置、项目或任务中选择本地代码目录，或复制任务说明。')
            check = self.inspect(item)
            work.setdefault('baseline', check['head'])
        ready = agents.require_ready(self.root, 'codex' if item['tool'] in ('cli', 'codex') else 'cursor')
        if item['tool'] == 'cli':
            self.runs.start(item, role, text)
            message = f'已启动本机 {ready["name"]} CLI。'
        else:
            message = ai.launch_desktop(self.root, item, role, text)
        history(work, role, message)
        return {'message': message}

    def check_pending_sources(self, before, after):
        for week in self.store.read().values():
            for draft in (week.get('days') or {}).values():
                for row in draft['rows']:
                    if row.get('mode') != 'finish' or row['status'] not in ('draft', 'sending'):
                        continue
                    task = week['tasks'][row['task_id']]
                    old, new = resolve(before, task), resolve(after, task)
                    if (old['local_path'], old['branch']) != (new['local_path'], new['branch']):
                        self.store.check_finish_source(week, task['id'])

    def purge_task(self, local, data, key, week, task):
        """Hard delete a task from this machine. Nothing is kept for recovery.

        Local tasks live in ``local['tasks']``. ZenTao tasks have a copy in every weekly bucket,
        plus hour logs and draft rows keyed by the ZenTao id; all of them are removed. Attachments
        and the generated reference file are erased outright instead of going to the cleanup backup.
        The upstream ZenTao task is never touched; only its id is remembered so a later sync does
        not silently bring the deleted task back.
        """
        ident = task['id']
        if week:
            for bucket in data.values():
                bucket['tasks'].pop(ident, None)
                bucket['logs'] = {i: log for i, log in bucket['logs'].items() if log['task_id'] != ident}
                for draft in bucket['days'].values():
                    if any(row.get('task_id') == ident for row in draft['rows']):
                        draft['rows'] = [row for row in draft['rows'] if row.get('task_id') != ident]
                        # Approval was bound to the previous content; make the draft confirm again.
                        draft['version'] = ''
            self.store.write(data)
            dismissed = local.setdefault('dismissed', [])
            if ident not in dismissed:
                dismissed.append(ident)
                atomic(self.path, json_text(local))
        else:
            local['tasks'].pop(key, None)
            local.pop('removed_tasks', None)
            atomic(self.path, json_text(local))
        self.runs.forget(key)
        directory = self.store.materials.task_directory(ident)
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)

    def profile_action(self, local, name, body):
        profiles = local['profiles']
        ident = field(body, 'id', 64)
        old = profiles.get(ident, {})
        if name == 'defaults-save':
            previous = local.get('defaults', {})
            if body.get('revision') != previous.get('revision'):
                raise FileExistsError('个人配置已更新，请刷新后重试。')
            values = profile(body)
            values['tool'] = values['tool'] or 'codex'
            values['skills'] = dict(previous.get('skills', {}))
            if 'selected' in body:
                role = local['role']
                values['skills'][role] = [s['id'] for s in skills.selected_skills(self.root, role, body['selected'])]
            if values['local_path']:
                values['local_path'] = str(local_project(values['local_path'])[0])
            # Stacks, branches, repositories and conventions belong to projects (and through them to
            # ZenTao / GitLab), not to the person: the personal page no longer asks for them, so an
            # older backend block is dropped here instead of silently overriding every project.
            local['defaults'] = dict(values, revision=serial())
            return {}
        if ident and (not old or old['revision'] != body.get('revision')):
            raise FileExistsError('项目已在其他窗口修改，请刷新。')
        if name == 'profile-save':
            values = profile(body)
            project = field(body, 'project', 200)
            if not project:
                raise ValueError('请填写项目名称。')
            zt = field(body, 'zentao_id', 200)
            # Accept pasted ZenTao links such as .../project-task-831-unclosed.html or .../execution-task-831.html.
            link = re.search(r'(?:project|execution)(?:-task)?-(\d+)', zt)
            if link:
                zt = link.group(1)
            if zt and not zt.isdigit():
                raise ValueError('请填写禅道节点编号，或直接粘贴禅道项目链接。')
            # Hierarchy mirrors ZenTao: a product (main project, e.g. Gridview / SACP / Fabricview) owns
            # executions (sub projects, e.g. "SACP 智算一体化 2.3"). Executions carry the ZenTao binding;
            # the product carries the ZenTao product binding and the shared configuration.
            product_id = field(body, 'product_id', 200)
            product_link = re.search(r'product-(?:browse|view)-(\d+)', product_id)
            if product_link:
                product_id = product_link.group(1)
            if product_id and not product_id.isdigit():
                raise ValueError('请填写禅道产品编号，或直接粘贴禅道产品链接。')
            parent = field(body, 'parent_id', 64)
            if parent:
                parent_profile = profiles.get(parent)
                if not parent_profile:
                    raise ValueError('所属产品不存在。')
                if parent_profile.get('parent_id'):
                    raise ValueError('节点下不能再建节点，请选择产品。')
                if parent == ident:
                    raise ValueError('产品不能作为自己的节点。')
                # An execution is never bound to a product itself; it inherits the product's binding.
                product_id = ''
            elif 'product_id' not in body:
                product_id = old.get('product_id', '')
            for key, p in profiles.items():
                if key == ident:
                    continue
                if zt and p.get('zentao_id') == zt:
                    raise ValueError('该禅道节点已绑定其他项目。')
                if product_id and not parent and p.get('product_id') == product_id and not p.get('parent_id'):
                    raise ValueError('该禅道产品已绑定其他产品。')
                if (p['project'] == project and p['release'] == values['release']
                        and p.get('zentao_id', '') == zt and p.get('parent_id', '') == parent):
                    raise ValueError('已有同名同版本的项目。')
            start, end = (field(body, k, 10) for k in ('start', 'end'))
            if any(v and date.fromisoformat(v).isoformat() != v for v in [start, end]) or (start and end and start > end):
                raise ValueError('请检查项目起止日期。')
            if values['local_path']:
                values['local_path'] = str(local_project(values['local_path'])[0])
            # Branches belong to sub projects and tasks: a main project only registers repositories.
            # Sub projects keep a branch per side (frontend flat, backend per repository) and inherit everything else.
            if not parent:
                values['branch'] = ''
            if 'sides' in body:
                chosen = sides(body)
            elif parent:
                # Sub projects do not decide sides: they follow their main project (``sides_of`` resolves it).
                chosen = old.get('sides') or sides_of(profiles[parent], local)
            else:
                chosen = sides_of(old, local)
            # Fields of a side that is no longer selected are dropped, not hidden, so nothing stale leaks.
            # Only the main-project dialog decides sides; sub projects keep their own flat fields.
            if 'sides' in body and 'frontend' not in chosen:
                values.update({k: '' for k in ('local_path', 'branch', 'gitlab')})
            # Sub projects post no ``backend`` block: keep whatever they already had.
            if parent and 'backend' in body:
                # A sub project keeps one entry per main-project repository (branch only) and may append
                # repositories of its own (name / local_path / gitlab / branch) for services only it ships.
                backend = {'repos': []}
                for r in body['backend'].get('repos', []):
                    if not isinstance(r, dict):
                        continue
                    repo = {k: field(r, k, size) for k, size in REPO.items()}
                    repo['branch'] = field(r, 'branch', 180)
                    if repo['branch'] and not re.fullmatch(r'[\w./-]+', repo['branch']):
                        raise ValueError('请检查后端仓库分支名称。')
                    if repo['local_path']:
                        repo['local_path'] = str(local_project(repo['local_path'])[0])
                    if repo['gitlab']:
                        verify_url(repo['gitlab'])
                    backend['repos'].append(repo)
                # Entries that only carry a name are placeholders for inherited rows; drop the name so
                # the row reads as "branch only" and the repository itself still comes from the parent.
                for repo in backend['repos']:
                    if repo['name'] and not (repo.get('local_path') or repo.get('gitlab')):
                        repo.pop('name', None)
            else:
                backend = backend_profile(body['backend']) if 'backend' in body else (old.get('backend') or {})
            if 'sides' in body and 'backend' not in chosen:
                backend = {}
            # Repository blocks are the new source of truth. A project that posts a non-empty list
            # stores it and keeps the flat frontend fields in step. An empty list together with a flat
            # checkout means an older client posted the flat form (the profile always carries the key),
            # so the checkout is folded into a block instead of being discarded.
            repositories = old.get('repositories') or []
            posted = body.get('repositories')
            if isinstance(posted, list) and (posted or not (values['local_path'] or values['gitlab'])):
                repositories = normalize_repositories(posted, chosen, local_project)
                front = next((r for r in repositories if r['side'] == 'frontend'), {})
                values.update(local_path=front.get('local_path', ''), gitlab=front.get('url', ''),
                              rules=front.get('note', ''))
            elif values['local_path'] or values['gitlab']:
                front = next((r for r in repositories if r['side'] == 'frontend'), None)
                if front is None:
                    repositories = list(repositories) + [{'id': 'fe-' + (ident or serial()), 'side': 'frontend',
                                                          'name': project, 'path': '', 'url': values['gitlab'],
                                                          'local_path': values['local_path'], 'branch': '',
                                                          'note': values['rules']}]
                else:
                    front.update(local_path=values['local_path'] or front.get('local_path', ''),
                                 url=values['gitlab'] or front.get('url', ''),
                                 note=values['rules'] if values['rules'] else front.get('note', ''))
            ident = ident or serial()
            profiles[ident] = dict(values, id=ident, project=project, zentao_id=zt, parent_id=parent,
                                   product_id=product_id, execution_id=zt if parent else '',
                                   start=start, end=end, stories=old.get('stories', []), revision=serial(),
                                   status=old.get('status', ''), sides=chosen, backend=backend,
                                   repositories=repositories)
            # A profile the ZenTao sync created becomes user-managed once edited here; only the
            # remote names / links are kept so the card can still show which ZenTao entity it mirrors.
            for key in ('zentao_name', 'zentao_url', 'zentao_kind'):
                if old.get(key):
                    profiles[ident][key] = old[key]
        elif not old:
            raise ValueError('项目不存在。')
        elif name == 'profile-delete':
            if any(p.get('parent_id') == ident for p in profiles.values()):
                raise ValueError('该主项目下还有子项目，请先移除或移出子项目。')
            if any(resolve(local, t)['profile_id'] == ident for _, t in self.records(local, self.store.read()).values()):
                raise ValueError('项目仍有关联任务，请先调整所属项目。')
            local.setdefault('removed_profiles', []).append(profiles.pop(ident))
        elif name in ('profile-finish', 'profile-archive', 'profile-reopen'):
            # Sub projects finish (all bound tasks must be done or unbound); main projects archive.
            parent = old.get('parent_id')
            if name == 'profile-finish' and not parent:
                raise ValueError('主项目请使用归档，子项目才需要完结。')
            if name == 'profile-archive' and parent:
                raise ValueError('子项目请使用完结，归档只用于主项目。')
            if name != 'profile-reopen':
                open_rows = [t for _, t in self.records(local, self.store.read()).values()
                             if resolve(local, t)['profile_id'] == ident and t['workspace'].get('stage') != 'done']
                if name == 'profile-archive':
                    open_rows = [t for _, t in self.records(local, self.store.read()).values()
                                 if resolve(local, t)['profile_id'] in ({ident} | {k for k, p in profiles.items() if p.get('parent_id') == ident})
                                 and t['workspace'].get('stage') != 'done']
                if open_rows:
                    raise ValueError(
                        '请先完结相关绑定任务，或解除任务与该项目的关联后再关闭：'
                        + '、'.join(t.get('name', '')[:30] for t in open_rows[:5])
                        + ('…' if len(open_rows) > 5 else ''))
            profiles[ident] = dict(old, status='' if name == 'profile-reopen' else ('done' if name == 'profile-finish' else 'archived'),
                                   revision=serial())
            return {'id': ident, 'status': profiles[ident]['status']}
        else:
            stories = list(old.get('stories', []))
            sid = field(body, 'story_id', 64)
            current = next((s for s in stories if s['id'] == sid), None)
            if sid and not current:
                raise ValueError('需求不存在。')
            if name == 'story-save':
                title = field(body, 'title', 300)
                if not title or any(s['title'] == title and s['id'] != sid for s in stories):
                    raise ValueError('请填写项目内唯一的需求名称。')
                record = dict(id=sid or serial(), title=title, **{k: field(body, k, n) for k, n in STORY.items()})
                if current:
                    stories[stories.index(current)] = record
                else:
                    stories.append(record)
            elif name == 'story-delete' and current:
                if any(t.get('workspace', {}).get('story_id') == sid for _, t in self.records(local, self.store.read()).values()):
                    raise ValueError('需求仍有关联任务，请先调整任务关联。')
                local.setdefault('removed_stories', []).append(dict(current, profile_id=ident))
                stories.remove(current)
            else:
                raise ValueError('请选择需求。')
            profiles[ident] = dict(old, stories=stories, revision=serial())
        return {'id': ident}

    def bug_bound(self, local, data):
        """Which task each Bug is bound to: local tasks first, then this week's ZenTao tasks."""
        bound = {}
        for week, bucket in sorted(data.items()):
            if not isinstance(bucket, dict) or not isinstance(bucket.get('tasks'), dict):
                continue
            for key, task in bucket['tasks'].items():
                bug = str((task.get('workspace', {}).get('bugfix') or {}).get('bug') or '')
                if bug and task.get('active', True):
                    bound[bug] = {'key': 'zt-' + key, 'task_id': key, 'name': task.get('name', ''),
                                  'week': week, 'step': (task.get('workspace', {}).get('bugfix') or {}).get('step', '')}
        for key, task in local['tasks'].items():
            bug = str((task.get('workspace', {}).get('bugfix') or {}).get('bug') or '')
            if bug:
                bound[bug] = {'key': key, 'task_id': '', 'name': task.get('name', ''), 'week': '',
                              'step': (task.get('workspace', {}).get('bugfix') or {}).get('step', '')}
        return bound

    # ---- ZenTao ownership: Bug → product / sub project and Bug → task ----------------------

    @staticmethod
    def profile_index(local):
        """Remote ID → profile, split by main project (product) and node (execution / project)."""
        nodes = {str(p.get('zentao_id') or ''): p for p in local['profiles'].values()
                 if p.get('parent_id') and p.get('zentao_id')}
        products = {str(p.get('product_id') or ''): p for p in local['profiles'].values()
                    if not p.get('parent_id') and p.get('product_id')}
        return nodes, products

    @classmethod
    def bug_owner(cls, row, nodes, products):
        """The product / node a Bug belongs to by **remote ID only** (execution → project → product).
        ``None`` when nothing local matches: an unresolved Bug is reported, never guessed."""
        ident = str(row.get('execution_id') or '')
        node = nodes.get(ident) if ident else None
        if node is None:
            ident = str(row.get('project_id') or '')
            node = nodes.get(ident) if ident else None
        if node is not None:
            return {'profile_id': node['id'], 'product_id': node.get('parent_id') or '', 'by': 'execution' if row.get('execution_id') else 'project'}
        ident = str(row.get('product_id') or '')
        product = products.get(ident) if ident else None
        if product is not None:
            return {'profile_id': product['id'], 'product_id': product['id'], 'by': 'product'}
        return None

    def bug_auto_task(self, bug_id_value, local, data, linked_from_tasks):
        """Task a Bug can be *automatically* bound to. Only two unambiguous sources count:
        1. a task whose ZenTao ``linkedBug`` names this Bug (passed in ``linked_from_tasks``);
        2. nothing else — a same-name / same-module task is never assumed.
        Returns ``{'key', 'task_id', 'name', 'week', 'step', 'auto': True}`` or ``{}``."""
        for key in linked_from_tasks.get(bug_id_value, []):
            record = self.records(local, data).get(key)
            if not record:
                continue
            week, task = record
            work = task.get('workspace') or {}
            if work.get('archived') or task.get('archived'):
                continue
            progress = work.get('bugfix') or {}
            if progress.get('bug') and progress['bug'] != bug_id_value:
                continue  # already fixing another Bug
            if self._task_closed(task, work):
                continue
            return {'key': key, 'task_id': '' if not key.startswith('zt-') else key[3:], 'name': task.get('name', ''),
                    'week': week, 'step': progress.get('step', ''), 'auto': True}
        return {}

    def linked_bug_index(self, local, data):
        """Bug ID → [task key] for every task whose ZenTao detail lists that Bug as linked."""
        index = {}
        for key, (week, task) in self.records(local, data).items():
            for ident in (task.get('linked_bugs') or []):
                index.setdefault(str(ident), []).append(key)
        return index

    def annotate_bugs(self, rows, local, data):
        """Attach ``bound`` (manual or auto) and ``owner`` (product / node) to each Bug row."""
        bound = self.bug_bound(local, data)
        linked = self.linked_bug_index(local, data)
        nodes, products = self.profile_index(local)
        for row in rows:
            key = str(row.get('id') or '')
            manual = bound.get(key)
            if manual:
                row['bound'] = dict(manual, auto=False)
            else:
                row['bound'] = self.bug_auto_task(key, local, data, linked)
            owner = self.bug_owner(row, nodes, products)
            row['owner'] = owner or {}
        return rows

    # A Bug can only be bound to a task that is still open. Finished / paused / closed / cancelled
    # tasks stay in the list (so the user sees they exist) but are marked unselectable; ``pause``
    # counts as not selectable (user rule). ZenTao tasks carry ``status``; a local task is finished
    # when its stage is ``done`` (the local lifecycle has no status field).
    CLOSED_TASK_STATUS = ('done', 'pause', 'closed', 'cancel')

    @classmethod
    def _task_closed(cls, task, work=None):
        return task.get('status') in cls.CLOSED_TASK_STATUS or (work or task.get('workspace') or {}).get('stage') == 'done'

    def bug_candidates(self, local, data, api, *, reuse=False):
        """Tasks a Bug can be bound to: local 修 Bug tasks plus unfinished tasks assigned in ZenTao.
        Every row carries ``selectable``; done / paused / closed / cancelled tasks are shown but
        must never be picked."""
        found, seen = [], set()
        for ident, (week, task) in self.records(local, data).items():
            work = task.get('workspace') or {}
            if work.get('archived') or 'bug' not in (work.get('labels') or []):
                continue
            status = task.get('status', '') or ('done' if work.get('stage') == 'done' else '')
            found.append({'key': ident, 'name': task.get('name', ''),
                          'source': 'zentao' if ident.startswith('zt-') else 'local',
                          'status': status, 'project': task.get('project', ''),
                          'deadline': task.get('deadline', ''),
                          'selectable': not self._task_closed(task, work),
                          'bug': (work.get('bugfix') or {}).get('bug', '')})
            seen.add(ident)
        try:
            remote = api.assigned(reuse=reuse)
        except ZenTaoError:
            remote = []
        for row in remote:
            ident = 'zt-' + row['id']
            if ident in seen:
                continue
            status = row.get('status', '')
            found.append({'key': ident, 'name': row.get('name', ''), 'source': 'zentao', 'remote': True,
                          'status': status, 'project': row.get('project', ''),
                          'deadline': row.get('deadline', ''),
                          'selectable': status not in self.CLOSED_TASK_STATUS, 'bug': ''})
        return found

    # ---- Unified ZenTao synchronisation --------------------------------------------------------

    def merge_project_work(self, role, result):
        """Mirror ``assigned_work`` output into the local tree (products / nodes) and bind every task
        copy that has no ``profile_id`` yet. Runs under the store lock; ``result`` comes from a remote
        read done *before* the lock. Returns what was created / linked / skipped."""
        from ai_work_tasks.domain.work_index import merge_work_into_profiles
        with self.store.lock():
            local = self.read()
            if local['role'] != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            before_profiles = {**local, 'profiles': dict(local['profiles'])}
            data = self.store.read()
            created_products, created_nodes, skipped = merge_work_into_profiles(
                local['profiles'], result['groups'], serial)
            nodes, products = self.profile_index(local)
            linked = set()
            # Every copy of a task (local drafts and each weekly record) sees the same binding.
            copies = [t for t in local['tasks'].values()]
            for week, bucket in data.items():
                if isinstance(bucket, dict) and isinstance(bucket.get('tasks'), dict):
                    copies.extend(bucket['tasks'].values())
            for task in copies:
                work = task.setdefault('workspace', {})
                if work.get('profile_id') or task.get('archived'):
                    continue
                node = nodes.get(str(task.get('execution_id') or '')) or nodes.get(str(task.get('project_id') or ''))
                profile = node or products.get(str(task.get('product_id') or ''))
                if profile:
                    work['profile_id'] = profile['id']
                    linked.add(str(task.get('id') or ''))
            # An auto-created project carries no checkout or branch, so a pending「全部完成」
            # draft's source is normally unchanged; the same guard as every other profile edit
            # applies and runs before the weekly data is persisted.
            self.check_pending_sources(before_profiles, local)
            if linked:
                self.store.write(data)
            atomic(self.path, json_text(local))
        return {'created_products': created_products, 'created_nodes': created_nodes,
                'linked': sorted(linked), 'skipped': skipped}

    def node_bind(self, body):
        """Mirror one remote product + execution into the local tree for the new-task wizard.

        The wizard offers every product / execution the account may see in ZenTao, bound or not.
        When the user picks an unbound one, this creates (or reuses, by remote ID) the product and
        node so the task has a project to inherit from. Auto-created profiles carry no repositories:
        the task starts without a checkout and the folder is filled in later. Read-only upstream.
        """
        from ai_work_tasks.domain.work_index import merge_work_into_profiles
        role = self.read()['role']
        if not role or body.get('role') != role:
            raise FileExistsError('当前角色发生变化，请刷新工作台。')
        product_id = str(body.get('product') or '').strip()
        node_id = str(body.get('id') or '').strip()
        if not (product_id.isdigit() and node_id.isdigit()):
            raise ValueError('请先选择禅道产品与项目 / 执行。')
        product_name = field(body, 'product_name', 200) or f'产品 #{product_id}'
        node_name = field(body, 'name', 200) or f'项目 #{node_id}'
        with self.store.lock():
            local = self.read()
            group = {'id': product_id, 'name': product_name, 'url': '', 'projects': [
                {'id': node_id, 'execution_id': node_id, 'name': node_name, 'url': '', 'item_keys': []}]}
            created_products, created_nodes, _ = merge_work_into_profiles(local['profiles'], [group], serial)
            nodes, products = self.profile_index(local)
            node = nodes.get(node_id) or products.get(product_id)
            atomic(self.path, json_text(local))
        return {'profile_id': node['id'] if node else '', 'created': bool(created_products or created_nodes),
                'created_products': created_products, 'created_nodes': created_nodes}

    # ---- 8.0 需求管理（产品经理） ---------------------------------------------------------
    # 需求保存在数据目录的「需求.json」（与禅道任务分开），阶段规则在 domain.requirements（纯函数）。
    # 本地保存不写禅道；真实写回禅道需求走 story-confirm（人工确认后调用 ZenTao）。
    @property
    def requirements_path(self):
        return self.root / '需求.json'

    def requirements_read(self):
        try:
            return json.loads(self.requirements_path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'requirements': [], 'tasks': [], 'cases': [], 'bugs': []}

    def requirement_action(self, name, body):
        from ai_work_tasks.domain import requirements as rules
        local = self.read()
        role = local['role']
        if not role or body.get('role') != role:
            raise FileExistsError('当前角色发生变化，请刷新工作台。')
        if role == 'admin':
            raise FileExistsError('需求管理仅对产品 / UI / 研发 / 测试角色开放。')
        if name == 'requirements-list':
            data = self.requirements_read()
            rows = data['requirements']
            if body.get('archived') is not True:
                rows = [r for r in rows if not r.get('archived')]
            if body.get('stage'):
                rows = [r for r in rows if r['stage'] == body['stage']]
            if body.get('bucket'):
                today = date.today().isoformat()
                rows = [r for r in rows if rules.bucket_of(r, today) == body['bucket']]
            return {'requirements': rows, 'tasks': data['tasks'], 'cases': data['cases'], 'bugs': data['bugs'],
                    'today': date.today().isoformat()}
        if name == 'requirements-get':
            data = self.requirements_read()
            ident = field(body, 'id', 60)
            req = next((r for r in data['requirements'] if r['id'] == ident), None)
            if not req:
                raise FileNotFoundError('需求不存在。')
            return {'requirement': req, 'tasks': [t for t in data['tasks'] if t.get('req_id') == ident],
                    'cases': [c for c in data['cases'] if c.get('req_id') == ident],
                    'bugs': [b for b in data['bugs'] if b.get('req_id') == ident]}
        ident = field(body, 'id', 60)
        with disk_lock(self.root, 'requirements.lock'):
            data = self.requirements_read()
            rows = data['requirements']
            if name == 'requirements-save':
                doc = body.get('doc') or {}
                document = {k: clean(doc.get(k, ''), 20000, f'请检查 {k}，最多 20000 字。') for k in rules.DOC_SECTIONS}
                basics = {k: field(body, k, size) for k, size in (('title', 200), ('owner', 100), ('source', 100), ('due', 10),
                                                                   ('product_id', 60), ('project_id', 60))}
                priority = body.get('priority', 3)
                if priority not in (1, 2, 3, 4):
                    raise ValueError('优先级需要是 1–4。')
                needs_ui = body.get('needs_ui') is not False
                existing = next((r for r in rows if r['id'] == ident), None)
                if existing:
                    merged = dict(existing, **basics, needs_ui=needs_ui, priority=priority)
                    updated = rules.edit_after_handoff(merged, document, by=basics['owner'] or existing.get('owner', ''),
                                                       time=now().isoformat(timespec='seconds'))
                else:
                    stamp = now().isoformat(timespec='seconds')
                    updated = dict(id=ident or 'r' + uuid.uuid4().hex[:8], code=rules.next_code(rows), **basics,
                                   priority=priority, needs_ui=needs_ui, doc=document, stage='draft', version=1,
                                   created_at=stamp, updated_at=stamp, revisions=[],
                                   logs=[{'time': stamp, 'role': 'product', 'actor': basics['owner'], 'from': 'draft', 'to': 'draft',
                                          'note': '创建需求草稿', 'deliverable': ''}])
                data['requirements'] = [updated] + [r for r in rows if r['id'] != updated['id']]
                atomic(self.requirements_path, json_text(data))
                return {'requirement': updated}
            req = next((r for r in rows if r['id'] == ident), None)
            if not req:
                raise FileNotFoundError('需求不存在。')
            if name == 'requirements-transition':
                option = {'to': body.get('to'), 'open_bugs': any(b.get('status') == 'active' and b.get('req_id') == ident
                                                                   for b in data['bugs'])}
                updated, tasks = rules.apply_transition(req, [t for t in data['tasks'] if t.get('req_id') == ident], option,
                                                        role=role, actor=body.get('actor') or role, time=now().isoformat(timespec='seconds'),
                                                        note=field(body, 'note', 2000), deliverable=field(body, 'deliverable', 500))
                data['requirements'] = [updated if r['id'] == ident else r for r in rows]
                data['tasks'] = [t for t in data['tasks'] if t.get('req_id') != ident] + tasks
                atomic(self.requirements_path, json_text(data))
                return {'requirement': updated, 'tasks': tasks}
            if name == 'requirements-split':
                rows_in = rules.validate_split(body.get('tasks') or [], req.get('needs_ui', True))
                data['tasks'] = [t for t in data['tasks'] if t.get('req_id') != ident]
                stamp = now().isoformat(timespec='seconds')
                for i, t in enumerate(rows_in, 1):
                    t.update(id=t['id'] or f'{ident}-{i}', req_id=ident)
                data['tasks'] += rows_in
                note = f'拆分为 {len(rows_in)} 个任务'
                req['logs'] = [{'time': stamp, 'role': 'product', 'actor': body.get('actor') or role, 'from': req['stage'], 'to': req['stage'],
                                'note': note, 'deliverable': ''}] + req.get('logs', [])[:rules.MAX_LOGS]
                req['updated_at'] = stamp
                atomic(self.requirements_path, json_text(data))
                return {'tasks': rows_in, 'requirement': req}
            if name == 'requirements-archive':
                req['archived'] = body.get('archived') is True
                req['logs'] = [{'time': now().isoformat(timespec='seconds'), 'role': 'product', 'actor': body.get('actor') or role,
                                'from': req['stage'], 'to': req['stage'], 'note': '归档' if req['archived'] else '恢复', 'deliverable': ''}] + req.get('logs', [])
                atomic(self.requirements_path, json_text(data))
                return {'requirement': req}
        raise FileNotFoundError('未知的需求操作。')

    def record_sync(self, local, **meta):
        """Persist the synchronisation summary shown as「最后更新」across pages. Never touches
        tasks / profiles; ``ok`` is False when any step failed so the UI keeps the previous data."""
        sync = dict(local.get('sync') or {})
        sync.update(meta)
        sync['at'] = now().isoformat(timespec='seconds')
        local['sync'] = sync
        atomic(self.path, json_text(local))
        return sync

    def sync_all(self, body):
        """One synchronisation for every page: assigned tasks → project ownership → Bugs.

        The three steps share one ZenTao client and the 60 s「指派给我」cache, so a background sync
        costs one round of remote requests no matter how many pages ask. Remote reads happen before
        the store lock; a failing step is reported and does not undo the others. Nothing is written
        to ZenTao here.
        """
        from ai_work_tasks.application.work_index import assigned_work
        role = self.read()['role']
        if not role or body.get('role') != role:
            raise FileExistsError('当前角色发生变化，请刷新工作台。')
        if not connections.settings(self.root).get('zentao_ready'):
            raise ValueError('尚未连接禅道，请先保存禅道连接。')
        background = body.get('background') is True
        client = connections.ZenTao(self.root)
        before = configuration(self.root)
        warnings, steps = [], {}
        day = now().date()

        # 1. Assigned tasks (same as the ``sync`` action) — reuse the list the other steps read too.
        try:
            tasks = connections.sync(self.root, day, reuse=background)
            steps['tasks'] = {'ok': True, 'message': tasks['message'], 'count': len(tasks.get('keys', []))}
            warnings.extend(tasks.get('warnings', []))
        except ZenTaoError as error:
            steps['tasks'] = {'ok': False, 'message': str(error)}
            warnings.append(f'任务同步失败：{error}')
        if configuration(self.root) != before:
            raise FileExistsError('连接设置已变化，请重新同步。')

        # 2. Project ownership (products / nodes) + task → node binding.
        try:
            result = assigned_work(client, reuse=True)
            merged = self.merge_project_work(role, result)
            steps['projects'] = {'ok': True, 'message': f'新增 {len(merged["created_products"])} 个产品、{len(merged["created_nodes"])} 个节点',
                                 'created_products': merged['created_products'], 'created_nodes': merged['created_nodes'],
                                 'linked': merged['linked'], 'skipped': merged['skipped']}
            warnings.extend(result.get('warnings', []))
        except (ZenTaoError, FileExistsError) as error:
            steps['projects'] = {'ok': False, 'message': str(error)}
            warnings.append(f'项目归属失败：{error}')

        # 3. Bugs: list + auto ownership. Read-only on the remote side.
        try:
            rows = client.bugs(reuse=True)
            local = self.read()
            rows = self.annotate_bugs(rows, local, self.store.read())
            owned = sum(1 for r in rows if r.get('owner'))
            auto = sum(1 for r in rows if (r.get('bound') or {}).get('auto'))
            steps['bugs'] = {'ok': True, 'message': f'{len(rows)} 个 Bug，{owned} 个已识别归属，{auto} 个自动关联任务', 'count': len(rows)}
        except ZenTaoError as error:
            steps['bugs'] = {'ok': False, 'message': str(error)}
            warnings.append(f'Bug 同步失败：{error}')

        ok = all(step['ok'] for step in steps.values())
        sync = self.record_sync(self.read(), ok=ok, steps=steps, background=background,
                                counts={'tasks': steps['tasks'].get('count', 0),
                                        'bugs': steps['bugs'].get('count', 0)})
        return {'message': '；'.join(f'{label}{step["message"]}' for label, step in
                                     zip(('任务：', '项目：', 'Bug：'), steps.values())) + ('。' if ok else '（部分失败，已保留上次数据）'),
                'ok': ok, 'steps': steps, 'warnings': warnings, 'sync': sync}

    def bug_action(self, name, body):
        """Bug page: read assigned Bugs and run「绑定任务 → 解决」without holding the store lock
        while talking to ZenTao.

        ``bugs-state`` lists the Bugs assigned to the signed-in account and the tasks they can be
        bound to (local 修 Bug tasks + unfinished ZenTao tasks). ``bug-bind-task`` creates a 修 Bug
        task, imports a remote ZenTao task, or reuses a task already bound to that Bug.
        ``bug-resolve-quick`` marks the Bug resolved in ZenTao; when「记录日志到任务」is ticked
        (default) the handling record is also appended as a note on the bound ZenTao task.
        """
        local = self.read()
        role = local['role']
        if not role or body.get('role') != role:
            raise FileExistsError('当前角色发生变化，请刷新工作台。')
        if not connections.settings(self.root).get('zentao_ready'):
            raise ValueError('尚未连接禅道，请先在「连接配置」保存禅道连接。')
        if name == 'bugs-state':
            try:
                api = connections.ZenTao(self.root)
                rows = api.bugs(reuse=body.get('background') is True)
            except ZenTaoError as error:
                raise ValueError(str(error)) from error
            data = self.store.read()
            rows = self.annotate_bugs(rows, local, data)
            return {'bugs': rows, 'tasks': self.bug_candidates(local, data, api, reuse=body.get('background') is True),
                    'account': local.get('zentao_account') or connections.settings(self.root).get('zentao_account', ''),
                    'base': connections.settings(self.root).get('zentao_url', ''),
                    'sync': local.get('sync') or {}}
        if name == 'bug-open':
            key = bug_id(clean(body.get('id', ''), 2000, 'Bug 编号过长。'), self.root)
            try:
                return {'bug': connections.ZenTao(self.root).bug_details(key)}
            except ZenTaoError as error:
                raise ValueError(str(error)) from error
        if name == 'bug-bind-task':
            key = bug_id(clean(body.get('id', ''), 2000, 'Bug 编号过长。'), self.root)
            task_key = str(body.get('key') or '').strip()
            if task_key:
                # A remote ZenTao task that is not in this week's store yet is imported first.
                if task_key not in self.records(local, self.store.read()):
                    remote = task_key[3:] if task_key.startswith('zt-') else ''
                    if not re.fullmatch(r'[1-9]\d{0,9}', remote):
                        raise ValueError('任务已移出工作台，请刷新。')
                    day = now().date()
                    try:
                        api = connections.ZenTao(self.root)
                        # Gate before importing: a done / paused / closed task must never be bound.
                        listed = next((r for r in api.assigned() if str(r.get('id')) == remote), None)
                        if listed is None:
                            raise ValueError('任务不在「指派给我」列表里，请刷新后重试。')
                        if listed.get('status') in self.CLOSED_TASK_STATUS:
                            raise ValueError('该任务已完成或已暂停，不能再绑定 Bug。请选择一个进行中的任务，或新建「修 Bug」任务。')
                        with self.store.lock():
                            data = self.store.read()
                            week = self.store.week(data, day)
                            self.store.sync(api, week, day, remote, data=data)
                            week['tasks'][remote]['active'] = True
                            self.store.write(data)
                    except ZenTaoError as error:
                        raise ValueError(str(error)) from error
                with self.store.lock():
                    current = self.read()
                    data = self.store.read()
                    week, task = self.record(current, data, task_key)
                    # Second gate: never bind to a finished / paused task even if the client sends one.
                    if self._task_closed(task):
                        raise ValueError('该任务已完成或已暂停，不能再绑定 Bug。请选择一个进行中的任务，或新建「修 Bug」任务。')
                    work = task.setdefault('workspace', {})
                    if 'bug' not in (work.get('labels') or []):
                        if not task_key.startswith('zt-'):
                            raise ValueError('只有「修 Bug」标签的任务才能关联禅道 Bug。')
                        # A ZenTao task bound from the Bug page becomes a 修 Bug task.
                        work['labels'] = [x for x in (work.get('labels') or []) if x == 'optimize'] + ['bug']
                    progress = self.bugfix(work)
                    if progress.get('bug') and progress['bug'] != key:
                        raise ValueError(f'该任务已关联 Bug #{progress["bug"]}，请换一个任务或先更换 Bug。')
                    detail = self.bug_bind(work, task, {'bug': key})
                    work['updated'] = now().isoformat(timespec='microseconds')
                    if week:
                        self.store.write(data)
                    else:
                        atomic(self.path, json_text(current))
                    item = self.view(current, data, task_key, week, task)
            else:
                # No task picked: create a 修 Bug task for this Bug, then bind it through the normal path.
                current = self.read()
                task_key = 'local-' + serial()
                week = ''
                with self.store.lock():
                    current = self.read()
                    task = current['tasks'][task_key] = {'id': task_key, 'name': '修复 Bug #' + key}
                    work = task.setdefault('workspace', {})
                    work['labels'] = ['bug']
                    detail = self.bug_bind(work, task, {'bug': key})
                    work['stage'] = role if role in STAGES else 'dev'
                    history(work, role, f'从 Bug 页面创建并关联禅道 Bug #{key}')
                    work['updated'] = now().isoformat(timespec='microseconds')
                    atomic(self.path, json_text(current))
                    data = self.store.read()
                    item = self.view(current, data, task_key, week, task)
            return {'key': task_key, 'task': item, 'bug': detail,
                    'message': f'已绑定到任务「{item["name"]}」。'}
        if name == 'bug-resolve-quick':
            key = bug_id(clean(body.get('id', ''), 2000, 'Bug 编号过长。'), self.root)
            comment = clean(body.get('comment', ''), 6000, '处理记录过长。')
            if not comment.strip():
                raise ValueError('请填写处理记录（根因、改动或验证）后再回写禅道。')
            resolution = body.get('resolution') or 'fixed'
            build = clean(body.get('resolvedBuild', ''), 100, '解决版本过长。') or 'trunk'
            row = {'resolution': resolution, 'resolvedBuild': build,
                   'assignedTo': clean(body.get('assignedTo', ''), 64, '指派人过长。'),
                   'comment': comment}
            log_task = flag(body.get('log_task'), True)
            bound = self.bug_bound(local, self.store.read()).get(key) or {}
            task_id = str(bound.get('task_id') or '')
            warning = ''
            try:
                api = connections.ZenTao(self.root)
                api.bug_resolve(key, row)
                message = f'已回写禅道 Bug #{key} 并标记为已解决。'
                if log_task:
                    if re.fullmatch(r'[1-9]\d{0,9}', task_id):
                        try:
                            api.task_comment(task_id, task_note(key, comment, resolution, build))
                            message += f' 已把处理记录写入禅道任务 #{task_id} 备注。'
                        except ZenTaoError as error:
                            warning = f' Bug 已解决，但任务 #{task_id} 备注未写入：{error}'
                    elif bound:
                        warning = ' 当前 Bug 绑定的不是禅道任务，未写入任务备注。'
                    else:
                        warning = ' 当前 Bug 未绑定禅道任务，未写入任务备注。'
            except BugRejected as error:
                raise ValueError(str(error)) from error
            except ZenTaoError as error:
                raise ValueError(str(error)) from error
            return {'message': message + warning}
        if name == 'bug-unbind':
            # Remove the manual Bug ↔ task binding. Auto bindings (``bound.auto``) have nothing stored
            # locally and are dissolved by the user's「取消关注」on the task, not here.
            key = bug_id(clean(body.get('id', ''), 2000, 'Bug 编号过长。'), self.root)
            task_key = str(body.get('key') or '').strip()
            bound = self.bug_bound(local, self.store.read()).get(key)
            if not bound or (task_key and bound['key'] != task_key):
                raise ValueError('该 Bug 当前没有绑定任务，请刷新后重试。')
            with self.store.lock():
                current = self.read()
                data = self.store.read()
                week, task = self.record(current, data, bound['key'])
                work = task.setdefault('workspace', {})
                progress = work.setdefault('bugfix', {'bug': '', 'step': BUG_STEPS[0], 'records': []})
                if str(progress.get('bug') or '') != key:
                    raise ValueError('该 Bug 的绑定已变化，请刷新后重试。')
                # Reset the progress record to its initial state; the handling history stays readable.
                progress.update(bug='', step=BUG_STEPS[0], records=[])
                history(work, role, f'解除禅道 Bug #{key} 的任务关联')
                work['updated'] = now().isoformat(timespec='microseconds')
                if week:
                    self.store.write(data)
                else:
                    atomic(self.path, json_text(current))
            return {'message': f'已解除 Bug #{key} 与任务的关联。', 'key': bound['key']}

    def development_task(self, local, data, key):
        _, task = self.record(local, data, key)
        return dict(task, local_path=resolve(local, task).get('local_path') or task.get('local_path') or '')

    def development_action(self, name, body):
        """Development records, delivery links and the AI dev context (7.0).

        Reads go outside the store lock: the record assembles Git and GitLab facts that can take
        seconds. Writes (manual links) take the lock, persist to the store and return the refreshed
        record so the page shows the effect immediately.
        """
        from ai_work_tasks.application import development as dev
        from ai_work_tasks.application import summaries
        local, data = self.read(), self.store.read()
        role = local['role']
        if not role or body.get('role') != role:
            raise FileExistsError('当前角色发生变化，请刷新工作台。')
        if name == 'dev-pending':
            return {'pending': dev.pending_deliveries(self.root, data, self.records(local, data)),
                    'today': now().date().isoformat()}
        if name in ('dev-report', 'dev-report-save', 'dev-report-list', 'dev-report-delete'):
            return self.report_action(name, body, local, data)
        if name == 'dev-suggest':
            # Smart hours need no task key: records are read (outside the store lock: Git / GitLab)
            # for every active task of the day, then the store turns them into suggestions without
            # writing anything.
            day = body.get('date')
            records = {}
            try:
                records = {t['id']: dev.record(self.root, k, t, data, start=day, end=day)
                           for k, (w, t) in self.records(local, data).items() if w and t.get('active')}
            except (OSError, ValueError, KeyError):
                records = {}
            payload = {k: v for k, v in body.items() if k != '_records'}
            payload['_records'] = records
            return self.store.suggest(date.fromisoformat(str(day)[:10]) if day else now().date(), payload)
        if name == 'dev-accept':
            return self.store.mutate('task-accept', {'date': body.get('date') or now().date().isoformat(), **body})
        key = str(body.get('key') or '').strip()
        bug = str(body.get('bug') or '').strip()
        if not key and bug:
            bound = self.bug_bound(local, data).get(bug)
            key = bound['key'] if bound else ''
        if not key:
            raise ValueError('请指定任务或 Bug。')
        # 8.0 「开发」抽屉（浮在工作台页面上）：多智能体绑定。复用 Codex开发聊天.json，与 daily 页一致。
        if name in ('dev-bind-state', 'dev-bind', 'dev-unbind-chat', 'dev-launch', 'dev-new-chat'):
            from ai_work_tasks.application import agent_bind
            from ai_work_tasks.tasks.work_task_materials import Materials
            task = self.development_task(local, data, key)
            try:
                reference = Materials(self.root).reference(task)
            except (OSError, ValueError, KeyError):
                reference = ''
            if name == 'dev-bind-state':
                return agent_bind.state(self.root, task, reference)
            if name == 'dev-bind':
                return agent_bind.bind(self.root, task, body.get('agent'), body.get('thread'), body.get('workspace'))
            if name == 'dev-unbind-chat':
                return agent_bind.unbind(self.root, task, body.get('expected'), pending_marker=body.get('pending_marker'),
                                         expected_agent=body.get('agent'))
            if name == 'dev-launch':
                target = agent_bind.launch(self.root, task, reference, expected=body.get('expected'),
                                           expected_agent=body.get('agent'))
                if target['mode'] == 'session':
                    return chat.bound_target(self.root, key, target)
                return target
            return agent_bind.new_chat(self.root, task, body.get('agent'), body.get('workspace'), reference)
        if name in ('dev-link', 'dev-unlink', 'dev-note'):
            with self.store.lock():
                data = self.store.read()
                current = self.read()
                _week, task = self.record(current, data, key)
                if name == 'dev-note':
                    text = clean(body.get('text', ''), 2000, '说明最多 2000 字。')
                    if not text:
                        raise ValueError('请填写说明内容。')
                    work = task.setdefault('workspace', {})
                    work.setdefault('notes', []).append({'id': serial(), 'at': now().isoformat(timespec='seconds'), 'text': text})
                    work['updated'] = now().isoformat(timespec='microseconds')
                    self.store.write(data) if _week else atomic(self.path, json_text(current))
                else:
                    kind = 'mr' if body.get('kind') == 'mr' else 'commit'
                    value = clean(body.get('value', ''), 200, '关联对象过长。')
                    if not value:
                        raise ValueError('请填写要关联的提交或合并请求编号。')
                    dev.link(data, key, kind, value, remove=name == 'dev-unlink', repo=str(body.get('repo') or ''))
                    self.store.write(data)
            local, data = self.read(), self.store.read()
            _week, task = self.record(local, data, key)
            record_ = dev.record(self.root, key, task, data)
            return {'links': record_['links'], 'record': record_}
        _week, task = self.record(local, data, key)
        if name == 'dev-context':
            return dev.context(self.root, key, task, data, full=body.get('full') is not False, role=role)
        if name == 'dev-summarize':
            record_ = dev.record(self.root, key, task, data)
            fingerprint = record_['fingerprint']
            cached = summaries.cached(self.root, data, key, fingerprint)
            if cached and not body.get('force'):
                return {'summary': cached['summary'], 'cached': True, 'fingerprint': fingerprint, 'record': record_}
            summary = summaries.model_summary(self.root, task, record_, body.get('day'), runner=self._summary_runner(body))
            with self.store.lock():
                data = self.store.read()
                summaries.store_summary(data, key, fingerprint, summary, body.get('day') or now().date().isoformat())
                self.store.write(data)
            return {'summary': summary, 'cached': False, 'fingerprint': fingerprint, 'record': record_}
        if name == 'dev-summary-state':
            record_ = dev.record(self.root, key, task, data)
            cached = summaries.cached(self.root, data, key, record_['fingerprint'])
            return {'summary': cached['summary'] if cached else None, 'cached': bool(cached), 'fingerprint': record_['fingerprint']}
        return {'record': dev.record(self.root, key, task, data, start=body.get('start'), end=body.get('end'))}

    def _summary_runner(self, body):
        """A read-only model call through the existing run layer, or ``None`` when no model is set."""
        if body.get('engine') == 'rules':
            return None
        model = str(body.get('model') or self.read().get('defaults', {}).get('model') or '').strip()
        if not model:
            return None

        def run(job_key, text):
            job = {'key': job_key, 'model': model, 'local_path': '', 'tool': 'cli'}
            self.runs.start(job, 'product', text, kind='summary')
            import time
            deadline = time.monotonic() + 1800
            while time.monotonic() < deadline:
                state = next((j for j in self.runs.state() if j['id'] == job_key or j.get('task') == job_key), None)
                if state and state['state'] in ('finished', 'error', 'stopped'):
                    if state['state'] != 'finished':
                        raise ValueError(state.get('result') or 'AI 整理失败。')
                    return state.get('result') or ''
                time.sleep(0.5)
            raise ValueError('AI 整理超时。')
        return run

    def report_action(self, name, body, local, data):
        from ai_work_tasks.application import development as dev
        from ai_work_tasks.application import summaries
        kind = 'weekly' if body.get('kind') == 'weekly' else 'daily'
        end = body.get('end') or now().date().isoformat()
        start = body.get('start') or (end if kind == 'daily' else (date.fromisoformat(str(end)[:10]) - timedelta(days=6)).isoformat())
        try:
            start_day = __import__('datetime').date.fromisoformat(str(start)[:10])
            end_day = __import__('datetime').date.fromisoformat(str(end)[:10])
        except ValueError:
            raise ValueError('日期格式应为 YYYY-MM-DD。')
        if start_day > end_day:
            start_day, end_day = end_day, start_day
        if name == 'dev-report':
            records = {}
            for k, (w, t) in self.records(local, data).items():
                if w and t.get('active'):
                    try:
                        records[k] = dev.record(self.root, k, t, data, start=start_day, end=end_day)
                    except (OSError, ValueError):
                        continue
            result = summaries.report(self.root, records, kind, start_day, end_day)
            result['markdown'] = summaries.to_markdown(result)
            result['feishu'] = summaries.to_feishu(result)
            return result
        with self.store.lock():
            data = self.store.read()
            reports = data.setdefault('reports', {})
            if name == 'dev-report-list':
                return {'reports': [{'id': ident, 'kind': r.get('kind'), 'start': r.get('start'), 'end': r.get('end'),
                                     'updated': r.get('updated'), 'title': r.get('title')} for ident, r in sorted(reports.items(), key=lambda kv: kv[1].get('updated', ''), reverse=True)[:50]]}
            if name == 'dev-report-delete':
                ident = clean(body.get('id', ''), 64, '报告编号过长。')
                if ident not in reports:
                    raise ValueError('报告草稿不存在。')
                reports.pop(ident)
                self.store.write(data)
                return {'removed': ident}
            ident = clean(body.get('id', ''), 64, '报告编号过长。') or serial()
            reports[ident] = {'id': ident, 'kind': kind, 'start': start_day.isoformat(), 'end': end_day.isoformat(),
                              'updated': now().isoformat(timespec='seconds'), 'title': clean(body.get('title', ''), 200, '标题过长。'),
                              'sections': {k: str(v)[:4000] for k, v in (body.get('sections') or {}).items() if k in summaries.report_sections(kind)},
                              'markdown': clean(body.get('markdown', ''), 20000, '报告过长。')}
            self.store.write(data)
            return {'report': reports[ident]}

    def action(self, name, body, *, staged=None):
        setup = self.setup()
        if not setup['ready'] and name not in SETUP_ACTIONS:
            # Nothing else works until the role is chosen and both ZenTao and GitLab are configured.
            raise FileExistsError('请先完成首次配置：选择角色，并保存禅道与 GitLab 连接。')
        if name in ('connections-save', 'connections-test', 'sync', 'zentao-form', 'zentao-my-open', 'zentao-scores',
                    'zentao-wizard-tree', 'setup-state'):
            if name == 'setup-state':
                return {'setup': setup}
            return connections.action(self.root, name, body)
        if name == 'work-index':
            from ai_work_tasks.application.work_index import read_work_index
            return read_work_index(self.root, self.read()['role'], body.get('role'), connections.ZenTao)
        if name == 'project-sync':
            # Fill the project tree from the account's own ZenTao work (read remote first, outside
            # the store lock: the requests can take a minute on a VPN).
            from ai_work_tasks.application.work_index import assigned_work
            role = self.read()['role']
            if not role or body.get('role') != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            if not connections.settings(self.root).get('zentao_ready'):
                raise ValueError('尚未连接禅道，请先保存禅道连接。')
            before = configuration(self.root)
            try:
                result = assigned_work(connections.ZenTao(self.root), reuse=body.get('background') is True)
            except ZenTaoError as error:
                raise ValueError(str(error)) from error
            if before != configuration(self.root):
                raise FileExistsError('连接设置已变化，请重新同步。')
            merged = self.merge_project_work(role, result)
            return {'message': f'已按禅道归属整理项目：新增 {len(merged["created_products"])} 个产品、{len(merged["created_nodes"])} 个节点'
                              + (f'，{len(merged["linked"])} 项任务已归入对应节点。' if merged['linked'] else '。'),
                    **merged, 'warnings': result['warnings'], 'counts': result['counts']}
        if name == 'sync-all':
            return self.sync_all(body)
        if name == 'node-bind':
            # Bind one ZenTao product + execution the new-task wizard offered (by remote ID) so a
            # local task can be created there. Auto-created projects carry no repositories; the
            # checkout is supplied later on the task. Nothing is written to ZenTao.
            return self.node_bind(body)
        if name.startswith('requirements-'):
            # 8.0 需求管理：本地保存与流转（domain.requirements 校验），不写禅道。
            return self.requirement_action(name, body)
        if name == 'zentao-competence':
            # Company-wide data: admin only, checked here so the handler itself stays read-only.
            local = self.read()
            if local['role'] != 'admin' or body.get('role') != 'admin':
                raise FileExistsError('仅管理员可查看能力视图。')
            if not connections.settings(self.root).get('zentao_ready'):
                raise ValueError('尚未连接禅道，请先在「公司设置」保存禅道连接。')
            return connections.action(self.root, name, body)
        if name == 'stop':
            self.runs.cancel(field(body, 'id', 40))
            return {}
        if name == 'runs':
            return {'runs': self.runs.state()}
        if name == 'pipeline-state':
            local = self.read()
            role = local['role']
            if role != body.get('role'):
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            result = self.board_tasks()
            result['counts'] = dict(active=len(result['rows']),
                                    review=sum(1 for r in result['rows'] if r['stage'] == 'release'))
            return result
        if name == 'admin-overview':
            local = self.read()
            if local['role'] != 'admin' or body.get('role') != 'admin':
                raise FileExistsError('仅管理员可查看全局数据。')
            if not connections.settings(self.root).get('zentao_ready'):
                raise ValueError('尚未连接禅道，请先在「公司设置」保存禅道连接。')
            return self.admin_overview(body.get('product') or None)
        if name == 'detail':
            local, data = self.read(), self.store.read()
            key = field(body, 'key', 60)
            if not local['role'] or body.get('role') != local['role']:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            return {'task': self.view(local, data, key, *self.record(local, data, key))}
        if name in ('dev-record', 'dev-context', 'dev-link', 'dev-unlink', 'dev-pending', 'dev-suggest', 'dev-accept',
                    'dev-summarize', 'dev-summary-state', 'dev-report', 'dev-report-save', 'dev-report-list', 'dev-report-delete',
                    'dev-note', 'dev-bind-state', 'dev-bind', 'dev-unbind-chat', 'dev-launch', 'dev-new-chat'):
            return self.development_action(name, body)
        if name == 'zentao-create':
            # Writes to the upstream system. Role check first, and outside the store lock because
            # the import step takes that lock itself.
            if not self.read()['role'] or body.get('role') != self.read()['role']:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            return connections.action(self.root, name, body)
        if name in ('agents-state', 'agent-toggle', 'agents-check'):
            if name == 'agents-state':
                return agents.state(self.root)
            if name == 'agents-check':
                return agents.check_updates(self.root)
            return agents.toggle(self.root, body.get('id'), body.get('enabled'))
        if name in ('accounts-state', 'accounts-prime', 'account-save', 'account-usage', 'account-usage-refresh', 'account-delete', 'account-use',
                    'accounts-autoswitch', 'account-rename'):
            return accounts.action(self.root, name, body)
        if name == 'chat-send' and body.get('resume_thread'):
            # Only a still-bound task may import an external thread, never a navigation string alone.
            from ai_work_tasks.application import agent_bind
            key = str(body.get('task_key') or '')
            task = self.development_task(self.read(), self.store.read(), key)
            target = agent_bind.target(self.root, task, expected_agent=body.get('agent'))
            if target['mode'] != 'session' or target['agent'] != body.get('agent'):
                raise FileExistsError('智能体绑定已变化，请从任务重新进入。')
            target = chat.bound_target(self.root, key, target)
            if target['thread'] != body['resume_thread'] or (body.get('id') or '') != target.get('session_id', ''):
                raise FileExistsError('会话已更新，请从任务重新进入。')
            if target['workspace'] and target['workspace'] != body.get('cwd'):
                raise FileExistsError('绑定的项目目录已变化，请从任务重新进入。')
            return chat.send(self.root, dict(body, task_name=task.get('name') or key), resume_thread=target['thread'])
        if name.startswith('chat-') or name.startswith('agent-login-'):
            return chat.action(self.root, name, body)
        if name in ('bugs-state', 'bug-open', 'bug-bind-task', 'bug-resolve-quick', 'bug-unbind'):
            return self.bug_action(name, body)
        if name == 'skills':
            return skills.skills_state(self.root, body.get('role'))
        if name.startswith(('skill-', 'skills-')):
            return skills.action(self.root, name, body)
        with self.store.lock():
            local = self.read()
            if name == 'role':
                wanted = body.get('role')
                # The role is picked once per data directory. It belongs to this product's role set
                # and cannot be changed here afterwards; ``--reset-role`` is the only way back.
                if wanted not in self.roles:
                    raise ValueError('该角色不属于当前产品。' if wanted in ROLES else '请选择有效的角色。')
                if local['role'] and local['role'] != wanted:
                    raise FileExistsError('角色已设定，不能随意更改。如需更改，请使用新的数据目录。')
                local['role'] = wanted
                atomic(self.path, json_text(local))
                return {}
            role = local['role']
            if role not in self.roles or body.get('role') != role:
                raise FileExistsError('当前角色发生变化，请刷新工作台。')
            if name in ('defaults-save', 'profile-save', 'profile-delete', 'story-save', 'story-delete',
                        'profile-finish', 'profile-archive', 'profile-reopen'):
                before = {**local, 'profiles': dict(local['profiles'])}
                result = self.profile_action(local, name, body)
                self.check_pending_sources(before, local)
                atomic(self.path, json_text(local))
                return result
            data = self.store.read()
            key = field(body, 'key', 60)
            if not key and name == 'save':
                key = 'local-' + serial()
                task = local['tasks'][key] = {'id': key}
                week = ''
            else:
                week, task = self.record(local, data, key)
            item = self.view(local, data, key, week, task)
            if body.get('key') and item['revision'] != body.get('revision'):
                raise FileExistsError('任务或禅道数据已更新，请刷新后再操作。')
            result = {'key': key}
            work = task.setdefault('workspace', {})
            source = self.git_source(item)
            if work.get('git_source') and work['git_source'] != source:
                work.pop('baseline', None)
                work.pop('inspection', None)
            if name == 'preview':
                return self.run(name, work, item, role, body)
            if name in ('transition', 'archive', 'launch', 'task-delete', 'bug-step') and any(
                    job['task'] == key and job['state'] == 'running' for job in self.runs.state(summary=True)):
                raise ValueError('当前任务的 AI 仍在运行，请等待结束或先停止运行。')

            def persist():
                work['updated'] = now().isoformat(timespec='microseconds')
                if week:
                    self.store.write(data)
                else:
                    atomic(self.path, json_text(local))

            if name in ('archive', 'restore'):
                work['archived'] = name == 'archive'
                history(work, role, '归档到本机' if work['archived'] else '恢复任务')
            elif name == 'task-delete':
                # Hard delete: nothing is kept for recovery (archiving is the way to keep a task).
                # ZenTao tasks: every local weekly copy, hour log and draft row is purged, and the
                # material folder is erased. The upstream ZenTao task itself is never touched.
                self.purge_task(local, data, key, week, task)
                return {'removed': key}
            elif item['archived']:
                raise ValueError('请先恢复已归档的任务。')
            elif name == 'save':
                self.save_task(local, data, task, item, body, role)
            elif name == 'accept-project':
                self.accept_project(local, task, item, body)
            elif name == 'transition':
                self.transition(work, item, role, body)
            elif name == 'inspect':
                work['inspection'] = self.inspect(item)
            elif name == 'launch':
                result.update(self.run(name, work, item, role, body))
            elif name in ('bug-bind', 'bug-step', 'bug-accept', 'bug-resolve'):
                # Bug-fix tasks only. Each action validates the step order and leaves a record.
                if 'bug' not in (work.get('labels') or []):
                    raise ValueError('只有「修 Bug」标签的任务才能关联禅道 Bug。')
                if name == 'bug-bind':
                    result['bug'] = self.bug_bind(work, task, body)
                    result['message'] = '已读取禅道 Bug。'
                elif name == 'bug-step':
                    result['message'] = self.bug_step(work, item, role, body)
                elif name == 'bug-accept':
                    result['message'] = self.bug_accept(work, item, body)
                else:
                    progress = self.bugfix(work)
                    result['message'] = self.bug_resolve(work, progress, body, task)
            elif name == 'attachment-add' and staged:
                file, pending = staged
                with self.store.materials.install(task['id'], file, pending):
                    task.setdefault('attachments', []).append(file)
                    persist()
            elif name == 'attachment-remove':
                ident = field(body, 'id', 32)
                file = next((row for row in item['attachments'] if row['id'] == ident), None)
                if not file:
                    raise ValueError('该附件已移除。')
                directory = self.store.materials.file(task['id'], file).parent
                moves = [(directory, f"开发资料/{task['id']}/附件/{ident}")]
                with self.store.materials.recycle(moves, {'task_id': task['id'], 'attachment': file}):
                    copies = self.store.copies(data, task['id']).values() if week else [task]
                    for copy in copies:
                        copy['attachments'] = [f for f in copy.get('attachments', []) if f['id'] != ident]
                    persist()
            else:
                raise ValueError('工作台操作不存在。')
            if name not in ('attachment-add', 'attachment-remove'):
                if name in ('inspect', 'launch', 'transition') and ('inspection' in work or 'baseline' in work):
                    work['git_source'] = source
                persist()
            if week and name in ('save', 'attachment-add', 'attachment-remove'):
                result['warning'] = self.store.update_reference(data, task)
            result['task'] = self.view(local, data, key, week, task)
            return result

def admin_stage(task):
    """Map a ZenTao task onto the six-stage flow by its type and status.

    ZenTao knows task types (devel / test / design / study ...) and a status (wait / doing /
    done / closed / cancel / pause). The admin flow collapses both into the stages the
    workbench already paints; anything unfinished that is neither a design nor a test task
    counts as development.
    """
    status = str(task.get('status') or '')
    if status in ('done', 'closed', 'cancel'):
        return 'done'
    kind = str(task.get('type') or task.get('raw_type') or '')
    if kind in ('design', 'ui'):
        return 'ui'
    if kind in ('test', 'qa'):
        return 'qa'
    return 'dev'


def admin_stuck(task, today, today_date):
    """A task is a stuck point when its deadline passed or it has not moved for three days."""
    if task.get('status') in ('done', 'closed', 'cancel'):
        return False
    deadline = str(task.get('deadline') or '')[:10]
    if deadline and not deadline.startswith('0000') and deadline < today:
        return True
    updated = str(task.get('lastEditedDate') or task.get('assignedDate') or task.get('finished_at') or '')[:10]
    try:
        return bool(updated) and (today_date - date.fromisoformat(updated)).days >= 3
    except ValueError:
        return False
