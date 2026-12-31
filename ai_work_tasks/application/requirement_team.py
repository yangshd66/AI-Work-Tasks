"""Explicitly shared requirement snapshots on a trusted, mounted team volume.

The volume ACL is the trust boundary. Readers see complete records via same-directory
rename. Writers serialize the story uniqueness check and compare the previous revision.
This requires one filesystem with atomic mkdir and rename, not replicated local folders.
"""
import hashlib
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from urllib.parse import urlsplit

from ai_work_tasks.application.requirement_merge import local_ids
from ai_work_tasks.domain import requirements as rules
from ai_work_tasks.domain.work_index import positive_id
from ai_work_tasks.runtime import service_url


MAX_BYTES = 8 * 1024 * 1024
OFFLINE = '无法访问团队目录，请检查共享盘挂载和读写权限。'
INVALID = '团队需求内容不完整或格式有误。'


def _folder(directory, base_url):
    root = Path(directory) if isinstance(directory, (str, Path)) else Path()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError('请选择已挂载且可用的团队目录，必须是绝对路径。')
    site = service_url(base_url, service='zentao').lower()
    site = site.removesuffix(':443' if site.startswith('https:') else ':80')
    return root.resolve(strict=True) / ('AI-Work-' + hashlib.sha256(site.encode()).hexdigest()[:20])


@contextmanager
def _writer(folder):
    # mkdir is exclusive across machines. Never remove a lock belonging to a slow writer.
    lock = folder / '.writing'
    deadline = time.monotonic() + 2
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise FileExistsError('团队正在保存，请稍后重试。') from None
            time.sleep(.05)
    try:
        yield
    finally:
        lock.rmdir()


