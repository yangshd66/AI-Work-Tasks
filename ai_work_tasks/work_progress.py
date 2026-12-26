"""Read-only management views of company-bound ZenTao projects and linked GitLab MRs."""
import math
import re
from datetime import date
from http.client import HTTPException
from urllib.parse import quote

from .company import addresses
from .company_config import safe_path
from .runtime import now, service_url
from .work_task_plan import gitlab_api
from .zentao_tasks import ZenTao, ZenTaoError, zentao_number

TYPE_STAGE = {'story': 'product', 'product': 'product', '需求': 'product', '产品': 'product',
              'design': 'ui', 'ui': 'ui', '设计': 'ui',
              'devel': 'dev', 'dev': 'dev', '开发': 'dev',
              'test': 'qa', 'qa': 'qa', '测试': 'qa'}
SIDES = {'frontend': 'frontend', 'backend': 'backend', '前端': 'frontend', '后端': 'backend'}
STAGE_NAMES = {'product': '产品', 'ui': 'UI', 'dev': '研发', 'qa': '测试',
               'frontend': '前端', 'backend': '后端', 'unknown': '待确认'}
EXPECTED_STAGES = ('product', 'ui', 'dev', 'qa')
LANES = EXPECTED_STAGES + ('release', 'done', 'unknown')
ACTIVE = ('wait', 'doing', 'pause')
FINISHED = ('done', 'closed')
PENDING = ('done', 'waitacceptance', 'pending_acceptance', '待验收')
STALE_DAYS = 7
MR_STATES = {'opened': '待合并', 'closed': '已关闭', 'locked': '已锁定', 'merged': '已合并'}


def _bound_projects(local, wanted):
    # Only the verified company document defines management scope. Personal profiles
    # and project overrides can contain unrelated bindings and draft schedules.
    snapshot = getattr(local, 'snapshot', None)
    profiles = ({p['id']: p for p in snapshot.config.get('projects', [])} if snapshot is not None
                else local['profiles'])
    bindings = {}
    for ident, profile in profiles.items():
        number = zentao_number(profile.get('zentao_id'))
        if not number or (wanted and number != wanted):
            continue
        parent = profiles.get(profile.get('parent_id'), {})
        repos = [*parent.get('repositories', []), *profile.get('repositories', [])]
        bindings[number] = dict(profile, id=ident, repo_sides={r['path']: r['side'] for r in repos})
    return bindings


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _review(link, base):
    if base and isinstance(link, str):
        match = re.fullmatch(re.escape(base) + r'/([\w./-]+)/-/merge_requests/([1-9][0-9]*)', link)
        if match and safe_path(match[1]):
            return match.groups()
    return None


def _mr_status(api, review, url):
    def unknown(reason):
        return dict(state='unknown', name='未确认', reason=reason)

    if not review:
        return unknown('链接不属于已绑定的 GitLab 站点或格式无效。')
    if api is None:
        return unknown('GitLab 未连接，合并请求状态未确认。')
    project, iid = review
    try:
        row = api(f'projects/{quote(project, safe="")}/merge_requests/{iid}')
    except (ValueError, OSError, HTTPException, ZenTaoError) as error:
        return unknown(str(error) or 'GitLab 合并请求状态未确认。')
    if (not isinstance(row, dict) or str(row.get('iid', iid)) != iid
            or row.get('web_url', url) != url or str(row.get('state')) not in MR_STATES):
        return unknown('GitLab 未返回匹配的合并请求和有效状态。')
    return dict(state=row['state'], name=MR_STATES[row['state']], url=url)


def _classify(task, review, repos):
    kind = str(task.get('task_type_raw') or '').strip().casefold()
    stage = 'dev' if kind in SIDES else TYPE_STAGE.get(kind, 'unknown')
    side = ''
    if stage == 'dev':
        # A generic development task can only be split using explicit side data
        # or its linked repository in this project's company configuration.
        side = SIDES.get(kind) or SIDES.get(str(task.get('task_side') or task.get('side')).casefold())
        if not side and review:
            side = repos.get(review[0])
    task.update(stage=stage, stage_name=STAGE_NAMES[stage], side=side or '',
                side_name=STAGE_NAMES.get(side, '待确认') if stage == 'dev' else '')


