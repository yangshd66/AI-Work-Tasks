"""Read existing team records as a manager, optionally checking one project in ZenTao."""
import re

from ai_work_tasks.application import requirement_quality, requirement_team
from ai_work_tasks.core import workspace_connections
from ai_work_tasks.domain import delivery_board as report
from ai_work_tasks.domain.work_index import binding_ids, member_ids, positive_id
from ai_work_tasks.integrations import zentao_quality
from ai_work_tasks.runtime import atomic, configuration, disk_lock, json_text, now, service_url


def _context(workspace, body):
    local = workspace.read()
    if workspace.app != 'manage' or body.get('role') != 'admin' or local.get('role') != 'admin':
        raise FileExistsError('仅管理端已绑定的管理员可以查看交付看板。')
    config = configuration(workspace.root)
    if not workspace.setup(local)['ready']:
        raise FileExistsError('请先完成管理端首次配置。')
    return config, local['profiles']


def _existing_team(directory, base):
    """Unlike the employee setup action, never create a namespace or a marker."""
    try:
        folder = requirement_team._folder(directory, base)
        if folder.is_symlink():
            raise ValueError
        team_id = requirement_team._load(folder / 'team.json')[0].get('team_id')
        if not isinstance(team_id, str) or not re.fullmatch('[a-f0-9]{32}', team_id):
            raise ValueError
    except (OSError, ValueError, RuntimeError):
        raise ValueError('未找到当前禅道站点的团队目录，请选择员工端已启用共享的上级目录。') from None
    return dict(directory=str(folder.parent), team_id=team_id)


def _connection(workspace, scope):
    teams = workspace.requirements_read().get('delivery_teams', {})
    if not isinstance(teams, dict) or not isinstance(teams.get(scope, {}), dict):
        raise ValueError('本机交付看板配置格式有误，请检查后重试。')
    return teams.get(scope, {})


def _connect(workspace, body, context, base, scope, previous):
    directory = body.get('directory')
    if body.get('confirm') is not True or not isinstance(directory, str):
        raise ValueError('请先确认团队目录的连接或断开操作。')
    new = _existing_team(directory, base) if directory else {}
    with disk_lock(workspace.root, 'requirements.lock'):
        data = workspace.requirements_read()
        teams = data.setdefault('delivery_teams', {})
        if not isinstance(teams, dict) or teams.get(scope, {}) != previous or _context(workspace, body) != context:
            raise FileExistsError('角色、连接或团队目录已变化，请刷新。')
        if new:
            teams[scope] = new
        else:
            teams.pop(scope, None)
        atomic(workspace.requirements_path, json_text(data))
    return new


def _board(team, base, profiles):
    timestamp = now()
    today = timestamp.date().isoformat()
    snapshots, warnings, online = [], [], False
    if team:
        try:
            snapshots, warnings = requirement_team.Team(team, base, profiles).pull()
            online = True
        except (ValueError, OSError, RuntimeError):
            warnings.append('团队目录不可用或标识已变化，未读取共享需求，请检查共享盘和目录。')
    items = [s for s in snapshots if not s['requirement'].get('archived')]
    bindings = binding_ids(profiles)
    projects = requirement_quality._projects(profiles, bindings, (s['requirement'] for s in items))
    rows = [report.requirement(item, today) for item in items]
    for row in rows:
        pair = row['product'], row['project']
        node = projects.get(pair, {})
        parent = profiles.get(bindings[0].get(row['product']), {})
        row['product_name'] = (node.get('product_name') or row['product_name'] or
                               parent.get('project') or '产品 #' + row['product'])
        if row['project']:
            row['project_name'] = node.get('name') or row['project_name'] or '项目 #' + row['project']
            if not node:
                warnings.append('存在重复绑定的产品或项目，已保留共享需求，相关禅道查询不可用。')
    return dict(today=today, updated_at=timestamp.isoformat(timespec='seconds'),
                team=dict(enabled=bool(team), directory=team.get('directory', ''), online=online),
                requirements=rows, projects=[projects[key] for key in sorted(projects)],
                warnings=list(dict.fromkeys(warnings)), remote=None)


def _remote(workspace, base, actor, board, body):
    product, project = requirement_quality._ids(body, 'product', 'project')
    if not any((p['product'], p['project']) == (product, project) for p in board['projects']):
        raise ValueError('请选择看板中明确关联的禅道产品和项目。')
    result = dict(product=product, project=project, tasks=None, bugs=None)
    warnings = board['warnings']
    try:
        client = getattr(workspace.requirement_adapter, 'connect', workspace_connections.ZenTao)(workspace.root)
        if client.account != actor or service_url(client.base, service='zentao') != base:
            raise FileExistsError('禅道连接与管理端账号不匹配，请刷新。')
        relation = client.project_relation(project)
        members = member_ids(relation)
        if positive_id(relation.get('id')) != project or product not in members:
            raise ValueError
    except FileExistsError:
        raise
    except zentao_quality.READ_ERRORS:
        warnings.append('无法核对禅道项目与产品的关联，请检查项目和读取权限。')
        return result
    try:
        rows = client.execution_tasks(project, project_style=True)
        result['tasks'], omitted = report.task_counts(rows, product, project, members, board['today'])
        if omitted:
            warnings.append(f'有 {omitted} 个禅道任务归属不明确，未计入当前产品。')
    except zentao_quality.READ_ERRORS:
        warnings.append('禅道任务未能完整读取，请检查项目权限后重试。')
    try:
        result['bugs'] = report.bug_counts(zentao_quality.project_bugs(client, product, project))
    except zentao_quality.READ_ERRORS:
        warnings.append('禅道 Bug 未能完整读取，请检查项目权限后重试。')
    return result


def action(workspace, name, body):
    if name not in ('delivery-board', 'delivery-connect'):
        raise ValueError('未知的交付看板操作。')
    context = _context(workspace, body)
    config, profiles = context
    base = service_url(config['zentao_url'], service='zentao')
    actor = config['zentao_account']
    scope = base + '|' + actor
    team = _connection(workspace, scope)
    if name == 'delivery-connect':
        team = _connect(workspace, body, context, base, scope, team)
    result = _board(team, base, profiles)
    if name == 'delivery-board' and (body.get('product') or body.get('project')):
        result['remote'] = _remote(workspace, base, actor, result, body)
    if _context(workspace, body) != context or _connection(workspace, scope) != team:
        raise FileExistsError('账号、产品绑定或团队目录在读取期间发生变化，请重新加载。')
    return result
