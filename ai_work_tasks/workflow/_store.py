"""Private, versioned record storage isolated by actor identity and task.

Layout below the data directory::

    workflow/<actor>/<task-key>/artifacts/<kind>/<artifact-id>/vNNNN.json
    workflow/<actor>/<task-key>/artifacts/<kind>/<artifact-id>/index.json
    workflow/<actor>/<task-key>/handoffs/<package-id>.json

Every artifact keeps every version forever (archived ones included); only the
``index`` records which version is current and adopted. Writes are serialised
per task with ``disk_lock`` and go through ``runtime.atomic`` so a crash never
leaves a half-written file.
"""
import hashlib
import json
import re
import uuid

from ..runtime import atomic, json_text, now
from ._errors import Conflict, WorkflowError

KINDS = ('requirement', 'design', 'development', 'test', 'handoff')
STATUSES = ('draft', 'adopted', 'archived')
MAX_TEXT = 400_000
MAX_ID = 64


def _safe(segment):
    """Only opaque, server-generated identifiers may become path components."""
    if not isinstance(segment, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', segment):
        raise WorkflowError('成果标识无效。')
    return segment


def base(root, ident, key):
    return root / 'workflow' / ident / _safe(key)


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Conflict('成果数据无法读取，请检查本机数据目录。') from error


def _write(path, record):
    atomic(path, json_text(record))


def load(root, ident, key):
    """Return the mutable task index ``{artifact-id: {...}}`` (never None)."""
    path = base(root, ident, key) / 'artifacts' / 'index.json'
    record = _read(path)
    if record is None:
        return {}
    if not isinstance(record, dict):
        raise Conflict('成果索引已损坏。')
    return record


def save_index(root, ident, key, index):
    _write(base(root, ident, key) / 'artifacts' / 'index.json', index)


def revision(index):
    """Opaque revision of the whole task index for optimistic concurrency."""
    return hashlib.sha256(json_text(index).encode('utf-8')).hexdigest()[:32]


def text_field(record, name, *, label=None, default='', required=True, limit=MAX_TEXT):
    value = record.get(name, default)
    if value is None:
        value = ''
    if not isinstance(value, str) or '\x00' in value or len(value) > limit:
        raise WorkflowError(f'{label or name}无效。')
    if required and not value.strip():
        raise WorkflowError(f'请填写{label or name}。')
    return value


def structured_field(record, name, *, default=None, limit=2_000_000):
    """Arbitrary JSON-serialisable structured data (lists, dicts, scalars)."""
    value = record.get(name, default)
    try:
        encoded = json_text(value)
    except (TypeError, ValueError) as error:
        raise WorkflowError(f'{name}必须是可序列化的结构化数据。') from error
    if len(encoded) > limit:
        raise WorkflowError(f'{name}内容过大。')
    return json.loads(encoded)


def new_id(prefix='a'):
    return f'{prefix}-{uuid.uuid4().hex[:20]}'


def artifact_dir(root, ident, key, kind, artifact):
    return base(root, ident, key) / 'artifacts' / _safe(kind) / _safe(artifact)


def read_version(root, ident, key, kind, artifact, version):
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise WorkflowError('版本号无效。')
    record = _read(artifact_dir(root, ident, key, kind, artifact) / f'v{version:04d}.json')
    if record is None:
        raise WorkflowError('该版本不存在。')
    return record


def write_version(root, ident, key, kind, artifact, version, record):
    _write(artifact_dir(root, ident, key, kind, artifact) / f'v{version:04d}.json', record)


def stamp():
    return now().strftime('%Y-%m-%d %H:%M:%S')


def list_versions(root, ident, key, kind, artifact):
    folder = artifact_dir(root, ident, key, kind, artifact)
    try:
        names = [p.name for p in folder.iterdir() if p.is_file()]
    except FileNotFoundError:
        return []
    return sorted(int(n[1:5]) for n in names if re.fullmatch(r'v\d{4,}\.json', n))


def check_revision(expected, index, label='成果'):
    """Guard every mutation with the revision the caller last saw."""
    if expected is not None and expected != revision(index):
        raise Conflict(f'{label}已被其他人或窗口更新，请刷新后重试。')


__all__ = ['KINDS', 'STATUSES', 'MAX_TEXT', 'artifact_dir', 'base', 'check_revision', 'list_versions', 'load',
           'new_id', 'read_version', 'revision', 'save_index', 'stamp', 'structured_field', 'text_field',
           'write_version']