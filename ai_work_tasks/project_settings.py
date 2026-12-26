"""Resolve personal, project and task settings without copying defaults to weekly records.

A project may touch several *sides* (前端 / 后端). The frontend side keeps the original flat
fields so existing data needs no migration; the backend side is a list of repositories because
projects can include several microservices. ``resolve`` flattens the side the task asked for
back into the same keys every consumer (AI prompt, hour attribution, Git inspection) already reads.

Branches belong to sub projects and tasks, never to a main project: a project registers *which*
repositories exist (技术栈 / 本地目录 / GitLab), sub projects and tasks pick the branch to work on.
"""
import json
import re
from urllib.parse import urlsplit

from . import company
from .admin_session import AccessDenied
from .company_config import EMPLOYEES
from .runtime import atomic, json_text

SIDES = ('frontend', 'backend')
SIDE_NAMES = {'frontend': '前端', 'backend': '后端'}
# Company-wide stacks, mirrored by STACKS in workspace-projects.js: the fallback when neither the
# project, its parent nor the personal defaults names one.
DEFAULT_STACKS = {'frontend': 'Vue 3 · Element Plus · Three.js', 'backend': 'Java 17 · Spring Boot'}
PROFILE = {'release': 100, 'local_path': 2000, 'branch': 180, 'gitlab': 1500, 'stack': 200,
           'ide': 100, 'rules': 6000, 'model': 100, 'tool': 20}
STORY = {'requirement': 24000, 'design': 8000, 'acceptance': 8000}
# Per-repository keys of a backend entry; ``stack``/``rules`` are shared by the whole side.
# ``branch`` is kept for data written before branches moved to sub projects and tasks.
REPO = {'name': 100, 'local_path': 2000, 'gitlab': 1500}
BACKEND = {'stack': 200, 'rules': 6000}
# One bound repository of a project. ``side`` is frontend or backend; ``path`` is the GitLab
# project path (demo/shop-ui) so the block can be re-connected even when the local folder moves.
# ``note`` replaces the old per-side 开发约定: what this repository is for, in one line.
REPOSITORY = {'id': 64, 'side': 20, 'name': 100, 'path': 400, 'url': 1500, 'local_path': 2000,
              'branch': 180, 'note': 6000}
MAX_REPOSITORIES = 12


def normalize_repositories(raw, side_filter=None, resolve_folder=None):
    """Validate the ``repositories`` list posted by the project dialog.

    Each block needs a GitLab path, a local checkout or a link to be usable; empty blocks are dropped.
    ``note`` is the per-repository remark (what this repository is for). A block whose ``local_path``
    is set must point at an existing folder; ``resolve_folder`` is injected so tests can stub the check.
    """
    if resolve_folder is None:
        from .work_task_evidence import local_project as resolve_folder

    if not isinstance(raw, list):
        raise ValueError('请检查仓库配置。')
    if len(raw) > MAX_REPOSITORIES:
        raise ValueError(f'一个项目最多绑定 {MAX_REPOSITORIES} 个仓库。')
    blocks, seen_paths, seen_folders = [], set(), set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError('请检查仓库配置。')
        block = {k: (item.get(k) or '') for k in REPOSITORY}
        block['side'] = block['side'] if block['side'] in SIDES else 'frontend'
        if side_filter and block['side'] not in side_filter:
            continue
        if not (block['path'] or block['local_path'] or block['url']):
            continue
        block['name'] = block['name'].strip() or block['path'].rsplit('/', 1)[-1] or '仓库'
        if block['path'] and not re.fullmatch(r'[\w.-]+(?:/[\w.-]+)+', block['path']):
            raise ValueError(f'仓库 {block["name"]} 的 GitLab 路径不正确。')
        if block['path'].casefold() in seen_paths:
            raise ValueError(f'仓库 {block["name"]} 重复绑定。')
        if block['path']:
            seen_paths.add(block['path'].casefold())
        if block['url']:
            url = urlsplit(block['url'])
            if url.scheme not in ('http', 'https') or not url.hostname:
                raise ValueError(f'仓库 {block["name"]} 的 GitLab 链接不正确。')
        if block['branch'] and not re.fullmatch(r'[\w./-]+', block['branch']):
            raise ValueError(f'请检查仓库 {block["name"]} 的分支名称。')
        if block['local_path']:
            block['local_path'] = str(resolve_folder(block['local_path'])[0])
            if block['local_path'] in seen_folders:
                raise ValueError(f'仓库 {block["name"]} 的本地目录与其他仓库重复。')
            seen_folders.add(block['local_path'])
        blocks.append(block)
    return blocks


