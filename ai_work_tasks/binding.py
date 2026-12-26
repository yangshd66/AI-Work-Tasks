"""Mandatory GitLab and ZenTao account binding. Secrets never enter status payloads."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from . import company
from .admin_session import AccessDenied
from .company_config import bootstrap
from .runtime import atomic, configuration, json_text, now, service_url
from .work_task_plan import GitLabDenied, GitLabOffline, gitlab_api, gitlab_token
from .zentao_tasks import SameSiteRedirect, ZenTao, ZenTaoError

SESSION = {}
OAUTH = {}
LOCK = threading.Lock()
OAUTH_TTL = 600
MARKER = 'binding-verified.json'
REPAIR = 'binding-repair.json'
OWNER_FIELDS = ('gitlab_url', 'gitlab_id', 'gitlab_account', 'zentao_url', 'zentao_account')
ALLOWED_ACTIONS = ('binding-save', 'binding-verify', 'binding-oauth-start', 'identity', 'company-config')
ALLOWED_GET = {'/', '/workspace', '/favicon.ico', '/favicon.svg', '/api/workspace',
               '/oauth/gitlab/callback'}
PERSONAL_FIELDS = ('git_root', 'git_name', 'git_email', 'git_roots', 'tool_order')
BINDING_FIELDS = ('zentao_url', 'zentao_account', 'gitlab_url', 'gitlab_account',
                  'gitlab_token', 'zentao_password', 'clear_gitlab', 'clear_zentao',
                  'gitlab_oauth_client_id')


def _root(root):
    return str(Path(root).resolve())


def _marker(root):
    return Path(root) / '.company' / MARKER


def _repair(root):
    return Path(root) / '.company' / REPAIR


def _repair_pending(root):
    return _repair(root).exists()


def _mark_repair(root):
    folder = Path(root) / '.company'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic(_repair(root), json_text(dict(pending=True)))


def _clear_repair(root):
    try:
        _repair(root).unlink()
    except FileNotFoundError:
        pass


def _company_mapping_ok(root, source):
    if not source:
        return True
    snapshot = company.current(root)
    return bool(snapshot.member) and snapshot.status == 'verified'


def _release_repair_after_live_verify(root, session, source=None):
    """Clear repair only after original dual accounts pass a live full check."""
    if (not session.get('ready') or session.get('offline') or session.get('status') != 'verified'
            or not owner_matches(root)):
        return False
    try:
        cfg = configuration(root)
    except (OSError, ValueError):
        return False
    if not _credentials_present(root, cfg, 'gitlab') or not _credentials_present(root, cfg, 'zentao'):
        return False
    if source is None:
        try:
            source = bootstrap(root)
        except (OSError, ValueError, RecursionError):
            return False
    if not _company_mapping_ok(root, source):
        return False
    _clear_repair(root)
    return True


def _fingerprint(cfg, user=None, member=None):
    return hashlib.sha256(json.dumps({
        'gitlab_url': cfg.get('gitlab_url') or '',
        'gitlab_account': (user or {}).get('username') or cfg.get('gitlab_account') or '',
        'gitlab_id': (user or {}).get('id') or '',
        'zentao_url': cfg.get('zentao_url') or '',
        'zentao_account': (member or {}).get('zentao_account') or cfg.get('zentao_account') or '',
    }, sort_keys=True).encode()).hexdigest()


REPAIR_MESSAGE = '上次换绑未完成，请用原 GitLab 与禅道账号在线重新验证。配置和个人数据已保留。'


def public_status(root):
    """Sanitized binding status. Never include tokens, passwords or personal records."""
    root = Path(root)
    session = SESSION.get(_root(root), {})
    cfg = {}
    try:
        cfg = configuration(root)
    except (OSError, ValueError):
        cfg = {}
    source = None
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        source = {'invalid': True}
    gitlab_url = (source or {}).get('gitlab_url') or cfg.get('gitlab_url') or ''
    client_id = (source or {}).get('gitlab_oauth_client_id') or cfg.get('gitlab_oauth_client_id') or ''
    unlocked = ready(root)
    status = session.get('status') or 'required'
    message = session.get('message') or '请先绑定并验证本人的 GitLab 与禅道账号。'
    verified_at = session.get('verified_at') or ''
    if not unlocked and (status == 'verified' or (status == 'offline' and session.get('ready'))):
        status = 'required'
        message = REPAIR_MESSAGE if _repair_pending(root) else '请先绑定并验证本人的 GitLab 与禅道账号。'
        verified_at = ''
    elif not unlocked and _repair_pending(root) and status == 'required' and not session.get('message'):
        message = REPAIR_MESSAGE
    return dict(
        ready=unlocked,
        mode='company' if source else 'open',
        status=status,
        message=message,
        gitlab_url=gitlab_url,
        gitlab_account=session.get('gitlab_account') or cfg.get('gitlab_account') or '',
        zentao_url=session.get('zentao_url') or cfg.get('zentao_url') or '',
        zentao_account=session.get('zentao_account') or cfg.get('zentao_account') or '',
        gitlab_locked=bool(source),
        zentao_locked=bool(source and (session.get('zentao_account') or cfg.get('zentao_account'))),
        oauth_available=bool(client_id),
        offline=bool(session.get('offline')) and unlocked,
        verified_at=verified_at if unlocked else '',
    )


def ready(root):
    session = SESSION.get(_root(root), {})
    if _repair_pending(root) or not session.get('ready'):
        return False
    try:
        cfg = configuration(root)
    except (OSError, ValueError):
        return False
    if not _credentials_present(root, cfg, 'gitlab') or not _credentials_present(root, cfg, 'zentao'):
        return False
    snapshot = company.current(root)
    if snapshot.locked and snapshot.status in (
            'auth_failed', 'unmatched', 'invalid_config', 'invalid_bootstrap',
            'site_changed', 'connection_required'):
        return False
    return owner_matches(root)


def require(root):
    ensure(root, live=False)
    if not ready(root):
        raise AccessDenied(public_status(root)['message'])
    if not owner_matches(root):
        raise AccessDenied('当前账号与本机已有个人数据所属账号不一致。请改回原账号，或使用新的数据目录。')
    return SESSION[_root(root)]


def require_admin(root):
    """Admin entry needs a live dual-account bind. Does not read personal tasks."""
    ensure(root, live=True)
    session = SESSION.get(_root(root), {})
    if (not ready(root) or session.get('offline') or session.get('status') != 'verified'
            or not owner_matches(root)):
        raise AccessDenied('管理员入口需要先完成并验证 GitLab 与禅道双账号绑定。')
    return session


def invalidate(root, message='请重新绑定并验证本人的 GitLab 与禅道账号。'):
    with LOCK:
        SESSION[_root(root)] = dict(ready=False, status='required', message=message, offline=False)


def _store(root, **values):
    with LOCK:
        SESSION[_root(root)] = values
    return values


def _read_marker(root):
    try:
        data = json.loads(_marker(root).read_text(encoding='utf-8'))
    except (FileNotFoundError, OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _clear_marker(root):
    try:
        _marker(root).unlink()
    except FileNotFoundError:
        pass


def _owner_path(root):
    return Path(root) / '.company' / 'workspace-owner.json'


def _owner_state(root):
    path = _owner_path(root)
    if not path.exists():
        return 'missing', {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 'invalid', {}
    if not isinstance(data, dict) or not _owner_complete(data):
        return 'invalid', data if isinstance(data, dict) else {}
    return 'ok', data


def _read_owner(root):
    return _owner_state(root)[1]


def _owner_complete(owner):
    return bool(owner) and all(owner.get(key) not in (None, '') for key in OWNER_FIELDS)


def _personal_data_exists(root):
    root = Path(root)
    return any((root / name).exists() for name in ('workspace.json', '禅道任务.json'))


def _identity_tuple(payload):
    gitlab_url = payload.get('gitlab_url') or ''
    zentao_url = payload.get('zentao_url') or ''
    try:
        if gitlab_url:
            gitlab_url = service_url(gitlab_url, service='gitlab')
        if zentao_url:
            zentao_url = service_url(zentao_url, service='zentao')
    except ValueError:
        return None
    return (gitlab_url, payload.get('gitlab_id'), payload.get('gitlab_account') or '',
            zentao_url, payload.get('zentao_account') or '')


def owner_matches(root):
    """Keep a previous account's personal files, but do not mix them into another identity."""
    state, owner = _owner_state(root)
    if state == 'missing':
        return True
    if state != 'ok':
        return False
    session = SESSION.get(_root(root), {})
    current = _identity_tuple(session)
    stored = _identity_tuple(owner)
    return bool(current and stored and current == stored)


