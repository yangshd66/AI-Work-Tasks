"""Schema for the read-only GitLab file and the private, device-local bootstrap."""
import difflib
import json
import re
from datetime import date

from .runtime import service_url

EMPLOYEES = ('product', 'ui', 'dev', 'qa')
ACCOUNT = r'[A-Za-z0-9_.@-]{1,100}'
PATH = r'[\w.-]+(?:/[\w.-]+)+'
BRANCH = r'[\w./-]+'
RECOMMENDED = {'branch': 180, 'stack': 200, 'rules': 6000, 'ide': 100, 'tool': 20, 'model': 100}
PROJECT = dict(RECOMMENDED, id=64, parent_id=64, project=200, zentao_id=10, zentao_execution_id=10,
               release=100, start=10, end=10, status=20)
REPO = {'id': 64, 'name': 100, 'side': 20, 'path': 400, 'url': 1500, 'branch': 180, 'note': 6000}


def check(condition, message='公司配置的字段或格式无效。'):
    if not condition:
        raise ValueError(message)


def fields(row, limits, extra=()):
    check(isinstance(row, dict) and set(row) <= set(limits).union(extra),
          '配置中有不支持的字段，请移除凭据、本机目录等个人设置。')
    for key, limit in limits.items():
        value = row.get(key, '')
        check(isinstance(value, str) and len(value) <= limit and '\0' not in value)
        if key == 'branch' and value:
            check(re.fullmatch(BRANCH, value) and '..' not in value and not value.startswith('/'))
        if key == 'tool' and value:
            check(value in ('codex', 'cli', 'cursor', 'copy'))


def safe_path(path):
    return re.fullmatch(PATH, path) and not {'.', '..'}.intersection(path.split('/'))


def bootstrap(root):
    """Only a missing file means open mode. An unreadable or dangling file stays locked."""
    path = root / 'company-bootstrap.json'
    try:
        raw = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        if path.is_symlink():
            raise ValueError('公司引导文件不可用。')
        return None
    source = json.loads(raw)
    check(isinstance(source, dict))
    if type(source.get('project')) is int:
        source['project'] = str(source['project'])
    fields(source, {'gitlab_url': 1500, 'project': 400, 'file': 400, 'branch': 180,
                    'gitlab_oauth_client_id': 200})
    check(source.get('file') and safe_path('root/' + source['file']) and source.get('branch'))
    project = source.get('project', '')
    check(re.fullmatch(r'[1-9]\d*', project) or safe_path(project))
    source['gitlab_url'] = service_url(source.get('gitlab_url'), service='gitlab')
    return source


def validate(config, source):
    """Allow-list every level. The same validation runs on import, cache read and export."""
    fields(config, {'version': 120, 'rules': 6000}, ('sites', 'members', 'projects', 'defaults'))
    sites = config.get('sites')
    fields(sites, {'gitlab_url': 1500, 'zentao_url': 1500})
    check(service_url(sites.get('gitlab_url'), service='gitlab') == source['gitlab_url'],
          '公司 GitLab 站点与本机引导不一致。')
    service_url(sites.get('zentao_url'), service='zentao')
    check(not any(ch in sites['zentao_url'] for ch in '?#'), '公司站点不能携带查询参数或片段。')
    members = config.get('members')
    check(isinstance(members, list))
    seen = set()
    for member in members:
        fields(member, {'name': 100, 'gitlab_account': 100, 'zentao_account': 100, 'role': 20},
               ('gitlab_id', 'admin'))
        check(type(member.get('gitlab_id')) is int and member['gitlab_id'] > 0)
        check(type(member.get('admin', False)) is bool and member.get('role') in EMPLOYEES,
              '每位成员必须绑定一个员工岗位。')
        for key in ('gitlab_account', 'zentao_account', 'gitlab_id'):
            value = str(member.get(key, '')).casefold()
            check(re.fullmatch(ACCOUNT, value) and (key, value) not in seen, '成员账号缺失或重复。')
            seen.add((key, value))
    defaults = config.get('defaults', {})
    fields(defaults, RECOMMENDED, ('backend',))
    fields(defaults.get('backend', {}), {'stack': 200, 'rules': 6000, 'branch': 180})
    projects = config.get('projects', [])
    check(isinstance(projects, list))
    ids, zentao = {}, set()
    for row in projects:
        fields(row, PROJECT, ('sides', 'repositories', 'backend'))
        fields(row.get('backend', {}), {'stack': 200, 'rules': 6000})
        ident = row.get('id', '')
        check(re.fullmatch(r'[\w.-]+', ident) and ident not in ids and row.get('project', '').strip(),
              '请填写项目名称和唯一项目 ID。')
        ids[ident] = row
        number = row.get('zentao_id', '')
        execution = row.get('zentao_execution_id', '')
        if row.get('parent_id') or number:
            check(re.fullmatch(r'[1-9]\d*', number) and number not in zentao, '禅道项目编号缺失或重复。')
            zentao.add(number)
        if execution:
            check(number and re.fullmatch(r'[1-9]\d*', execution), '禅道执行号须为数字，且需同时填写项目编号。')
        start, end = row.get('start'), row.get('end')
        check(all(not v or date.fromisoformat(v).isoformat() == v for v in (start, end))
              and not (start and end and start > end), '项目日期无效。')
        check(row.get('status', '') in ('', 'archived', 'done'))
        sides = row.get('sides', ['frontend', 'backend'])
        check(isinstance(sides, list) and sides and all(s in ('frontend', 'backend') for s in sides))
        repos = row.get('repositories', [])
        check(isinstance(repos, list) and len(repos) <= 12)
        paths = set()
        for repo in repos:
            fields(repo, REPO)
            path = repo.get('path', '')
            check(safe_path(path) and path.casefold() not in paths and repo.get('side') in sides,
                  '仓库路径或涉及端无效，或存在重复仓库。')
            check(not repo.get('url') or repo['url'] == source['gitlab_url'] + '/' + path,
                  '仓库链接必须与 GitLab 站点及项目路径一致。')
            paths.add(path.casefold())
    for row in projects:
        parent = row.get('parent_id')
        check(not parent or (parent in ids and not ids[parent].get('parent_id')), '子项目必须关联主项目。')
    return config


def export(snapshot, body):
    if body.get('version', snapshot.version) != snapshot.version:
        raise FileExistsError('公司配置已刷新，请重新核对差异。')
    config = validate(body.get('config', snapshot.config), snapshot.source)
    old, new = [json.dumps(item, ensure_ascii=False, sort_keys=True, indent=2) + '\n'
                for item in (snapshot.config, config)]
    check(len(new.encode('utf-8')) <= 1_900_000, '公司配置过大。')
    diff = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        fromfile='current', tofile='proposed'))
    return dict(valid=True, version=snapshot.version, diff=diff, content=new,
                filename=snapshot.source['file'].rsplit('/', 1)[-1])
