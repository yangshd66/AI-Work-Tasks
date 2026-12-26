"""Handoff packages: export / preview / import between roles and machines.

Package format ``ai-work/2``::

    {"format": "ai-work/2", "id": "...", "created": "...", "sender": {"role": "..."},
     "task": {"name", "project_id", "zentao_project_id", "zentao_story_id", "zentao_task_id"},
     "artifacts": [{"id", "kind", "title", "version", "source", "content", "data", "case"}],
     "links": [{"label", "value"}], "notes": "..."}

Only *adopted* artifacts are exported, with an explicit field allowlist. Local
paths, attachments, credentials, sessions and free-text that looks like a secret
or a private address never leave the machine. Legacy ``ai-work/1`` packets from
``workspace.js`` are accepted on import as a single requirement artifact.

Import is two-step: ``preview`` validates and returns a token-bound summary;
``import`` with that exact ``token`` (plus ``confirmed: true``) writes into the
current task. Nothing is merged into an adopted version and the upstream test
conclusion is never trusted as a local measurement.
"""
import hashlib
import json
import re

from ..runtime import atomic, json_text
from ._errors import Conflict, WorkflowError
from ._store import KINDS, base, load, new_id, read_version, revision, save_index, stamp, write_version
from . import _artifacts, _preview

FORMAT = 'ai-work/2'
LEGACY_FORMAT = 'ai-work/1'
LEGACY_TEXT = ('requirement', 'acceptance', 'design', 'evidence', 'feedback')
EXPORT_FIELDS = ('id', 'kind', 'title', 'version', 'source', 'content', 'data', 'case')
MAX_PACKET = 4_000_000
MAX_ITEMS = 100
SECRET_PATTERNS = (
    # ``password: x``, ``"password": "x"``, ``密码：x`` -- with or without JSON/INI/YAML quoting around the key.
    re.compile(r'(?i)(password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key|credential|密码|口令|密钥|令牌)["\']?\s*[:=：]\s*["\']?\S+'),
    re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}'),
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    re.compile(r'(?i)glpat-[A-Za-z0-9_-]{10,}'),
    re.compile(r'(?i)\bsk-[A-Za-z0-9]{16,}'),
)
PRIVATE_ADDRESS = re.compile(
    r'\b(?:\d{1,3}\.){3}\d{1,3}\b'                           # any IPv4 literal (internal or public)
    r'|\b(?:[a-z0-9-]+\.)+(?:local|lan|internal|intranet|corp|home)\b'
    r'|\b(?:[a-z0-9-]+\.)+example\.test\b',
    re.I)
LOCAL_PATH = re.compile(
    r'(?:^|[\s(（\[\'":：,，])/(?:Users|home|private|var|tmp|mnt|opt|data|srv|root|etc)/(?:[^\s\'"]*)'  # /Users/x/..., /home/x/...
    r'|\b[A-Za-z]:\\[^\s\'"]+'                                                    # C:\...
    r'|(?<![\w.])~(?:/[\w.-]+)+',                                                 # ~/Documents/...
    re.I)
# Repo-relative file names such as ``src/login.py`` or ``ai_work_tasks/runtime.py`` are fine to ship.
URL = re.compile(r'https?://[^\s<>"\')\]]+', re.I)


class HandoffError(WorkflowError):
    pass


def _sensitive(text, *, allow_urls=False):
    """Return a reason string if ``text`` must not leave the machine."""
    if not isinstance(text, str) or not text:
        return ''
    for pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return '包含疑似凭据或密钥'
    if LOCAL_PATH.search(text):
        return '包含本机路径'
    # Bare IPv4 literals are private addresses in practice (``192.168.x.x``, ``10.x.x.x``); version-like
    # strings such as ``1.2.3`` have only three parts and do not match.
    if re.search(r'\b(?:\d{1,3}\.){3}\d{1,3}\b', text):
        return '包含内网地址'
    for match in URL.finditer(text):
        url = match.group(0)
        if PRIVATE_ADDRESS.search(url) or re.search(r'(?i)://[^/\s]*@', url):
            return '链接指向内网地址或包含账号信息'
    return ''


