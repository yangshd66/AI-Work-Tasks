"""Device-local connection settings and explicit, read-only upstream sync."""
import os
import re
import sys
import uuid
from datetime import timedelta, date
from pathlib import Path

from .runtime import atomic, configuration, json_text, service_url
from .work_task_plan import connect_gitlab
from .work_tasks import TaskStore, clean, monday, workday
from .zentao_tasks import ZenTao, ZenTaoError, login_file, task_id

FIELDS = ('zentao_url', 'zentao_account', 'gitlab_url', 'gitlab_account',
          'git_root', 'git_name', 'git_email')
SERVICES = {'zentao': 'zentao_password', 'gitlab': 'gitlab_token'}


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


def settings(root):
    cfg = configuration(root)
    result = {key: str(cfg.get(key) or '') for key in FIELDS}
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

        if any(cfg['zentao_' + field] != public['zentao_' + field] for field in ('url', 'account')):
            if public['zentao_url'] and any(w['tasks'] for w in store.read().values()):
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
    if name == 'connections-test':
        service = body.get('service')
        if service == 'zentao':
            ZenTao(root)
        elif service == 'gitlab':
            connect_gitlab(root, settings(root)['git_root'] or root)
        else:
            raise ValueError('请选择要测试的连接。')
        return {'message': '连接正常，已核对登录信息。'}
    if name != 'sync':
        raise ValueError('未知连接操作。')
    return sync(root, workday(body.get('date')), body.get('links'))


def sync(root, day, links=None):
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
            assigned = client.assigned()
        except ZenTaoError as error:
            if not keys:
                raise
            assigned = []
            warnings.append(f'读取指派列表失败，仅刷新已导入任务。{error}')
        for row in assigned:
            key = row['id']
            if key not in tasks and relevant(row, day):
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
