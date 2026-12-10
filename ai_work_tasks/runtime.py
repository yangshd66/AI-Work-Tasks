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


def service_url(value):
    if not isinstance(value, str):
        raise ValueError('服务地址须填写 HTTP 或 HTTPS 地址。')
    url = urlsplit(value.strip())
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password
            or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError('服务地址须填写 HTTP 或 HTTPS 站点根地址。')
    return url.geturl().rstrip('/')


def service_hosts(value, aliases):
    hosts = {alias.casefold() for alias in aliases}
    if value:
        hosts.add(urlsplit(service_url(value)).netloc.casefold())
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
