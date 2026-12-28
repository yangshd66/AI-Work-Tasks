"""Shared local configuration, clock, and atomic record storage."""
import json
import os
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

TZ = timezone(timedelta(hours=8))


def now():
    return datetime.now(TZ)


# Two products share this code base: ``tasks`` (AI Work Tasks, the personal workbench) and
# ``manage`` (AI Work Manage, the admin console). Each has its own data directory so the admin
# app never reads an employee's local tasks and vice versa.
APPS = {'tasks': 'AI Work Tasks', 'manage': 'AI Work Manage'}
APP_ENV = {'tasks': 'AI_WORK_TASKS_DATA_DIR', 'manage': 'AI_WORK_MANAGE_DATA_DIR'}
# The admin console only has the admin role; the workbench only has the execution roles.
APP_ROLES = {'tasks': ('product', 'ui', 'dev', 'qa'), 'manage': ('admin',)}


def app_name():
    """Which product this process serves. Fixed by the launcher, never by a request."""
    return os.environ.get('AI_WORK_APP') or 'tasks'


def default_data_dir(app=None):
    app = app or app_name()
    override = os.environ.get(APP_ENV.get(app, ''))
    if override:
        return Path(override).expanduser().resolve()
    if app == 'tasks':
        # Source runs keep the repository-local folder; the desktop build sets the env var.
        return Path(__file__).resolve().parents[1] / '.local'
    # The admin console never shares a directory with the personal workbench.
    return (Path(__file__).resolve().parents[1] / '.local-manage').resolve()


def configuration(root=None):
    directory = Path(root) if root is not None else default_data_dir()
    try:
        result = json.loads((directory / 'local.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(result, dict):
        raise ValueError('本机配置 local.json 必须是 JSON 对象。')
    return result


def local_path(root, value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path(root) / path


def service_url(value, *, service=''):
    message = {
        'zentao': '禅道地址请填写 HTTP 或 HTTPS 站点根地址，也可粘贴以 /my 结尾的地址。',
        'gitlab': 'GitLab 地址请填写 HTTP 或 HTTPS 站点根地址，可带端口，请去掉项目路径。',
    }.get(service, '服务地址须填写 HTTP 或 HTTPS 站点根地址。')
    if not isinstance(value, str):
        raise ValueError(message)
    try:
        url = urlsplit(value.strip())
        port = url.port
    except ValueError:
        raise ValueError(message) from None
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
            or port == 0 or '\\' in url.netloc or any(c.isspace() for c in url.netloc)):
        raise ValueError(message)
    # ZenTao's personal dashboard is a page. API routes start at the site root.
    dashboard = service == 'zentao' and url.path in ('/my', '/my/', '/my.html', '/my-index.html')
    if not dashboard and (url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError(message)
    return f'{url.scheme}://{url.netloc}'


def service_hosts(value, aliases, *, service=''):
    hosts = {alias.casefold() for alias in aliases}
    if value:
        hosts.add(urlsplit(service_url(value, service=service)).netloc.casefold())
    return hosts


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        with temporary.open('w', encoding='utf-8', newline='') as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + '\n'


@contextmanager
def disk_lock(root, filename):
    configured = configuration(root).get('lock_dir')
    folder = local_path(root, configured) if configured else Path(root) / '.locks'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / filename).open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            if lock.tell() == 0:
                lock.write(b'0')
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
