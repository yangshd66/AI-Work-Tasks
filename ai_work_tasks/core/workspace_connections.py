"""Device-local connection settings and explicit, read-only upstream sync."""
import os
import re
import sys
import uuid
from datetime import timedelta, date
from pathlib import Path

from ai_work_tasks.runtime import atomic, configuration, json_text, service_url
from ai_work_tasks.core.project_settings import read_workspace
from ai_work_tasks.tasks.work_task_plan import connect_gitlab
from ai_work_tasks.tasks.work_tasks import TaskStore, clean, monday, workday
from ai_work_tasks.integrations.zentao_tasks import ZenTao, ZenTaoError, login_file, task_id
from ai_work_tasks.integrations.workspace_ai import TOOLS as TOOL_ORDER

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


# One Keychain read per process per credential: every sync opens a fresh ZenTao/GitLab client, and
# each read that the Keychain has to confirm would otherwise pop the system prompt again.
_secret_cache = {}


def stored_secret(cfg, service):
    pair = credential(cfg, service)
    if pair in _secret_cache:
        return _secret_cache[pair]
    try:
        secret = vault().get_password(*pair)
    except Exception as error:
        raise ValueError('无法读取系统凭据，请检查授权或重新保存连接。') from error
    if not secret:
        raise ValueError('系统凭据已失效，请重新保存连接。')
    _secret_cache[pair] = secret
    return secret


def forget_secret(service):
    """Drop the cached copy after a credential is added, replaced or removed."""
    prefix = f'AI Work Tasks/{service}/'
    for value in [key for key in _secret_cache if key[0].startswith(prefix)]:
        _secret_cache.pop(value, None)


def external(cfg, service):
    if service == 'zentao':
        return bool(cfg.get('zentao_login_file') or os.environ.get('WORK_TASK_ZENTAO_PASSWORD'))
    return bool(cfg.get('gitlab_auth_helper') or cfg.get('gitlab_token_file')
                or os.environ.get('WORK_TASK_GITLAB_TOKEN'))


def settings(root):
    cfg = configuration(root)
    result = {key: str(cfg.get(key) or '') for key in FIELDS}
    result['git_roots'] = git_roots(cfg)
    result['tool_order'] = [t for t in cfg.get('tool_order') or TOOL_ORDER if t in TOOL_ORDER] or list(TOOL_ORDER)
    if not result['zentao_account'] and cfg.get('zentao_login_file'):
        try:
            result['zentao_account'] = login_file(root, cfg['zentao_login_file'])[1]
        except ZenTaoError:
            pass
    for service, field in SERVICES.items():
        known = bool(cfg.get(service + '_keyring') or external(cfg, service))
        result[service + '_stored'] = bool(cfg.get(service + '_keyring'))
        result['has_' + field.split('_')[-1]] = known
        result[service + '_ready'] = bool(known and result[service + '_url'] and result[service + '_account'])
    return result


def save_settings(root, body):
    store = TaskStore(root)
    with store.lock():
        old = configuration(root)
        public = settings(root)
        cfg = old.copy()
        for key in FIELDS:
            value = clean(body.get(key, public[key]), 2048, '请检查连接配置。')
            if value and key.endswith('_url'):
                value = service_url(value, service=key.removesuffix('_url'))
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

        if any(cfg['zentao_' + field] != public['zentao_' + field] for field in ('url', 'account')):
            # Only week buckets carry ``tasks``; 7.0's top-level ``links`` / ``summaries`` / ``reports`` do not.
            if public['zentao_url'] and any(isinstance(w, dict) and w.get('tasks') for w in store.read().values()):
                raise ValueError('当前目录已有禅道记录，更换站点或账号请使用新的数据目录。')
        added, retired = [], []
        try:
            for service, field in SERVICES.items():
                key = service + '_keyring'
                secret = body.get(field, '')
                if not isinstance(secret, str) or '\0' in secret or len(secret) > 2000:
                    raise ValueError('请检查凭据格式。')
                changed = any(cfg[service + k] != public[service + k] for k in ('_url', '_account'))
                drop = body.get('clear_' + service) is True
                if changed and public[service + '_url'] and external(old, service):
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
        for service in SERVICES:
            forget_secret(service)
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