class WorkspaceView(dict):
    """A disposable overlay. Only explicitly personal fields can reach workspace.json."""

    def __init__(self, personal, snapshot):
        super().__init__(personal)
        self.snapshot = snapshot
        self.personal_role = personal.get('role') if personal.get('role') in EMPLOYEES else ''
        self['role'] = snapshot.member.get('role', '') if snapshot.locked else self.personal_role
        self['profiles'] = dict(personal.get('profiles', {}))
        self.setdefault('tasks', {})
        self.originals = {}
        self.namespace = company.digest([snapshot.source, snapshot.user])
        self.overlay()

    def overlay(self):
        snapshot = self.snapshot
        profiles = self['profiles']
        projects = snapshot.config.get('projects', [])
        overrides = self.get('company_overrides', {}).get(self.namespace, {})
        for source in projects:
            ident = source['id']
            original = self.originals.setdefault(ident, profiles.get(ident))
            personal = original or {}
            custom = overrides.get(ident, {})
            project = dict.fromkeys(PROFILE, '')
            project.update(repositories=[], release='', parent_id='', zentao_id='', zentao_execution_id='',
                           start='', end='', status='')
            project.update(source)
            project.update(company=True, stories=custom.get('stories', personal.get('stories', [])),
                           revision=company.digest([snapshot.version, source, custom, personal]))
            for key in ('tool', 'model', 'ide', 'stack', 'branch'):
                project[key] = custom.get(key) or personal.get(key) or project[key]
            project['personal_rules'] = custom.get('rules', personal.get('rules', ''))
            repositories = []
            for repo in project['repositories']:
                path = repo['path']
                url = snapshot.source['gitlab_url'] + '/' + path
                old = next((r for r in personal.get('repositories', [])
                            if r.get('url') == url or (not r.get('url') and r.get('path') == path)), {})
                folder = custom.get('folders', {}).get(path, old.get('local_path', ''))
                repositories.append(dict(repo, name=repo.get('name') or path.rsplit('/', 1)[-1],
                                         url=url, local_path=folder))
            project['repositories'] = repositories
            if not project.get('sides') and repositories and not project['parent_id']:
                project['sides'] = [side for side in SIDES if any(r['side'] == side for r in repositories)]
            profiles[ident] = project

    def write(self, path):
        if self.get('role') == 'admin':
            raise AccessDenied('管理会话不能写入个人工作区。')
        record = dict(self, profiles=dict(self['profiles']))
        if self.snapshot.locked:
            record['role'] = self.personal_role
        if record['role'] not in EMPLOYEES:
            record['role'] = ''
        for ident, original in self.originals.items():
            record['profiles'].pop(ident, None)
            if original is not None:
                record['profiles'][ident] = original
        if self.migrating:
            # Preserve the exact pre-migration bytes, including unknown legacy fields.
            backup = path.with_name('workspace.before-' + company.digest(self.raw)[:16] + '.json')
            if not backup.exists():
                atomic(backup, self.raw)
        atomic(path, json_text(record))


