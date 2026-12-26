"""Local admin enrollment and process-only authorization, independent of workspace roles."""
import hashlib
import hmac
import json
import os
import secrets

from . import company
from .runtime import json_text


class AccessDenied(FileExistsError):
    """Map permission failures to HTTP 403 while preserving workspace conflict compatibility."""


def _designated(snapshot):
    if not snapshot.principal or snapshot.member.get('admin') is not True:
        raise AccessDenied('仅管理员可访问，请在线验证已指定的 GitLab 身份。')
    return company.digest([snapshot.source, snapshot.user])


def _derive(password, salt):
    if not isinstance(password, str) or not password.strip() or len(password) > 1024:
        raise AccessDenied('本机管理口令无效。')
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600000).hex()


def initialize(root, password):
    """Private CLI/desktop entry only. No HTTP enrollment or overwrite."""
    from . import binding
    binding.require_admin(root)
    identity = _designated(company.refresh(root, management=True))
    salt = secrets.token_bytes(32)
    record = dict(identity=identity, salt=salt.hex(), verifier=_derive(password, salt))
    path = root / '.company' / 'admin.json'
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w', encoding='utf-8') as output:
        output.write(json_text(record))


def authorize(root, snapshot, password):
    from . import binding
    if not binding.ready(root):
        raise AccessDenied('管理员入口需要先完成并验证 GitLab 与禅道双账号绑定。')
    identity = _designated(snapshot)
    try:
        record = json.loads((root / '.company' / 'admin.json').read_text(encoding='utf-8'))
        if record['identity'] == identity and hmac.compare_digest(
                record['verifier'], _derive(password, bytes.fromhex(record['salt']))):
            return snapshot.principal
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raise AccessDenied('本机管理口令未初始化、身份已变更或口令无效。')
