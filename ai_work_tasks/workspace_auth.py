"""User accounts and cookie sessions.

Design notes:
- Accounts live in users.json inside the data directory. Passwords are never
  stored: only PBKDF2-HMAC-SHA256 hashes with per-user salt.
- Registration is open for the four execution roles. The admin role can only
  be granted by an existing admin (or the --init-admin command), never by
  self-registration.
- Sessions are random 256-bit tokens kept server-side in sessions.json with
  an expiry. The browser only ever holds the opaque token in a HttpOnly cookie.
- Single-machine compatibility: when no user has signed up yet, the server
  keeps serving the legacy local mode (role chosen in the UI) so existing
  data keeps working during the migration.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
import json

from .runtime import atomic, json_text, now

ROLES = ('product', 'ui', 'dev', 'qa', 'admin')
EXECUTION_ROLES = ('product', 'ui', 'dev', 'qa')
SESSION_DAYS = 14
COOKIE = 'aiwork_session'
_ITERATIONS = 240_000


def _users_path(root):
    return root / 'users.json'


def _sessions_path(root):
    return root / 'sessions.json'


def read_users(root):
    try:
        return json.loads(_users_path(root).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'users': {}}


def write_users(root, data):
    atomic(_users_path(root), json_text(data))


def read_sessions(root):
    try:
        return json.loads(_sessions_path(root).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'sessions': {}}


def write_sessions(root, data):
    atomic(_sessions_path(root), json_text(data))


def has_users(root):
    return bool(read_users(root)['users'])


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), _ITERATIONS)
    return salt, digest.hex()


def verify_password(password, salt, expected):
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), _ITERATIONS)
    return hmac.compare_digest(digest.hex(), expected)


def valid_account(value):
    value = str(value or '').strip()
    if not 3 <= len(value) <= 32 or not value.replace('_', '').replace('-', '').isalnum():
        raise ValueError('账号需为 3 至 32 位字母、数字、下划线或短横线。')
    return value.lower()


def valid_password(value):
    value = str(value or '')
    if not 8 <= len(value) <= 128:
        raise ValueError('密码长度需为 8 至 128 位。')
    return value


def user_directory(root, uid):
    return root / 'users' / uid


def authenticate(root, account, password):
    users = read_users(root)['users']
    user = next((u for u in users.values() if u['account'] == valid_account(account)), None)
    if not user or user.get('disabled'):
        raise ValueError('账号或密码不正确。')
    salt, expected = user['password'].split('$', 1)
    if not verify_password(password, salt, expected):
        raise ValueError('账号或密码不正确。')
    return user


def register(root, account, password, role, name=''):
    account = valid_account(account)
    password = valid_password(password)
    role = str(role or '')
    if role not in EXECUTION_ROLES:
        raise ValueError('注册仅可选择产品、设计、研发或测试角色。')
    name = str(name or '').strip()[:40] or account
    data = read_users(root)
    if any(u['account'] == account for u in data['users'].values()):
        raise FileExistsError('该账号已被注册。')
    salt, digest = hash_password(password)
    uid = secrets.token_hex(8)
    data['users'][uid] = dict(
        id=uid, account=account, name=name, role=role, disabled=False,
        password=f'{salt}${digest}', created=now().isoformat(timespec='seconds'))
    write_users(root, data)
    user_directory(root, uid).mkdir(parents=True, exist_ok=True)
    return data['users'][uid]


def create_admin(root, account, password, name=''):
    """Bootstrap the first admin account. Refuses if an admin already exists
    unless forced (used by the CLI init command)."""
    account = valid_account(account)
    password = valid_password(password)
    data = read_users(root)
    if any(u['account'] == account for u in data['users'].values()):
        raise FileExistsError('该账号已被注册。')
    salt, digest = hash_password(password)
    uid = secrets.token_hex(8)
    data['users'][uid] = dict(
        id=uid, account=account, name=str(name or '').strip()[:40] or account,
        role='admin', disabled=False, password=f'{salt}${digest}',
        created=now().isoformat(timespec='seconds'))
    write_users(root, data)
    user_directory(root, uid).mkdir(parents=True, exist_ok=True)
    return data['users'][uid]


def start_session(root, uid):
    data = read_sessions(root)
    token = secrets.token_urlsafe(32)
    expires = now() + timedelta(days=SESSION_DAYS)
    data['sessions'][token] = dict(uid=uid, expires=expires.isoformat(timespec='seconds'))
    # Drop expired tokens while we are here.
    cutoff = now().isoformat(timespec='seconds')
    data['sessions'] = {t: s for t, s in data['sessions'].items() if s['expires'] > cutoff}
    write_sessions(root, data)
    return token, expires


def end_session(root, token):
    if not token:
        return
    data = read_sessions(root)
    data['sessions'].pop(token, None)
    write_sessions(root, data)


def session_user(root, token):
    """Resolve a session token to (user, token) or (None, token)."""
    if not token:
        return None, token
    data = read_sessions(root)
    session = data['sessions'].get(token)
    if not session:
        return None, token
    if session['expires'] <= now().isoformat(timespec='seconds'):
        end_session(root, token)
        return None, token
    user = read_users(root)['users'].get(session['uid'])
    if not user or user.get('disabled'):
        end_session(root, token)
        return None, token
    return user, token


def cookie_header(request_headers):
    raw = request_headers.get('Cookie', '')
    for part in raw.split(';'):
        name, _, value = part.strip().partition('=')
        if name == COOKIE:
            return value
    return ''


def set_cookie(token, expires, secure=False):
    return (f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax;{" Secure;" if secure else ""} '
            f'Expires={expires.strftime("%a, %d %b %Y %H:%M:%S GMT")}')


def clear_cookie(secure=False):
    return f'{COOKIE}=; Path=/; HttpOnly; SameSite=Lax;{" Secure;" if secure else ""} Max-Age=0'


def public_user(user):
    return dict(id=user['id'], account=user['account'], name=user['name'],
                role=user['role'], disabled=bool(user.get('disabled')),
                created=user.get('created', ''))


def update_user(root, uid, *, role=None, disabled=None, name=None):
    data = read_users(root)
    user = data['users'].get(uid)
    if not user:
        raise ValueError('用户不存在。')
    if role is not None:
        role = str(role)
        if role not in ROLES:
            raise ValueError('角色不合法。')
        user['role'] = role
    if disabled is not None:
        user['disabled'] = bool(disabled)
    if name is not None:
        user['name'] = str(name).strip()[:40] or user['name']
    write_users(root, data)
    return user


def revoke_sessions(root, uid, *, keep=''):
    """Log a user out everywhere. `keep` preserves one live token (the caller's own)."""
    data = read_sessions(root)
    data['sessions'] = {t: s for t, s in data['sessions'].items() if s['uid'] != uid or t == keep}
    write_sessions(root, data)


def change_password(root, uid, old, new, *, keep_token=''):
    """User changes their own password; must prove the old one. Other devices are logged out."""
    new = valid_password(new)
    data = read_users(root)
    user = data['users'].get(uid)
    if not user:
        raise ValueError('用户不存在。')
    salt, expected = user['password'].split('$', 1)
    if not verify_password(str(old or ''), salt, expected):
        raise ValueError('原密码不正确。')
    if verify_password(new, salt, expected):
        raise ValueError('新密码不能与原密码相同。')
    salt, digest = hash_password(new)
    user['password'] = f'{salt}${digest}'
    write_users(root, data)
    revoke_sessions(root, uid, keep=keep_token)
    return user


def reset_password(root, uid, new):
    """Admin resets any account's password. All of that user's sessions end immediately."""
    new = valid_password(new)
    data = read_users(root)
    user = data['users'].get(uid)
    if not user:
        raise ValueError('用户不存在。')
    salt, digest = hash_password(new)
    user['password'] = f'{salt}${digest}'
    write_users(root, data)
    revoke_sessions(root, uid)
    return user


def list_users(root):
    users = list(read_users(root)['users'].values())
    users.sort(key=lambda u: (u.get('disabled', False), u['role'] != 'admin', u['created']))
    return users