def read_workspace(root, snapshot=None):
    try:
        raw = (root / 'workspace.json').read_bytes().decode('utf-8')
        personal = json.loads(raw)
    except FileNotFoundError:
        raw, personal = '', {}
    migrating = personal.get('role') == 'admin'
    for project in personal.get('profiles', {}).values():
        if isinstance(project, dict) and not project.get('repositories'):
            migrate_repositories(project)
            migrating = migrating or bool(project.get('repositories'))
    result = WorkspaceView(personal, snapshot or company.current(root))
    result.raw = raw if migrating else ''
    result.migrating = migrating
    return result


def migrate_repositories(project):
    """Turn the flat frontend fields and the backend ``repos`` list into ``repositories`` blocks.

    Idempotent: a project that already has blocks is left alone. Blocks keep the old per-side
    开发约定 as their ``note``, so nothing the user wrote is lost.
    """
    if project.get('repositories'):
        return project
    blocks = []
    if project.get('local_path') or project.get('gitlab'):
        blocks.append({'id': 'fe-' + (project.get('id') or 'main'), 'side': 'frontend',
                       'name': project.get('project') or '前端', 'path': '', 'url': project.get('gitlab', ''),
                       'local_path': project.get('local_path', ''), 'branch': '',
                       'note': project.get('rules', '')})
    for i, repo in enumerate((project.get('backend') or {}).get('repos', [])):
        if not isinstance(repo, dict) or not (repo.get('local_path') or repo.get('gitlab')):
            continue
        blocks.append({'id': f'be-{project.get("id") or "main"}-{i}', 'side': 'backend',
                       'name': repo.get('name') or '后端', 'path': '', 'url': repo.get('gitlab', ''),
                       'local_path': repo.get('local_path', ''), 'branch': repo.get('branch', ''),
                       'note': ''})
    if blocks:
        project['repositories'] = blocks
    return project


def repositories_of(project):
    """Usable repository blocks of a project (a block needs a GitLab path or a local checkout)."""
    migrate_repositories(project)
    return [r for r in project.get('repositories', [])
            if isinstance(r, dict) and (r.get('path') or r.get('local_path') or r.get('url'))]


def side_repositories(project, side):
    return [r for r in repositories_of(project) if r.get('side') == side]


def profile_missing(project, local=None):
    """Required fields of a project that are still empty, as short labels.

    Mirrors what ``profile-save`` refuses: a name, a side, and at least one repository per side.
    Sub projects additionally need the ZenTao binding and a parent. Archived projects are complete
    by definition. The UI shows a red dot wherever this list is not empty.
    """
    if project.get('status') in ('archived', 'done'):
        return []
    missing = []
    if not (project.get('project') or '').strip():
        missing.append('项目名称')
    if project.get('parent_id'):
        if not str(project.get('zentao_id') or '').strip():
            missing.append('禅道项目')
    sides = sides_of(project, local)
    if not sides:
        missing.append('涉及端')
    # Repositories are the main project's job: a sub project inherits them and only picks branches,
    # so a gap there is reported on the main project, not repeated on every sub project.
    if not project.get('parent_id'):
        for side in sides:
            if not side_repositories(project, side):
                missing.append(f'{SIDE_NAMES.get(side, side)}仓库')
    return missing


def sides_of(project, local=None):
    """Projects saved before sides existed only carried a frontend checkout.

    Sub projects without their own selection follow the main project's sides.
    """
    value = project.get('sides')
    if isinstance(value, list) and value:
        return [s for s in SIDES if s in value]
    parent = (local or {}).get('profiles', {}).get(project.get('parent_id')) if project.get('parent_id') else None
    if parent:
        return sides_of(parent, local)
    return ['frontend']


def project_for(local, task):
    profiles = local['profiles']
    work = task.get('workspace', {})
    if work.get('profile_id'):
        return profiles.get(work['profile_id'], {})
    upstream = str(task.get('project_id') or '')
    candidates = [p for p in profiles.values() if upstream and p.get('zentao_id') == upstream]
    if any(p.get('company') for p in candidates):
        candidates = [p for p in candidates if p.get('company')]
    if not candidates:
        candidates = [p for p in profiles.values() if p['project'] == task.get('project')
                      and not (upstream and p.get('zentao_id'))]
    if len(candidates) > 1 and work.get('release'):
        candidates = [p for p in candidates if p['release'] == work['release']]
    return candidates[0] if len(candidates) == 1 else {}