def _clean_text(value, label, *, limit=200_000, allow_urls=False, required=False):
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise HandoffError(f'{label}格式无效。')
    value = value.replace('\x00', '').strip()
    if required and not value:
        raise HandoffError(f'请填写{label}。')
    if len(value) > limit:
        raise HandoffError(f'{label}过长。')
    reason = _sensitive(value, allow_urls=allow_urls)
    if reason:
        raise HandoffError(f'{label}{reason}，请移除后再交接。')
    return value


def _clean_link(value, label):
    value = _clean_text(value, label, limit=500, allow_urls=False)
    if value and not re.match(r'^https?://', value, re.I):
        raise HandoffError(f'{label}须为 HTTP 或 HTTPS 链接。')
    return value


def _task_out(scope, role):
    """Whitelist of task fields. The local ``story_id`` is deliberately absent."""
    return {
        'name': scope['name'], 'project_id': scope['project_id'],
        'zentao_project_id': scope['zentao_project_id'], 'zentao_story_id': scope['zentao_story_id'],
        'zentao_task_id': scope['zentao_task_id'],
    }


def _export(root, ident, scope, body):
    index = load(root, ident, scope['key'])
    kinds = body.get('kinds')
    if kinds is None:
        kinds = list(KINDS)
    if not isinstance(kinds, list) or not kinds or any(k not in KINDS for k in kinds):
        raise HandoffError('交接类别无效。')
    items = []
    for artifact, entry in sorted(index.items()):
        if entry['kind'] not in kinds or not entry.get('adopted') or entry.get('archived'):
            continue
        version = entry['adopted']
        record = read_version(root, ident, scope['key'], entry['kind'], artifact, version)
        item = {k: record.get(k) for k in EXPORT_FIELDS if k in record}
        item.update(id=artifact, kind=entry['kind'], version=version)
        item['title'] = _clean_text(item.get('title'), '成果标题', limit=200)
        item['content'] = _clean_text(item.get('content'), '成果正文', allow_urls=True)
        item['data'] = item.get('data') if isinstance(item.get('data'), (dict, list)) else {}
        data_text = json_text(item['data'])
        reason = _sensitive(data_text, allow_urls=True)
        if reason:
            raise HandoffError(f'成果「{item["title"]}」的结构化数据{reason}，请移除后再交接。')
        if entry['kind'] == 'test' and item.get('case'):
            # Never ship a local test conclusion as if it were the receiver's measurement.
            case = dict(item['case'])
            case.update(status='pending', actual='', evidence='', executed_at='', executed_by='',
                        upstream_status=item['case'].get('status', 'pending'))
            item['case'] = case
        items.append(item)
        if len(items) > MAX_ITEMS:
            raise HandoffError('交接成果过多，请分批导出。')
    if not items:
        raise HandoffError('没有已采纳的成果可以交接，请先采纳需要交接的版本。')
    links = []
    # Links are an allowlist: anything that is not a clean public HTTP(S) URL is dropped, not shipped.
    for link in body.get('links') or []:
        if not isinstance(link, dict):
            continue
        try:
            value = _clean_link(link.get('value'), '资料链接')
            label = _clean_text(link.get('label') or '资料', '链接标题', limit=60) or '资料'
        except HandoffError:
            continue
        if value:
            links.append({'label': label, 'value': value})
    packet = {
        'format': FORMAT, 'id': new_id('ho'), 'created': stamp(),
        'sender': {'role': scope['role']},
        'task': _task_out(scope, scope['role']),
        'artifacts': items, 'links': links[:24],
        'notes': _clean_text(body.get('notes'), '交接说明', limit=2000, allow_urls=True),
    }
    packet['digest'] = hashlib.sha256(json_text(packet).encode('utf-8')).hexdigest()[:32]
    folder = base(root, ident, scope['key']) / 'handoffs'
    atomic(folder / f'{packet["id"]}.json', json_text(packet))
    return {'packet': packet, 'text': json_text(packet), 'count': len(items), 'revision': revision(index)}


