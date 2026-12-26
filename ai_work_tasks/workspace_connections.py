"""Device-local connection settings and explicit, read-only upstream sync."""
import os
import re
import sys
import uuid
from datetime import timedelta, date
from pathlib import Path

from . import company
from .admin_session import AccessDenied
from .runtime import atomic, configuration, json_text, service_url
from .project_settings import read_workspace
from .work_task_plan import connect_gitlab
from .work_tasks import TaskStore, clean, monday, workday
from .zentao_tasks import UnconfirmedWrite, ZenTao, ZenTaoError, login_file, task_id, zentao_number
from .workspace_ai import TOOLS as TOOL_ORDER

FIELDS = ('zentao_url', 'zentao_account', 'gitlab_url', 'gitlab_account',
          'git_root', 'git_name', 'git_email')
# AI tools in preference order (same set as the task tool picker). The first one is the default;
# projects and tasks may still override the tool individually.
SERVICES = {'zentao': 'zentao_password', 'gitlab': 'gitlab_token'}


def git_roots(cfg):
    """All configured code roots. ``git_roots`` is a list; ``git_root`` is kept as the primary one."""
    roots = []
    for item in [cfg.get('git_root'), *(cfg.get('git_roots') or [])]:
        if item and item not in roots:
            roots.append(item)
    return roots


def vault():
    try:
        if sys.platform == 'darwin':
            from keyring.backends.macOS import Keyring
            return Keyring()
        if sys.platform == 'win32':
            from keyring.backends.Windows import WinVaultKeyring
            return WinVaultKeyring()
    except ImportError:
        pass
    raise ValueError('系统凭据库不可用。源码运行请安装 keyring 或改用环境变量。')


def credential(cfg, service):
    return (f"AI Work Tasks/{service}/{cfg[service + '_keyring']}",
            cfg[service + '_account'] + '@' + cfg[service + '_url'])


def stored_secret(cfg, service):
    try:
        secret = vault().get_password(*credential(cfg, service))
    except Exception as error:
        raise ValueError('无法读取系统凭据，请检查授权或重新保存连接。') from error
    if not secret:
        raise ValueError('系统凭据已失效，请重新保存连接。')
    return secret


def external(cfg, service):
    if service == 'zentao':
        return bool(cfg.get('zentao_login_file') or os.environ.get('WORK_TASK_ZENTAO_PASSWORD'))
    return bool(cfg.get('gitlab_auth_helper') or cfg.get('gitlab_token_file')
                or os.environ.get('WORK_TASK_GITLAB_TOKEN'))


def settings(root, *, management=None):
    cfg = configuration(root)
    if management is not None:
        # Management only needs the company sites, signed-in accounts and readiness.
        try:
            ready = management.matches(cfg, 'zentao') and bool(cfg.get('zentao_keyring') or external(cfg, 'zentao'))
        except ValueError:
            ready = False
        return dict(management.bindings(), gitlab_account=management.user['username'],
                    gitlab_ready=True, zentao_ready=ready)
    snapshot = company.current(root)
    result = {key: str(cfg.get(key) or '') for key in FIELDS}
    result.update(snapshot.bindings())
    if not result['gitlab_account']:
        result['gitlab_account'] = snapshot.user.get('username', '')
    result['git_roots'] = git_roots(cfg)
    result['tool_order'] = [t for t in cfg.get('tool_order') or TOOL_ORDER if t in TOOL_ORDER] or list(TOOL_ORDER)
    if not result['zentao_account'] and cfg.get('zentao_login_file'):
        try:
            result['zentao_account'] = login_file(root, cfg['zentao_login_file'])[1]
        except ZenTaoError:
            pass
    for service, field in SERVICES.items():
        try:
            bound = snapshot.matches(cfg, service)
        except ValueError:
            bound = False
        if snapshot.locked:
            bound = bound and bool(snapshot.scope if service == 'gitlab' else snapshot.member)
        known = bound and bool(cfg.get(service + '_keyring') or external(cfg, service))
        result[service + '_rebind'] = not bound
        result[service + '_stored'] = bound and bool(cfg.get(service + '_keyring'))
        result['has_' + field.split('_')[-1]] = known
        result[service + '_ready'] = bool(known and result[service + '_url'] and result[service + '_account'])
    return result


