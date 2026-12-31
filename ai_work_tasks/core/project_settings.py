"""Resolve personal, project and task settings without copying defaults to weekly records.

The hierarchy mirrors ZenTao: a *product* (a main project, bound to a ZenTao product) owns
*executions* (sub projects, each bound to a ZenTao execution / iteration); tasks belong to an
execution and may be bound to a story. A developer binds the product once; the configuration
(repositories, stack, conventions, model …) lives on the product and every execution and task
below it inherits it. A product may touch several *sides* (前端 / 后端). The frontend side keeps
the original flat fields so existing data needs no migration; the backend side is a list of
repositories because ACX-style projects ship several micro-services. ``resolve`` flattens the
side the task asked for back into the same keys every consumer (AI prompt, hour attribution, Git
inspection) already reads.

Branches belong to executions and tasks, never to a product: a product registers *which*
repositories exist (技术栈 / 本地目录 / GitLab), executions and tasks pick the branch to work on.
"""
import json
import re
from urllib.parse import urlsplit

from ai_work_tasks.domain.work_index import positive_id, profile_bindings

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
# project path (aui/sacp-ui) so the block can be re-connected even when the local folder moves.
# ``note`` replaces the old per-side 开发约定: what this repository is for, in one line.
REPOSITORY = {'id': 64, 'side': 20, 'name': 100, 'path': 400, 'url': 1500, 'local_path': 2000,
              'branch': 180, 'note': 6000}
MAX_REPOSITORIES = 12
# Fields whose project value a task may override and that are worth comparing when the project changes.
DRIFT_FIELDS = (('branch', '分支'), ('stack', '技术栈'), ('tool', 'AI 工具'), ('model', '模型'),
                ('ide', '开发软件'), ('rules', '开发约定'), ('gitlab', 'GitLab 仓库'),
                ('local_path', '本地目录'))


def normalize_repositories(raw, side_filter=None, resolve_folder=None):
    """Validate the ``repositories`` list posted by the project dialog.

    Each block needs a GitLab path, a local checkout or a link to be usable; empty blocks are dropped.
    ``note`` is the per-repository remark (what this repository is for). A block whose ``local_path``
    is set must point at an existing folder; ``resolve_folder`` is injected so tests can stub the check.
    """
    if resolve_folder is None:
        from ai_work_tasks.tasks.work_task_evidence import local_project as resolve_folder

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