def action(root, name, body):
    if name == 'connections-save':
        return save_settings(root, body)
    if name == 'zentao-form':
        # Read-only: the create form's selectable modules for a ZenTao project.
        project = str(body.get('project') or '')
        if not project.isdigit():
            raise ValueError('请先为子项目绑定禅道项目。')
        _, modules = ZenTao(root).create_form(project)
        return {'modules': modules, 'types': ZenTao.CREATE_TYPES}
    if name == 'zentao-my-open':
        # Read-only: the signed-in user's unfinished ZenTao tasks, optionally narrowed to one
        # execution (禅道项目 / 执行) or one product. Feeds the「关联现有任务」list of the new-task
        # wizard; the caller marks the ones already imported so they are not offered twice.
        #
        # ZenTao tasks come in two shapes: iteration tasks carry ``execution_id`` (plus the project
        # they belong to), while tasks opened directly on a project carry only ``project_id``. A
        # node bound to that project must still see its project-level tasks, so an ``execution``
        # filter matches either the execution itself or the project the execution belongs to.
        execution = str(body.get('execution') or '').strip()
        product = str(body.get('product') or '').strip()
        project = str(body.get('project') or '').strip()
        for label, value in (('禅道项目编号', execution), ('禅道产品编号', product), ('禅道项目编号', project)):
            if value and not value.isdigit():
                raise ValueError(label + '无效。')
        if project and not execution:
            execution = project
        api = ZenTao(root)
        rows = api.assigned(reuse=body.get('background') is not True)
        # The project a bound execution belongs to: read from ZenTao so a task with only a
        # ``project_id`` can be recognised. ``project_relation`` answers for a project id (older
        # builds / tasks opened on the project); an execution (15+) is read from its own view. One
        # failed lookup only narrows the list, it never blocks.
        def relation_of(node):
            try:
                return api.project_relation(node)
            except Exception:
                pass
            try:
                block = api.view(f'/execution-view-{node}.json').get('execution') or {}
                return {'id': str(block.get('project') or block.get('projectID') or node),
                        'products': [{'id': api.remote_id(block.get('product'), block.get('productID'))}]}
            except Exception:
                return {'id': node, 'products': []}
        project_ids = set()
        if execution:
            relation = relation_of(execution)
            project_ids = {execution, str(relation.get('id') or execution)}
            if not product:
                product = next((p['id'] for p in relation.get('products') or [] if p.get('id')), '')
        elif product:
            # Product-only filter: the product's executions (and the projects they belong to) are
            # the nodes whose tasks count; a failed read only means project-level tasks are not matched.
            try:
                for execution_row in api.executions(product):
                    project_ids.add(str(execution_row['id']))
                    project_ids.add(str(relation_of(execution_row['id']).get('id') or ''))
            except Exception:
                pass
        project_ids -= {''}
        found = []
        for row in rows:
            if row.get('status') in ('done', 'closed', 'cancel', 'cancelled', 'canceled'):
                continue
            row_execution = str(row.get('execution_id') or '')
            row_product = str(row.get('product_id') or '')
            # A task opened directly on a project has no execution: it belongs to the node bound to
            # that project (matched by business project id), and to the product that project is in.
            row_project = str(row.get('business_project_id') or row.get('project_id') or '')
            if execution:
                # An iteration task carries its execution: it belongs to that execution *only*, so
                # two executions of the same project never see each other's tasks. The project match
                # is reserved for project-level tasks (no execution at all).
                if row_execution:
                    if row_execution != execution:
                        continue
                elif row_project not in project_ids:
                    continue
            elif project and row_project != project:
                continue
            if product and row_product != product and not (not row_product and row_project in project_ids):
                continue
            found.append({k: row.get(k, '') for k in (
                'id', 'name', 'status', 'priority', 'deadline', 'estimate', 'consumed', 'story',
                'product_id', 'execution_id', 'execution_name', 'project_id', 'business_project_id', 'url')})
        found.sort(key=lambda r: (r.get('deadline') or '9999-99-99', r['id']))
        return {'tasks': found}
    if name == 'zentao-wizard-tree':
        # Read-only: every ZenTao product the account may see, each with its executions and which of
        # them this workbench has bound (profile ids), for the new-task wizard's two selects. Bound
        # products the account can no longer see are kept so existing local projects stay selectable.
        local = read_workspace(root)
        bound_products = {str(p.get('product_id')): ident for ident, p in local.get('profiles', {}).items()
                          if not p.get('parent_id') and p.get('product_id')}
        bound_nodes = {str(p.get('zentao_id')): ident for ident, p in local.get('profiles', {}).items()
                       if p.get('parent_id') and p.get('zentao_id')}
        api = ZenTao(root)
        products, warnings = [], []
        seen = set()
        for row in api.products():
            ident = row['id']
            seen.add(ident)
            try:
                executions, error = api.executions(ident), ''
            except Exception as failure:
                executions, error = [], str(failure)
                warnings.append(f'产品 #{ident} {row["name"]} 的项目列表读取失败：{error}')
            products.append(dict(row, profile_id=bound_products.get(ident, ''), error=error,
                                 executions=[dict(e, profile_id=bound_nodes.get(e['id'], '')) for e in executions]))
        for ident, profile_id in bound_products.items():
            if ident in seen:
                continue
            profiles = local.get('profiles', {})
            name = next((p.get('project') for p in profiles.values() if p.get('id') == profile_id), '')
            executions = []
            for zentao_id, node_id in bound_nodes.items():
                node = profiles.get(node_id) or {}
                if str(node.get('parent_id')) != profile_id:
                    continue
                executions.append({'id': zentao_id, 'name': node.get('project') or '项目 #' + zentao_id, 'status': '',
                                   'begin': '', 'end': '', 'tasks': 0, 'done': 0, 'hours': 0, 'url': '',
                                   'project_style': False, 'profile_id': node_id})
            products.append({'id': ident, 'name': name or '产品 #' + ident, 'status': '', 'url': '',
                             'profile_id': profile_id, 'error': '当前账号无法读取该产品，仅列出已绑定的项目。',
                             'executions': executions})
        return {'products': products, 'warnings': warnings}
    if name == 'zentao-create':
        # Create a real task in ZenTao, then import it into this week's list like a normal sync.
        row = {
            'name': clean(body.get('name', ''), 500, '请填写任务名称。'),
            'type': body.get('type') or 'devel', 'pri': int(body.get('pri') or 3),
            'module': str(body.get('module') or '0'), 'story': str(body.get('story') or '0'),
            'assignedTo': body.get('assignedTo') or '', 'estimate': float(body.get('estimate') or 0),
            'estStarted': clean(body.get('estStarted', ''), 10, '请检查开始日期。'),
            'deadline': clean(body.get('deadline', ''), 10, '请检查截止日期。'),
            'desc': clean(body.get('desc', ''), 20000, '任务描述过长。'),
        }
        if not row['name']:
            raise ValueError('请填写任务名称。')
        if row['type'] not in ZenTao.CREATE_TYPES:
            raise ValueError('请选择有效的任务类型。')
        if row['pri'] not in (1, 2, 3, 4):
            raise ValueError('请选择 1 到 4 的优先级。')
        if not 0 <= row['estimate'] <= 1000:
            raise ValueError('请检查预计工时。')
        project = str(body.get('project') or '')
        if not project.isdigit():
            raise ValueError('请先选择禅道项目 / 执行。')
        ident = ZenTao(root).create_task(project, row)
        result = sync(root, workday(body.get('day')), ident)
        result.update(id=ident, url=f'/task-view-{ident}.html')
        # The task now exists upstream. Mirror its product / execution into the local project tree so
        # the developer never has to maintain the project by hand: the wizard passes the remote
        # product and node names it offered, and an auto-created project carries no repositories —
        # the task simply starts without a checkout and the folder can be filled in later.
        result['binding'] = bind_created_task(root, ident, body, result)
        return result
    if name == 'connections-test':
        service = body.get('service')
        if service == 'zentao':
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
        return ZenTao(root).scores(role=role, period=period, account=account or None, start=start, end=end)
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
    return sync(root, workday(body.get('date')), body.get('links'), reuse=body.get('background') is True)