def save_settings(root, body):
    store = TaskStore(root)
    with store.lock():
        old = configuration(root)
        public = settings(root)
        snapshot = company.current(root)
        managed = snapshot.bindings()
        cfg = old.copy()
        for key in FIELDS:
            value = clean(body.get(key, public[key]), 2048, '请检查连接配置。')
            if value and key.endswith('_url'):
                value = service_url(value, service=key.removesuffix('_url'))
            if key in managed:
                if value != managed[key]:
                    raise ValueError('公司站点和映射账号由公共配置维护。')
                service = key.split('_')[0]
                # Displaying a new endpoint must not silently rebind or retire a secret.
                if not body.get(SERVICES[service]):
                    value = old.get(key, '')
            if (key == 'gitlab_account' and not old.get(key) and snapshot.user
                    and value == snapshot.user['username'] and not body.get('gitlab_token')):
                value = ''
            cfg[key] = value
        if cfg['git_root'] and cfg['git_root'] != public['git_root']:
            path = Path(cfg['git_root']).expanduser()
            if not path.is_absolute() or not path.is_dir():
                raise ValueError('请选择本机已存在的代码根目录。')
            cfg['git_root'] = str(path.resolve())
        # Multiple code roots (e.g. several Git workspaces). Each must be an existing directory.
        roots = body.get('git_roots', public['git_roots'])
        if isinstance(roots, str):
            roots = [line.strip() for line in roots.splitlines() if line.strip()]
        if not isinstance(roots, list) or len(roots) > 20:
            raise ValueError('代码目录最多 20 个。')
        cleaned = []
        for item in roots:
            path = Path(str(item)).expanduser()
            if not path.is_absolute() or not path.is_dir():
                raise ValueError(f'代码目录不存在：{item}')
            resolved = str(path.resolve())
            if resolved not in cleaned:
                cleaned.append(resolved)
        if cfg['git_root']:
            primary = str(Path(cfg['git_root']).expanduser().resolve())
            if primary not in cleaned:
                cleaned.insert(0, primary)
        cfg['git_roots'] = cleaned
        if cleaned and not cfg['git_root']:
            cfg['git_root'] = cleaned[0]
        order = body.get('tool_order', public['tool_order'])
        if not isinstance(order, list) or not order or any(t not in TOOL_ORDER for t in order):
            raise ValueError('请检查 AI 工具优先级。')
        cfg['tool_order'] = list(dict.fromkeys(order))

        def changed_binding(service):
            old_url = old.get(service + '_url')
            if old_url:
                old_url = service_url(old_url, service=service)
            return ((old_url or '') != cfg[service + '_url']
                    or (old.get(service + '_account') or '') != cfg[service + '_account'])

        if changed_binding('zentao'):
            if old.get('zentao_url') and any(w['tasks'] for w in store.read().values()):
                raise ValueError('当前目录已有禅道记录，更换站点或账号请使用新的数据目录。')
        from . import binding
        binding.guard_settings_write(root, old, cfg, body)
        added, retired = [], []
        try:
            for service, field in SERVICES.items():
                key = service + '_keyring'
                secret = body.get(field, '')
                if not isinstance(secret, str) or '\0' in secret or len(secret) > 2000:
                    raise ValueError('请检查凭据格式。')
                changed = changed_binding(service)
                drop = body.get('clear_' + service) is True
                if changed and old.get(service + '_url') and external(old, service):
                    raise ValueError('切换站点或账号需要新凭据，不能沿用环境变量或外部配置。')
                if old.get(key) and (changed or drop or secret):
                    retired.append(credential(old, service))
                    cfg.pop(key, None)
                if secret:
                    if not cfg[service + '_url'] or not cfg[service + '_account']:
                        raise ValueError('保存凭据前请先填写对应的站点地址和账号。')
                    cfg[key] = uuid.uuid4().hex
                    pair = credential(cfg, service)
                    try:
                        vault().set_password(*pair, secret)
                    except ValueError:
                        raise
                    except Exception as error:
                        raise ValueError('系统凭据库保存失败，请检查系统授权。') from error
                    added.append(pair)
            atomic(root / 'local.json', json_text(cfg))
        except Exception:
            for pair in added:
                try:
                    vault().delete_password(*pair)
                except Exception:
                    pass
            raise
        message = '连接设置已保存在本机。'
        for pair in retired:
            try:
                vault().delete_password(*pair)
            except Exception:
                message += ' 旧凭据已解绑，请在系统凭据库中手动清理。'
        return {'settings': settings(root), 'message': message}