def side_repos(project, side):
    """Repositories of one side.

    Repository blocks are the source of truth; the flat frontend checkout and the backend ``repos``
    list are the older shape and are read only when a project has no blocks yet. Placeholder rows
    (no checkout and no link) are skipped so tasks only pick usable ones.
    """
    blocks = side_repositories(project, side)
    if blocks:
        return blocks
    if side == 'backend':
        return [r for r in (project.get('backend') or {}).get('repos', [])
                if isinstance(r, dict) and (r.get('local_path') or r.get('gitlab'))]
    return [project] if project.get('local_path') or project.get('gitlab') else []


def find_repo(repos, work):
    """Resolve a stable selection. Never fall back to a position when that selection disappears."""
    wanted = str(work.get('repo_id') or '').strip()
    if wanted:
        matches = [r for r in repos if r.get('id') == wanted
                   or (r.get('path') or '').casefold() == wanted.casefold()]
        return (matches[0], False) if len(matches) == 1 else ({}, True)
    folder = str(work.get('local_path') or '').rstrip('/')
    link = str(work.get('gitlab') or '').rstrip('/').casefold()
    for repo in repos:
        url = str(repo.get('url') or repo.get('gitlab') or '').rstrip('/').casefold()
        if (folder and str(repo.get('local_path') or '').rstrip('/') == folder) or (link and url == link):
            return repo, False
    if 'repo_index' in work:
        try:
            index = int(work['repo_index'])
        except (TypeError, ValueError):
            return {}, True
        if 0 <= index < len(repos):
            return repos[index], False
        # Legacy tasks store zero even on a project with no repositories.
        return {}, bool(index or repos)
    return {}, False


def effective_repos(project, parent, side):
    """Return the same inherited rows to both the task resolver and the repository picker."""
    def blocks(profile):
        rows = []
        for source in side_repos(profile, side):
            url = source.get('url') or source.get('gitlab') or ''
            key = (source.get('path') or url or source.get('local_path') or '').rstrip('/')
            # Two GitLab groups may both have a repository named "web".
            ident = source.get('id') or company.digest([side, key])
            rows.append(dict(source, side=side, url=url, id=ident))
        return rows

    own = blocks(project)
    if not parent:
        return own
    inherited = blocks(parent)
    if side == 'backend' and not project.get('company'):
        # Old child records encode the inherited branches as a positional list.
        legacy = (project.get('backend') or {}).get('repos', [])
        for base, override in zip(inherited, legacy):
            if isinstance(override, dict) and not (override.get('local_path') or override.get('gitlab')):
                base['branch'] = override.get('branch') or base.get('branch', '')
    for child in own:
        key = child.get('path') or child['id']
        base, missing = find_repo(inherited, {'repo_id': key})
        if missing:
            inherited.append(child)
        else:
            for name in ('branch', 'note', 'local_path'):
                if child.get(name):
                    base[name] = child[name]
    return inherited


