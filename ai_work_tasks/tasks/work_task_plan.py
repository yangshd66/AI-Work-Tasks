"""Match weekly tasks to local Git versions and prepare drafts without writing ZenTao."""
import importlib.util
import json
import math
import os
import re
import subprocess
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener

from ai_work_tasks.runtime import TZ, atomic, configuration, json_text, local_path, service_hosts, service_url
from ai_work_tasks.tasks.work_task_evidence import git, git_root, identity, local_project, read_repo, repositories
from ai_work_tasks.tasks.work_task_routes import component_score, route_component_scopes

from ai_work_tasks.domain.development import delivery_state, eligible_delivery, merge_request_targets
from ai_work_tasks.integrations.zentao_tasks import SameSiteRedirect, ZenTaoError
FINISHABLE = {'wait', 'doing', 'pause', 'suspend'}
DAILY_TARGET = 8       # the reference load for a day; below it the page nudges to supplement
DAILY_CEILING = 10     # hours may still be supplemented up to here; beyond it only a warning is shown
DAILY_EXTENDED = 12    # opt-in ceiling for the rare long day; the page offers it only on request
MAX_DRAFT_ROWS = 30
BRANCH_PREFIXES = ('refs/heads/', 'refs/remotes/origin/')
COMMIT_PREFIX = r'(?:task|fix)(?:\([^()\r\n]+\))?!?(?:\s*[:：]\s*|[ \t]+)'
BUG_REFERENCE = re.compile(r'(?:bug|缺陷|问题)\s*[:：-]?\s*#\s*(\d+)', re.I)
# A commit that leads with the bug it fixes: "fix bug #143963 某节点异常", "BUG: 143963 某页面空白",
# or a verb before it: "修复 bug#123 首页加载缓慢". The bug number itself stays out of the prose.
BUG_LEAD = re.compile(
    r'^(?:fix\s+)?(?:修复|处理|解决|修改)?\s*(?:bug|缺陷|问题)\s*[:：-]?\s*#?\s*(?P<bug>\d+)'
    r'\s*[:：,，-]?\s*(?P<detail>.*)$', re.I)
CHANGE_VERB = r'(?=修复|调整|优化|实现|新增|完善|对齐|更新|补充|处理|统一|移除|改进|重构|增加|修正|修改|补齐|整理|解决|支持)'
LAYOUT_CHANGE = re.compile(
    r'(?P<subject>(?:优化|调整|完善|统一)[^，！？：、]+?布局)'
    r'(?:与|和|及|、)(?P<detail>交互(?:细节|体验)?|样式(?:细节)?|指标展示|数据显示|状态展示)'
)


def finish_date(task):
    try:
        deadline = date.fromisoformat(task.get('deadline', ''))
    except ValueError:
        return None
    if deadline.weekday() in (5, 6):
        return deadline - timedelta(days=deadline.weekday() - 5)
    return None


def has_code_source(task):
    return bool(task.get('mapping') or task.get('local_path'))


def in_version(branch, version, *, source=False, suffixes=('dev',)):
    if branch == version or branch.startswith(version + '/'):
        return True
    return (source and version.rsplit('/', 1)[-1] in suffixes
            and '/' in version and branch.rpartition('/')[0] == version.rpartition('/')[0])


def repo_catalog(repo=None, *, root=None):
    base = git_root(root)
    folders, warnings = repositories(base, configuration(root).get('repository_prefixes', []))
    catalog = {folder.relative_to(base).as_posix(): folder for folder in folders}
    if repo is None:
        return {'repos': sorted(catalog), 'warnings': warnings}
    folder = catalog.get(repo)
    if not folder:
        raise ValueError('请选择本机已检出的仓库或子模块。')
    if not folder.resolve().is_relative_to(base.resolve()):
        raise ValueError('所选仓库不在本机代码目录中。')
    return folder


def refs_for(folder):
    refs = git(folder, 'for-each-ref', '--format=%(refname)', *BRANCH_PREFIXES)
    return {ref: ref.removeprefix('refs/remotes/origin/').removeprefix('refs/heads/')
            for ref in refs.splitlines() if not ref.endswith('/HEAD')}


def versions_for(repo=None, local_path='', *, root=None):
    selected_repo = repo_catalog(repo, root=root) if repo else None
    if local_path:
        directory, folder, _scope = local_project(local_path)
    else:
        directory = folder = selected_repo
    try:
        branches = set(refs_for(folder).values())
        current = git(folder, 'branch', '--show-current').strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError('无法读取所选仓库的本地分支。') from error
    personal = set(configuration(root).get('branch_suffixes', ['dev']))
    versions = {value.rpartition('/')[0] for value in branches
                if '/' in value and value.rsplit('/', 1)[-1] in personal}
    choices = sorted(branches | versions, key=lambda name: (
        name != current, name not in versions and name.rsplit('/', 1)[-1] not in personal, name))
    try:
        gitlab = service_url(configuration(root).get('gitlab_url'))
        project_url = f'{gitlab}/{gitlab_project(selected_repo or folder, root)}'
    except (OSError, subprocess.SubprocessError, ValueError):
        project_url = ''
    return {'versions': choices, 'current': current, 'project_url': project_url, 'checkout_path': str(directory)}