def owner_matches_payload(root, payload):
    state, owner = _owner_state(root)
    if state == 'missing':
        return True
    if state != 'ok':
        return False
    current = _identity_tuple(payload)
    stored = _identity_tuple(owner)
    return bool(current and stored and current == stored)


MISMATCH = '当前账号与本机已有个人数据所属账号不一致。请改回原账号，或使用新的数据目录。已有数据未被删除。'


def _probed_identity(probed):
    user = probed.get('user') or {}
    return dict(
        gitlab_url=probed.get('gitlab_url') or '',
        gitlab_id=user.get('id') if user else probed.get('gitlab_id'),
        gitlab_account=probed.get('gitlab_account') or user.get('username') or '',
        zentao_url=probed.get('zentao_url') or '',
        zentao_account=probed.get('zentao_account') or '',
    )


def owner_allows_candidate(root, probed):
    """True when this directory has no owner yet, or the live candidate is the same owner."""
    state, owner = _owner_state(root)
    if state == 'missing':
        return True
    if state != 'ok':
        return False
    identity = _probed_identity(probed)
    if probed.get('complete'):
        return owner_matches_payload(root, identity)
    stored = _identity_tuple(owner)
    current = _identity_tuple(identity)
    if not stored or not current:
        return False
    if current[0] != stored[0] or current[1] != stored[1] or current[2] != stored[2]:
        return False
    if identity.get('zentao_url') and current[3] != stored[3]:
        return False
    if identity.get('zentao_account') and current[4] != stored[4]:
        return False
    return True


