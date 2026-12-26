"""Business workflow: versioned artifacts and cross-role handoff packages.

Public entry point: :func:`action`. Everything is stored under the personal data
directory, isolated by actor identity and task, and guarded by ``disk_lock`` and
``atomic`` writes. The module never touches the network or upstream systems.
"""
import hashlib
import re

from ..runtime import disk_lock
from ._errors import Conflict, Forbidden, WorkflowError

KINDS = ('requirement', 'design', 'development', 'test', 'handoff')
OPS = {'artifacts': ('list', 'get', 'save', 'adopt', 'archive', 'restore', 'history'),
       'handoff': ('export', 'preview', 'import')}


def _key(value):
    return value if isinstance(value, str) and re.fullmatch(r'(local-[a-f0-9]{32}|zt-[1-9][0-9]{0,9})', value) else ''


def _number(value):
    text = str(value if value is not None else '').strip()
    return text if re.fullmatch(r'[1-9][0-9]{0,9}', text) else ''


def _text(value, limit, label, *, allow_empty=False):
    if value is None and allow_empty:
        return ''
    if not isinstance(value, str) or (not allow_empty and not value.strip()) or len(value) > limit or '\x00' in value:
        raise WorkflowError(f'{label}无效。')
    return value.strip()


def actor_id(actor):
    """Stable on-disk identity: a digest, never the raw identity string."""
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 256 or '\x00' in actor:
        raise Forbidden('无法确认当前身份。')
    return hashlib.sha256(actor.strip().encode('utf-8')).hexdigest()


def validate_task(task, actor):
    """Return the normalised task scope for ``action`` or raise."""
    ident = actor_id(actor)
    if not isinstance(task, dict):
        raise WorkflowError('请先选择任务。')
    key = _key(task.get('key') or task.get('id'))
    if not key:
        raise WorkflowError('请先选择有效的任务。')
    if key.startswith('zt-'):
        # The server looked the task up; its id must agree with the key or the caller is spoofing.
        if 'id' in task and str(task['id']) != key[3:]:
            raise WorkflowError('任务编号不一致，请刷新后重试。')
        if _number(task.get('zentao_task_id')) not in ('', key[3:]):
            raise WorkflowError('任务编号不一致，请刷新后重试。')
    project = task.get('project_id')
    if project is not None and (not isinstance(project, (str, int)) or isinstance(project, bool) or len(str(project)) > 64):
        raise WorkflowError('任务所属项目无效。')
    return {
        'key': key,
        'id': key[3:] if key.startswith('zt-') else key,
        'name': _text(task.get('name') or '', 200, '任务名称', allow_empty=True),
        'project_id': '' if project in (None, '') else str(project),
        'zentao_project_id': _number(task.get('zentao_project_id')),
        'zentao_story_id': _number(task.get('zentao_story_id')),
        'zentao_task_id': key[3:] if key.startswith('zt-') else '',
        'stage': _text(task.get('stage') or '', 32, '任务阶段', allow_empty=True),
        'role': _text(task.get('role') or '', 16, '岗位', allow_empty=True),
    }


def action(root, name, body, *, task, actor):
    """Dispatch ``body['op']`` for ``name`` (``artifacts`` or ``handoff``).

    ``task`` is the current task record as looked up by the server and ``actor``
    a stable personal identity string supplied by the server. Returns a JSON-
    compatible dict. Raises :class:`WorkflowError`, :class:`Forbidden` or
    :class:`Conflict` (a ``FileExistsError``) for the caller to map.
    """
    if name not in OPS:
        raise WorkflowError('未知的成果操作。')
    if not isinstance(body, dict):
        raise WorkflowError('请求内容无效。')
    op = body.get('op')
    if op not in OPS[name]:
        raise WorkflowError('未知的成果操作。')
    scope = validate_task(task, actor)
    ident = actor_id(actor)
    # Imported lazily: both submodules import the error classes defined above.
    from . import _artifacts, _handoff
    with disk_lock(root, f'workflow-{scope["key"]}.lock'):
        if name == 'artifacts':
            return _artifacts.perform(root, ident, scope, op, body)
        return _handoff.perform(root, ident, scope, op, body)


__all__ = ['KINDS', 'OPS', 'WorkflowError', 'Conflict', 'Forbidden', 'action', 'actor_id', 'validate_task']