def _parse(raw):
    if isinstance(raw, dict):
        try:
            return json.loads(json_text(raw))
        except (TypeError, ValueError) as error:
            raise HandoffError('交接包格式无效。') from error
    if not isinstance(raw, str):
        raise HandoffError('请粘贴完整的 AI Work 交接包。')
    if len(raw) > MAX_PACKET:
        raise HandoffError('交接包过大。')
    try:
        packet = json.loads(raw)
    except ValueError as error:
        raise HandoffError('请粘贴完整的 AI Work 交接包。') from error
    if not isinstance(packet, dict):
        raise HandoffError('交接包格式无效。')
    return packet


def _legacy_to_items(packet):
    """Map an ``ai-work/1`` packet to requirement/handoff artifacts.

    The legacy packet had flat text fields. They become one ``requirement``
    artifact (requirement + acceptance) and one ``development`` artifact
    (design + evidence + feedback). Upstream evidence is plain text, never a
    passed test case.
    """
    fields = {}
    for key in LEGACY_TEXT:
        value = packet.get(key)
        if value is not None and not isinstance(value, str):
            raise HandoffError('交接单格式无效，请重新复制。')
        fields[key] = (value or '').strip()
    if not packet.get('name') or not str(packet['name']).strip():
        raise HandoffError('交接单格式无效，请重新复制。')
    resources = packet.get('resources')
    if resources is not None and (not isinstance(resources, list) or any(
            not isinstance(r, dict) or not isinstance(r.get('label'), str) or not isinstance(r.get('value'), str) for r in resources)):
        raise HandoffError('交接单格式无效，请重新复制。')
    items = []
    requirement = '\n\n'.join(x for x in (fields['requirement'],) if x)
    if requirement or fields['acceptance']:
        content = '\n\n'.join(x for x in (fields['requirement'], '## 验收条件\n' + fields['acceptance'] if fields['acceptance'] else '') if x)
        items.append({'id': 'legacy-requirement', 'kind': 'requirement', 'title': str(packet['name']).strip()[:200],
                      'version': 1, 'source': 'import',
                      'content': content or '（无正文）', 'data': {'legacy': True, 'acceptance': fields['acceptance']}, 'case': None})
    development = '\n\n'.join(x for x in (fields['design'] and '## 设计\n' + fields['design'],
                                          fields['evidence'] and '## 自测证据\n' + fields['evidence'],
                                          fields['feedback'] and '## 反馈\n' + fields['feedback']) if x)
    if development:
        items.append({'id': 'legacy-development', 'kind': 'development', 'title': str(packet['name']).strip()[:200],
                      'version': 1, 'source': 'import', 'content': development, 'data': {'legacy': True}, 'case': None})
    links = [{'label': r['label'][:60] or '资料', 'value': r['value']} for r in (resources or []) if r['value'].strip()]
    zentao = (packet.get('zentao') or '').strip()
    match = re.fullmatch(r'(https?://\S+?)/task-view-([1-9]\d*)\.html', zentao)
    task = {'name': str(packet['name']).strip()[:200], 'project_id': str(packet.get('project') or '')[:64],
            'zentao_project_id': '', 'zentao_story_id': '', 'zentao_task_id': match.group(2) if match else ''}
    if zentao:
        links.insert(0, {'label': '原禅道任务', 'value': zentao})
    return {'format': FORMAT, 'id': 'legacy', 'created': '', 'sender': {'role': ''}, 'task': task,
            'artifacts': items, 'links': links[:24], 'notes': ''}