def actor_key(root):
    """Stable opaque id for the bound actor. Never reads request bodies or secrets."""
    session = require(root)
    gitlab_url = _normalized(session.get('gitlab_url'), 'gitlab')
    zentao_url = _normalized(session.get('zentao_url'), 'zentao')
    gitlab_id = session.get('gitlab_id')
    zentao_account = session.get('zentao_account') or ''
    if (not gitlab_url or not zentao_url or type(gitlab_id) is not int or gitlab_id <= 0
            or not zentao_account):
        raise AccessDenied(public_status(root)['message'])
    material = json.dumps(dict(
        gitlab_url=gitlab_url, zentao_url=zentao_url,
        gitlab_id=gitlab_id, zentao_account=zentao_account,
    ), sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(material.encode()).hexdigest()


def _write_owner(root, payload):
    folder = Path(root) / '.company'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink():
        raise ValueError('本机绑定状态目录不可用。')
    atomic(_owner_path(root), json_text({key: payload.get(key) for key in OWNER_FIELDS}))


def _write_marker(root, payload):
    folder = Path(root) / '.company'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink():
        raise ValueError('本机绑定状态目录不可用。')
    safe = {key: payload[key] for key in (
        'fingerprint', 'gitlab_url', 'gitlab_account', 'gitlab_id',
        'zentao_url', 'zentao_account', 'verified_at') if key in payload}
    atomic(_marker(root), json_text(safe))


def _credentials_present(root, cfg, service):
    from .workspace_connections import external, stored_secret
    if service == 'gitlab':
        try:
            return bool(gitlab_token(root, cfg))
        except (OSError, ValueError):
            return False
    if cfg.get('zentao_keyring'):
        try:
            return bool(stored_secret(cfg, 'zentao'))
        except (OSError, ValueError):
            return False
    return bool(external(cfg, 'zentao'))


def _existing_secret(root, cfg, service):
    from .workspace_connections import stored_secret
    from .zentao_tasks import login_file
    if service == 'gitlab':
        try:
            return gitlab_token(root, cfg) or ''
        except (OSError, ValueError):
            return ''
    if cfg.get('zentao_keyring'):
        try:
            return stored_secret(cfg, 'zentao')
        except (OSError, ValueError):
            return ''
    password = os.environ.get('WORK_TASK_ZENTAO_PASSWORD', '')
    if password:
        return password
    if cfg.get('zentao_login_file'):
        try:
            return login_file(root, cfg['zentao_login_file'])[2]
        except (OSError, ValueError, ZenTaoError):
            return ''
    return ''


def _normalized(url, service):
    return service_url(url, service=service) if url else ''


def _binding_changed(old, cfg, service):
    old_url = _normalized(old.get(service + '_url'), service)
    new_url = _normalized(cfg.get(service + '_url'), service)
    old_account = old.get(service + '_account') or ''
    new_account = cfg.get(service + '_account') or ''
    if not old_url and not old_account:
        return False
    return old_url != new_url or old_account != new_account


def _candidate_secret(root, old, cfg, body, service):
    field = 'gitlab_token' if service == 'gitlab' else 'zentao_password'
    if body.get(field):
        return str(body.get(field))
    if body.get('clear_' + service) is True:
        return ''
    if _binding_changed(old, cfg, service):
        return ''
    return _existing_secret(root, old, service)


def _verify_gitlab_user(url, token, account, *, oauth=False):
    if not url:
        raise ValueError('请填写 GitLab 站点地址。')
    url = service_url(url, service='gitlab')
    if not token:
        raise GitLabDenied('请提供 GitLab 只读令牌，或通过官方授权页登录。')
    api = gitlab_api(None, dict(gitlab_url=url, gitlab_auth='oauth' if oauth else 'token'), token=token)
    if api is None:
        raise GitLabDenied('请提供 GitLab 只读令牌，或通过官方授权页登录。')
    who = api('user')
    if (not isinstance(who, dict) or type(who.get('id')) is not int or who['id'] <= 0
            or not isinstance(who.get('username'), str) or not who['username']
            or who.get('state', 'active') != 'active'):
        raise GitLabDenied('GitLab 当前用户无效。')
    if account and account != who['username']:
        raise GitLabDenied('GitLab 用户名与当前登录身份不一致。')
    return dict(id=who['id'], username=who['username']), url, api


def _company_member(source, api, user):
    path_config, version = company._download(api, source)
    member = next((m for m in path_config['members'] if m['gitlab_id'] == user['id']
                   and m['gitlab_account'] == user['username']), {})
    if not member:
        raise GitLabDenied('当前 GitLab 身份未匹配到岗位，请联系管理员。已有个人数据仍保留。')
    zentao_url = service_url(path_config['sites']['zentao_url'], service='zentao')
    return member, zentao_url, path_config, version


def _verify_zentao_login(url, account, password):
    if not url or not account or not password:
        raise ZenTaoError('请输入本人禅道账号密码并完成登录核验。')
    client = ZenTao(None, settings=dict(zentao_url=url, zentao_account=account), password=password)
    if account and client.account != account:
        raise ZenTaoError('禅道登录账号与绑定账号不一致。')
    return client.account, client.base


def probe(root, cfg, body=None, *, oauth=False):
    """Live-check candidate identity without writing credentials, config or owner."""
    body = body or {}
    root = Path(root)
    old = configuration(root)
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        raise ValueError('公司引导文件不可用。')
    if source and company.current(root).status == 'site_changed':
        raise ValueError('公司 GitLab 站点已变化，不能把现有凭据发往新站点。')
    gitlab_url = (source or {}).get('gitlab_url') or cfg.get('gitlab_url') or old.get('gitlab_url')
    gitlab_account = cfg.get('gitlab_account') or ''
    token = _candidate_secret(root, old, dict(cfg, gitlab_url=gitlab_url or ''), body, 'gitlab')
    oauth = oauth or cfg.get('gitlab_auth') == 'oauth' or body.get('gitlab_auth') == 'oauth'
    user, gitlab_url, api = _verify_gitlab_user(gitlab_url, token, gitlab_account, oauth=oauth)
    member = {}
    zentao_url = cfg.get('zentao_url') or ''
    zentao_account = cfg.get('zentao_account') or ''
    if source:
        member, mapped_url, _config, _version = _company_member(source, api, user)
        zentao_url = mapped_url
        zentao_account = member.get('zentao_account') or zentao_account
        cfg = dict(cfg, gitlab_url=gitlab_url, gitlab_account=user['username'],
                   zentao_url=zentao_url, zentao_account=zentao_account)
    password = _candidate_secret(root, old, cfg, body, 'zentao')
    result = dict(user=user, member=member, gitlab_url=gitlab_url, gitlab_account=user['username'],
                  zentao_url=zentao_url, zentao_account=zentao_account, complete=False,
                  gitlab_auth='oauth' if oauth else (cfg.get('gitlab_auth') or old.get('gitlab_auth') or 'token'))
    if not zentao_url or not zentao_account or not password:
        result['status'] = 'zentao_required'
        result['message'] = 'GitLab 已验证。请继续用本人禅道账号密码登录。'
        return result
    logged, base = _verify_zentao_login(zentao_url, zentao_account, password)
    result.update(complete=True, zentao_account=logged, zentao_url=base, status='verified',
                  message='双账号已验证。')
    return result


def _offline_allowed(root, cfg, previous):
    if not previous.get('fingerprint') or not previous.get('gitlab_account') or not previous.get('zentao_account'):
        return False
    if not _credentials_present(root, cfg, 'gitlab') or not _credentials_present(root, cfg, 'zentao'):
        return False
    if _owner_state(root)[0] == 'invalid' or not owner_matches_payload(root, previous):
        return False
    current = (
        _normalized(cfg.get('gitlab_url'), 'gitlab') if cfg.get('gitlab_url') else previous.get('gitlab_url'),
        cfg.get('gitlab_account') or previous.get('gitlab_account') or '',
        _normalized(cfg.get('zentao_url'), 'zentao') if cfg.get('zentao_url') else previous.get('zentao_url'),
        cfg.get('zentao_account') or previous.get('zentao_account') or '',
    )
    marked = (previous.get('gitlab_url'), previous.get('gitlab_account'),
              previous.get('zentao_url'), previous.get('zentao_account'))
    return current == marked


def _commit_session(root, probed):
    payload = dict(fingerprint=_fingerprint(
        dict(gitlab_url=probed['gitlab_url'], gitlab_account=probed['gitlab_account'],
             zentao_url=probed['zentao_url'], zentao_account=probed['zentao_account']),
        probed['user'], probed.get('member') or {'zentao_account': probed['zentao_account']}),
                   gitlab_url=probed['gitlab_url'], gitlab_account=probed['gitlab_account'],
                   gitlab_id=probed['user']['id'], zentao_url=probed['zentao_url'],
                   zentao_account=probed['zentao_account'],
                   verified_at=now().isoformat(timespec='seconds'))
    state, owner = _owner_state(root)
    if state != 'missing' and (state != 'ok' or not owner_matches_payload(root, payload)):
        cfg = {}
        try:
            cfg = configuration(root)
        except (OSError, ValueError):
            cfg = {}
        return _store(root, ready=False, status='account_mismatch', offline=False, message=MISMATCH,
                      gitlab_account=cfg.get('gitlab_account') or '',
                      gitlab_id=owner.get('gitlab_id') if state == 'ok' else '',
                      zentao_account=cfg.get('zentao_account') or '',
                      zentao_url=cfg.get('zentao_url') or '',
                      gitlab_url=cfg.get('gitlab_url') or '')
    if state == 'missing':
        _write_owner(root, payload)
    _write_marker(root, payload)
    return _store(root, ready=True, status='verified', offline=False, message='双账号已验证。',
                  **{k: payload[k] for k in payload if k != 'fingerprint'})


def verify(root, *, live=True):
    """Live-check both accounts. Cached local fields alone never unlock the workspace."""
    root = Path(root)
    cfg = configuration(root)
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        return _store(root, ready=False, status='invalid_bootstrap',
                      message='公司引导文件不可用，请修复后再绑定。', offline=False)
    previous = _read_marker(root)
    try:
        if not _credentials_present(root, cfg, 'gitlab'):
            gitlab_url = (source or {}).get('gitlab_url') or cfg.get('gitlab_url') or ''
            return _store(root, ready=False, status='required', gitlab_url=gitlab_url,
                          gitlab_account=cfg.get('gitlab_account') or '',
                          zentao_url=cfg.get('zentao_url') or '',
                          zentao_account=cfg.get('zentao_account') or '',
                          message='请先绑定并验证本人的 GitLab 与禅道账号。', offline=False)
        probed = probe(root, cfg)
        if not probed.get('complete'):
            return _store(root, ready=False, status='zentao_required',
                          gitlab_account=probed['gitlab_account'], gitlab_url=probed['gitlab_url'],
                          gitlab_id=probed['user']['id'], zentao_url=probed.get('zentao_url') or '',
                          zentao_account=probed.get('zentao_account') or '',
                          message=probed.get('message') or 'GitLab 已验证。请继续用本人禅道账号密码登录。',
                          offline=False)
        if source:
            snapshot = company.refresh(root)
            if snapshot.status in ('auth_failed', 'invalid_config', 'invalid_bootstrap', 'site_changed',
                                   'connection_required'):
                raise GitLabDenied('公司 GitLab 身份或配置未能通过验证。')
            if snapshot.status == 'unmatched' or not snapshot.member:
                return _store(root, ready=False, status='unmatched',
                              gitlab_account=probed['gitlab_account'],
                              message='当前 GitLab 身份未匹配到岗位，请联系管理员。已有个人数据仍保留。',
                              offline=False)
        committed = _commit_session(root, probed)
        _release_repair_after_live_verify(root, committed, source)
        return committed
    except GitLabOffline:
        snapshot = company.current(root)
        if snapshot.locked and snapshot.status in ('auth_failed', 'unmatched', 'invalid_config',
                                                   'invalid_bootstrap', 'site_changed'):
            return _store(root, ready=False, status=snapshot.status, offline=False,
                          message='公司身份验证失败，不能沿用离线缓存。')
        if _repair_pending(root):
            return _store(root, ready=False, status='offline', offline=True,
                          message='无法在离线状态下完成绑定修复。请连接网络后用原双账号重新验证。配置和个人数据已保留。')
        if _offline_allowed(root, cfg, previous):
            stored = _store(root, ready=True, status='offline', offline=True,
                            message='网络不可用，已沿用最近一次成功绑定。',
                            **{k: previous[k] for k in ('gitlab_url', 'gitlab_account', 'gitlab_id',
                                                        'zentao_url', 'zentao_account', 'verified_at')
                               if k in previous})
            if owner_matches(root):
                return stored
        return _store(root, ready=False, status='offline', offline=True,
                      message='无法在离线状态下证明双账号仍然有效。请连接网络后重新验证。配置和个人数据已保留。')
    except (GitLabDenied, ZenTaoError, ValueError, OSError) as error:
        status = 'auth_failed' if isinstance(error, (GitLabDenied, ZenTaoError)) else 'required'
        if isinstance(error, (GitLabDenied, ZenTaoError)):
            _clear_marker(root)
        return _store(root, ready=False, status=status, offline=False, message=str(error) or '双账号验证失败。')


def ensure(root, *, live=True):
    root = Path(root)
    session = SESSION.get(_root(root))
    cfg = configuration(root)
    if session and session.get('ready') and not live and ready(root):
        return session
    if not live and session and not session.get('ready'):
        return session
    if (cfg.get('gitlab_url') or bootstrap_url(root) or cfg.get('zentao_url')
            or _credentials_present(root, cfg, 'gitlab') or _credentials_present(root, cfg, 'zentao')):
        return verify(root, live=True)
    if not session:
        _store(root, ready=False, status='required', offline=False,
               message='请先绑定并验证本人的 GitLab 与禅道账号。')
    return SESSION[_root(root)]


def bootstrap_url(root):
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        return ''
    return (source or {}).get('gitlab_url') or ''


def _habit_only(root, body):
    if any(body.get(key) for key in ('gitlab_token', 'zentao_password', 'gitlab_oauth_client_id')):
        return False
    if body.get('clear_gitlab') is True or body.get('clear_zentao') is True:
        return False
    cfg = configuration(root)
    for key in ('zentao_url', 'zentao_account', 'gitlab_url', 'gitlab_account'):
        if key not in body:
            continue
        incoming, current = str(body.get(key) or ''), str(cfg.get(key) or '')
        if key.endswith('_url') and incoming and current:
            try:
                incoming = service_url(incoming, service=key.removesuffix('_url'))
                current = service_url(current, service=key.removesuffix('_url'))
            except ValueError:
                return False
        if incoming != current:
            return False
    return True


def _candidate_cfg(root, body):
    from .workspace_connections import settings
    current = settings(root)
    cfg = configuration(root)
    payload = {key: body.get(key, current.get(key, cfg.get(key, ''))) for key in
               ('zentao_url', 'zentao_account', 'gitlab_url', 'gitlab_account', 'git_root', 'git_name', 'git_email')}
    source = None
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        raise ValueError('公司引导文件不可用。')
    if source:
        payload['gitlab_url'] = source['gitlab_url']
    payload['gitlab_auth'] = body.get('gitlab_auth') or cfg.get('gitlab_auth') or ''
    if body.get('gitlab_oauth_client_id') and not source:
        payload['gitlab_oauth_client_id'] = str(body.get('gitlab_oauth_client_id')).strip()
    return payload, source


def save(root, body):
    """Validate the candidate bind first. Failed replacement never drops the previous secrets."""
    from .workspace_connections import save_settings
    root = Path(root)
    body = dict(body or {})
    body.pop('_binding_probed', None)
    invalidate(root, '正在验证新的绑定，完成前不能查看数据。')
    try:
        payload, source = _candidate_cfg(root, body)
        probed = probe(root, payload, body, oauth=body.get('gitlab_auth') == 'oauth')
    except (GitLabDenied, GitLabOffline, ZenTaoError, ValueError, OSError) as error:
        _mark_repair(root)
        return dict(binding=public_status(root), ready=False, message=str(error) or '双账号验证失败。')
    persist = dict(payload)
    persist['gitlab_account'] = probed['gitlab_account']
    persist['gitlab_url'] = probed['gitlab_url']
    if source:
        persist['zentao_url'] = probed.get('zentao_url') or persist.get('zentao_url')
        persist['zentao_account'] = probed.get('zentao_account') or persist.get('zentao_account')
    persist['git_roots'] = configuration(root).get('git_roots') or []
    if configuration(root).get('tool_order'):
        persist['tool_order'] = configuration(root).get('tool_order')
    for secret in ('gitlab_token', 'zentao_password'):
        if body.get(secret):
            persist[secret] = body.get(secret)
    persist.pop('_binding_probed', None)
    if not owner_allows_candidate(root, probed):
        status = _store(root, ready=False, status='account_mismatch', offline=False, message=MISMATCH)
        return dict(binding=public_status(root), ready=False, message=status.get('message'))
    try:
        save_settings(root, persist)
        cfg = configuration(root)
        cfg['gitlab_account'] = probed['gitlab_account']
        cfg['gitlab_url'] = probed['gitlab_url']
        if probed.get('gitlab_auth'):
            cfg['gitlab_auth'] = probed['gitlab_auth']
        if body.get('gitlab_oauth_client_id') and not source:
            cfg['gitlab_oauth_client_id'] = str(body.get('gitlab_oauth_client_id')).strip()
        atomic(root / 'local.json', json_text(cfg))
    except (ValueError, OSError) as error:
        _mark_repair(root)
        return dict(binding=public_status(root), ready=False, message=str(error) or '无法保存绑定。')
    if not probed.get('complete'):
        status = _store(root, ready=False, status='zentao_required', offline=False,
                        gitlab_account=probed['gitlab_account'], gitlab_id=probed['user']['id'],
                        gitlab_url=probed['gitlab_url'], zentao_url=probed.get('zentao_url') or '',
                        zentao_account=probed.get('zentao_account') or '',
                        message=probed.get('message'))
        return dict(binding=public_status(root), ready=False, message=status.get('message'))
    if source:
        company.refresh(root)
    status = _commit_session(root, probed)
    if not _release_repair_after_live_verify(root, status, source):
        _mark_repair(root)
    view = public_status(root)
    return dict(binding=view, ready=view['ready'],
                message=status.get('message') if view['ready'] else view['message'])


def guard_settings_write(root, old, cfg, body):
    """Reject a connections write that would replace secrets before the candidate is proven."""
    body = dict(body or {})
    body.pop('_binding_probed', None)
    if _habit_only(root, body):
        return
    changing = any(body.get(key) for key in ('gitlab_token', 'zentao_password')) or any(
        body.get('clear_' + service) is True for service in ('gitlab', 'zentao'))
    changing = changing or _binding_changed(old, cfg, 'gitlab') or _binding_changed(old, cfg, 'zentao')
    if not changing:
        return
    probed = probe(root, cfg, body, oauth=body.get('gitlab_auth') == 'oauth' or cfg.get('gitlab_auth') == 'oauth')
    if not owner_allows_candidate(root, probed):
        raise ValueError(MISMATCH)


def save_connections(root, body):
    from .workspace_connections import save_settings
    root = Path(root)
    body = dict(body or {})
    body.pop('_binding_probed', None)
    if _habit_only(root, body):
        result = save_settings(root, body)
        result['binding'] = public_status(root)
        return result
    previous = dict(SESSION.get(_root(root), {}))
    before = configuration(root)
    invalidate(root, '正在验证新的绑定，完成前不能查看数据。')
    try:
        payload, _source = _candidate_cfg(root, body)
        probed = probe(root, payload, body, oauth=body.get('gitlab_auth') == 'oauth')
        if probed.get('complete') and not owner_allows_candidate(root, probed):
            _store(root, ready=False, status='account_mismatch', offline=False, message=MISMATCH)
            raise AccessDenied(MISMATCH)
        if not probed.get('complete') and not owner_allows_candidate(root, probed):
            gitlab_only = dict(probed, complete=False, zentao_url='', zentao_account='')
            if not owner_allows_candidate(root, gitlab_only):
                _store(root, ready=False, status='account_mismatch', offline=False, message=MISMATCH)
                raise AccessDenied(MISMATCH)
        result = save_settings(root, body)
    except AccessDenied:
        raise
    except (GitLabDenied, GitLabOffline, ZenTaoError, ValueError, OSError) as error:
        unchanged = configuration(root) == before
        if unchanged and previous.get('ready') and isinstance(error, ValueError) and not isinstance(
                error, (GitLabDenied, GitLabOffline, ZenTaoError)):
            _store(root, **previous)
        else:
            _mark_repair(root)
        raise ValueError(str(error) or '连接验证失败，原凭据已保留。') from error
    if not probed.get('complete'):
        _store(root, ready=False, status='zentao_required', offline=False,
               gitlab_account=probed['gitlab_account'], gitlab_url=probed['gitlab_url'],
               zentao_url=probed.get('zentao_url') or '', zentao_account=probed.get('zentao_account') or '',
               message=probed.get('message'))
        raise AccessDenied(probed.get('message') or public_status(root)['message'])
    status = _commit_session(root, probed)
    if not _release_repair_after_live_verify(root, status):
        _mark_repair(root)
    result['binding'] = public_status(root)
    if not ready(root):
        raise AccessDenied(status.get('message') or public_status(root)['message'])
    return result


def oauth_start(root, redirect_uri):
    root = Path(root)
    cfg = configuration(root)
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        raise ValueError('公司引导文件不可用。')
    client_id = (source or {}).get('gitlab_oauth_client_id') or cfg.get('gitlab_oauth_client_id') or ''
    if not client_id:
        raise ValueError('当前站点未配置公开 OAuth 应用，请改用只读令牌。')
    gitlab_url = (source or {}).get('gitlab_url') or cfg.get('gitlab_url')
    if not gitlab_url:
        raise ValueError('请先填写 GitLab 站点地址。')
    gitlab_url = service_url(gitlab_url, service='gitlab')
    redirect = urlsplit(redirect_uri)
    if redirect.scheme != 'http' or redirect.hostname != '127.0.0.1' or redirect.path != '/oauth/gitlab/callback':
        raise ValueError('OAuth 回调仅允许本机地址。')
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    state = secrets.token_urlsafe(32)
    with LOCK:
        OAUTH[state] = dict(root=_root(root), verifier=verifier, redirect_uri=redirect_uri,
                            client_id=client_id, gitlab_url=gitlab_url, created=time.time(),
                            account=cfg.get('gitlab_account') or '')
    query = urlencode(dict(client_id=client_id, redirect_uri=redirect_uri, response_type='code',
                           state=state, scope='read_user read_api', code_challenge=challenge,
                           code_challenge_method='S256'))
    return dict(url=f'{gitlab_url}/oauth/authorize?{query}', state=state)


def oauth_callback(root, query, redirect_uri):
    root = Path(root)
    state = (query.get('state') or [''])[0]
    code = (query.get('code') or [''])[0]
    error = (query.get('error') or [''])[0]
    with LOCK:
        pending = OAUTH.pop(state, None)
    if error:
        raise ValueError('GitLab 授权已取消或失败。')
    if not pending or pending['root'] != _root(root) or time.time() - pending['created'] > OAUTH_TTL:
        raise ValueError('OAuth 状态无效或已使用，请重新授权。')
    if pending['redirect_uri'] != redirect_uri or not code:
        raise ValueError('OAuth 回调校验失败。')
    body = urlencode(dict(client_id=pending['client_id'], code=code, grant_type='authorization_code',
                          redirect_uri=redirect_uri, code_verifier=pending['verifier'])).encode()
    request = Request(pending['gitlab_url'] + '/oauth/token', data=body,
                      headers={'Content-Type': 'application/x-www-form-urlencoded'})
    opener = build_opener(SameSiteRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
    except (HTTPError, URLError, OSError, ValueError) as error:
        raise ValueError('无法完成 GitLab 授权码交换。') from error
    token = payload.get('access_token') if isinstance(payload, dict) else ''
    if not token or not isinstance(token, str):
        raise ValueError('GitLab 未返回可用令牌。')
    try:
        user, gitlab_url, _api = _verify_gitlab_user(
            pending['gitlab_url'], token, pending.get('account') or '', oauth=True)
    except (GitLabDenied, GitLabOffline, ValueError, OSError) as error:
        raise ValueError(str(error) or 'GitLab 授权身份核验失败。') from error
    saved = save(root, dict(gitlab_url=gitlab_url, gitlab_token=token, gitlab_account=user['username'],
                            gitlab_auth='oauth'))
    if saved.get('binding', {}).get('gitlab_account') != user['username']:
        raise ValueError(saved.get('message') or 'GitLab 授权身份核验失败。')
    return public_status(root)


def allowed_unbound_get(path):
    if path in ALLOWED_GET or path.startswith('/oauth/gitlab/'):
        return True
    from .workspace import ASSETS
    return path in ASSETS


def allowed_unbound_action(name):
    return name in ALLOWED_ACTIONS