def normalize_mapping(repo, version='', local_path='', *, root=None):
    if not isinstance(repo, str) or not repo.strip():
        raise ValueError('请选择仓库或子模块。')
    if not isinstance(version, str):
        raise ValueError('请填写有效的 Git 版本或分支名。')
    repo, version = repo.strip(), version.strip()
    if not version:
        repo_catalog(repo, root=root)
    else:
        if len(version) > 180 or not re.fullmatch(r'[\w./-]+', version):
            raise ValueError('请填写有效的 Git 版本或分支名。')
        if not any(branch == version or branch.startswith(version + '/') for branch in versions_for(repo, local_path, root=root)['versions']):
            raise ValueError('该仓库没有这个本地版本或分支。请核对版本，或先在本机检出对应分支。')
    return {'repo': repo, 'version': version}


def gitlab_api(root):
    """A ``api(path)`` callable for the configured GitLab account, or ``None`` when no token is available.

    Unlike :func:`connect_gitlab` this needs no local checkout, so it can list repositories before
    any project is bound to a folder. The account check is skipped on purpose: listing only needs a
    valid token, and some setups store a token that belongs to a bot or a shared account.
    """
    settings = configuration(root)
    base = service_url(settings.get('gitlab_url'))
    token = os.environ.get('WORK_TASK_GITLAB_TOKEN', '')
    if settings.get('gitlab_keyring'):
        from ai_work_tasks.core.workspace_connections import stored_secret
        try:
            token = stored_secret(settings, 'gitlab')
        except ValueError:
            token = ''
    token_file = settings.get('gitlab_token_file')
    if not token and token_file:
        token = local_path(root, token_file).read_text(encoding='utf-8').strip()
    if not token:
        return None
    opener = build_opener(SameSiteRedirect())

    def api(path):
        request = Request(base + '/api/v4/' + path, headers={'PRIVATE-TOKEN': token})
        try:
            with opener.open(request, timeout=20) as response:
                return json.load(response)
        except (OSError, ValueError, ZenTaoError) as error:
            raise ValueError('GitLab API 不可用，请核对连接和权限。') from error
    return api


def gitlab_repositories(root, refresh=False):
    """Every GitLab project the account is a member of, with the local checkout attached when there is one.

    The GitLab pages are cached on disk for ten minutes: the list is 200+ repositories and only changes
    when someone creates a project, so opening the configuration dialog should not wait on the network.
    ``refresh=True`` bypasses the cache for the "重新读取" button.
    """
    cache = local_path(root, 'gitlab-projects.json') if root else None
    if cache and cache.is_file() and not refresh:
        try:
            if time.time() - cache.stat().st_mtime < 600:
                return dict(json.loads(cache.read_text(encoding='utf-8')), cached=True)
        except (OSError, ValueError):
            pass
    api = gitlab_api(root)
    if not api:
        return {'projects': [], 'warnings': ['尚未配置 GitLab 凭据，无法读取仓库列表。请先在「连接设置」里登录 GitLab。']}
    try:
        user = api('user')
    except ValueError as error:
        return {'projects': [], warnings: [str(error)]}
    username = user.get('username', '') if isinstance(user, dict) else ''
    projects = []
    checkouts = local_checkouts(root)
    for page in range(1, 11):
        params = {'membership': 'true', 'min_access_level': 10, 'order_by': 'last_activity_at', 'sort': 'desc',
                  'per_page': 100, 'page': page, 'simple': 'true'}
        rows = api('projects?' + urlencode(params))
        if not isinstance(rows, list):
            break
        for row in rows:
            path = row.get('path_with_namespace', '')
            if not path:
                continue
            projects.append({'id': row.get('id'), 'name': row.get('name') or path.rsplit('/', 1)[-1],
                             'path': path, 'url': row.get('web_url') or '',
                             'default_branch': row.get('default_branch') or '',
                             'local_path': checkouts.get(path.casefold(), '')})
        if len(rows) < 100:
            break
    projects.sort(key=lambda item: (not item['local_path'], item['path'].casefold()))
    result = {'projects': projects, 'warnings': [], 'account': username}
    if cache:
        try:
            atomic(cache, json_text(result))
        except OSError:
            pass
    return result


def local_checkouts(root):
    """``{gitlab path (casefolded): local folder}`` for every repository checked out under the code roots.

    Built once per request: running ``git remote`` for every GitLab project would mean hundreds of
    subprocesses, while this walks the local folders a single time.
    """
    base = git_root(root)
    if not base:
        return {}
    try:
        folders, _warnings = repositories(base, configuration(root).get('repository_prefixes', []))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    checkouts = {}
    for folder in folders:
        try:
            origin = git(folder, 'remote', 'get-url', 'origin').strip()
        except (OSError, subprocess.SubprocessError):
            continue
        scp = re.fullmatch(r'(?:[^@/:]+@)?([^/:]+):(.+)', origin) if '://' not in origin else None
        project = scp[2] if scp else urlsplit(origin).path.lstrip('/')
        project = project.removesuffix('.git').casefold()
        if project:
            checkouts.setdefault(project, str(folder))
    return checkouts


def gitlab_project(folder, root):
    origin = git(folder, 'remote', 'get-url', 'origin').strip()
    settings = configuration(root)
    hosts = service_hosts(settings.get('gitlab_url'), settings.get('gitlab_aliases', []))
    scp = re.fullmatch(r'(?:[^@/:]+@)?([^/:]+):(.+)', origin) if '://' not in origin else None
    if scp:
        host, project = scp.groups()
    else:
        parsed = urlsplit(origin)
        host = parsed.netloc.rsplit('@', 1)[-1]
        project = parsed.path.lstrip('/')
    if host.casefold() not in hosts:
        raise ValueError('所选仓库的 origin 不属于本机配置的 GitLab。')
    project = project.removesuffix('.git')
    if not re.fullmatch(r'[\w.-]+(?:/[\w.-]+)+', project):
        raise ValueError('无法识别所选仓库的 GitLab 项目。')
    return project