def read_workspace(root):
    try:
        local = json.loads((root / 'workspace.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'role': '', 'tasks': {}, 'profiles': {}}
    # Projects saved before repository blocks carried one flat frontend checkout and a backend list.
    # Fold both into ``repositories`` once, so the rest of the app only reads one shape.
    for project in local.get('profiles', {}).values():
        if isinstance(project, dict):
            migrate_repositories(project)
            migrate_hierarchy(project)
    return local


def migrate_hierarchy(project):
    """Give a profile its ZenTao meaning in the product → execution → task hierarchy.

    A main project (no ``parent_id``) *is* a ZenTao product; a sub project *is* one of its
    executions (iterations). Older files only knew "main / sub project", so the product binding
    (``product_id``) starts empty and is filled on the product card. Idempotent.
    """
    if 'product_id' not in project:
        project['product_id'] = ''
    if project.get('parent_id'):
        project.setdefault('execution_id', project.get('zentao_id', ''))
    return project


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
    """Required fields of a profile that are still empty, as short labels.

    Mirrors what ``profile-save`` refuses: a name, a side, and at least one repository per side.
    A product (main project) should be bound to a ZenTao product; an execution (sub project) needs
    the ZenTao execution binding and a parent. Archived profiles are complete by definition. The UI
    shows a red dot wherever this list is not empty.
    """
    if project.get('status') in ('archived', 'done'):
        return []
    missing = []
    if not (project.get('project') or '').strip():
        missing.append('项目名称')
    if project.get('parent_id'):
        if not str(project.get('zentao_id') or '').strip():
            missing.append('禅道节点')
    sides = sides_of(project, local)
    if not sides:
        missing.append('涉及端')
    # Repositories are the product's job: an execution inherits them and only picks branches,
    # so a gap there is reported on the product, not repeated on every execution.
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


def bound_node(nodes, product, remote):
    """A remote project can belong to several products, each with its own repositories."""
    product, remote = positive_id(product), positive_id(remote)
    if not remote:
        return None
    if product:
        return nodes.get((product, remote))
    matches = [node for (_, ident), node in nodes.items() if ident == remote]
    return matches[0] if len(matches) == 1 else None


def project_for(local, task):
    profiles = local['profiles']
    work = task.get('workspace', {})
    if work.get('profile_id'):
        return profiles.get(work['profile_id'], {})
    if work.get('ownership_pending'):
        return {}
    execution = positive_id(task.get('execution_id'))
    upstream = positive_id(task.get('business_project_id'), task.get('project_id'))
    product = positive_id(task.get('product_id'))
    if execution or upstream or product:
        products, nodes = profile_bindings(profiles)
        return (bound_node(nodes, product, execution) or bound_node(nodes, product, upstream)
                or products.get(product) or {})
    if 'assignee_account' in task or '/task-view-' in str(task.get('url') or ''):
        return {}
    candidates = [p for p in profiles.values() if p['project'] == task.get('project')
                  and not p.get('archived') and p.get('status') != 'archived']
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


def _own_rows(project, side):
    """Raw rows a project registered for ``side`` itself, not filtered for usability.

    Repository blocks come first; the older shapes (``backend.repos[]`` for the backend side) are read
    only when the project has no blocks for that side yet. Sub projects use these rows to pick a
    branch per inherited repository and to register repositories only they ship.
    """
    blocks = [r for r in repositories_of(project) if r.get('side') == side]
    if blocks:
        return blocks
    if side == 'backend':
        return [r for r in (project.get('backend') or {}).get('repos', []) if isinstance(r, dict)]
    # The flat frontend checkout is the older shape of a main project, never a sub project override.
    return [project] if not project.get('parent_id') and (project.get('local_path') or project.get('gitlab')) else []


def chained_repos(project, parent, side):
    """Repositories of ``side`` a task on ``project`` may pick, in order.

    A main project lists its own. A sub project without rows of its own inherits the product's
    repositories as they are. A sub project that did register rows lists the product's repositories
    first — each overridden with the branch the sub project chose for it — followed by repositories
    the sub project registered itself (services only it ships). Placeholder rows (no checkout or
    link) are skipped, so ``repo_index`` counts usable repositories only, for both sides alike.

    Repository blocks are matched by GitLab path, then by position, so a sub project keeps pointing at
    the same repository when the product reorders its blocks.
    """
    own_blocks = [r for r in repositories_of(project) if r.get('side') == side]
    if not project.get('parent_id'):
        return own_blocks or side_repos(project, side)
    parent_rows = [r for r in repositories_of(parent) if r.get('side') == side] or \
        side_repos(dict(backend=parent.get('backend'), local_path=parent.get('local_path'),
                        gitlab=parent.get('gitlab')), side)
    own = _own_rows(project, side)
    if not own:
        return list(parent_rows)
    # A row of the sub project that names one of the product's repositories (same GitLab path, else
    # same position — how rows written before repository blocks were paired) only picks its branch.
    by_path = {r.get('path'): r for r in own if isinstance(r, dict) and r.get('path')}
    inherited_keys = {str(r.get('path') or r.get('gitlab') or r.get('url') or r.get('local_path') or '') for r in parent_rows}
    rows = []
    for i, base in enumerate(parent_rows):
        chosen = by_path.get(base.get('path')) if base.get('path') else None
        if chosen is None:
            chosen = own[i] if i < len(own) and isinstance(own[i], dict) else {}
        rows.append(dict(base, branch=chosen.get('branch') or base.get('branch', '')))
    # Usable rows that are none of the product's repositories are the sub project's own (services
    # only it ships); branch-only rows are not repositories and are skipped.
    rows.extend(r for r in own if isinstance(r, dict) and (r.get('local_path') or r.get('gitlab') or r.get('url'))
                and str(r.get('path') or r.get('gitlab') or r.get('url') or r.get('local_path') or '') not in inherited_keys)
    return rows


def backend_repos(project, parent):
    """Backend repositories a task on ``project`` may pick (``chained_repos`` for the backend side)."""
    return chained_repos(project, parent, 'backend')

def resolve(local, task):
    work = task.get('workspace', {})
    project = project_for(local, task)
    story = next((s for s in project.get('stories', []) if s['id'] == work.get('story_id')), {})
    defaults = local.get('defaults', {})
    # Sub projects inherit unset fields from their main project, then personal defaults.
    parent = local['profiles'].get(project.get('parent_id'), {}) if project else {}
    values = {k: project.get(k) or parent.get(k) or defaults.get(k) or '' for k in PROFILE}
    values['tool'] = values['tool'] or 'codex'
    values.update({k: story.get(k, '') for k in STORY})
    overrides = {k: work[k] for k in values if work.get(k)}
    sides = sides_of(project, local)
    side = work.get('side') if work.get('side') in sides else (sides[0] if sides else 'frontend')
    try:
        repo_index = int(work.get('repo_index', 0) or 0)
    except (TypeError, ValueError):
        repo_index = 0
    # Stack / conventions of the backend side come from the project, else its parent, else defaults.
    # A sub project's ``backend`` only carries branches (and its own repositories), so each shared
    # key has to fall back to the main project on its own — the block itself is never empty.
    backend = {k: (project.get('backend') or {}).get(k) or (parent.get('backend') or {}).get(k) or ''
               for k in BACKEND}
    repos = chained_repos(project, parent, side)
    # Both sides pick the repository by ``repo_index`` into the same product → sub project → task chain;
    # an index out of range falls back to the first row (the save path clamps it anyway).
    repo = repos[repo_index:repo_index + 1] or repos[:1] or [{}]
    repo = repo[0] if isinstance(repo[0], dict) else {}
    if side == 'backend':
        # Backend never falls back to the frontend checkout: an unset repo stays empty on purpose.
        # Branches are chosen per sub project (per repository) / task; stale branches on main-project rows are ignored.
        # The repository name is exposed as ``repo_name``: ``name`` is the task's own name and must not be touched.
        # Blocks store the link as ``url``; rows folded from the older ``repos`` list call it ``gitlab``.
        for key in ('local_path',):
            values[key] = repo.get(key) or ''
        values['gitlab'] = repo.get('url') or repo.get('gitlab') or ''
        values['repo_name'] = repo.get('name') or ''
        values['branch'] = repo.get('branch') or (defaults.get('backend') or {}).get('branch') or ''
        if repo.get('note'):
            values['rules'] = repo['note']
        for key in BACKEND:
            values[key] = backend.get(key) or (defaults.get('backend') or {}).get(key) or defaults.get(key) or ''
    else:
        # Frontend reads the block ``repo_index`` points at — the same chain the picker offers (product
        # blocks, the sub project's branch per block, repositories only the sub project ships). A main
        # project without blocks gets its flat checkout as the first row. A block's note is the side's
        # 开发约定. The branch falls back to what the sub project / personal defaults chose, as before.
        values['local_path'] = repo.get('local_path') or ''
        values['gitlab'] = repo.get('url') or repo.get('gitlab') or ''
        values['repo_name'] = repo.get('name') or ''
        values['branch'] = repo.get('branch') or values['branch'] or ''
        if repo.get('note'):
            values['rules'] = repo['note']
    # Company-wide stacks: when nothing was configured anywhere, state the standard one instead of
    # leaving the AI prompt without a stack.
    values['stack'] = values['stack'] or DEFAULT_STACKS[side]
    # The project's own view, before the task's overrides are applied: what ``drift`` compares against.
    project_values = {k: values.get(k, '') for k, _ in DRIFT_FIELDS}
    if task.get('local_path'):
        overrides['local_path'] = task['local_path']
    # A repository selected through daily hours already supplies its own checkout.
    if task.get('mapping'):
        values['local_path'] = ''
        overrides['branch'] = task['mapping'].get('version', '')
    values.update(overrides)
    values.update(profile_id=project.get('id', ''), story_id=story.get('id', ''),
                  story=story.get('title') or task.get('story', ''), overrides=overrides,
                  side=side, sides=sides, repo_index=repo_index, repos=repos,
                  repositories=repositories_of(project), project_values=project_values)
    if project and str(task['id']).startswith('local-'):
        values['project'] = project['project']
    # Which fields the project (or sub project) changed since the task last looked. Two cases:
    # the task carries its own value that now differs from the project's (the user must decide), or
    # the task has no value of its own and silently followed the project (worth a one-line notice).
    values['drift'] = drift(values, work, task)
    return values


def drift(values, work, task=None):
    """Differences between a task and the project it belongs to.

    ``values`` is the fully resolved configuration; ``work`` is the task's stored ``workspace``.
    Each entry is ``{field, name, own, project, followed}``: ``own`` is the value the task
    carries itself (empty when it only inherits), ``project`` is what the project says now.
    ``followed`` marks a task without a value of its own whose inherited value changed since the
    last time the task was saved (the snapshot in ``work['inherited']``).
    """
    task = task or {}
    inherited = work.get('inherited') or {}
    kept = work.get('kept') or {}
    result = []
    for key, name in DRIFT_FIELDS:
        # The checkout is stored on the task itself, not in ``workspace``; every other field is in ``work``.
        own = ((task.get('local_path') if key == 'local_path' else work.get(key)) or '').strip()
        project = (values.get('project_values') or {}).get(key, '')
        project = (project or '').strip()
        if own:
            # 保留 is remembered per project value: the row stays hidden until the project moves again.
            if project and own != project and kept.get(key) != project:
                result.append(dict(field=key, name=name, own=own, project=project, followed=False))
        elif key in inherited and inherited[key] and values.get(key) and inherited[key] != values.get(key):
            # ``own`` is the value the task used to inherit, so the row reads 旧值 → 新值.
            result.append(dict(field=key, name=name, own=inherited[key], project=values.get(key), followed=True))
    return result


def inherited_snapshot(values, work, task=None):
    """The inherited values a task relies on right now, to compare against after the project changes."""
    task = task or {}
    return {key: values.get(key, '') for key, _ in DRIFT_FIELDS
            if not ((task.get('local_path') if key == 'local_path' else work.get(key)) or '').strip()}


def code_task(local, task):
    """Read-only view for daily hours. Keep inherited fields out of the task file."""
    values = resolve(local, task)
    return dict(task, local_path=values['local_path'],
                workspace=dict(task.get('workspace', {}), branch=values['branch']))
