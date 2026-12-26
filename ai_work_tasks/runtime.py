"""Shared local configuration, clock, and atomic record storage."""
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

TZ = timezone(timedelta(hours=8))


def now():
    return datetime.now(TZ)


def default_data_dir():
    return Path(os.environ.get('AI_WORK_TASKS_DATA_DIR') or Path(__file__).resolve().parents[1] / '.local').expanduser().resolve()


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


def atomic(path, text, *, shared=False):
    """Restrict private records before writing any bytes, including the temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666 if shared else 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as output:
            if os.name == 'posix':
                if not shared:
                    os.fchmod(output.fileno(), 0o600)
                elif path.is_file() and not path.is_symlink():
                    os.fchmod(output.fileno(), path.stat().st_mode & 0o777)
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