def _save(path, record, *, limit_message='单条需求及其历史记录超过 8 MB，无法共享。'):
    # runtime.atomic creates missing parents, which could hide an unmounted share.
    raw = json.dumps(record, ensure_ascii=False, allow_nan=False, sort_keys=True).encode('utf-8')
    if len(raw) > MAX_BYTES:
        raise ValueError(limit_message)
    temp = path.parent / ('.' + uuid.uuid4().hex + '.tmp')
    try:
        with temp.open('xb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return hashlib.sha256(raw).hexdigest()


def _load(path, schemas=(1,)):
    if path.is_symlink() or not path.is_file():
        raise ValueError(INVALID)
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(INVALID)
    try:
        data = json.loads(raw.decode('utf-8'))
    except (RecursionError, ValueError):
        raise ValueError(INVALID) from None
    if not isinstance(data, dict) or data.get('schema') not in schemas:
        raise ValueError(INVALID)
    return data, hashlib.sha256(raw).hexdigest()


def configure(directory, base_url):
    """Only an explicit directory choice may create a team namespace."""
    try:
        folder = _folder(directory, base_url)
        if folder.is_symlink():
            raise ValueError(OFFLINE)
        marker = folder / 'team.json'
        try:
            folder.mkdir()
        except FileExistsError:
            if not folder.is_dir():
                raise ValueError(OFFLINE) from None
        else:
            _save(marker, dict(schema=1, team_id=uuid.uuid4().hex))
        team_id = _load(marker)[0].get('team_id')
        if not isinstance(team_id, str) or not re.fullmatch('[a-f0-9]{32}', team_id):
            raise ValueError('团队标识无效，请重新选择团队目录。')
        return dict(directory=str(folder.parent), team_id=team_id)
    except OSError:
        raise ValueError(OFFLINE) from None


def _text(row, fields):
    """Whitelist scalar business fields at every level. Never export raw profiles or config."""
    if not isinstance(row, dict):
        raise ValueError(INVALID)
    result = {k: row[k] for k in fields if k in row}
    if any(not isinstance(v, str) for v in result.values()):
        raise ValueError(INVALID)
    return result


def _rows(record, key):
    rows = record.get(key, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(INVALID)
    return rows


def _numbers(row, keys):
    values = {}
    for key in keys:
        value = row.get(key)
        if value not in (None, ''):
            if not isinstance(value, (int, str)) or not positive_id(value):
                raise ValueError(INVALID)
            values[key] = positive_id(value)
    return values


def _number(row, key, default, minimum, maximum):
    num = row.get(key, default)
    if type(num) is not int or not minimum <= num <= maximum:
        raise ValueError(INVALID)
    return num


def _identifier(row):
    ident = row.get('id')
    if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_:-]{1,100}', ident):
        raise ValueError(INVALID)
    return ident


def _delivery(row):
    result = _text(row, ('label', 'url', 'version', 'time', 'actor'))
    if result.get('url'):
        url = urlsplit(result['url'])
        if url.scheme not in ('http', 'https') or not url.hostname or url.username is not None:
            raise ValueError('交付物只能使用不带登录信息的网页链接。')
    return result


def _children(snapshot, req_id):
    children = {}
    ids = {}
    for key, fields, statuses in (
        ('tasks', ('kind', 'note', 'owner', 'start', 'end', 'acceptance', 'remote_status', 'publish_id', 'publish_at'), rules.TASK_STATUSES),
        ('cases', ('task_id', 'precondition', 'steps', 'expected', 'actual', 'time', 'actor'), ('pending', 'pass', 'fail')),
        ('bugs', ('task_id', 'case_id', 'steps', 'regression'), ('active', 'resolved', 'closed')),
    ):
        children[key], ids[key] = [], set()
        for item in _rows(snapshot, key):
            row = _text(item, ('id', 'req_id', 'title', 'status') + fields)
            ident = _identifier(row)
            if row.get('req_id') != req_id or ident in ids[key] or row.get('status') not in statuses:
                raise ValueError(INVALID)
            ids[key].add(ident)
            if row.get('task_id') and row['task_id'] not in ids['tasks']:
                raise ValueError(INVALID)
            if key == 'tasks':
                deps = item.get('depends_on', [])
                if (row.get('kind') not in rules.TASK_KINDS or not isinstance(deps, list)
                        or any(not isinstance(d, str) for d in deps)):
                    raise ValueError(INVALID)
                row.update(_numbers(item, ('remote_id',)), estimate=_number(item, 'estimate', 0, 0, 1000),
                           depends_on=list(deps), deliverables=[_delivery(d) for d in _rows(item, 'deliverables')])
            elif key == 'cases':
                row.update(_numbers(item, ('remote_test_task_id', 'remote_run_id', 'remote_case_id', 'remote_case_version')))
                if 'round' in item:
                    row['round'] = _number(item, 'round', 1, 1, 10**9)
                if 'results' in item:
                    row['results'] = []
                    for result in _rows(item, 'results'):
                        if result.get('status') not in statuses:
                            raise ValueError(INVALID)
                        row['results'].append(dict(_text(result, ('status', 'actual', 'actor', 'time')),
                                                   round=_number(result, 'round', 1, 1, 10**9)))
            elif key == 'bugs':
                if row.get('case_id') and row['case_id'] not in ids['cases']:
                    raise ValueError(INVALID)
                row['severity'] = _number(item, 'severity', 3, 1, 4)
            children[key].append(row)
    deps = {t['id']: t['depends_on'] for t in children['tasks']}
    if any(d not in deps for values in deps.values() for d in values):
        raise ValueError(INVALID)
    try:
        TopologicalSorter(deps).prepare()
    except CycleError:
        raise ValueError('任务之间存在循环依赖，请调整后再共享。') from None
    return children


def _snapshot(snapshot):
    if not isinstance(snapshot, dict) or not all(k in snapshot for k in ('tasks', 'cases', 'bugs')):
        raise ValueError(INVALID)
    src = snapshot.get('requirement')
    req = _text(src, ('id', 'code', 'stage', 'title', 'source', 'owner', 'due', 'created_at', 'updated_at',
                      'story_status', 'remote_product_name', 'remote_project_name'))
    rid = _identifier(req)
    if len(rid) > 60 or req.get('stage') not in rules.STAGES or not req.get('updated_at'):
        raise ValueError(INVALID)
    req.update(_numbers(src, ('story_id', 'remote_product_id', 'remote_project_id')),
               priority=_number(src, 'priority', 3, 1, 4), version=_number(src, 'version', 1, 1, 10**9),
               doc=_text(src.get('doc', {}), rules.DOC_SECTIONS), revisions=[], logs=[])
    if 'test_round' in src:
        req['test_round'] = _number(src, 'test_round', 1, 1, 10**9)
    for key in ('needs_ui', 'archived', 'rejected'):
        if key in src:
            if type(src[key]) is not bool:
                raise ValueError(INVALID)
            req[key] = src[key]
    for rev in _rows(src, 'revisions'):
        req['revisions'].append(dict(_text(rev, ('time', 'by', 'summary')),
                                     version=_number(rev, 'version', 1, 1, 10**9),
                                     doc=_text(rev.get('doc', {}), rules.DOC_SECTIONS)))
    for log in _rows(src, 'logs'):
        event = _text(log, ('time', 'role', 'actor', 'from', 'to', 'note', 'deliverable', 'brief'))
        if (not event.get('time') or event.get('role') not in ('product', 'ui', 'dev', 'qa')
                or event.get('from') not in rules.STAGES or event.get('to') not in rules.STAGES):
            raise ValueError(INVALID)
        req['logs'].append(event)
    return dict(requirement=req, **_children(snapshot, rid))


def _name(profile):
    return profile.get('zentao_name') or profile.get('project') or profile.get('name') or ''


def _filename(ident):
    return 'req-' + hashlib.sha256(ident.encode()).hexdigest() + '.json'


class Team:
    def __init__(self, config, base_url, profiles):
        if not isinstance(config, dict) or not isinstance(profiles, dict):
            raise ValueError('请重新设置团队目录并同步产品和项目。')
        try:
            self.folder = _folder(config.get('directory'), base_url)
        except OSError:
            raise ValueError(OFFLINE) from None
        self.team_id = config.get('team_id')
        self.profiles = profiles
        self._check()

    def _check(self):
        try:
            if (not self.team_id or self.folder.is_symlink() or
                    _load(self.folder / 'team.json')[0].get('team_id') != self.team_id):
                raise ValueError(OFFLINE)
        except (OSError, ValueError):
            raise ValueError('团队目录不可用或禅道站点已变化，请重新检查连接。') from None

    def _remote_ids(self, src, req, existing):
        _text(src, ('product_id', 'project_id'))
        product = self.profiles.get(src.get('product_id'))
        project = self.profiles.get(src.get('project_id'))
        pid = positive_id(product.get('product_id')) if product and not product.get('parent_id') else ''
        if pid:
            if req.get('remote_product_id', pid) != pid:
                raise ValueError('本机产品已重新绑定，请先同步并核对需求归属。')
            req.update(remote_product_id=pid, remote_product_name=_name(product))
        elif not existing or not req.get('remote_product_id') or src.get('product_id'):
            raise ValueError('共享前请选择已绑定禅道产品的项目。')
        if src.get('project_id'):
            if not pid or not project or project.get('parent_id') != src.get('product_id') or not positive_id(project.get('zentao_id')):
                raise ValueError('请选择当前产品下已绑定禅道的子项目。')
            project_id = positive_id(project['zentao_id'])
            if req.get('remote_project_id', project_id) != project_id:
                raise ValueError('本机项目已重新绑定，请先同步并核对需求归属。')
            req.update(remote_project_id=project_id, remote_project_name=_name(project))

    def _read(self, path):
        record, revision = _load(path, (1, 2, 3))
        result = _snapshot(record)
        req = result['requirement']
        if (record.get('team_id') != self.team_id or _filename(req['id']) != path.name
                or not req.get('remote_product_id')):
            raise ValueError(INVALID)
        req.update(team_revision=revision, team_id=self.team_id)
        req['product_id'], req['project_id'] = local_ids(self.profiles, req['remote_product_id'],
                                                        req.get('remote_project_id'))
        return result

    def revision(self, ident):
        """Check one shared requirement without pulling unrelated team records."""
        self._check()
        return self._read(self.folder / _filename(ident))['requirement']['team_revision']

    def pull(self):
        self._check()
        snapshots, warnings = [], []
        try:
            for path in sorted(self.folder.iterdir()):
                if path.name.startswith('req-') and path.name.endswith('.json'):
                    try:
                        snapshots.append(self._read(path))
                    except (ValueError, OSError):
                        warnings.append('有一条团队需求损坏或暂不可读，已保留本机记录。')
        except OSError:
            raise ValueError(OFFLINE) from None
        self._check()
        return snapshots, warnings

    def push(self, snapshot, expected_revision=''):
        """Return the revision and the exact remote bindings saved with it, including on first share."""
        self._check()
        result = _snapshot(snapshot)
        src, req = snapshot['requirement'], result['requirement']
        if src.get('team_id') and src['team_id'] != self.team_id:
            raise ValueError('不能将其他团队的需求同步到当前目录。')
        self._remote_ids(src, req, bool(expected_revision))
        path = self.folder / _filename(req['id'])
        try:
            with _writer(self.folder):
                self._check()
                current = self._read(path)['requirement'] if path.exists() or path.is_symlink() else {}
                if current.get('team_revision', '') != expected_revision:
                    raise FileExistsError('团队需求已变化，请刷新后重试。')
                story = req.get('story_id')
                if story and (story, req['remote_product_id']) != (current.get('story_id'), current.get('remote_product_id')):
                    for other in self.folder.iterdir():
                        if other != path and other.name.startswith('req-') and other.name.endswith('.json'):
                            row = self._read(other)['requirement']
                            if story == row.get('story_id') and req['remote_product_id'] == row['remote_product_id']:
                                raise FileExistsError('团队中已有相同产品和禅道需求的记录，请先同步。')
                self._check()
                # Older clients must refuse to overwrite regression history they cannot preserve.
                schema = 3 if any(event.get('brief') for event in req['logs']) else 2
                revision = _save(path, dict(schema=schema, team_id=self.team_id, **result))
                return revision, {k: v for k, v in req.items() if k.startswith('remote_')}
        except FileExistsError:
            raise
        except OSError:
            raise ValueError(OFFLINE) from None
