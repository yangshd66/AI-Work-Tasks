"""Resolve personal, project and task settings without copying defaults to weekly records.

A project may touch several *sides* (前端 / 后端). The frontend side keeps the original flat
fields so existing data needs no migration; the backend side is a list of repositories because
ACX-style projects ship several micro-services. ``resolve`` flattens the side the task asked for
back into the same keys every consumer (AI prompt, hour attribution, Git inspection) already reads.

Branches belong to sub projects and tasks, never to a main project: a project registers *which*
repositories exist (技术栈 / 本地目录 / GitLab), sub projects and tasks pick the branch to work on.
"""
import json

SIDES = ('frontend', 'backend')
PROFILE = {'release': 100, 'local_path': 2000, 'branch': 180, 'gitlab': 1500, 'stack': 200,
           'ide': 100, 'rules': 6000, 'model': 100, 'tool': 20}
STORY = {'requirement': 24000, 'design': 8000, 'acceptance': 8000}
# Per-repository keys of a backend entry; ``stack``/``rules`` are shared by the whole side.
# ``branch`` is kept for data written before branches moved to sub projects and tasks.
REPO = {'name': 100, 'local_path': 2000, 'gitlab': 1500}
BACKEND = {'stack': 200, 'rules': 6000}


def read_workspace(root):
    try:
        return json.loads((root / 'workspace.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'role': '', 'tasks': {}, 'profiles': {}}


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
    upstream = task.get('project_id')
    candidates = [p for p in profiles.values() if upstream and p.get('zentao_id') == upstream]
    if not candidates:
        candidates = [p for p in profiles.values() if p['project'] == task.get('project')
                      and not (upstream and p.get('zentao_id'))]
    if len(candidates) > 1 and work.get('release'):
        candidates = [p for p in candidates if p['release'] == work['release']]
    return candidates[0] if len(candidates) == 1 else {}


def side_repos(project, side):
    """Repositories of one side: frontend is the project itself, backend is its ``repos`` list.

    Placeholder backend rows (a name but no checkout or link) are skipped so tasks only pick usable ones.
    """
    if side == 'backend':
        return [r for r in (project.get('backend') or {}).get('repos', [])
                if isinstance(r, dict) and (r.get('local_path') or r.get('gitlab'))]
    return [project] if project.get('local_path') or project.get('gitlab') else []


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
    repo_index = work.get('repo_index', 0)
    # A sub project only stores branches: its repositories come from the main project that owns them.
    own = project.get('backend') or {}
    inherited = parent.get('backend') or {}
    backend = inherited if not side_repos(dict(backend=own), 'backend') else own
    backend = backend or own
    repos = side_repos(dict(backend=backend), 'backend') if side == 'backend' else []
    if side == 'backend':
        repo = repos[repo_index:repo_index + 1] or [{}]
        repo = repo[0] if isinstance(repo[0], dict) else {}
        # Backend never falls back to the frontend checkout: an unset repo stays empty on purpose.
        # Branches are chosen per sub project (per repository) / task; stale branches on main-project rows are ignored.
        # The repository name is exposed as ``repo_name``: ``name`` is the task's own name and must not be touched.
        for key in ('local_path', 'gitlab'):
            values[key] = repo.get(key) or ''
        values['repo_name'] = repo.get('name') or ''
        rows = own.get('repos', [])
        own_branch = rows[repo_index].get('branch') if repo_index < len(rows) and isinstance(rows[repo_index], dict) else ''
        values['branch'] = own_branch or (defaults.get('backend') or {}).get('branch') or ''
        for key in BACKEND:
            values[key] = backend.get(key) or (defaults.get('backend') or {}).get(key) or defaults.get(key) or ''
    if task.get('local_path'):
        overrides['local_path'] = task['local_path']
    # A repository selected through daily hours already supplies its own checkout.
    if task.get('mapping'):
        values['local_path'] = ''
        overrides['branch'] = task['mapping'].get('version', '')
    values.update(overrides)
    values.update(profile_id=project.get('id', ''), story_id=story.get('id', ''),
                  story=story.get('title') or task.get('story', ''), overrides=overrides,
                  side=side, sides=sides, repo_index=repo_index,
                  repos=repos if side == 'backend' else side_repos(project, side))
    if project and str(task['id']).startswith('local-'):
        values['project'] = project['project']
    return values


def code_task(local, task):
    """Read-only view for daily hours. Keep inherited fields out of the task file."""
    values = resolve(local, task)
    return dict(task, local_path=values['local_path'],
                workspace=dict(task.get('workspace', {}), branch=values['branch']))