def _validate_incoming(packet):
    """Validate an incoming packet and return a normalised copy (no writes)."""
    if packet.get('format') == LEGACY_FORMAT:
        packet = _legacy_to_items(packet)
    if packet.get('format') != FORMAT:
        raise HandoffError('交接包格式无效，请重新复制。')
    for key in ('id', 'created'):
        if not isinstance(packet.get(key), str):
            raise HandoffError('交接包格式无效。')
    task = packet.get('task')
    if not isinstance(task, dict) or not isinstance(task.get('name'), str) or not task['name'].strip():
        raise HandoffError('交接包缺少任务信息。')
    for key in ('project_id', 'zentao_project_id', 'zentao_story_id', 'zentao_task_id'):
        value = task.get(key, '')
        if not isinstance(value, str) or len(value) > 64:
            raise HandoffError('交接包任务信息无效。')
        if key.startswith('zentao_') and value and not re.fullmatch(r'[1-9][0-9]{0,9}', value):
            raise HandoffError('交接包中的禅道编号无效。')
    sender = packet.get('sender') if isinstance(packet.get('sender'), dict) else {}
    items = packet.get('artifacts')
    if not isinstance(items, list) or not items or len(items) > MAX_ITEMS:
        raise HandoffError('交接包中没有可接收的成果。')
    cleaned = []
    for item in items:
        if not isinstance(item, dict) or item.get('kind') not in KINDS:
            raise HandoffError('交接包中的成果类别无效。')
        version = item.get('version')
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise HandoffError('交接包中的成果版本无效。')
        content = _clean_text(item.get('content'), '成果正文', allow_urls=True, required=True)
        title = _clean_text(item.get('title'), '成果标题', limit=200)
        data = item.get('data') if isinstance(item.get('data'), (dict, list)) else {}
        if _sensitive(json_text(data), allow_urls=True):
            raise HandoffError(f'成果「{title}」的结构化数据包含敏感信息。')
        case = None
        if item.get('case') is not None:
            if item['kind'] != 'test' or not isinstance(item['case'], dict):
                raise HandoffError('交接包中的测试基准无效。')
            upstream = str(item['case'].get('upstream_status') or item['case'].get('status') or 'pending')[:16]
            if item['case'].get('status') == 'passed':
                # A sender may describe its own run under upstream_status only; a "passed" here is a forged local result.
                raise HandoffError('交接包不能直接带入已通过的测试结论，请在接收方实测后记录。')
            case, _ = _artifacts._validate_case(dict(item['case'], status='pending'), executing=False)
            # Never carry the sender's results across; only ``upstream_status`` describes what they claim.
            case.update(status='pending', actual='', evidence='', executed_at='', executed_by='', upstream_status=upstream)
        cleaned.append({'id': re.sub(r'[^a-z0-9-]', '', str(item.get('id') or ''))[:64] or new_id('in'),
                        'kind': item['kind'], 'title': title or '未命名成果', 'version': version, 'source': 'import',
                        'content': content, 'data': data, 'case': case})
    links = packet.get('links')
    if links is None:
        links = []
    if not isinstance(links, list) or len(links) > 24:
        raise HandoffError('交接包中的资料链接过多。')
    # Same policy as export: links are an allowlist, so an unsafe link is dropped rather than blocking the package.
    cleaned_links = []
    for link in links:
        if not isinstance(link, dict) or not link.get('value'):
            continue
        try:
            cleaned_links.append({'label': _clean_text(link.get('label') or '资料', '链接标题', limit=60) or '资料',
                                  'value': _clean_link(link.get('value'), '资料链接')})
        except HandoffError:
            continue
    links = cleaned_links
    notes = _clean_text(packet.get('notes'), '交接说明', limit=2000, allow_urls=True)
    return {'format': FORMAT, 'id': str(packet['id'])[:64], 'created': str(packet['created'])[:32],
            'sender': {'role': str(sender.get('role') or '')[:16]}, 'task': {
                'name': task['name'].strip()[:200], 'project_id': (task.get('project_id') or '')[:64],
                'zentao_project_id': task.get('zentao_project_id') or '', 'zentao_story_id': task.get('zentao_story_id') or '',
                'zentao_task_id': task.get('zentao_task_id') or ''},
            'artifacts': cleaned, 'links': links, 'notes': notes}