def connect_gitlab(root, folder):
    settings = configuration(root)
    base = service_url(settings.get('gitlab_url'))
    account = settings.get('gitlab_account')
    if not account:
        raise ValueError('请先配置本人 GitLab 用户名。')
    helper = None if settings.get('gitlab_keyring') else settings.get('gitlab_auth_helper')
    if helper:
        path = local_path(root, helper)
        spec = importlib.util.spec_from_file_location('work_task_gitlab_auth', path)
        if not spec or not spec.loader or not path.is_file():
            raise ValueError('找不到本机指定的 GitLab 登录工具。')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        api, _method = module.connect(str(folder))
    else:
        token = os.environ.get('WORK_TASK_GITLAB_TOKEN', '')
        if settings.get('gitlab_keyring'):
            from ai_work_tasks.core.workspace_connections import stored_secret
            token = stored_secret(settings, 'gitlab')
        token_file = settings.get('gitlab_token_file')
        if not token and token_file:
            token = local_path(root, token_file).read_text(encoding='utf-8').strip()
        if not token:
            raise ValueError('请配置本机 GitLab API 凭据。')
        opener = build_opener(SameSiteRedirect())

        def api(path):
            request = Request(base + '/api/v4/' + path, headers={'PRIVATE-TOKEN': token})
            try:
                with opener.open(request, timeout=20) as response:
                    return json.load(response)
            except (OSError, ValueError, ZenTaoError) as error:
                raise ValueError('GitLab API 不可用，请核对连接和权限。') from error

    user = api('user')
    if not isinstance(user, dict) or user.get('username') != account:
        raise ValueError('GitLab 登录账号与本机配置的用户名不匹配。')
    return api


def merge_requests(api, project, version, day, *, gitlab, author, suffixes=('dev',), limit=200):
    """The author's merge requests touching ``version`` (source or target) created up to ``day``.

    Returns a list of ``{'iid', 'url', 'title', 'state', 'delivery', 'source_branch', 'target_branch',
    'created_at', 'updated_at', 'commits', 'project'}`` newest first. ``delivery`` is the domain
    bucket (``delivered`` / ``pending`` / ``rejected`` / ``unknown``): a closed-but-unmerged request is
    ``rejected`` and callers must not use it as a delivery. Commits are read lazily per request (one
    extra API call each) and capped at ``limit`` requests overall.
    """
    prefix = f'projects/{quote(project, safe="")}/merge_requests?'
    until = (day + timedelta(days=1)).isoformat() + 'T00:00:00+08:00'
    rows = []
    for page in range(1, 11):
        params = {
            'author_username': author, 'state': 'all', 'order_by': 'created_at', 'sort': 'desc',
            'created_before': until, 'per_page': 100, 'page': page,
        }
        results = api(prefix + urlencode(params))
        if not isinstance(results, list):
            raise ValueError('GitLab 未返回可用的合并请求。')
        for item in results:
            if item.get('author', {}).get('username') != author:
                continue
            if version and not any(in_version(item.get(key, ''), version, source=True, suffixes=suffixes)
                                   for key in ('source_branch', 'target_branch')):
                continue
            created = datetime.fromisoformat(item['created_at'].replace('Z', '+00:00')).astimezone(TZ).date()
            if created > day:
                continue
            ident = str(item.get('iid', ''))
            if not re.fullmatch(r'[1-9]\d*', ident):
                continue
            rows.append({
                'iid': ident, 'url': f'{gitlab}/{project}/-/merge_requests/{ident}', 'project': project,
                'title': item.get('title') or '', 'description': item.get('description') or '',
                'state': item.get('state') or '',
                'merged_at': item.get('merged_at') or '',
                'source_branch': item.get('source_branch') or '', 'target_branch': item.get('target_branch') or '',
                'created_at': item.get('created_at') or '', 'updated_at': item.get('updated_at') or '',
            })
            if len(rows) >= limit:
                break
        if len(results) < 100 or len(rows) >= limit:
            break
    for row in rows:
        row['delivery'] = delivery_state(row['state'], row['merged_at'])
        try:
            commits = api(f'projects/{quote(project, safe="")}/merge_requests/{row["iid"]}/commits?per_page=100')
            row['commits'] = [{'sha': str(c.get('id', ''))[:12], 'subject': c.get('title') or c.get('message', '')}
                              for c in commits if isinstance(c, dict)] if isinstance(commits, list) else []
        except (ValueError, OSError):
            row['commits'] = []
    return rows


