"""Artifact operations: list / get / save / adopt / archive / restore / history.

Kinds: ``requirement``, ``design``, ``development``, ``test``, ``handoff``.

Every save writes a new immutable version; regenerating never overwrites an
adopted version. ``adopt`` promotes one version as the confirmed result. Archived
artifacts are hidden from the default list and can be restored with history
intact. Test baselines (``kind == 'test'``) carry execution rules: AI or
imported cases start as pending, and only an explicit measured run with real
results and evidence may pass. Editing a case resets it to pending.
"""
from ._errors import WorkflowError
from . import _preview
from ._store import (KINDS, check_revision, list_versions, load, new_id, read_version, revision,
                     save_index, stamp, structured_field, text_field, write_version)

CASE_STATUSES = ('pending', 'passed', 'failed', 'blocked')
SOURCES = ('manual', 'ai', 'import')
TEST_BENCHMARK_FIELDS = ('version', 'environment', 'preconditions', 'steps', 'expected', 'actual', 'evidence', 'defects')
TEXT_LIMIT = 200_000


def _kind(body):
    kind = body.get('kind')
    if kind not in KINDS:
        raise WorkflowError('成果类别无效。')
    return kind


def _entry(index, kind, artifact):
    if artifact not in index or index[artifact]['kind'] != kind:
        raise WorkflowError('成果不存在。')
    return index[artifact]


def _expected_revision(body):
    value = body.get('revision')
    if value is not None and (not isinstance(value, str) or len(value) != 32):
        raise WorkflowError('成果版本标识无效。')
    return value


def _status(entry):
    return 'archived' if entry.get('archived') else ('adopted' if entry.get('adopted') else 'draft')


def _summary(ident, artifact, entry):
    versions = entry.get('versions') or []
    adopted = entry.get('adopted')
    case = entry.get('case') or {}
    return {
        'id': artifact, 'kind': entry['kind'], 'title': entry.get('title', ''), 'status': _status(entry),
        'source': entry.get('source', 'manual'), 'version': versions[-1] if versions else 0,
        'adopted': adopted, 'versions': len(versions), 'updated': entry.get('updated', ''),
        'archived': bool(entry.get('archived')), 'actor': ident, 'case': case or None,
    }


def _validate_case(case, *, executing):
    """Normalise the structured ``case`` block of a test artifact.

    ``case`` holds ``status`` plus benchmark fields. Without ``executing`` the
    case is always pending (AI drafts and imports never carry a result). With
    ``executing`` a ``passed`` status requires actual results and evidence,
    which is what stops a forged "all passed". Returns ``(case, reset)``.
    """
    if case is None:
        return None, False
    if not isinstance(case, dict):
        raise WorkflowError('测试基准须为结构化对象。')
    result = {}
    for field in TEST_BENCHMARK_FIELDS:
        if field not in case:
            continue
        value = case[field]
        if field == 'defects':
            if not isinstance(value, list) or len(value) > 200 or any(not isinstance(v, (str, int)) or isinstance(v, bool) for v in value):
                raise WorkflowError('缺陷列表无效。')
            result[field] = [str(v)[:64] for v in value]
        elif isinstance(value, (list, dict)):
            result[field] = structured_field({field: value}, field, limit=TEXT_LIMIT)
        else:
            result[field] = text_field({field: '' if value is None else value}, field, default='', required=False, limit=TEXT_LIMIT)
    status = case.get('status', 'pending')
    if status not in CASE_STATUSES:
        raise WorkflowError('用例状态无效。')
    result['status'] = status
    result['executed_at'] = ''
    result['executed_by'] = ''
    if not executing:
        # Not a measured run: whatever status the caller claims, it is only a pending case.
        result['status'] = 'pending'
        return result, True
    if status == 'passed':
        if not str(result.get('actual', '')).strip() or not str(result.get('evidence', '')).strip():
            raise WorkflowError('用例通过须填写实际结果和实测证据。')
        result['executed_at'] = stamp()
    elif status == 'failed':
        if not str(result.get('actual', '')).strip():
            raise WorkflowError('用例失败须填写实际结果。')
        result['executed_at'] = stamp()
    return result, False