def _assess(task, today):
    deadline = _day(task.get('deadline'))
    updated = _day(task.get('updated_at'))
    age = (today - updated).days if updated and updated <= today else None
    status = task.get('status')
    known = status in ACTIVE + FINISHED + PENDING + ('cancel',)
    task.update(updated=task.get('updated_at') if updated else '', age=age,
                deadline=deadline.isoformat() if deadline else '',
                overdue=status in ACTIVE and deadline < today if known and deadline else None,
                stale=status in ACTIVE and age >= STALE_DAYS if known and age is not None else None,
                pending_acceptance=status in PENDING if known else None,
                done=status in FINISHED if known else None)
    if not task.get('owner'):
        account = task.get('assignee_account')
        task['owner'] = '待确认' if account == 'closed' else task.get('assignee') or account or '待确认'


def _owners(tasks):
    return sorted({t['owner'] for t in tasks if t['owner'] != '待确认'})


def _story_group(project, story, tasks, complete):
    stages, sides = {}, {}
    for task in tasks:
        stages.setdefault(task['stage'], []).append(task['id'])
        if task['stage'] == 'dev':
            sides.setdefault(task['side'] or 'unknown', []).append(task['id'])
    known = complete and 'unknown' not in stages
    confirmed = known and all(t['confirmed'] for t in tasks)
    return dict(project_id=project, story=story, zentao_story_id=story,
                title=next((t['story'] for t in tasks if t.get('story')), ''),
                tasks=[t['id'] for t in tasks], owners=_owners(tasks), stages=stages, sides=sides,
                done=sum(t['done'] is True for t in tasks) if confirmed else None,
                closed=all(t.get('status') == 'closed' for t in tasks) if confirmed else None,
                overdue=[t['id'] for t in tasks if t['overdue']],
                stale=[t['id'] for t in tasks if t['stale']],
                pending_acceptance=[t['id'] for t in tasks if t['pending_acceptance']],
                missing=[s for s in EXPECTED_STAGES if s not in stages] if known else None,
                confirmed=confirmed)


def _hours(tasks):
    try:
        values = [float(t.get('consumed')) for t in tasks]
    except (TypeError, ValueError, OverflowError):
        return None
    total = sum(values)
    if values and math.isfinite(total) and all(v >= 0 for v in values):
        return round(total, 2)


def _project(profile, number, rows, stories, today, complete):
    first = rows[0] if rows else {}
    start, end = _day(first.get('project_start')), _day(first.get('project_end'))
    confirmed = complete and all(t['confirmed'] for t in rows)
    done = sum(t['done'] is True for t in rows) if confirmed else None
    percent = None
    if rows and confirmed:
        percent = 100 if done == len(rows) else min(99, round(done / len(rows) * 100))
    hours = _hours(rows) if complete else None
    return dict(id=profile['id'], zentao_id=number, name=first.get('project') or profile.get('project') or number,
                parent_id=profile.get('parent_id', ''), release=profile.get('release', ''), revision='', budget=None,
                start=start.isoformat() if start else '', end=end.isoformat() if end else '',
                deadline=(end - today).days if end and end >= today else None,
                overdue=bool(end < today and done != len(rows)) if end and rows and confirmed else None,
                tasks=len(rows), stories=sorted(stories), owners=_owners(rows),
                stages={s: sum(t['stage'] == s for t in rows) for s in LANES},
                done=done, hours=hours, progress=percent, complete=complete, confirmed=confirmed,
                tasks_text=str(len(rows)) if complete else f'已读取 {len(rows)} 项，合计未确认',
                done_text=str(done) if done is not None else '未确认',
                progress_text=f'{percent}%' if percent is not None else ('未确认' if not confirmed else '暂无数据'),
                hours_text=f'{hours}h' if hours is not None else '未确认')


def flow(projects, tasks):
    """Legacy lane shape, derived from exactly the same rows as the project totals."""
    lanes = {p['id']: {stage: [] for stage in LANES} for p in projects}
    stuck = {}
    for task in tasks:
        profile = task['profile_id']
        card = {k: task[k] for k in ('key', 'id', 'name', 'project_id', 'zentao_story_id', 'stage', 'stage_name',
                                     'side', 'side_name', 'deadline', 'age', 'owner', 'updated', 'status', 'url',
                                     'overdue', 'stale', 'pending_acceptance', 'confirmed', 'mr')}
        lanes[profile][task['stage']].append(card)
        if task['overdue'] or (task['status'] in ACTIVE and (task['age'] or 0) >= 3):
            stuck.setdefault(profile, card)
    return [dict(id=p['id'], name=p['name'], end=p['end'], overdue=p['overdue'], progress=p['progress'],
                 confirmed=p['confirmed'], lanes=lanes[p['id']], stuck=stuck.get(p['id'])) for p in projects]