def relevant(task, day):
    start = monday(day).isoformat()
    end = (monday(day) + timedelta(days=6)).isoformat()

    def valid(value):
        try:
            return date.fromisoformat(value).isoformat()
        except (ValueError, TypeError):
            return ''
    first, last = valid(task.get('start')), valid(task.get('deadline'))
    if task.get('status') in ('done', 'closed', 'cancel'):
        finished = valid(task.get('finished_at', '')[:10])
        return start <= (finished or last) <= end
    return (not first or first <= end) and (not last or last >= start)


def zentao_story_number(value):
    """Only the explicit ZenTao number or the legacy numeric story field."""
    if value is None or str(value).strip() in ('', '0'):
        return '0'
    number = zentao_number(value)
    if not number:
        raise ValueError('禅道需求编号只能是数字，请核对后重试。')
    return number


def assignee(value):
    account = clean(value, 100, '请填写有效的禅道账号。')
    if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,100}', account):
        raise ValueError('请填写有效的禅道账号。')
    return account


def bound_execution(root, project, requested=''):
    """Use only an explicitly bound execution id. Never infer one from the project number."""
    requested = zentao_number(requested) if requested not in (None, '') else ''
    local = read_workspace(root)
    bound = set()
    for profile in (local.get('profiles') or {}).values():
        if zentao_number(profile.get('zentao_id')) == project:
            ident = zentao_number(profile.get('zentao_execution_id'))
            if ident:
                bound.add(ident)
    if requested:
        if requested not in bound:
            raise ValueError('执行号与已绑定配置不一致，不能猜测禅道执行号。')
        return requested
    if len(bound) > 1:
        raise ValueError('同一禅道项目绑定了多个执行号，请核对配置。')
    return next(iter(bound), '')