def perform(root, ident, scope, op, body):
    kind = _kind(body) if op in ('list', 'get', 'save', 'adopt', 'archive', 'restore', 'history') else None
    index = load(root, ident, scope['key'])
    if op == 'list':
        status = body.get('status')
        if status not in (None, '', 'draft', 'adopted', 'archived', 'all'):
            raise WorkflowError('成果状态筛选无效。')
        items = [_summary(ident, a, e) for a, e in sorted(index.items()) if e['kind'] == kind]
        if status and status != 'all':
            items = [i for i in items if i['status'] == status]
        elif not status:
            items = [i for i in items if not i['archived']]
        return {'kind': kind, 'items': items, 'revision': revision(index)}
    artifact = body.get('id')
    if op == 'save':
        return _save(root, ident, scope, index, kind, body)
    if not isinstance(artifact, str) or not artifact:
        raise WorkflowError('请先选择成果。')
    entry = _entry(index, kind, artifact)
    if op == 'get':
        version = body.get('version')
        latest = entry['versions'][-1] if entry.get('versions') else None
        if version is None:
            version = entry.get('adopted') or latest
        record = read_version(root, ident, scope['key'], kind, artifact, version) if version else None
        if record is None:
            raise WorkflowError('该成果还没有内容。')
        # ``version`` is the version returned in ``record``; ``latest`` tells whether newer drafts exist.
        return dict(_summary(ident, artifact, entry), version=version, latest=latest, record=record, revision=revision(index))
    if op == 'history':
        versions = list_versions(root, ident, scope['key'], kind, artifact)
        return {'id': artifact, 'kind': kind, 'versions': versions, 'adopted': entry.get('adopted'),
                'status': _status(entry), 'revision': revision(index)}
    if op == 'adopt':
        version = body.get('version')
        if not isinstance(version, int) or isinstance(version, bool) or version not in entry.get('versions', []):
            raise WorkflowError('只能采纳已存在的版本。')
        check_revision(_expected_revision(body), index)
        entry['adopted'] = version
        entry['updated'] = stamp()
        save_index(root, ident, scope['key'], index)
        return dict(_summary(ident, artifact, entry), revision=revision(index))
    if op == 'archive':
        check_revision(_expected_revision(body), index)
        entry['archived'] = True
        entry['updated'] = stamp()
        save_index(root, ident, scope['key'], index)
        return dict(_summary(ident, artifact, entry), revision=revision(index))
    if op == 'restore':
        check_revision(_expected_revision(body), index)
        entry['archived'] = False
        entry['updated'] = stamp()
        save_index(root, ident, scope['key'], index)
        return dict(_summary(ident, artifact, entry), revision=revision(index))
    raise WorkflowError('未知的成果操作。')


def _save(root, ident, scope, index, kind, body):
    """Create a new artifact or append a version to an existing one."""
    artifact = body.get('id')
    source = body.get('source', 'manual')
    if source not in SOURCES:
        raise WorkflowError('成果来源无效。')
    executing = body.get('executed') is True
    title = text_field(body, 'title', label='标题', limit=200, required=False) if 'title' in body else None
    if artifact:
        entry = _entry(index, kind, artifact)
        check_revision(_expected_revision(body), index)
    else:
        if not title:
            raise WorkflowError('请填写标题。')
        artifact = new_id(kind[:1])
        entry = index[artifact] = {'kind': kind, 'title': title, 'source': source, 'versions': [], 'adopted': None,
                                   'archived': False, 'created': stamp(), 'updated': stamp(), 'case': None}
    if entry.get('archived'):
        raise WorkflowError('成果已归档，请先恢复后再编辑。')
    content = body.get('content')
    if not isinstance(content, str) or not content.strip():
        raise WorkflowError('请填写成果正文。')
    if len(content) > 400_000 or '\x00' in content:
        raise WorkflowError('成果正文无效。')
    data = structured_field(body, 'data', default={}) if body.get('data') is not None else {}
    record = {'title': title if title is not None else entry['title'], 'content': content, 'data': data,
              'source': source, 'version': len(entry['versions']) + 1, 'actor': ident, 'saved': stamp()}
    if kind == 'test':
        if source != 'manual' and executing:
            raise WorkflowError('只有本机人工实测才能记录为已执行。')
        supplied = body.get('case')
        if supplied is None:
            # No explicit result: a new or edited case is pending until a real run records it.
            supplied = {f: (entry.get('case') or {}).get(f) for f in TEST_BENCHMARK_FIELDS if (entry.get('case') or {}).get(f) not in (None, '')}
            supplied.update(body.get('benchmark') or {})
        case, _ = _validate_case(supplied, executing=executing)
        if not executing:
            case = dict(case or {}, status='pending', actual='', evidence='', executed_at='')
        record['case'] = case
        entry['case'] = case
    if kind == 'design':
        record['preview'] = _preview.preview_html(content, title=record['title'])
    version = len(entry['versions']) + 1
    record['version'] = version
    write_version(root, ident, scope['key'], kind, artifact, version, record)
    entry['versions'].append(version)
    entry['title'] = record['title']
    entry['source'] = source
    entry['updated'] = stamp()
    save_index(root, ident, scope['key'], index)
    return dict(_summary(ident, artifact, entry), revision=revision(index), saved_version=version)


def list_for_task(root, ident, key, kind=None, status=None):
    """Read-only helper used by handoff export; never exposes other actors."""
    index = load(root, ident, key)
    items = [_summary(ident, a, e) for a, e in sorted(index.items())
             if (kind is None or e['kind'] == kind) and (status is None or _status(e) == status)]
    return items


__all__ = ['CASE_STATUSES', 'TEST_BENCHMARK_FIELDS', 'perform']
