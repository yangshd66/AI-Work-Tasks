"""Verified employee identity and versioned, source-specific GitLab config snapshots."""
import base64
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlencode

from .company_config import bootstrap, check, validate
from .runtime import atomic, configuration, default_data_dir, disk_lock, json_text, now, service_url


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass
class Snapshot:
    status: str
    source: dict = field(default_factory=dict)
    config: dict = field(default_factory=dict)
    user: dict = field(default_factory=dict)
    member: dict = field(default_factory=dict)
    version: str = ''
    updated: str = ''
    scope: str = ''

    @property
    def locked(self):
        return self.status != 'open'

    def identity(self, role):
        return dict(mode='company' if self.locked else 'open', status=self.status, locked=self.locked,
                    role=role, gitlab_id=self.user.get('id'), gitlab_account=self.user.get('username', ''),
                    zentao_account=self.member.get('zentao_account', ''), version=self.version,
                    updated_at=self.updated, cached=self.status == 'offline' and bool(self.config))

    def bindings(self):
        result = {}
        if self.source:
            result['gitlab_url'] = self.source['gitlab_url']
        if self.member:
            result.update(zentao_url=service_url(self.config['sites']['zentao_url'], service='zentao'),
                          zentao_account=self.member['zentao_account'])
        return result

    def matches(self, cfg, service):
        for key, expected in self.bindings().items():
            if key.startswith(service + '_'):
                actual = cfg.get(key)
                if key == 'gitlab_url' and not actual and self.scope:
                    # An external token can be pinned to the private bootstrap on first use.
                    continue
                if key.endswith('_url') and actual:
                    actual = service_url(actual, service=service)
                if actual != expected:
                    return False
        return True

    @property
    def principal(self):
        return digest([self.scope, self.user, self.member]) if self.status == 'verified' else ''


def _context(root, *, enroll=False):
    try:
        source = bootstrap(root)
    except (OSError, ValueError, RecursionError):
        return Snapshot('invalid_bootstrap')
    if not source:
        return Snapshot('open')
    snapshot = Snapshot('connection_required', source)
    cfg = configuration(root)
    try:
        if cfg.get('gitlab_url') and not snapshot.matches(cfg, 'gitlab'):
            snapshot.status = 'site_changed'
            return snapshot
        # Keyring entries have a unique UUID and include the site in their key.
        # External tokens may rotate in place, with no change to local.json.
        binding = cfg.get('gitlab_keyring')
        if not binding:
            from .work_task_plan import gitlab_token
            token = gitlab_token(root, cfg)
            if not token:
                return snapshot
            binding = digest(token)
            # An installation using just the private bootstrap and an external token
            # has no local URL. Pin its first origin before sending any request.
            marker = root / '.company' / ('origin-' + binding)
            try:
                pinned = marker.read_text(encoding='utf-8')
            except FileNotFoundError:
                if not enroll:
                    return snapshot
                pinned = digest(source['gitlab_url'])
                atomic(marker, pinned)
            if pinned != digest(source['gitlab_url']):
                snapshot.status = 'site_changed'
                return snapshot
        elif not cfg.get('gitlab_url'):
            return snapshot
        snapshot.scope = digest([source, cfg.get('gitlab_account') or '', binding])
    except (OSError, ValueError):
        snapshot.status = 'connection_required'
    return snapshot