def task_links(root, tasks):
    """Manual commit / merge-request bindings the user made for ``tasks`` (top-level ``links``)."""
    try:
        data = json.loads((Path(root) / '禅道任务.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    links = data.get('links') or {}
    return {task['id']: links.get(task['id']) or {} for task in tasks if links.get(task['id'])}


def owned_deliveries(candidates, tasks, *, manual=None):
    """Assign merged merge requests to the tasks / Bugs that explicitly name them.

    ``candidates`` are rows from :func:`merge_requests` (newest first); ``tasks`` are the finishing
    tasks of one repository / version. A request belongs to a task only when its title, description
    or a commit subject names that task's ZenTao id (or a Bug bound to it); otherwise it is left for
    the user to confirm. Manual bindings (``{'task_id': {'mrs': [...]}}``) are honoured first and
    never downgraded. Returns ``(deliveries, pending)``: ``deliveries`` maps ``task_id -> row`` for
    requests that are merged, ``pending`` lists ``{'iid', 'title', 'url', 'reason'}`` for everything
    that could not be assigned unambiguously.
    """
    deliveries, pending = {}, []
    bugs_of = {}
    for task in tasks:
        for bug in task.get('bugs', ()) or ():
            ident = str((bug or {}).get('id', '') if isinstance(bug, dict) else bug)
            if ident:
                bugs_of.setdefault(ident, []).append(task['id'])
    taken = set()
    for task in tasks:
        bound = [str(item.get('value', '')) for item in ((manual or {}).get(task['id']) or {}).get('mrs', ())
                 if item.get('source') == 'manual']
        for value in bound:
            row = next((c for c in candidates if c['iid'] == value or c['url'] == value), None)
            if row and eligible_delivery(row['state'], row['merged_at']) and task['id'] not in taken:
                deliveries[task['id']] = row
                taken.add(task['id'])
    for row in candidates:
        if not eligible_delivery(row['state'], row['merged_at']):
            continue
        targets = merge_request_targets(row['title'], row.get('description', ''), row.get('commits', ()))
        owners = [t['id'] for t in tasks if t['id'] in targets['tasks'] or any(t['id'] in bugs_of.get(b, ()) for b in targets['bugs'])]
        owners = [owner for owner in owners if owner not in deliveries]
        if len(owners) == 1:
            deliveries[owners[0]] = row
        elif len(owners) > 1:
            # Several finishing tasks are named by one request: the user must pick which one it completes.
            pending.append({'iid': row['iid'], 'title': row['title'], 'url': row['url'], 'tasks': owners,
                            'reason': '合并请求同时引用了多个任务，请确认它完成的是哪一个。'})
        elif not targets['tasks'] and not targets['bugs']:
            # Names no task at all: a candidate for the user, never an automatic finish.
            pending.append({'iid': row['iid'], 'title': row['title'], 'url': row['url'], 'tasks': [t['id'] for t in tasks],
                            'reason': '合并请求没有引用任务编号，请确认它是否属于当前任务。'})
    return deliveries, pending


def generation_blockers(tasks):
    active = [task for task in tasks if task['active']]
    if not active:
        return ['本周还没有可记工时的任务，请先在「我的任务」里同步禅道任务。']
    missing = [f'#{task["id"]}' for task in active
               if task.get('status', '') not in ('done', 'closed', 'cancel') and not has_code_source(task)]
    return ['读取代码前，请为以下任务设置本地项目目录，或关联 GitLab 仓库：' + '、'.join(missing)] if missing else []


def route_match_score(routes, paths):
    lengths = []
    for route in routes:
        static = re.split(r'/(?:[:*]|\[)', route.casefold(), maxsplit=1)[0].rstrip('/')
        if static and re.search(re.escape(static) + r'''(?=$|[/.?#\s"'，。；、）])''', paths):
            lengths.append(len(static))
    return max(lengths, default=0)


def explicit_task_ids(text):
    # A bug number describes the change, not the weekly task that owns it.
    text = BUG_REFERENCE.sub('', text)
    return set(re.findall(r'(?:禅道|任务|task|#)[\s#:：-]*(\d{3,})', text))


# Words that only name the project, the role or the kind of work; they never tell two sibling
# tasks apart (every task of a batch is "前端 … 页面布局优化及业务代码调整").
GENERIC_TERMS = {
    '前端', '后端', '服务端', '移动端', '页面', '相关', '布局', '优化', '业务', '代码', '调整', '功能',
    '问题', '修改', '处理', '完善', '实现', '开发', '需求', '设计', '联调', '测试', '沟通', '修复', '重构',
    '及', '与', '和', '的', '等',
}
# Chinese task words and the directory / file names that carry the same meaning in the repository.
# They let a commit be matched by what it touches even when the tasks share one route.
TERM_ALIASES = {
    '文件仓库': ('file-repository', 'filerepository', 'file_repository', 'warehouse', 'file-repo'),
    '配置库': ('configuration', 'config-library', 'configlibrary', 'version', 'instance'),
    '配置任务': ('tasks', 'task', 'configuration-task'),
    '执行记录': ('execute-records', 'executerecords', 'execution', 'record'),
    '资产管理': ('asset', 'assets'),
    '告警': ('alarm', 'alert'),
    '用户': ('user', 'account'),
    '角色': ('role',),
    '权限': ('permission', 'auth'),
    '日志': ('log', 'logs'),
    '模板': ('template',),
    '模型': ('model',),
    '系统': ('system', 'setting'),
}


def _task_words(task):
    """Business words of one task title: bracket tags and generic work words removed.

    The title is cut at every generic word (相关 / 页面 / 布局 / 优化 …), so only whole business
    phrases survive — 文件仓库, 配置库, 配置任务 — never fragments that straddle two words.
    """
    title = re.sub(r'【.*?】', '', task.get('name', ''))
    words = []
    for group in re.findall(r'[\u4e00-\u9fff]+|[a-zA-Z][a-zA-Z0-9_-]+', title):
        if not re.match(r'[\u4e00-\u9fff]', group):
            if group.casefold() not in GENERIC_TERMS:
                words.append(group.casefold())
            continue
        # Longest generic words first so 相关页面 is removed as one piece.
        pieces = [group]
        for stop in sorted(GENERIC_TERMS, key=len, reverse=True):
            if not re.match(r'[\u4e00-\u9fff]', stop):
                continue
            pieces = [part for piece in pieces for part in piece.split(stop)]
        words.extend(part for part in pieces if len(part) >= 2)
    return list(dict.fromkeys(words))


def task_terms(task, siblings=()):
    """The words that tell ``task`` apart from its sibling tasks.

    Sibling tasks of one batch usually share the project tag and the kind of work ("【Fabricview】
    【前端】…页面布局优化及业务代码调整"); only the business object (文件仓库 / 配置库 / 配置任务)
    differs. Words every sibling shares are dropped because they cannot break a tie.
    """
    mine = _task_words(task)
    if len(siblings) < 2:
        return mine
    shared = set(_task_words(siblings[0]))
    for other in siblings[1:]:
        shared &= set(_task_words(other))
    return [w for w in mine if w not in shared]


def term_score(text, terms):
    """How strongly ``text`` (commit subject + file paths) speaks about the task's business words.

    Chinese words are matched as substrings of the whole text. English aliases are matched against
    whole path segments (``configuration-management/configuration/index.vue`` has the segments
    configuration-management, configuration, index.vue), so a parent folder that merely *contains*
    the alias as a substring does not count for every file below it.
    """
    folded = text.casefold()
    segments = {part for token in re.split(r'[\s]+', folded) for part in re.split(r'[\\/]', token)}
    score = 0
    for word in terms:
        if word in folded:
            score += len(word) * 4
        for alias in TERM_ALIASES.get(word, ()):
            if alias in segments:
                score += len(alias) * 3
    return score


def relevant_task(commit, tasks, scopes=None):
    text = ' '.join((commit['subject'], *commit['files'])).casefold()
    explicit = explicit_task_ids(text)
    if explicit:
        matched = [task for task in tasks if task['id'] in explicit]
        return matched[0] if len(matched) == 1 else None
    if len(tasks) == 1:
        return tasks[0]
    if any(task.get('routes') for task in tasks):
        evidence = [(commit['subject'], tasks)]
        unresolved = [task for task in tasks if not scopes or not scopes.get(task['id'])]
        if unresolved:
            evidence.extend(('/' + file.lstrip('/'), unresolved) for file in commit['files'])
        route_tasks = set()
        for item, candidates in evidence:
            scores = [(route_match_score(task.get('routes', []), item.casefold()), task['id'])
                      for task in candidates]
            highest = max((score for score, _key in scores), default=0)
            if highest:
                route_tasks.update(key for score, key in scores if score == highest)
        if route_tasks:
            tasks = [task for task in tasks if task['id'] in route_tasks]
            if len(tasks) == 1:
                return tasks[0]
    # Last resort: which task's business words does the commit speak about most clearly?
    scores = ranked_by_terms(commit, tasks)
    return scores[0][1] if scores and scores[0][0] > scores[1][0] and scores[0][0] > 0 else None


def ranked_by_terms(commit, tasks):
    """Tasks ordered by how strongly the commit's subject and files match their business words."""
    text = ' '.join((commit['subject'], *commit['files']))
    scores = [(term_score(text, task_terms(task, tasks)), task) for task in tasks]
    scores.sort(key=lambda pair: pair[0], reverse=True)
    return scores


def best_by_route(file, owners, scopes):
    """Task ids whose configured route components contain ``file``; several if they tie."""
    scores = [(component_score(file, scopes.get(key, ())), key) for key in owners]
    highest = max((score for score, _key in scores), default=0)
    matched = [key for score, key in scores if score == highest and score > 0]
    if not matched and len(owners) == 1:
        matched = [owners[0]]
    return matched


def best_by_terms(text, owners, tasks):
    """Task ids whose business words ``text`` matches best; several if they tie or none scores."""
    by_id = {task['id']: task for task in tasks}
    scores = [(term_score(text, task_terms(by_id[key], [by_id[o] for o in owners])), key) for key in owners]
    highest = max((score for score, _key in scores), default=0)
    return [key for score, key in scores if score == highest and highest > 0]


def assign_commit(commit, tasks, scopes, available_files=None):
    """Group files from a shared commit by their uniquely matching task."""
    files_by_task = available_files if available_files is not None else {task['id']: set(commit['files']) for task in tasks}

    def for_task(key):
        return dict(commit, files=[file for file in commit['files'] if file in files_by_task[key]])

    explicit = explicit_task_ids(commit['subject'].casefold())
    if explicit:
        tasks = [task for task in tasks if task['id'] in explicit]
        if len(tasks) == 1:
            return {tasks[0]['id']: for_task(tasks[0]['id'])}
        if not tasks:
            return {}
    else:
        # A repository-wide checkout can see the same SHA as a bound branch.
        bound = [task for task in tasks if (task.get('mapping') or {}).get('version')
                 or task.get('workspace', {}).get('branch')]
        tasks = bound or tasks
    if len(tasks) == 1:
        return {tasks[0]['id']: for_task(tasks[0]['id'])}
    grouped = defaultdict(list)
    ambiguous = []
    for file in commit['files']:
        owners = [task['id'] for task in tasks if file in files_by_task[task['id']]]
        matched = best_by_route(file, owners, scopes)
        if len(matched) != 1:
            # Routes often coincide for sibling tasks (same menu page); what the file *is* still
            # tells them apart: file-repository/ belongs to 文件仓库, tasks/ to 配置任务 …
            matched = best_by_terms(file, owners, tasks) or matched
        if len(matched) == 1:
            grouped[matched[0]].append(file)
        else:
            ambiguous.append(file)
    # Files every task could own (shared styles, components, locales) follow the commit's own
    # wording when it names exactly one task's business object.
    if ambiguous:
        named = [task['id'] for task in tasks if task['id'] in grouped]
        subject = best_by_terms(commit['subject'], [task['id'] for task in tasks], tasks)
        if len(subject) == 1 and (not named or subject == named):
            grouped[subject[0]].extend(ambiguous)
        elif len(named) == 1:
            grouped[named[0]].extend(ambiguous)
        else:
            grouped = {key: files for key, files in grouped.items()}
    if not grouped:
        task = relevant_task(commit, tasks, scopes)
        return {task['id']: for_task(task['id'])} if task else {}
    if len(grouped) == 1:
        key, files = next(iter(grouped.items()))
        return {key: dict(commit, files=files)}
    assignments = {}
    for key, files in grouped.items():
        names = [PurePosixPath(file).name for file in files[:5]]
        details = '、'.join(dict.fromkeys(names))
        if len(files) > 5:
            details += f'等 {len(files)} 个文件'
        work = '调整页面相关文件（' + details + '）'
        assignments[key] = dict(commit, subject=work, files=files)
    return assignments


def hour_units(value):
    return round(float(value or 0) * 100)


def daily_gap(day, logs, rows, target=DAILY_CEILING):
    """Hours that may still be added to the day: by default up to the 10h ceiling, so a day that
    already reached the 8h reference can still be supplemented."""
    logged = sum(hour_units(log['hours']) for log in logs)
    pending = sum(hour_units(row['hours']) for row in rows
                  if row.get('status', 'draft') in ('draft', 'sending')
                  and (not row.get('finished_at') or row['finished_at'].startswith(day.isoformat())))
    return max(0, target * 100 - logged - pending)


def merge_layout_changes(changes):
    groups = defaultdict(list)
    for index, change in enumerate(changes):
        match = LAYOUT_CHANGE.fullmatch(change)
        if match:
            key = re.sub(r'\s+', '', match['subject']).casefold()
            groups[key].append((index, match['subject'], match['detail']))
    for group in groups.values():
        if len(group) < 2:
            continue
        first, subject, _ = group[0]
        details = list(dict.fromkeys(detail for _, _, detail in group))
        changes[first] = '、'.join([subject, *details[:-1]]) + '和' + details[-1]
        for index, _, _ in group[1:]:
            changes[index] = ''
    return filter(None, changes)


def fix_description(part):
    """`fix bug #123 某节点异常` → `处理BUG: 某节点异常`. The bug number lives in ZenTao, not in the prose."""
    match = BUG_LEAD.match(part.strip())
    if not match:
        return part
    detail = match['detail'].strip(' ：:，,；;。-')
    # Without a description there is nothing to say but the number: keep the original wording.
    return '处理BUG: ' + detail if detail else part


def work_content(subjects):
    changes = []
    for subject in subjects:
        for part in re.split(r'[；;。\n]+', subject):
            part = re.sub('^' + COMMIT_PREFIX, '', part.strip(), flags=re.IGNORECASE)
            part = re.sub(r'(?<=\s)' + COMMIT_PREFIX + CHANGE_VERB, '；', part, flags=re.IGNORECASE)
            part = fix_description(part)
            for item in part.split('；'):
                change = item.strip().rstrip('.').rstrip()
                if change:
                    change = change.replace('已经改成', '改为').replace('单图单调接口', '按图表分别调用接口')
                    changes.append(change)
    return '；'.join(merge_layout_changes(list(dict.fromkeys(changes))))


def allocate_hours(candidates, budget, *, minimum=0):
    """Distribute whole hours by weight without exceeding task capacity."""
    ranked = sorted(candidates, key=lambda item: (-item[2], -item[1], item[0]))
    assigned = {key: 0 for key, _, _ in ranked}
    for key, capacity, _ in ranked:
        grant = min(minimum, capacity, budget)
        assigned[key] = grant
        budget -= grant
    for _ in range(budget):
        selected = min(((assigned[key] / weight, key) for key, limit, weight in ranked
                        if assigned[key] < limit), default=None, key=lambda item: item[0])
        if selected is None:
            break
        assigned[selected[1]] += 1
    return assigned


def project_activity(task, day):
    consumed = hour_units(task.get('consumed'))
    remaining = hour_units(task.get('remaining'))
    progress = consumed / (consumed + remaining) if consumed + remaining else 0
    try:
        start = date.fromisoformat(task.get('start') or '')
        end = date.fromisoformat(task.get('deadline') or '')
        if end > start:
            progress = max(progress, (day - start) / (end - start))
    except ValueError:
        pass
    name = task.get('name', '')
    topic = next((word for word in ('表单', '图表', '列表', '接口', '页面') if word in name), '功能')
    if progress < 1 / 3:
        options = (f'确认{topic}需求和验收细节', f'梳理{topic}需求场景，核对交互规则',
                   f'讨论{topic}需求边界和异常场景')
    elif progress < 2 / 3:
        options = (f'核对{topic}实现细节，完善数据校验', f'讨论{topic}联调问题，梳理数据处理',
                   f'梳理{topic}实现逻辑，核对数据异常分支')
    else:
        options = (f'调整{topic}布局和样式细节', f'核对{topic}布局，整理相关交互逻辑',
                   f'梳理{topic}布局及状态展示，优化相关逻辑')
        if topic == '接口':
            options = ('整理接口字段和状态处理', '核对接口边界，梳理错误处理逻辑', '调整接口调用逻辑，核对返回结果')
    index = (day.toordinal() + int(task.get('id') or 0)) % len(options)
    return options[index]


def locked_before(day, logs):
    """Task ids that already have written hours *after* ``day``.

    Hours already sent to ZenTao are history: adding an earlier day for the same task would be
    written with a stale "remaining" and corrupt the task's totals. Such a task may only be
    supplemented on or after its latest written day. ``logs`` must cover every week that may
    hold the task's entries, not just the week being viewed.
    """
    return {log['task_id'] for log in logs if log.get('date', '') > day.isoformat()}


def supplemental_proposals(day, tasks, logs, drafts, history=None, hours=None, ceiling=DAILY_CEILING):
    """``logs`` are the day's written entries (they count towards the day total); ``history`` is
    every written entry of the task across weeks and is only used to spot locked tasks.

    ``hours`` is how much the user asked to add; ``ceiling`` is the day's limit (10, or 12 once the
    user opts in). Without ``hours`` the call tops the day up to the ceiling; with it, the amount is
    still capped by the ceiling and by what the tasks can take.
    """
    room = math.ceil(daily_gap(day, logs, drafts, target=ceiling) / 100)
    budget = room if hours is None else min(room, max(0, int(hours)))
    if not budget:
        return []
    current = defaultdict(list)
    for row in drafts:
        if row['status'] == 'draft':
            current[row['task_id']].append(row)
    blocked = {row['task_id'] for row in drafts if row['status'] == 'sending' or
               (row['status'] == 'written' and row.get('mode') == 'finish')}
    blocked |= locked_before(day, logs if history is None else history)
    logged = {log['task_id'] for log in logs}
    candidates = []
    for task in tasks:
        key = task['id']
        if key in blocked or task.get('status') not in FINISHABLE:
            continue
        start = task.get('start') or ''
        if start > day.isoformat():
            continue
        pending = current.get(key, [])
        if any(row.get('finished_at') and not row['finished_at'].startswith(day.isoformat()) for row in pending):
            continue
        capacity = (hour_units(task.get('remaining')) - sum(hour_units(row['hours']) for row in pending)) // 100
        if capacity <= 0:
            continue
        size = sum(row.get('code_size', 0) for row in pending)
        weight = math.sqrt(capacity) * (1 + math.log1p(size / 40))
        if pending or key in logged:
            weight *= 2
        candidates.append((key, capacity, weight))
    ranked = sorted(candidates, key=lambda item: (-item[2], -item[1], item[0]))
    slots = max(0, MAX_DRAFT_ROWS - sum(map(len, current.values())))
    new_rows = [item for item in ranked if item[0] not in current][:slots]
    eligible = [item for item in ranked if item[0] in current] + new_rows
    allocated = allocate_hours(eligible, budget, minimum=1 if budget == 1 else 0)
    return [dict(task_id=task['id'], hours=allocated[task['id']], work=project_activity(task, day))
            for task in tasks if allocated.get(task['id'])]


def change_groups(commits):
    """Keep follow-up commits for the same bug or description together."""
    groups = defaultdict(list)
    for commit in sorted(commits, key=lambda item: item.get('time', '')):
        subject = work_content([commit['subject']])
        # The bug number is read from the raw subject: work_content() moves it out of the prose.
        bug = BUG_REFERENCE.search(commit['subject']) or BUG_LEAD.match(commit['subject'])
        groups[('bug', bug[1]) if bug else ('work', subject)].append(commit)
    return list(groups.values())


def code_stats(commits):
    files = {file for item in commits for file in item['files']}
    lines = sum(item.get('changes', {}).get(file, 0) for item in commits for file in item['files'])
    return len(files), lines, lines + 12 * len(files)


def code_rows(task, groups, hours, slots):
    # Split only substantial batches. Put any extra hours in the later rows.
    count = min(slots, max(1, len(groups) // 2), max(1, hours // 2), 3)
    for i in range(count):
        batch = groups[i * len(groups) // count:(i + 1) * len(groups) // count]
        commits = [item for group in batch for item in group]
        files, lines, size = code_stats(commits)
        work = work_content(item['subject'] for item in commits) or task['name']
        basis = f'Git：{files} 个文件，增删 {lines} 行。提交：' + '、'.join(item['commit'] for item in commits[:12])
        if len(commits) > 12:
            basis += f' 等 {len(commits)} 条'
        if len(work) > 600:
            basis += '。内容超过 600 字，已截断，请核对提交'
        yield dict(task_id=task['id'], work=work[:600], hours=hours // count + int(i >= count - hours % count),
                   basis=basis + '。本次工时为估算，请核对。', code_size=size)


def proposals(root, day, tasks, logs, existing, *, connect=connect_gitlab):
    settings = configuration(root)
    suffixes = settings.get('branch_suffixes', ['dev'])
    groups = defaultdict(list)
    for task in tasks:
        if task.get('status') in FINISHABLE and has_code_source(task):
            mapping = task.get('mapping') or {}
            version = mapping.get('version') if mapping else task.get('workspace', {}).get('branch')
            groups[(mapping.get('repo', ''), version or '', task.get('local_path') or '')].append(task)
    rows = []
    notes = []
    api = None
    assigned = defaultdict(list)
    evidence_by_commit = {}
    commit_tasks = defaultdict(dict)
    commit_scopes = defaultdict(lambda: defaultdict(set))
    available_files = defaultdict(lambda: defaultdict(set))
    logged_tasks = {log['task_id'] for log in logs}
    deliveries = {}
    for (repo, version, local_path), grouped in groups.items():
        source = local_path or repo
        names = f'{source} · {version}' if version else source
        try:
            if local_path:
                _directory, folder, project_path = local_project(local_path)
            else:
                folder, project_path = repo_catalog(repo, root=root), ''
            path_options = {'project_path': project_path} if project_path else {}
            revision = 'HEAD'
            matching = None
            if version:
                refs = refs_for(folder)
                matching = [ref for ref, name in refs.items() if in_version(name, version)]
                if not matching:
                    raise ValueError('本机没有对应的版本引用。')
                revision = next((ref for ref in matching if refs[ref] == version), matching[0])
            evidence = read_repo(folder, git_root(root) or folder, *identity(root, folder), day, matching, **path_options)
        except (OSError, subprocess.SubprocessError, ValueError):
            notes.append(f'{names} 的本地记录暂不可读。请核对本地项目目录、仓库和分支。')
            continue
        try:
            configured = {route for task in grouped for route in task.get('routes', ())}
            by_route = route_component_scopes(folder, revision, configured, **path_options) if evidence['commits'] else {}
        except (OSError, subprocess.SubprocessError):
            by_route = {}
            notes.append(f'{names} 的菜单路由暂不可读，请核对相关提交。')
        for commit in evidence['commits']:
            sha = commit['commit']
            known = evidence_by_commit.setdefault(sha, dict(commit, changes={}))
            known['files'] = list(dict.fromkeys(known['files'] + commit['files']))
            known['changes'].update(commit.get('changes', {}))
            commit_tasks[sha].update((task['id'], task) for task in grouped)
            for task in grouped:
                available_files[sha][task['id']].update(commit['files'])
                for route in task.get('routes', ()):
                    commit_scopes[sha][task['id']].update(by_route.get(route, ()))
        if evidence['working_tree']:
            notes.append(f'{source} 有未提交改动，日期和归属待核对。')
        finishing = [task for task in grouped if finish_date(task) == day]
        if finishing:
            try:
                delivery_repo = repo_catalog(repo, root=root) if repo and local_path else folder
                if api is None:
                    api = connect(root, delivery_repo)
                candidates = merge_requests(api, gitlab_project(delivery_repo, root), version, day,
                                            gitlab=service_url(settings.get('gitlab_url')),
                                            author=settings.get('gitlab_account'), suffixes=suffixes, limit=40)
                found, waiting = owned_deliveries(candidates, finishing, manual=task_links(root, finishing))
            except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError):
                found, waiting = {}, []
            deliveries.update(found)
            for item in waiting:
                notes.append(f'{names} 的合并请求 !{item["iid"]}「{item["title"][:30]}」{item["reason"]}')
            if not found and not waiting:
                notes.append(f'{names} 暂无可核验的本人已合并请求，请核对版本与交付物。')
    unassigned = []
    for sha, commit in evidence_by_commit.items():
        assignments = assign_commit(commit, list(commit_tasks[sha].values()), commit_scopes[sha], available_files[sha])
        for key, evidence in assignments.items():
            assigned[key].append(evidence)
        if not assignments:
            unassigned.append(commit['subject'])
    existing_tasks = {row['task_id']: row for row in existing}
    code = {}
    candidates = []
    for task in tasks:
        key = task['id']
        if key in existing_tasks or key in logged_tasks or not assigned[key]:
            continue
        commits = assigned[key]
        files, lines, size = code_stats(commits)
        if not files:
            continue
        changes = change_groups(commits)
        code[key] = (changes, lines, files, size)
        capacity = max(0, hour_units(task.get('remaining')) // 100)
        estimate = min(4, max(1, math.ceil(size / 80)))
        if len(changes) >= 4 and key not in deliveries:
            estimate = min(DAILY_TARGET, max(len(changes), math.ceil(size / 80)))
        limit = min(capacity, estimate)
        if limit:
            weight = (1 + math.sqrt(size / 40)) * (1 + math.sqrt(capacity / 8))
            candidates.append((key, limit, weight))
    # Generating a draft aims at the 8h reference; only "补充工时" may go on up to the 10h ceiling.
    planned = allocate_hours(candidates, math.ceil(daily_gap(day, logs, existing, target=DAILY_TARGET) / 100), minimum=1)
    slots = MAX_DRAFT_ROWS - sum(row['status'] == 'draft' for row in existing)
    reserved = set(deliveries) | {key for key, hours in planned.items() if hours}
    for task in tasks:
        key = task['id']
        existing_row = existing_tasks.get(key)
        can_finish = key in deliveries and (not existing_row or
                     (existing_row['status'] == 'written' and existing_row.get('mode') != 'finish'))
        if len(rows) >= slots:
            if can_finish or planned.get(key):
                notes.append(f'草稿已达 {MAX_DRAFT_ROWS} 条上限，请核对未生成的任务。')
            continue
        reserved.discard(key)
        changes, lines, files, size = code.get(key, ([], 0, 0, 0))
        guess = planned.get(key, 0)
        git_basis = f'Git：{files} 个文件，增删 {lines} 行。' if changes else ''
        if can_finish:
            delivery = deliveries[key]
            rows.append(dict(task_id=key, mode='finish', work='完成', hours=guess, code_size=size,
                             finished_at=day.isoformat() + ' 19:00', review_url=delivery['url'],
                             review_id=delivery.get('id', ''), review_title=delivery.get('title', ''),
                             ai=80, basis=('交付物取此分支范围内本人已合并的请求' + (f' !{delivery["id"]}' if delivery.get('id') else '') + '。'
                                           if (task.get('mapping') or {}).get('version')
                                           else '交付物取此仓库内本人已合并的请求。') +
                             git_basis + ('本次耗时为估算，请核对。' if guess else '请核对是否有额外实际耗时。')))
        elif guess:
            available = max(1, slots - len(rows) - len(reserved))
            rows.extend(code_rows(task, changes, guess, available))
    if unassigned:
        notes.append('以下提交还不能唯一对应任务，请核对：' + '；'.join(unassigned[:8]))
    if not rows and not existing:
        notes.insert(0, '当前没有可归属到任务的代码提交或交付物。')
    return rows, '\n'.join(dict.fromkeys(notes))[:1800]
