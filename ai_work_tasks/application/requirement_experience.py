"""Manually published guidance on the existing trusted requirement volume.

Keep the library separate from requirement snapshots and Skill instructions.
The only requirement metadata copied is its stable ID, number and product ID.
"""
from contextlib import nullcontext
import re
from unicodedata import normalize
from uuid import uuid4

from ai_work_tasks.application import requirement_team as shared
from ai_work_tasks.application.requirement_sync import require_confirm, stamp
from ai_work_tasks.domain.work_index import positive_id


LIBRARY = 'experiences.json'
STALE = '共享需求或团队目录已变化，请同步后重新打开需求。'
INVALID = '团队经验库不可读或格式有误，请检查共享目录。'
FIELDS = ('id', 'revision', 'title', 'content', 'step', 'scope', 'author', 'role',
          'source', 'created_at', 'updated_at', 'archived')
# Common pasted secrets and contacts. Human review is still required for business data.
SENSITIVE = re.compile(
    r'(?:https?|file|ftp|ssh)://|www\.|@[\w.-]+\.\w+|(?<!\d)1[3-9]\d(?:[ -]?\d){8}(?!\d)'
    r'|(?:password|passwd|token|secret|api[-_ ]?key|密码|密钥|令牌)\s*[:=]\s*\S'
    r'|\bBearer\s+\S|\b(?:sk-|ghp_|github_pat_|glpat-)[A-Za-z0-9_-]{8,}|BEGIN [ A-Z]*PRIVATE KEY'
    r'|(?:/Users/|/home/|[A-Z]:[\\/]Users[\\/])\S', re.I)


def _fields(body):
    result = {}
    for key, label, limit in (('title', '标题', 80), ('content', '正文', 2000), ('step', '步骤', 60)):
        raw = body.get(key, '')
        if not isinstance(raw, str) or len(raw.strip()) > limit or (key != 'step' and not raw.strip()):
            raise ValueError(f'请检查经验{label}，最多 {limit} 字。')
        value = raw.strip()
        if (re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', value)
                or (key != 'content' and ('\n' in value or '\r' in value))):
            raise ValueError(f'经验{label}含无效字符。')
        if SENSITIVE.search(normalize('NFKC', value)):
            raise ValueError('请移除经验中的链接、路径、联系方式或凭据，确认脱敏后再共享。')
        result[key] = value
    scope = body.get('scope', 'product')
    if scope not in ('product', 'team'):
        raise ValueError('请选择本产品或全团队。')
    return dict(result, scope=scope)


def _load(path, team_id):
    if not path.is_symlink() and not path.exists():
        return dict(schema=1, team_id=team_id, items=[])
    try:
        library, _ = shared._load(path)
        rows = library.get('items')
        if library.get('team_id') != team_id or not isinstance(rows, list):
            raise ValueError
        seen = set()
        for row in rows:
            if (not isinstance(row, dict)
                    or any(not isinstance(row.get(k), str) or (k != 'step' and not row[k])
                           for k in FIELDS if k != 'archived')
                    or type(row.get('archived')) is not bool
                    or row['role'] not in ('product', 'ui', 'dev', 'qa')
                    or positive_id(row.get('product')) != row.get('product') or not row.get('product')
                    or not isinstance(row.get('requirement_id'), str)
                    or not all(re.fullmatch('[a-f0-9]{32}', row[k]) for k in ('id', 'revision'))
                    or row['id'] in seen):
                raise ValueError
            _fields(row)
            seen.add(row['id'])
        return library
    except (OSError, ValueError):
        raise ValueError(INVALID) from None


def _visible(row, actor, product):
    return ((row['scope'] == 'team' or row['product'] == product)
            and (not row['archived'] or row['author'] == actor))


def _change(service, rows, req, body, archive):
    actor, product = service.actor, req['remote_product_id']
    key = body.get('experience_id')
    if archive or 'experience_id' in body or 'expected_revision' in body:
        row = next((r for r in rows if r['id'] == key and _visible(r, actor, product)), None)
        if not row or row['author'] != actor:
            raise ValueError('只能维护本人发布且当前可见的经验。')
        if row['revision'] != body.get('expected_revision'):
            raise FileExistsError('这条经验已有更新，请刷新后重试。')
        if archive:
            if type(body.get('archived')) is not bool:
                raise ValueError('请确认下架或恢复经验。')
            fields = dict(archived=body['archived'])
        else:
            if row['archived']:
                raise ValueError('请先恢复这条经验再编辑。')
            fields = _fields(body)
            if fields['scope'] == 'product' and product != row['product']:
                raise ValueError('请在原产品的需求下调整共享范围。')
        if all(row[k] == v for k, v in fields.items()):
            return False
        row.update(fields, revision=uuid4().hex, updated_at=stamp())
    else:
        fields = _fields(body)
        # A lost response and subsequent retry must not create another identical entry.
        if any(r['author'] == actor and r['requirement_id'] == req['id'] and not r['archived']
               and all(r[k] == v for k, v in fields.items()) for r in rows):
            return False
        now = stamp()
        rows.append(dict(fields, id=uuid4().hex, revision=uuid4().hex, author=actor, role=service.role,
                         product=product, requirement_id=req['id'], source=req.get('code') or req['id'],
                         created_at=now, updated_at=now, archived=False))
    return True


def _context(service, body):
    service.check(bindings=True)
    # Reuse the detail projection, including individual developer visibility.
    req = service.listing('requirements-get', body)['requirement']
    _, state, config = service.read()
    if not req.get('team_id') or not req.get('team_revision'):
        raise ValueError('请先共享需求再使用团队经验。')
    if not state.get('online'):
        raise FileExistsError('团队目录离线，请先同步。')
    if config.get('team_id') != req['team_id'] or req.get('updated_at') != body.get('expected_updated_at'):
        raise FileExistsError(STALE)
    return config, req['id'], req['team_revision']


def action(service, name, body):
    if name not in ('requirements-experience-list', 'requirements-experience-save', 'requirements-experience-archive'):
        raise FileNotFoundError('未知的团队经验操作。')
    write = name != 'requirements-experience-list'
    if write:
        require_confirm(body)
    context = _context(service, body)
    config, ident, revision = context
    peer = shared.Team(config, service.base, service.profiles)
    path = peer.folder / LIBRARY
    try:
        with shared._writer(peer.folder) if write else nullcontext():
            peer._check()
            req = peer._read(peer.folder / shared._filename(ident))['requirement']
            if req['team_revision'] != revision:
                raise FileExistsError(STALE)
            library = _load(path, peer.team_id)
            rows = library['items']
            changed = write and _change(service, rows, req, body, name.endswith('-archive'))
            peer._check()
            if _context(service, body) != context:
                raise FileExistsError(STALE)
            if changed:
                shared._save(path, library, limit_message='团队经验库超过 8 MB，请精简经验内容。')
            result = [dict({k: r[k] for k in FIELDS}, mine=r['author'] == service.actor)
                      for r in rows if _visible(r, service.actor, req['remote_product_id'])]
            return dict(items=sorted(result, key=lambda r: r['updated_at'], reverse=True))
    except FileExistsError:
        raise
    except OSError:
        raise ValueError(shared.OFFLINE) from None