def action(root, name, body, *, management=None):
    if management is not None:
        if (name not in ('zentao-scores', 'zentao-competence') or not management.principal
                or management.member.get('admin') is not True):
            raise AccessDenied('管理会话仅可读取公司数据。')
    elif name == 'zentao-competence' or body.get('role') == 'admin':
        raise AccessDenied('请从独立管理入口访问。')
    if name == 'connections-save':
        return save_settings(root, body)
    if name == 'zentao-form':
        # Read-only: the create form's selectable modules for a ZenTao project.
        project = zentao_number(body.get('project'))
        if not project:
            raise ValueError('请先为子项目绑定禅道项目。')
        company.require_employee(root, body.get('role'))
        execution = bound_execution(root, project, body.get('zentao_execution_id') or body.get('execution'))
        _, modules = ZenTao(root).create_form(project, execution)
        return {'modules': modules, 'types': ZenTao.CREATE_TYPES}
    if name == 'zentao-create':
        if body.get('confirmed') is not True:
            raise ValueError('请先确认要在禅道创建的任务。')
        # Create a real task in ZenTao, then import it into this week's list like a normal sync.
        # ``zentao_story_id`` is ZenTao's own story number. The local ``story_id`` (a profile-level
        # requirement serial) is deliberately never read here: it belongs to another numbering space.
        row = {
            'name': clean(body.get('name', ''), 500, '请填写任务名称。'),
            'type': body.get('type') or 'devel', 'pri': str(body.get('pri', 3)),
            'module': str(body.get('module') or '0'),
            'story': zentao_story_number(body.get('zentao_story_id', body.get('story'))),
            'assignedTo': assignee(body['assignedTo']) if body.get('assignedTo') else '',
            'estimate': float(body.get('estimate') or 0),
            'estStarted': clean(body.get('estStarted', ''), 10, '请检查开始日期。'),
            'deadline': clean(body.get('deadline', ''), 10, '请检查截止日期。'),
            'desc': clean(body.get('desc', ''), 20000, '任务描述过长。'),
        }
        if not row['name']:
            raise ValueError('请填写任务名称。')
        if row['type'] not in ZenTao.CREATE_TYPES:
            raise ValueError('请选择有效的任务类型。')
        if row['pri'] not in ('1', '2', '3', '4'):
            raise ValueError('请选择 1 到 4 的优先级。')
        if not 0 <= row['estimate'] <= 1000:
            raise ValueError('请检查预计工时。')
        project = zentao_number(body.get('project'))
        if not project:
            raise ValueError('请先为子项目绑定禅道项目。')
        for field in ('estStarted', 'deadline'):
            if row[field] and date.fromisoformat(row[field]).isoformat() != row[field]:
                raise ValueError('请检查任务日期。')
        if row['deadline'] and row['estStarted'] > row['deadline']:
            raise ValueError('截止日期不能早于开始日期。')
        day = workday(body.get('day'))
        verified = company.require_employee(root, body.get('role'))
        execution = bound_execution(root, project, body.get('zentao_execution_id') or body.get('execution'))
        client = ZenTao(root)
        try:
            ident = client.create_task(project, row, execution)
        except UnconfirmedWrite as error:
            return dict(id='', keys=[], confirmed=False, warning=str(error),
                        message=str(error) if '请勿重复' in str(error) else str(error) + '请勿重复提交。')
        except ZenTaoError:
            raise
        expected = dict(id=ident, project_id=project, zentao_story_id=zentao_number(row['story']),
                        name=row['name'], task_type_raw=row['type'],
                        assignee_account=row['assignedTo'] or client.account)
        if execution:
            expected['execution_id'] = execution
        result = sync(root, day, ident, client=client, expected=expected, verified=verified)
        result.update(id=ident, url=f'/task-view-{ident}.html', confirmed='zt-' + ident in result['keys'],
                      project_id=project, execution_id=execution)
        if not result['confirmed']:
            result['warning'] = result['message'] = f'禅道已返回任务 #{ident}，回读未确认，请勿重复创建。'
        return result
    if name == 'connections-test':
        service = body.get('service')
        if service == 'zentao':
            company.require_employee(root, body.get('role'))
            ZenTao(root)
        elif service == 'gitlab':
            connect_gitlab(root, settings(root)['git_root'] or root)
        else:
            raise ValueError('请选择要测试的连接。')
        return {'message': '连接正常，已核对登录信息。'}
    if name == 'zentao-scores':
        # Read-only: competence score from the ZenTao team dashboard. ``account`` defaults to
        # the signed-in user; ``start``/``end`` (YYYY-MM-DD) switch to a custom date range.
        role = {'product': 'Product', 'dev': 'Development', 'qa': 'Test'}.get(str(body.get('role') or 'dev'), 'Development')
        period = str(body.get('period') or 'quarter')
        if period not in ('month', 'quarter', 'year', 'custom'):
            raise ValueError('统计周期无效。')
        account = str(body.get('account') or '').strip()
        if account and not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}', account):
            raise ValueError('人员账号格式无效。')
        start = str(body.get('start') or '').strip() or None
        end = str(body.get('end') or '').strip() or None
        if period == 'custom' and not (start and end):
            raise ValueError('请选择开始和结束日期。')
        if management is None:
            company.require_employee(root, body.get('role'))
            if account and account != settings(root)['zentao_account']:
                raise AccessDenied('员工只可查看本人评分。')
            account = ''
        result = ZenTao(root).scores(role=role, period=period, account=account or None, start=start, end=end)
        if management is None:
            return {k: v for k, v in result.items() if k not in ('peers', 'roster')}
        return result
    if name == 'zentao-competence':
        # Read-only: company-wide competence data for the admin capability view. One request to the
        # scoring endpoint carries everybody; ``trend`` adds that many earlier periods (0 = none).
        period = str(body.get('period') or 'quarter')
        if period not in ('month', 'quarter', 'year'):
            raise ValueError('统计周期无效。')
        try:
            trend = int(body.get('trend', 4))
        except (TypeError, ValueError):
            raise ValueError('趋势周期数无效。') from None
        if not 0 <= trend <= 8:
            raise ValueError('趋势周期数应在 0 到 8 之间。')
        # Optional project scope (ZenTao project id) and "the period still running" switch.
        project = str(body.get('project') or '').strip() or None
        if project and not re.fullmatch(r'[1-9]\d{0,9}', project):
            raise ValueError('项目编号无效。')
        current = body.get('current') in (True, 1, '1', 'true', 'True', 'on')
        return ZenTao(root).competence(period=period, trend=trend, project=project, current_only=current)
    if name != 'sync':
        raise ValueError('未知连接操作。')
    return sync(root, workday(body.get('date')), body.get('links'), role=body.get('role'))


