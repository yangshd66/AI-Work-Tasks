"""Account-local assistant preferences, independent of collaborative requirement snapshots."""
import hashlib
import uuid

from ai_work_tasks.domain import skill_workflow as rules
from ai_work_tasks.integrations import workspace_skills
from ai_work_tasks.runtime import atomic, disk_lock, json_text


def _profile(data, scope, role, stage):
    profiles = data.setdefault('workflows', {}).setdefault(scope, {}).setdefault(role, {})
    current = profiles.get(stage)
    if current is None:
        # Even two pristine accounts must not accept each other's stale editor forms.
        version = hashlib.sha256(json_text([scope, role, stage]).encode()).hexdigest()
        current = dict(revision=version)
    if not isinstance(current, dict) or not isinstance(current.get('revision'), str):
        raise ValueError('本机流程设置异常，请检查后重试。')
    return profiles, current


def plan(ws, scope, role, stage, catalog, defaults, context, model=''):
    warning = ''
    try:
        items = workspace_skills.skills_state(ws.root, role)['skills']
    except (OSError, ValueError):
        items = []
        warning = 'Skills 仓库暂不可用，可先编辑草稿，或检查设置中的仓库目录。'
    library = {s['id']: s for s in items}
    skills = [{k: s[k] for k in ('id', 'name', 'description')} for s in items]
    _, saved = _profile(ws.requirements_read(), scope, role, stage)
    workflow = rules.settings(catalog, stage, saved)
    by_id = {s['id']: s for s in catalog}
    steps = []
    for entry in workflow['steps']:
        step = by_id[entry['id']]
        if not entry['enabled'] or not step.get('applies', True):
            continue
        selected, reason = rules.recommend(role, step, entry, library, defaults, context.lower())
        steps.append(dict(step, selected=selected, reason=reason))
    selected = [(s['id'], [(key, library[key].get('version')) for key in s['selected']]) for s in steps]
    token = hashlib.sha256(json_text([workflow['revision'], selected]).encode()).hexdigest()
    # Keep the reviewed instructions on the server. The token and prompt must describe
    # the same read of a potentially remote skill directory.
    public = dict(steps=steps, skills=skills, model=model, warning=warning, workflow=workflow, token=token)
    return public, {key: library[key]['content'] for s in steps for key in s['selected']}


def save(ws, scope, role, stage, catalog, body, check):
    reset = body.get('reset') is True
    if reset and 'steps' in body:
        raise ValueError('请单独操作恢复默认流程。')
    entries = [] if reset else rules.validate(catalog, body.get('steps'))
    ids = [key for item in entries for key in item['skills']]
    if ids:
        try:
            workspace_skills.selected_skills(ws.root, role, ids)
        except OSError:
            raise ValueError('Skills 仓库暂不可用，请稍后再保存。') from None
    with disk_lock(ws.root, 'requirements.lock'):
        data = ws.requirements_read()
        profiles, current = _profile(data, scope, role, stage)
        if body.get('revision') != current['revision']:
            raise FileExistsError('默认流程已变化，请重新读取后再修改。')
        saved = dict(revision=uuid.uuid4().hex, steps=entries)
        profiles[stage] = saved
        check(data)
        atomic(ws.requirements_path, json_text(data))
    return rules.settings(catalog, stage, saved)