def _read(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    check(isinstance(data, dict))
    return data


def _match(snapshot, data):
    user = data['user']
    check(isinstance(user, dict) and type(user.get('id')) is int and user['id'] > 0
          and isinstance(user.get('username'), str) and user['username'])
    config = validate(data['config'], snapshot.source)
    member = next((m for m in config['members'] if m['gitlab_id'] == user['id']
                   and m['gitlab_account'] == user['username']), {})
    check(isinstance(data['version'], str) and isinstance(data['updated'], str))
    return Snapshot('verified' if member else 'unmatched', snapshot.source, config if member else {},
                    user, member, data['version'], data['updated'], snapshot.scope)


def _cached(snapshot, folder, online_user=None):
    cursor = _read(folder / 'active.json')
    if 'version_key' not in cursor:
        check(cursor.get('status') in ('auth_failed', 'invalid_config', 'offline', 'connection_required'))
        snapshot.status = cursor['status']
        return snapshot
    key = cursor['version_key']
    check(isinstance(key, str) and len(key) == 64 and key.isalnum())
    data = _read(folder / (key + '.json'))
    check(digest([snapshot.scope, data]) == key and (online_user is None or online_user == data['user']))
    cached = _match(snapshot, dict(data, updated=cursor['updated']))
    if cursor.get('offline') and cached.member:
        cached.status = 'offline'
    return cached


def current(root):
    """No network, including reads from the daily task store."""
    root = Path(root) if root is not None else default_data_dir()
    snapshot = _context(root)
    if snapshot.scope:
        try:
            return _cached(snapshot, root / '.company' / snapshot.scope)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            snapshot.status = 'invalid_config'
    return snapshot


def _download(api, source):
    path = 'projects/{}/repository/files/{}?{}'.format(
        quote(source['project'], safe=''), quote(source['file'], safe=''), urlencode({'ref': source['branch']}))
    file = api(path)
    check(isinstance(file, dict) and file.get('encoding') == 'base64' and isinstance(file.get('content'), str))
    check(len(file['content']) <= 3_000_000)
    raw = base64.b64decode(''.join(file['content'].split()), validate=True)
    check(len(raw) <= 1_900_000)
    config = validate(json.loads(raw.decode('utf-8')), source)
    version = file.get('last_commit_id') or file.get('blob_id') or digest(config)
    check(isinstance(version, str) and len(version) <= 128)
    return config, version


def refresh(root):
    from .work_task_plan import GitLabDenied, GitLabOffline, gitlab_api
    root = Path(root)
    context = _context(root)
    if not context.source:
        return context
    with disk_lock(root, 'company.lock'):
        (root / '.company').mkdir(mode=0o700, parents=True, exist_ok=True)
        context = _context(root, enroll=True)
        if not context.scope:
            return context
        folder = root / '.company' / context.scope
        active = folder / 'active.json'
        cfg = configuration(root)
        user = None
        try:
            if _context(root).scope != context.scope or not context.matches(cfg, 'gitlab'):
                return Snapshot('connection_required', context.source)
            api = gitlab_api(root, dict(cfg, gitlab_url=context.source['gitlab_url']))
            if api is None:
                raise GitLabDenied()
            who = api('user')
            if (not isinstance(who, dict) or type(who.get('id')) is not int or who['id'] <= 0
                    or not isinstance(who.get('username'), str) or not who['username']
                    or who.get('state', 'active') != 'active'
                    or (cfg.get('gitlab_account') and cfg['gitlab_account'] != who['username'])):
                raise GitLabDenied()
            user = dict(id=who['id'], username=who['username'])
            config, version = _download(api, context.source)
            data = dict(user=user, config=config, version=version)
            snapshot = _match(context, dict(data, updated=now().isoformat(timespec='seconds')))
        except GitLabOffline:
            try:
                previous = _cached(context, folder, user)
                if previous.member:
                    cursor = _read(active)
                    atomic(active, json_text(dict(cursor, offline=True)))
                    previous.status = 'offline'
                    return previous
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                pass
            context.status = 'offline'
        except GitLabDenied:
            context.status = 'auth_failed'
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            context.status = 'invalid_config' if user else 'auth_failed'
        else:
            if _context(root).scope != context.scope:
                return Snapshot('connection_required', context.source)
            key = digest([context.scope, data])
            atomic(folder / (key + '.json'), json_text(data))
            atomic(active, json_text(dict(version_key=key, updated=snapshot.updated)))
            return snapshot
        # A denied token, changed account or malformed document must invalidate
        # the pointer, including for the next offline startup. Keep historical files.
        atomic(active, json_text(dict(status=context.status)))
        return context


def reject_identity(root, snapshot):
    """An authenticated request can discover revocation before the next full refresh."""
    if not snapshot.scope or not snapshot.member:
        return
    root = Path(root) if root is not None else default_data_dir()
    with disk_lock(root, 'company.lock'):
        latest = current(root)
        if (latest.scope, latest.user, latest.updated) == (snapshot.scope, snapshot.user, snapshot.updated):
            atomic(root / '.company' / snapshot.scope / 'active.json', json_text(dict(status='auth_failed')))


def bound_settings(root, service):
    """Never reuse credentials when a company changes a host, protocol or account."""
    cfg = configuration(root)
    snapshot = current(root)
    if snapshot.locked and (not snapshot.matches(cfg, service) or
                            (service == 'zentao' and not snapshot.member) or
                            (service == 'gitlab' and not snapshot.scope)):
        raise ValueError('公司连接已变化或尚未验证，请先核对本机账号和站点。')
    if service == 'gitlab' and snapshot.source:
        cfg['gitlab_url'] = snapshot.source['gitlab_url']
        cfg['gitlab_account'] = cfg.get('gitlab_account') or snapshot.user.get('username', '')
    return cfg


def addresses(root):
    """For parsing links and attribution only. Never overlay credentials."""
    snapshot = current(root)
    personal = configuration(root)
    result = {k: personal.get(k) for k in ('gitlab_url', 'gitlab_account', 'zentao_url')}
    result.update(snapshot.bindings())
    if snapshot.user:
        result['gitlab_account'] = snapshot.user['username']
    return result