def _mismatch(scope, task):
    """Describe why the packet does not belong to the current task, or ''.

    Several ZenTao tasks may share one story (front end / back end), so a
    different task number alone is not a mismatch; project and story must agree.
    """
    problems = []
    if task['zentao_story_id'] and scope['zentao_story_id'] and task['zentao_story_id'] != scope['zentao_story_id']:
        problems.append('禅道需求不一致')
    if task['zentao_project_id'] and scope['zentao_project_id'] and task['zentao_project_id'] != scope['zentao_project_id']:
        problems.append('禅道项目不一致')
    if task['zentao_task_id'] and scope['key'].startswith('zt-') and not scope['zentao_story_id'] \
            and task['zentao_task_id'] != scope['zentao_task_id']:
        problems.append('当前任务未关联禅道需求且任务不一致')
    return '、'.join(problems)


def _preview_import(root, ident, scope, body):
    packet = _validate_incoming(_parse(body.get('packet')))
    mismatch = _mismatch(scope, packet['task'])
    token = hashlib.sha256((ident + scope['key'] + json_text(packet)).encode()).hexdigest()[:32]
    atomic(base(root, ident, scope['key']) / 'handoffs' / f'preview-{token}.json', json_text(packet))
    return {'token': token, 'packet': packet, 'count': len(packet['artifacts']), 'mismatch': mismatch,
            'target': {'key': scope['key'], 'name': scope['name'], 'zentao_story_id': scope['zentao_story_id']},
            'revision': revision(load(root, ident, scope['key']))}


def _import(root, ident, scope, body):
    if body.get('confirmed') is not True:
        raise HandoffError('请先预览并明确确认后再导入交接包。')
    token = body.get('token')
    if not isinstance(token, str) or not re.fullmatch(r'[a-f0-9]{32}', token):
        raise HandoffError('请先预览交接包。')
    stored = base(root, ident, scope['key']) / 'handoffs' / f'preview-{token}.json'
    try:
        packet = json.loads(stored.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise HandoffError('预览已失效，请重新预览。') from error
    if _mismatch(scope, packet['task']):
        raise HandoffError('交接包与当前任务不一致，请选择对应的任务后再导入。')
    index = load(root, ident, scope['key'])
    if body.get('revision') is not None and body['revision'] != revision(index):
        raise Conflict('目标任务的成果已更新，请重新预览后再导入。')
    created = []
    for item in packet['artifacts']:
        artifact = new_id(item['kind'][:1])
        entry = {'kind': item['kind'], 'title': item['title'], 'source': 'import', 'versions': [1], 'adopted': None,
                 'archived': False, 'created': stamp(), 'updated': stamp(), 'case': item.get('case'),
                 'imported_from': packet['id']}
        record = {'title': item['title'], 'content': item['content'], 'data': item['data'], 'source': 'import',
                  'version': 1, 'actor': ident, 'saved': stamp(), 'case': item.get('case'), 'imported_from': packet['id']}
        if item['kind'] == 'design':
            record['preview'] = _preview.preview_html(item['content'], title=item['title'])
        write_version(root, ident, scope['key'], item['kind'], artifact, 1, record)
        index[artifact] = entry
        created.append({'id': artifact, 'kind': item['kind'], 'title': item['title'], 'version': 1})
    save_index(root, ident, scope['key'], index)
    stored.unlink(missing_ok=True)
    return {'created': created, 'count': len(created), 'links': packet['links'], 'notes': packet['notes'],
            'source_packet': packet['id'], 'revision': revision(index)}


def perform(root, ident, scope, op, body):
    if op == 'export':
        return _export(root, ident, scope, body)
    if op == 'preview':
        return _preview_import(root, ident, scope, body)
    if op == 'import':
        return _import(root, ident, scope, body)
    raise HandoffError('未知的交接操作。')


__all__ = ['FORMAT', 'LEGACY_FORMAT', 'HandoffError', 'perform']