def sync(root, day, links=None, reuse=False):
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
    client = ZenTao(root)
    if links is None:
        try:
            assigned = client.assigned(reuse=reuse)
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
            updates[key] = client.details(key), client.worklog(key)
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


def bind_created_task(root, ident, body, result):
    """Give a task just created in ZenTao its local home (product → node), without asking the
    developer to maintain projects.

    The wizard names the ZenTao *product* (``product``: remote id) and the *project / execution*
    (``project``: remote id, ``execution_name``) the task was created in. Both are mirrored into
    the local tree through ``merge_work_into_profiles`` — matched by remote ID only, so an existing
    binding is reused and never duplicated. The new task's local copies are then bound to that node
    the same way ``merge_project_work`` does it. An auto-created project carries no repositories;
    the task starts without a checkout and the folder can be supplied later. Never writes ZenTao.
    """
    from ai_work_tasks.domain.work_index import merge_work_into_profiles
    from ai_work_tasks.tasks.work_tasks import serial
    local = read_workspace(root)
    if not local.get('role'):
        return {'profile_id': '', 'created': False}
    product_id = str(body.get('product') or '').strip()
    node_id = str(body.get('project') or '').strip()
    if not (product_id.isdigit() and node_id.isdigit()):
        return {'profile_id': '', 'created': False}
    product_name = str(body.get('product_name') or '')[:200] or f'产品 #{product_id}'
    node_name = str(body.get('execution_name') or '')[:200] or f'项目 #{node_id}'
    with TaskStore(root).lock():
        local = read_workspace(root)
        group = {'id': product_id, 'name': product_name, 'url': '', 'projects': [
            {'id': node_id, 'execution_id': node_id, 'name': node_name, 'url': '', 'item_keys': []}]}
        created_products, created_nodes, _ = merge_work_into_profiles(local['profiles'], [group], serial)
        nodes, products = _profile_index(local)
        node = nodes.get(node_id) or products.get(product_id)
        profile_id = node['id'] if node else ''
        store = TaskStore(root)
        data = store.read()
        linked = []
        for week, bucket in data.items():
            if not (isinstance(bucket, dict) and isinstance(bucket.get('tasks'), dict)):
                continue
            for key, task in bucket['tasks'].items():
                if str(key) == str(ident) and not (task.get('workspace') or {}).get('profile_id'):
                    task.setdefault('workspace', {})['profile_id'] = profile_id
                    linked.append(key)
        if linked:
            store.write(data)
        if created_products or created_nodes:
            atomic(root / 'workspace.json', json_text(local))
    return {'profile_id': profile_id, 'created': bool(created_products or created_nodes),
            'linked': linked, 'created_products': created_products, 'created_nodes': created_nodes}


def _profile_index(local):
    nodes = {str(p.get('zentao_id') or ''): p for p in local['profiles'].values()
             if p.get('parent_id') and p.get('zentao_id')}
    products = {str(p.get('product_id') or ''): p for p in local['profiles'].values()
                if not p.get('parent_id') and p.get('product_id')}
    return nodes, products
