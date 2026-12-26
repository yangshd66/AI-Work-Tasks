"""Match weekly tasks to local Git versions and prepare drafts without writing ZenTao."""
import hashlib
import importlib.util
import json
import math
import os
import re
import ssl
import subprocess
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener

from .company import addresses, bound_settings, current as company_snapshot, reject_identity
from .runtime import TZ, atomic, configuration, json_text, local_path, service_hosts, service_url
from .work_task_evidence import git, git_root, identity, local_project, read_repo, repositories
from .work_task_routes import component_score, route_component_scopes

from .zentao_tasks import SameSiteRedirect, ZenTaoError
FINISHABLE = {'wait', 'doing', 'pause', 'suspend'}
DAILY_TARGET = 8       # the reference load for a day; below it the page nudges to supplement
DAILY_CEILING = 10     # hours may still be supplemented up to here; beyond it only a warning is shown
DAILY_EXTENDED = 12    # opt-in ceiling for the rare long day; the page offers it only on request
MAX_DRAFT_ROWS = 30
BRANCH_PREFIXES = ('refs/heads/', 'refs/remotes/origin/')
COMMIT_PREFIX = r'(?:task|fix)(?:\([^()\r\n]+\))?!?(?:\s*[:：]\s*|[ \t]+)'
BUG_REFERENCE = re.compile(r'(?:bug|缺陷|问题)\s*[:：-]?\s*#\s*(\d+)', re.I)
# A commit that leads with the bug it fixes: "fix bug #100001 某节点异常", "BUG: 100001 某页面空白",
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


# ZenTao task types that deliver no code: the finish form needs no merge request for them. ``devel``
# (开发) and anything unknown keep the delivery check, so a mis-typed or unrecognized task can
# never skip GitLab verification. The type is read from the ZenTao record itself (``task_type_raw``
# is only ever set by the ZenTao client), never from a request body.
NON_CODE_TYPES = frozenset({'design', 'test', 'study', 'discuss', 'affair', 'misc', 'story', 'install',
                            'ui', 'product', 'qa'})


def non_code_task(task):
    """True only when ZenTao itself marks the task as a non-code type.

    Any value the client could have posted is ignored: only ``task_type_raw`` from the synced ZenTao
    record counts, and only when it is one of the known non-code types.
    """
    kind = str(task.get('task_type_raw') or '').strip().casefold()
    return kind in NON_CODE_TYPES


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
        gitlab = service_url(addresses(root)['gitlab_url'])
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


class GitLabOffline(ValueError):
    """Only transport failures may fall back to a previously verified identity."""


class GitLabDenied(ValueError):
    """Rejected credentials or repository permissions, never a cache hit."""


def gitlab_token(root, settings):
    if settings.get('gitlab_keyring'):
        from .workspace_connections import stored_secret
        return stored_secret(settings, 'gitlab')
    token = os.environ.get('WORK_TASK_GITLAB_TOKEN', '')
    if not token and settings.get('gitlab_token_file'):
        token = local_path(root, settings['gitlab_token_file']).read_text(encoding='utf-8').strip()
    return token


def gitlab_auth_headers(token, settings=None):
    """Send one GitLab auth header: Bearer for OAuth tokens, PRIVATE-TOKEN otherwise."""
    if (settings or {}).get('gitlab_auth') == 'oauth':
        return {'Authorization': 'Bearer ' + token}
    return {'PRIVATE-TOKEN': token}