def progress(root, local, *, project='', today=None, client=None, api=None):
    """Query only requested bindings. Partial pages can show evidence but never prove totals."""
    wanted = str(project).strip()
    if project != '' and not zentao_number(wanted):
        raise ValueError('项目编号须为 1 至 10 位数字，且首位不能为 0。')
    today = date.fromisoformat(today) if today else now().date()
    projects, stories, rows, risks, unconfirmed = [], [], [], [], []
    result = dict(today=today.isoformat(), source='zentao', projects=projects, stories=stories,
                  tasks=rows, risks=risks, unconfirmed=unconfirmed, confirmed=False)
    bindings = _bound_projects(local, wanted)
    if not bindings:
        unconfirmed.append(dict(scope=f'project:{wanted}' if wanted else 'zentao', reason='未找到已绑定的禅道项目。'))
        return result
    if client is None:
        try:
            client = ZenTao(root)
        except (ZenTaoError, ValueError, OSError) as error:
            unconfirmed.append(dict(scope='zentao', reason=str(error)))
            return result
    try:
        base = service_url(addresses(root)['gitlab_url'], service='gitlab')
    except (ValueError, KeyError):
        base = ''
    checked_api = api is not None
    mr_cache = {}

    def lookup(link, review):
        nonlocal api, checked_api
        if review and not checked_api:
            checked_api = True
            try:
                api = gitlab_api(root)
            except (ValueError, OSError):
                api = None
        if link not in mr_cache:
            mr_cache[link] = _mr_status(api, review, link)
        return mr_cache[link]

    for number, profile in bindings.items():
        try:
            execution = zentao_number(profile.get('zentao_execution_id'))
            if execution:
                tasks, complete = client.project_tasks(number, execution)
            else:
                tasks, complete = client.project_tasks(number)
        except (ZenTaoError, OSError, ValueError) as error:
            unconfirmed.append(dict(scope=f'project:{number}', project=number, reason=str(error)))
            continue
        grouped, seen, items = {}, set(), []
        for raw in tasks:
            ident = zentao_number(raw.get('id'))
            if not ident or ident in seen or (raw.get('project_id') and str(raw['project_id']) != number):
                complete = False
                continue
            seen.add(ident)
            story = zentao_number(raw.get('zentao_story_id'))
            task = dict(raw, id=ident, key=f'zt-{number}-{story or "none"}-{ident}', profile_id=profile['id'],
                        project_id=number, project_zentao_id=number, zentao_story_id=story,
                        name=raw.get('name') or f'任务 #{ident}', status=raw.get('status') or '',
                        url=raw.get('url', ''), confirmed=True, mr=None)
            link = task.get('review_url')
            review = _review(link, base)
            _classify(task, review, profile['repo_sides'])
            _assess(task, today)
            if link:
                if not review:
                    task['review_url'] = ''
                task['mr'] = lookup(link, review)
                if task['mr']['state'] == 'unknown':
                    task['confirmed'] = False
                    unconfirmed.append(dict(scope=f'mr:{ident}', project=number, story=story,
                                            task=ident, reason=task['mr']['reason']))
            if task['stage'] == 'unknown' or task['done'] is None:
                task['confirmed'] = False
                unconfirmed.append(dict(scope=f'task:{ident}', project=number, story=story,
                                        task=ident, reason='任务类型或状态待确认。'))
            risk = dict(project=number, story=story, task=ident, name=task['name'], owner=task['owner'])
            for kind in ('overdue', 'stale', 'pending_acceptance'):
                if task[kind]:
                    risks.append(dict(risk, kind=kind))
            if story:
                grouped.setdefault(story, []).append(task)
            else:
                risks.append(dict(risk, kind='missing', field='zentao_story_id'))
            items.append(task)
        if not complete:
            reason = ('仅读取了已配置的执行任务，不能视为整个项目已确认。'
                      if profile.get('zentao_execution_id') else
                      '禅道项目任务分页或编号不完整，仅展示已核实的记录。')
            unconfirmed.insert(0, dict(scope=f'project:{number}', project=number, reason=reason))
        for story, members in grouped.items():
            group = _story_group(number, story, members, complete)
            stories.append(group)
            if group['missing'] and not group['closed']:
                risks.append(dict(kind='missing', project=number, story=story,
                                  stages=group['missing'], name=f'需求 #{story}'))
        projects.append(_project(profile, number, items, grouped, today, complete))
        rows.extend(items)
    result['confirmed'] = not unconfirmed
    return result