def resolve(local, task):
    work = task.get('workspace', {})
    project = project_for(local, task)
    story = next((s for s in project.get('stories', []) if s['id'] == work.get('story_id')), {})
    shared = local.snapshot.config if isinstance(local, WorkspaceView) else {}
    defaults = dict(shared.get('defaults', {}))
    personal = local.get('defaults', {})
    backend_defaults = dict(defaults.get('backend', {}))
    backend_defaults.update({k: v for k, v in personal.get('backend', {}).items() if v})
    defaults.update({k: v for k, v in personal.items() if v})
    defaults['backend'] = backend_defaults
    # Sub projects inherit unset fields from their main project, then personal defaults.
    parent = local['profiles'].get(project.get('parent_id'), {}) if project else {}
    values = {k: project.get(k) or parent.get(k) or defaults.get(k) or '' for k in PROFILE}
    values['tool'] = values['tool'] or 'codex'
    values.update({k: story.get(k, '') for k in STORY})
    overrides = {k: work[k] for k in values if work.get(k)}

    sides = sides_of(project, local)
    side = work.get('side') if work.get('side') in sides else (sides[0] if sides else 'frontend')
    by_side = {s: effective_repos(project, parent, s) if s in sides else [] for s in SIDES}
    repos = by_side[side]
    repo, missing = find_repo(repos, work)
    if not repo and not missing and repos:
        repo = repos[0]
    repo_index = repos.index(repo) if repo else 0
    if side == 'backend':
        for key in BACKEND:
            values[key] = ((project.get('backend') or {}).get(key) or (parent.get('backend') or {}).get(key)
                           or backend_defaults.get(key) or defaults.get(key) or '')
        values['branch'] = repo.get('branch') or backend_defaults.get('branch') or ''
    elif repo and (project.get('parent_id') or project.get('company')):
        values['branch'] = project.get('branch') or repo.get('branch') or values['branch']
    if repo or side == 'backend':
        values['local_path'] = repo.get('local_path') or ''
        values['gitlab'] = repo.get('url') or ''
        values['repo_name'] = repo.get('name') or ''
        if repo.get('note'):
            values['rules'] = repo['note']
    # Company-wide stacks: when nothing was configured anywhere, state the standard one instead of
    # leaving the AI prompt without a stack.
    values['stack'] = values['stack'] or DEFAULT_STACKS[side]
    if task.get('local_path'):
        overrides['local_path'] = task['local_path']
    # A repository selected through daily hours already supplies its own checkout.
    if task.get('mapping'):
        values['local_path'] = ''
        overrides['branch'] = task['mapping'].get('version', '')
    values.update(overrides)
    if missing:
        values.update(local_path='', gitlab='', repo_name='')
    if shared:
        rules = [shared.get('rules')]
        for scope in (parent, project):
            if scope.get('company'):
                rules.append(scope.get('rules'))
                if side == 'backend':
                    rules.append(scope.get('backend', {}).get('rules'))
                rules.append(scope.get('personal_rules'))
        rules += [repo.get('note'), values['rules']]
        values['rules'] = '\n'.join(dict.fromkeys(r for r in rules if r))
    keys = ('id', 'side', 'name', 'path', 'url', 'local_path', 'branch')
    choices = {s: [{k: r.get(k, '') for k in keys} for r in rows] for s, rows in by_side.items()}
    values.update(profile_id=project.get('id', ''), story_id=story.get('id', ''),
                  story=story.get('title') or task.get('story', ''), overrides=overrides,
                  side=side, sides=sides, repo_index=repo_index,
                  repo_id=repo.get('id') or '', repo_path=repo.get('path') or '', repo_missing=missing,
                  repos=repos, choices=choices[side], side_repos=choices,
                  repositories=repositories_of(project))
    if project and str(task['id']).startswith('local-'):
        values['project'] = project['project']
    return values


def code_task(local, task):
    """Read-only view for daily hours. Keep inherited fields out of the task file."""
    values = resolve(local, task)
    workspace = dict(task.get('workspace', {}), branch=values['branch'], repo_missing=values['repo_missing'])
    # The repository the task resolved to (by stable key), so hour mapping and MR lookup use the
    # same repository the task page shows — never the one that merely happens to be first.
    workspace.update({key: values.get(key, '') for key in ('repo_id', 'repo_path', 'repo_name')})
    if task.get('mapping') or (task.get('local_path') and not task.get('workspace', {}).get('repo_id')):
        # A manual daily checkout must not inherit an unrelated project's GitLab path.
        workspace['repo_path'] = ''
    if isinstance(local, WorkspaceView) and local.snapshot.member:
        workspace.update({key: values[key] for key in ('profile_id', 'gitlab', 'stack', 'rules', 'tool', 'model')})
    return dict(task, local_path=values['local_path'], workspace=workspace)
