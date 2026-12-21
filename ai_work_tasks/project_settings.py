"""Resolve personal, project and task settings without copying defaults to weekly records."""
import json

PROFILE = {'release': 100, 'local_path': 2000, 'branch': 180, 'gitlab': 1500, 'stack': 200,
           'ide': 100, 'rules': 6000, 'model': 100, 'tool': 20}
STORY = {'requirement': 24000, 'design': 8000, 'acceptance': 8000}


def read_workspace(root):
    try:
        return json.loads((root / 'workspace.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'role': '', 'tasks': {}, 'profiles': {}}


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
    if task.get('local_path'):
        overrides['local_path'] = task['local_path']
    # A repository selected through daily hours already supplies its own checkout.
    if task.get('mapping'):
        values['local_path'] = ''
        overrides['branch'] = task['mapping'].get('version', '')
    values.update(overrides)
    values.update(profile_id=project.get('id', ''), story_id=story.get('id', ''),
                  story=story.get('title') or task.get('story', ''), overrides=overrides)
    if project and str(task['id']).startswith('local-'):
        values['project'] = project['project']
    return values


def code_task(local, task):
    """Read-only view for daily hours. Keep inherited fields out of the task file."""
    values = resolve(local, task)
    return dict(task, local_path=values['local_path'],
                workspace=dict(task.get('workspace', {}), branch=values['branch']))