def gitlab_api(root, settings=None, *, token=None):
    """GET-only GitLab client. Never follow a redirect carrying the token off site."""
    if settings is None:
        settings = bound_settings(root, 'gitlab')
    if not settings.get('gitlab_url'):
        return None
    base = service_url(settings['gitlab_url'], service='gitlab')
    token = token if token is not None else gitlab_token(root, settings)
    if not token:
        return None
    opener = build_opener(SameSiteRedirect())
    headers = gitlab_auth_headers(token, settings)

    def api(path):
        request = Request(base + '/api/v4/' + path, headers=headers)
        try:
            with opener.open(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code in (401, 403, 404):
                raise GitLabDenied('GitLab 认证失败或无访问权限。') from error
            if error.code in (408, 429) or 500 <= error.code <= 599:
                raise GitLabOffline('GitLab 服务暂不可用。') from error
            raise ValueError('GitLab 请求失败，请核对配置和权限。') from error
        except (URLError, OSError, HTTPException) as error:
            if isinstance(getattr(error, 'reason', error), ssl.SSLError):
                raise GitLabDenied('GitLab 证书验证失败。') from error
            raise GitLabOffline('无法连接 GitLab。') from error
        except (ValueError, ZenTaoError) as error:
            raise ValueError('GitLab 响应无效，请核对站点。') from error
    api.credential_id = hashlib.sha256(token.encode()).hexdigest()
    return api


def checked_user(root, api, account, snapshot):
    try:
        user = api('user')
        if (not isinstance(user, dict) or not user.get('username') or user.get('state', 'active') != 'active'
                or (account and user['username'] != account)
                or (snapshot.user and any(user.get(k) != v for k, v in snapshot.user.items()))):
            raise GitLabDenied('GitLab 登录身份已变化，请刷新公司配置。')
    except GitLabDenied:
        reject_identity(root, snapshot)
        raise
    return user


def gitlab_repositories(root, refresh=False):
    """Authorize before reading the ten-minute membership cache, even on a warm start."""
    try:
        snapshot = company_snapshot(root)
        settings = configuration(root)
        api = gitlab_api(root)
        if not api:
            return {'projects': [], 'warnings': ['尚未配置 GitLab 凭据，无法读取仓库列表。请先在「连接设置」里登录 GitLab。']}
        user = checked_user(root, api, settings.get('gitlab_account'), snapshot)
        username = user['username']
        if configuration(root) != settings or snapshot.scope != company_snapshot(root).scope:
            raise ValueError('连接设置已变化，请重新加载。')
    except (ValueError, OSError) as error:
        return {'projects': [], 'warnings': [str(error)]}
    credential_id = getattr(api, 'credential_id', '')
    scope = [snapshot.source, settings.get('gitlab_url'), user.get('id'), username,
             credential_id if isinstance(credential_id, str) else '', settings.get('git_root'),
             settings.get('git_roots'), os.environ.get('WORK_TASK_GIT_ROOT')]
    key = hashlib.sha256(json_text(scope).encode()).hexdigest()
    cache = local_path(root, f'.cache/gitlab-projects/{key}.json') if root else None
    if cache and not refresh:
        try:
            if time.time() - cache.stat().st_mtime < 600:
                data = json.loads(cache.read_text(encoding='utf-8'))
                if isinstance(data, dict) and data.get('account') == username:
                    return dict(data, cached=True)
        except (OSError, ValueError):
            pass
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
    hosts = service_hosts(addresses(root)['gitlab_url'], configuration(root).get('gitlab_aliases', []))
    for folder in folders:
        try:
            origin = git(folder, 'remote', 'get-url', 'origin').strip()
        except (OSError, subprocess.SubprocessError):
            continue
        scp = re.fullmatch(r'(?:[^@/:]+@)?([^/:]+):(.+)', origin) if '://' not in origin else None
        host = scp[1] if scp else urlsplit(origin).netloc.rsplit('@', 1)[-1]
        if host.casefold() not in hosts:
            continue
        project = scp[2] if scp else urlsplit(origin).path.lstrip('/')
        project = project.removesuffix('.git').casefold()
        if project:
            checkouts.setdefault(project, str(folder))
    return checkouts


def gitlab_project(folder, root):
    origin = git(folder, 'remote', 'get-url', 'origin').strip()
    settings = configuration(root)
    hosts = service_hosts(addresses(root)['gitlab_url'], settings.get('gitlab_aliases', []))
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
    settings = bound_settings(root, 'gitlab')
    service_url(settings.get('gitlab_url'))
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
        api = gitlab_api(root, settings)
        if not api:
            raise ValueError('请配置本机 GitLab API 凭据。')

    checked_user(root, api, account, company_snapshot(root))
    return api


def latest_delivery(api, project, version, day, *, gitlab, author, suffixes=('dev',)):
    prefix = f'projects/{quote(project, safe="")}/merge_requests?'
    until = (day + timedelta(days=1)).isoformat() + 'T00:00:00+08:00'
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
            if re.fullmatch(r'[1-9]\d*', ident):
                return {'url': f'{gitlab}/{project}/-/merge_requests/{ident}', 'id': ident}
        if len(results) < 100:
            break
    return None


def generation_blockers(tasks):
    active = [task for task in tasks if task['active']]
    if not active:
        return ['本周还没有任务，请先导入禅道任务。']
    # A task ZenTao types as non-code (UI / 测试 / 研究 …) has no code to read, so it never blocks
    # the daily draft with a "set a local directory" nag; development tasks still do.
    missing = [f'#{task["id"]}' for task in active
               if task.get('status', '') not in ('done', 'closed', 'cancel')
               and not has_code_source(task) and not non_code_task(task)]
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

    Sibling tasks of one batch usually share the project tag and the kind of work ("【DemoShop】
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
    settings = addresses(root)
    suffixes = configuration(root).get('branch_suffixes', ['dev'])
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
        finishing = [task for task in grouped if not non_code_task(task) and finish_date(task) == day]
        if finishing:
            try:
                delivery_repo = repo_catalog(repo, root=root) if repo and local_path else folder
                if api is None:
                    api = connect(root, delivery_repo)
                delivery = latest_delivery(api, gitlab_project(delivery_repo, root), version, day,
                                           gitlab=service_url(settings.get('gitlab_url')),
                                           author=settings.get('gitlab_account'), suffixes=suffixes)
            except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError):
                delivery = None
            if delivery:
                deliveries.update((task['id'], delivery) for task in finishing)
            else:
                notes.append(f'{names} 暂无可核验的本人合并请求，请核对版本与交付物。')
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
                             ai=80, basis=('交付物取此分支范围内最新的本人合并请求。' if (task.get('mapping') or {}).get('version')
                                          else '交付物取此仓库内最新的本人合并请求。') +
                             git_basis + ('本次耗时为估算，请核对。' if guess else '请核对是否有额外实际耗时。')))
        elif guess:
            available = max(1, slots - len(rows) - len(reserved))
            rows.extend(code_rows(task, changes, guess, available))
    if unassigned:
        notes.append('以下提交还不能唯一对应任务，请核对：' + '；'.join(unassigned[:8]))
    if not rows and not existing:
        notes.insert(0, '当前没有可归属到任务的代码提交或交付物。')
    return rows, '\n'.join(dict.fromkeys(notes))[:1800]