def zentao_write(root, name, body, original, check_revision, *, verified=None):
    """Check the live task before POST. Only a matching read-back confirms the change."""
    company.require_employee(root, body.get('role'), verified=verified)
    ident = str(original['id'])
    kind = 'assign' if name == 'zentao-assign' else 'close'
    comment = clean(body.get('comment', ''), 2000, '备注最多 2000 字。')
    account = assignee(body.get('assignedTo', '')) if kind == 'assign' else ''
    client = ZenTao(root)
    before = client.details(ident)
    if kind == 'close' and before['status'] == 'closed':
        raise ZenTaoError(f'任务 #{ident} 已关闭，无需重复操作。')
    if kind == 'assign' and before['assignee_account'] == account:
        raise ZenTaoError(f'任务 #{ident} 已指派给 {account}，无需重复操作。')
    fields = ('url', 'project_id', 'execution_id', 'zentao_story_id', 'name', 'status', 'assignee_account', 'updated_at')
    if not before['status'] or any(original[k] != before[k] for k in fields if k in original):
        raise FileExistsError('禅道任务已经变化，请同步后重新确认。')
    if original.get('execution_id') and before.get('execution_id') != original.get('execution_id'):
        raise FileExistsError('禅道任务已经变化，请同步后重新确认。')
    if original.get('project_id') and before.get('project_id') != original.get('project_id'):
        raise FileExistsError('禅道任务已经变化，请同步后重新确认。')
    warning = ''
    try:
        client.change_task(ident, kind, account, comment, check_revision)
    except UnconfirmedWrite as error:
        warning = str(error)
    result = dict(key='zt-' + ident, id=ident, confirmed=False, task=None,
                  before={k: before[k] for k in ('status', 'assignee_account', 'owner')})
    try:
        after = client.details(ident)
    except (ZenTaoError, OSError, ValueError) as error:
        result['warning'] = result['message'] = warning or f'禅道已接受请求，回读未确认，请勿重复提交。{error}'
        if '请勿重复' not in result['warning']:
            result['warning'] = result['message'] = result['warning'] + '请勿重复提交。'
        return result
    result['task'] = after
    expected = ('assignee_account', account) if kind == 'assign' else ('status', 'closed')
    if (after.get(expected[0]) != expected[1] or not after.get('status')
            or any(after.get(k) != before.get(k) for k in ('id', 'project_id', 'execution_id', 'zentao_story_id'))):
        result['warning'] = result['message'] = '禅道已接受请求，回读内容不一致，结果未确认，请勿重复提交。'
        return result
    return dict(result, confirmed=True, message='已写入禅道并回读确认。')


def sync(root, day, links=None, *, client=None, expected=None, role=None, verified=None):
    company.require_employee(root, role, verified=verified)
    store = TaskStore(root)
    # HTTP requests may take minutes on a VPN. Only lock while merging into
    # the latest local copy, and skip any upstream rows changed meanwhile.
    config = configuration(root)
    original = store.week(store.read(), day)
    tasks = original['tasks']
    warnings = []
    if links is not None:
        raw = clean(links, 6000, '请填写任务 ID 或详情链接。')
        keys = list(dict.fromkeys(task_id(part, root) for part in re.split(r'[\s,，]+', raw) if part))
        if not 1 <= len(keys) <= 20:
            raise ValueError('每次可导入 1 至 20 个禅道任务。')
    else:
        keys = [key for key, task in tasks.items() if task.get('active')]
    if client is None:
        client = ZenTao(root)
    if links is None:
        try:
            assigned = client.assigned()
        except ZenTaoError as error:
            if not keys:
                raise
            assigned = []
            warnings.append(f'读取指派列表失败，仅刷新已导入任务。{error}')
        # Tasks deleted on this machine stay deleted: an automatic sync must not bring them back.
        dismissed = set(read_workspace(root).get('dismissed', []))
        for row in assigned:
            key = row['id']
            if key not in tasks and key not in dismissed and relevant(row, day):
                keys.append(key)
    updates = {}
    for key in keys:
        try:
            detail = client.details(key)
            if expected and any(detail.get(k) != v for k, v in expected.items()):
                warnings.append(f'#{key} 禅道回读内容与创建时不一致。')
                continue
            updates[key] = detail, client.worklog(key)
        except ZenTaoError as error:
            warnings.append(f'#{key} {error}')

    def upstream(bucket, key):
        task = bucket['tasks'].get(key, {})
        local = {'workspace', 'mapping', 'local_path', 'attachments', 'resources', 'routes'}
        return ({k: v for k, v in task.items() if k not in local},
                {k: v for k, v in bucket['logs'].items() if v['task_id'] == key})

    synced = []
    with store.lock():
        if config != configuration(root):
            raise FileExistsError('连接设置已变化，请重新同步。')
        data = store.read()
        week = store.week(data, day)
        for key, (detail, entries) in updates.items():
            if upstream(original, key) != upstream(week, key):
                warnings.append(f'#{key} 已在其他窗口更新，请重新同步。')
                continue
            store.merge_remote(week, day, key, detail, entries, data=data)
            week['tasks'][key]['active'] = True
            synced.append('zt-' + key)
        if synced:
            store.write(data)
    return {'message': f'已更新本周 {len(synced)} 项任务。', 'warnings': warnings, 'keys': synced}
