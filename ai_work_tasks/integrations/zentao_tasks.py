"""Read ZenTao task details and record approved effort through its normal form."""
import hashlib
import http.cookiejar
import json
import os
import random
import re
import time
from calendar import monthrange
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


from ai_work_tasks.runtime import TZ, configuration, local_path, service_hosts, service_url
from ai_work_tasks.domain.requirements import DOC_SECTIONS
from ai_work_tasks.domain.work_index import positive_id


class ZenTaoError(RuntimeError):
    pass


class ZenTaoAccessError(ZenTaoError):
    """Authentication / permission responses are never a reason to try a different route."""


class ZenTaoMissingView(ZenTaoError):
    """Only a missing view warrants trying the route for another ZenTao version."""


def _required_id(value):
    ident = positive_id(value)
    if not ident:
        raise ZenTaoError('禅道对象编号无效。')
    return ident


def _pager(data, expected, default_size):
    raw = data.get('pager', data)
    if not isinstance(raw, dict):
        raise ZenTaoError('禅道分页格式异常。')
    try:
        size = int(raw.get('recPerPage', default_size))
        total = int(raw.get('recTotal', 0))
        calculated = (total + size - 1) // size
        pages = int(raw.get('pageTotal', calculated))
        if (int(raw.get('pageID', expected)) != expected or size < 1 or total < 0 or pages < 0
                or expected > max(1, pages) or (total and pages < calculated)):
            raise ValueError()
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise ZenTaoError('禅道分页信息异常，请刷新后重试。') from None
    return dict(pageID=expected, pageTotal=max(1, pages), recTotal=total, recPerPage=size)


def _unique_pages(fetch):
    """Validate and de-duplicate each page before exposing its rows. Never truncate silently."""
    seen = set()
    total, size, pages = 0, 0, 1
    for page in range(1, 101):
        rows, pager = fetch(page, total, size)
        fresh = []
        for row in rows:
            if row['id'] not in seen:
                seen.add(row['id'])
                fresh.append(row)
        if not fresh and (page > 1 or pager['pageTotal'] > 1 or pager['recTotal']):
            raise ZenTaoError('禅道分页重复或缺少记录，未能完整读取。')
        yield from fresh
        if page >= pager['pageTotal']:
            if page < pages or len(seen) < max(total, pager['recTotal']):
                raise ZenTaoError('禅道列表页数或记录数不足，未能完整读取。')
            return
        total, size, pages = pager['recTotal'], pager['recPerPage'], pager['pageTotal']
    raise ZenTaoError('禅道列表超过单次同步上限，未能完整读取。')


def _catalog_rows(block, *, keyed=False):
    if not isinstance(block, (list, dict)):
        raise ZenTaoError('禅道列表格式异常。')
    for key, row in (block.items() if isinstance(block, dict) else enumerate(block)):
        if not isinstance(row, dict):
            raise ZenTaoError('禅道明细格式异常。')
        if keyed and isinstance(block, dict) and not row.get('id'):
            row = dict(row, id=key)
        yield row


def _check_owner(data, kind, expected, *, required=False):
    values = [data.get(kind + 'ID'), data.get(kind)]
    ids = {positive_id(value) for value in values} - {''}
    if (required or ids) and ids != {expected}:
        raise ZenTaoError('禅道返回的列表与所选产品或项目不一致。')


# ZenTao started keeping per-user metrics on this date; the custom-range endpoint rejects anything earlier.
METRICS_SINCE = date(2025, 12, 1)


class Rejected(ZenTaoError):
    """The worklog endpoint explicitly rejected the form."""


# Short-lived reuse of the two「指派给我」lists. After a sign-in the shell runs sync → project-sync
# → bugs-state back to back; each opens its own client (one login each) and reads the same pages.
# A background chain may reuse a reading made moments ago; an explicit user refresh never does,
# because the user asked for fresh numbers. Keyed by site + account so two configurations never mix.
LIST_TTL = 60
_LIST_CACHE = {}  # (base, account, name) -> (timestamp, rows)


def cached_list(base, account, name, read, *, reuse=False):
    """Return ``read()``'s rows, reusing a reading younger than ``LIST_TTL`` when ``reuse`` is set."""
    key = (base, account, name)
    now = time.time()
    hit = _LIST_CACHE.get(key)
    if reuse and hit and now - hit[0] < LIST_TTL:
        return list(hit[1])
    rows = read()
    _LIST_CACHE[key] = (now, rows)
    return list(rows)


def forget_lists():
    _LIST_CACHE.clear()


def linked_bug_ids(value) -> list:
    """Bug IDs a ZenTao task is linked to (``task.linkedBug``: a comma-separated string, a list or a
    dict keyed by ID, depending on the build). Only explicit positive IDs count; anything else is []."""
    if isinstance(value, dict):
        value = list(value.keys())
    if isinstance(value, (list, tuple, set)):
        parts = [str(v.get('id') if isinstance(v, dict) else v) for v in value]
    else:
        parts = re.split(r'[,，\s]+', str(value or ''))
    found = []
    for part in parts:
        part = part.strip()
        if re.fullmatch(r'[1-9]\d{0,9}', part) and part not in found:
            found.append(part)
    return found


class SameSiteRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(req.full_url)[:2] != urlsplit(newurl)[:2]:
            raise ZenTaoError('禅道跳转到了其他站点。')
        if req.get_method() == 'POST' and code in (307, 308):
            raise ZenTaoError('禅道返回了需要重新发送的请求。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.links = []

    def handle_data(self, text):
        self.parts.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in ('br', 'p', 'div', 'li', 'tr'):
            self.parts.append(' ')
        if tag == 'a':
            self.links.append(dict(attrs).get('href'))


def plain_text(value):
    parser = PlainText()
    parser.feed(str(value or ''))
    return ' '.join(''.join(parser.parts).split())


def requirement_fields(base, task, story):
    """Keep upstream documents separate from the user's notes and local links."""
    fields, links = {}, []
    for key, source, limit in (
        ('description', task.get('desc'), 12000),
        ('story_spec', task.get('storySpec') or story.get('spec'), 24000),
        ('story_verify', task.get('storyVerify') or story.get('verify'), 8000),
    ):
        parser = PlainText()
        parser.feed(str(source or ''))
        fields[key] = ' '.join(''.join(parser.parts).split())[:limit]
        for value in parser.links:
            if not value or len(value) > 3000 or len(links) >= 24 or value.startswith('#'):
                continue
            try:
                link = urljoin(base, value.strip())
                parsed = urlsplit(link)
                if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                        or parsed.username or parsed.password or link in links):
                    continue
            except ValueError:
                continue
            links.append(link)
    return dict(fields, upstream_links=links)


def task_id(value, root=None):
    value = value.strip()
    if re.fullmatch(r'[1-9]\d{0,9}', value):
        return value
    url = urlsplit(value)
    settings = configuration(root)
    hosts = service_hosts(settings.get('zentao_url'), settings.get('zentao_aliases', []), service='zentao')
    if (url.scheme in ('http', 'https') and url.netloc.lower() in hosts
            and not url.username and not url.password):
        route = re.fullmatch(r'/task-view-([1-9]\d{0,9})(?:-[^/]+)?\.(?:html|json)', url.path, re.I)
        if route:
            return route[1]
        query = parse_qs(url.query)
        if url.path in ('/', '/index.php') and query.get('m') == ['task'] and query.get('f') == ['view']:
            key = (query.get('taskID') or query.get('taskid') or [''])[0]
            if re.fullmatch(r'[1-9]\d{0,9}', key):
                return key
    raise ValueError('请输入已配置禅道站点的任务详情链接或任务 ID。')


def bug_id(value, root=None):
    """Accept a Bug id or a bug detail link on the configured ZenTao site (``bug-view-123.html``)."""
    value = value.strip()
    if re.fullmatch(r'[1-9]\d{0,9}', value):
        return value
    url = urlsplit(value)
    settings = configuration(root)
    hosts = service_hosts(settings.get('zentao_url'), settings.get('zentao_aliases', []), service='zentao')
    if (url.scheme in ('http', 'https') and url.netloc.lower() in hosts
            and not url.username and not url.password):
        route = re.fullmatch(r'/bug-view-([1-9]\d{0,9})(?:-[^/]+)?\.(?:html|json)', url.path, re.I)
        if route:
            return route[1]
        query = parse_qs(url.query)
        if url.path in ('/', '/index.php') and query.get('m') == ['bug'] and query.get('f') == ['view']:
            key = (query.get('bugID') or query.get('bugid') or [''])[0]
            if re.fullmatch(r'[1-9]\d{0,9}', key):
                return key
    raise ValueError('请输入已配置禅道站点的 Bug 详情链接或 Bug ID。')


def work_hours_text(value):
    return format(value, '.2f').rstrip('0').rstrip('.')


def login_file(root, filename):
    try:
        credentials = local_path(root, filename).read_text(encoding='utf-8')
    except (OSError, UnicodeError) as error:
        raise ZenTaoError('无法读取本机指定的禅道登录文件。') from error

    def section(name):
        match = re.search(rf'^## {name}\s*\n+([^\n#]+)', credentials, re.M)
        return match[1].strip() if match else ''

    return section('登录地址'), section('账号'), section('密码')


class ZenTao:
    def __init__(self, root):
        settings = configuration(root)
        base = settings.get('zentao_url')
        self.account = settings.get('zentao_account')
        password = os.environ.get('WORK_TASK_ZENTAO_PASSWORD', '')
        credential_file = settings.get('zentao_login_file')
        if settings.get('zentao_keyring'):
            from ai_work_tasks.core.workspace_connections import stored_secret
            try:
                password = stored_secret(settings, 'zentao')
            except ValueError as error:
                raise ZenTaoError(str(error)) from error
        elif credential_file:
            address, account, secret = login_file(root, credential_file)
            base = address or base
            self.account = self.account or account
            password = password or secret
        if not base:
            raise ZenTaoError('请先在本机 local.json 中设置禅道地址。')
        self.base = service_url(base, service='zentao')
        hosts = service_hosts(settings.get('zentao_url'), settings.get('zentao_aliases', []), service='zentao')
        if urlsplit(self.base).netloc.casefold() not in hosts:
            raise ZenTaoError('本机禅道登录文件的地址与已配置站点不匹配。')
        if not self.account or not password:
            raise ZenTaoError('本机禅道登录配置缺少账号或密码。')
        self.opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()), SameSiteRedirect())
        login_path = '/user-login.html'
        login_page = self.request(login_path)
        challenge = re.search(r'name=[\'"]verifyRand[\'"][^>]*value=[\'"]([^\'"]+)', login_page)
        if not challenge:
            raise ZenTaoError('禅道登录页面格式已变化。')
        rand = challenge[1]
        hashed = hashlib.md5((hashlib.md5(password.encode()).hexdigest() + rand).encode()).hexdigest()
        reply = self.request(login_path, {
            'account': self.account, 'password': hashed, 'verifyRand': rand,
            'passwordStrength': 1, 'referer': '/', 'keepLogin': 0,
        }, ajax=True)
        if self.json(reply).get('result') != 'success':
            raise ZenTaoError('禅道登录失败，请核对本机登录配置。')

    def request(self, path, data=None, *, referer='/user-login.html', ajax=False, timeout=20):
        headers = {'User-Agent': 'Mozilla/5.0', 'Referer': self.base + referer}
        if ajax:
            headers['X-Requested-With'] = 'XMLHttpRequest'
        request = Request(self.base + path, data=None if data is None else urlencode(data).encode(), headers=headers)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                return response.read().decode('utf-8', 'replace')
        except (OSError, ValueError) as error:
            if getattr(error, 'code', None) in (401, 403):
                raise ZenTaoAccessError('请检查当前禅道登录状态和访问权限。') from None
            if getattr(error, 'code', None) in (404, 405):
                raise ZenTaoMissingView('禅道未找到该页面。') from None
            raise ZenTaoError('无法连接禅道，请检查网络后重试。') from error

    @staticmethod
    def json(raw):
        try:
            result = json.loads(raw)
            if isinstance(result, dict):
                return result
        except (TypeError, ValueError):
            pass
        raise ZenTaoError('禅道返回了无法识别的响应。')

    def view(self, path):
        response = self.json(self.request(path))
        data = response.get('data')
        if response == {'status': 'fail'}:
            raise ZenTaoMissingView('禅道未返回页面数据。')
        if ('locate' in response or (response.get('status') != 'success'
                and re.search(r'权限|登录|拒绝|denied|forbidden|login', str(response), re.I))):
            raise ZenTaoAccessError('禅道要求重新登录或没有权限查看该记录。')
        if response.get('status') != 'success' or not isinstance(data, (str, dict)):
            raise ZenTaoError('禅道未返回任务数据。')
        result = self.json(data) if isinstance(data, str) else data
        if 'locate' in result or result.get('result') == 'fail':
            raise ZenTaoAccessError('禅道要求重新登录或没有权限查看该记录。')
        return result

    def _catalog_view(self, primary, *alternatives):
        """Try the former view only when the requested route is unavailable."""
        for index, path in enumerate((primary,) + alternatives):
            try:
                return self.view(path), index
            except ZenTaoMissingView:
                if index == len(alternatives):
                    raise

    # The ID rule is shared by the domain, not owned by this HTTP adapter.
    remote_id = staticmethod(positive_id)

    def task_fields(self, task, users, project):
        key = str(task['id'])
        field = {
            'name': 'name', 'assignee': 'assignedToRealName', 'creator': 'openedBy',
            'assignee_account': 'assignedTo', 'status': 'status', 'priority': 'pri',
            'start': 'estStarted', 'deadline': 'deadline', 'estimate': 'estimate',
            'consumed': 'consumed', 'remaining': 'left', 'story': 'storyTitle',
            'finished_at': 'finishedDate', 'finished_by': 'finishedBy', 'closed_reason': 'closedReason',
            'review_url': 'reviewLink', 'review_id': 'reviewId', 'ai': 'finishedByAI',
        }
        result = {name: str(task[source]) if task.get(source) is not None else ''
                  for name, source in field.items()}
        result['creator'] = users.get(result['creator'], result['creator'])
        if not result['assignee']:
            account = result['assignee_account']
            result['assignee'] = users.get(account, account)
        result.update(
            id=key, url=f'{self.base}/task-view-{key}.html', project=str(project.get('name') or ''),
            story_id=self.remote_id(task.get('storyID'), task.get('story')),
            project_id=str(project.get('id') or ''),
            business_project_id=self.remote_id(task.get('projectID'), task.get('project'), project.get('id')),
            product_id=self.remote_id(task.get('productID'), task.get('product')),
            execution_id=self.remote_id(task.get('executionID'), task.get('execution')),
            execution_name=plain_text(task.get('executionName'))[:200],
            # Raw type (devel / test / design ...) so the admin flow can place the task in a lane.
            type=str(task.get('type') or ''),
            description=plain_text(task.get('desc') or task.get('storySpec'))[:1500],
        )
        return result

    # ---- product tree -------------------------------------------------------------
    # The hierarchy the admin console walks: product → execution (ZenTao calls a project iteration an
    # "execution"; the browse page lists them under ``projects`` on older builds) → task. Each list is
    # read through the same .json views the task reader uses, so one login covers everything.
    PRODUCT_STATES = {'normal': '正常', 'closed': '已关闭'}

    @staticmethod
    def _rows(block):
        """ZenTao lists are dicts keyed by id on most builds and plain lists on a few; accept both."""
        if isinstance(block, dict):
            return [v for v in block.values() if isinstance(v, dict)]
        return [v for v in (block or []) if isinstance(v, dict)]

    def products(self):
        """Read all statuses, pairing the ID-to-name selector with paginated product details."""
        first, _ = self._catalog_view('/product-all-0--all.json', '/product-all.json')
        names = {}

        def fetch(page, total, size):
            data = first if page == 1 else self.view(
                f'/product-all-0-0-all-order_desc-{total}-{size}-{page}.json')
            choices = data.get('products')
            if isinstance(choices, dict):
                for key, value in choices.items():
                    if self.remote_id(key) and isinstance(value, str) and value.strip():
                        names[str(key)] = value
            if 'productStats' in data:
                rows = _catalog_rows(data['productStats'], keyed=True)
            elif isinstance(choices, dict) and all(isinstance(v, str) for v in choices.values()):
                rows = (dict(id=key, name=name) for key, name in names.items())
            else:
                rows = _catalog_rows(choices, keyed=True)
            return [dict(row, id=_required_id(row.get('id'))) for row in rows], _pager(data, page, 10)

        details = {p['id']: p for p in _unique_pages(fetch)}
        for key, name in names.items():
            details.setdefault(key, dict(id=key, name=name))
        found = []
        for ident, row in details.items():
            if str(row.get('deleted')) == '1':
                continue
            name = plain_text(row.get('name') or names.get(ident))[:200]
            if not name:
                raise ZenTaoError('禅道产品名称缺失。')
            status = str(row.get('status') or '')
            found.append(dict(id=ident, name=name, status=self.PRODUCT_STATES.get(status, status),
                              raw_status=status, url=f'{self.base}/product-browse-{ident}.html'))
        found.sort(key=lambda p: (p['raw_status'] == 'closed', p['name']))
        return found

    def project_relation(self, project_id):
        """Read project ownership from its own view (not from repository names).
        The company build returns products as a dict keyed by product ID.
        """
        ident = self.remote_id(project_id)
        if not ident:
            raise ZenTaoError('禅道项目编号无效。')
        data = self.view(f'/project-view-{ident}.json')
        project = data.get('project')
        if not isinstance(project, dict) or self.remote_id(project.get('id')) != ident:
            raise ZenTaoError(f'禅道没有返回项目 #{ident} 的归属。')
        products = data.get('products')
        if not isinstance(products, (dict, list)):
            raise ZenTaoError(f'禅道没有返回项目 #{ident} 的关联产品。')
        found = {}
        for key, row in (products.items() if isinstance(products, dict) else enumerate(products)):
            if isinstance(row, dict):
                product_id = self.remote_id(row.get('id'), row.get('product'), key if isinstance(products, dict) else '')
                name = plain_text(row.get('name') or row.get('title'))[:200]
            elif isinstance(products, dict) and isinstance(row, str):
                product_id, name = self.remote_id(key), plain_text(row)[:200]
            else:
                continue
            if product_id:
                found[product_id] = {'id': product_id, 'name': name}
        if products and not found:
            raise ZenTaoError(f'禅道项目 #{ident} 的关联产品格式无法识别。')
        return {'id': ident, 'name': plain_text(project.get('name'))[:200], 'products': list(found.values())}

    def executions(self, product):
        """Read projects scoped to one product; 'projects' on project-all is a global selector."""
        product = _required_id(product)
        path = f'/project-all-all-0-order_desc-{product}'
        first, legacy = self._catalog_view(path + '.json', f'/product-browse-{product}.json')
        modern = legacy and 'executions' in first

        def fetch(page, total, size):
            if legacy and page > 1:
                raise ZenTaoError('当前禅道版本不支持此项目列表的分页。')
            data = first if page == 1 else self.view(f'{path}-{total}-{size}-{page}.json')
            _check_owner(data, 'product', product)
            if not legacy and self.remote_id(data.get('productID')) != product:
                raise ZenTaoError('无法确认禅道项目列表所属产品。')
            field = ('executions' if modern else 'projects') if legacy else 'projectStats'
            counters = data.get('executionStats') or data.get('projectStats') or {}
            result = []
            for row in _catalog_rows(data.get(field), keyed=True):
                ident = _required_id(row.get('id'))
                stat = counters.get(ident, {}) if legacy and isinstance(counters, dict) else {}
                result.append(dict(
                    id=ident, name=plain_text(row.get('name'))[:200], status=str(row.get('status') or ''),
                    begin=str(row.get('begin') or '')[:10], end=str(row.get('end') or '')[:10],
                    tasks=self._number(stat.get('taskCount', row.get('taskCount'))) or 0,
                    done=self._number(stat.get('doneTaskCount', row.get('doneTaskCount'))) or 0,
                    hours=self._number(stat.get('totalConsumed', row.get('totalConsumed', row.get('consumed')))) or 0,
                    url=(f'{self.base}/execution-task-{ident}.html' if modern
                         else f'{self.base}/project-task-{ident}.html'),
                    project_style=not modern, deleted=str(row.get('deleted')) == '1'))
            return result, _pager(data, page, 10)

        found = [row for row in _unique_pages(fetch) if not row.pop('deleted')]
        found.sort(key=lambda e: (e['end'] or '9999', e['name']))
        return found

    def execution_tasks(self, execution, *, project_style=None):
        """Explicitly include closed tasks and retain the same filter and ordering across pages."""
        execution = _required_id(execution)
        project_path = f'/project-task-{execution}'
        execution_path = f'/execution-task-{execution}'
        paths = [project_path + '-all.json', project_path + '-0-100-1.json']
        if project_style is None:
            paths.insert(1, execution_path + '-0-100-1.json')
        elif not project_style:
            paths = [execution_path + '-0-100-1.json']
        first, index = self._catalog_view(*paths)
        selected = paths[index]
        kind = 'execution' if selected.startswith(execution_path) else 'project'

        def fetch(page, total, size):
            if page == 1:
                data = first
            elif selected.endswith('-all.json'):
                data = self.view(f'{project_path}-all-0-status,id_desc-{total}-{size}-{page}.json')
            else:
                data = self.view(f'/{kind}-task-{execution}-0-{size}-{page}.json')
            _check_owner(data, kind, execution)
            block = data.get('tasks', data.get('projectTask', data.get('executionTask')))
            users = data.get('users') or {}
            project = data.get('project') or data.get('execution') or {'id': execution}
            if not isinstance(project, dict) or not isinstance(users, dict):
                raise ZenTaoError('禅道项目任务格式异常。')
            result = []
            for task in _catalog_rows(block, keyed=True):
                _check_owner(task, kind, execution)
                _required_id(task.get('id'))
                entry = self.task_fields(task, users, project)
                entry['deleted'] = str(task.get('deleted')) == '1'
                result.append(entry)
            return result, _pager(data, page, 100)

        return [row for row in _unique_pages(fetch) if not row.pop('deleted')]

    # Keep the same native story aliases as requirement_fields(). Site extensions
    # can supply a canonical document key directly on the story or under doc.
    STORY_DOCUMENT_FIELDS = {'features': ('spec', 'storySpec'), 'acceptance': ('verify', 'storyVerify')}

    def _story_document(self, row):
        extended = row.get('doc') if isinstance(row.get('doc'), dict) else {}
        result = {}
        for key in DOC_SECTIONS:
            aliases = self.STORY_DOCUMENT_FIELDS.get(key, ()) + (key,)
            for raw in [row.get(name) for name in aliases] + [extended.get(key)]:
                if isinstance(raw, str) and raw.strip():
                    result[key] = plain_text(raw)[:20000]
                    break
        return result

    def _story_fields(self, row, product):
        ident = self.remote_id(row.get('id'), row.get('storyID'))
        if not ident or str(row.get('deleted')) == '1':
            return None
        product_id = self.remote_id(row.get('productID'), row.get('product'))
        if product_id and product_id != product:
            raise ZenTaoError('禅道需求与所属产品不一致。')
        return dict(id=ident, product_id=product, title=plain_text(row.get('title') or row.get('storyTitle'))[:200],
                    project_id=self.remote_id(row.get('executionID'), row.get('execution'),
                                              row.get('projectID'), row.get('project')),
                    status=str(row.get('status') or ''), owner=str(row.get('assignedTo') or '')[:100],
                    priority=str(row.get('pri') or ''), url=f'{self.base}/story-view-{ident}.html',
                    doc=self._story_document(row))

    def stories(self, product):
        return list(self.iter_stories(product))

    def product_story_page(self, product, page=1, total=0, size=0):
        """One product page for incremental readers; subsequent requests use the returned pager."""
        product = _required_id(product)
        if not all(type(n) is int and n >= 0 for n in (page, total, size)) or not page or (page > 1 and not size):
            raise ZenTaoError('禅道需求分页参数无效。')
        path = f'/product-browse-{product}-0-allstory-0-story'
        legacy_path = f'/product-story-{product}'
        if page > 1:
            path += f'-id_desc-{total}-{size}-{page}'
            legacy_path += f'-0-0-all-0-id_desc-{total}-{size}-{page}'
        data, _ = self._catalog_view(path + '.json', legacy_path + '.json')
        _check_owner(data, 'product', product)
        pager = _pager(data, page, size or 20)
        rows = data.get('stories')
        if not rows and 'productStories' in data:
            rows = data['productStories']
        found = {}
        for row in _catalog_rows(rows):
            _check_owner(row, 'product', product)
            _required_id(self.remote_id(row.get('id'), row.get('storyID')))
            entry = self._story_fields(row, product)
            if entry:
                found.setdefault(entry['id'], entry)
        if not found and (page > 1 or pager['pageTotal'] > 1 or pager['recTotal']):
            raise ZenTaoError('禅道需求分页缺少记录。')
        return list(found.values()), pager

    def iter_stories(self, product):
        """Yield validated product pages; a later failure does not discard earlier pages."""
        yield from _unique_pages(lambda page, total, size: self.product_story_page(product, page, total, size))

    def iter_project_stories(self, project, product):
        """Read project associations, filtering multi-product pages only after pagination checks."""
        project, product = _required_id(project), _required_id(product)
        path = f'/project-story-{project}'

        def fetch(page, total, size):
            data = self.view(path + '.json' if page == 1 else
                             f'{path}-order_desc-all-0-{total}-{size}-{page}.json')
            _check_owner(data, 'project', project)
            result = []
            for row in _catalog_rows(data.get('stories')):
                _check_owner(row, 'project', project, required=True)
                owner = _required_id(self.remote_id(row.get('productID'), row.get('product')))
                _check_owner(row, 'product', owner)
                ident = _required_id(self.remote_id(row.get('storyID'), row.get('story'), row.get('id')))
                entry = self._story_fields(dict(row, id=ident), owner)
                if entry:
                    entry['project_id'] = project
                    result.append(entry)
            return result, _pager(data, page, 50)

        for entry in _unique_pages(fetch):
            if entry['product_id'] == product:
                yield entry

    def story(self, ident):
        """Verify a single story's current product before writing a task."""
        ident = self.remote_id(ident)
        if not ident:
            raise ZenTaoError('禅道需求编号无效。')
        data = self.view(f'/story-view-{ident}.json')
        row = data.get('story')
        if not isinstance(row, dict) or self.remote_id(row.get('id'), row.get('storyID')) != ident:
            raise ZenTaoError('禅道未返回指定的需求。')
        product = self.remote_id(row.get('productID'), row.get('product'), data.get('productID'), data.get('product'))
        result = self._story_fields(row, product)
        if not product or not result:
            raise ZenTaoError('无法确认禅道需求当前的归属。')
        # The top-level projects dictionary is a site-wide selector. Only story.projects
        # represents actual membership. Keep every association, never just the first one.
        projects = {self.remote_id(p.get('project'), p.get('id')) for p in self._rows(row.get('projects'))}
        if projects - {''}:
            result['project_ids'] = sorted(projects - {''}, key=int)
        return result

    def details(self, key):
        data = self.view(f'/task-view-{key}.json')
        task = data.get('task') or {}
        if str(task.get('id')) != key or str(task.get('deleted')) == '1':
            raise ZenTaoError(f'找不到任务 #{key}。')
        result = self.task_fields(task, data.get('users') or {}, data.get('project') or {})
        result['product_id'] = self.remote_id(result['product_id'], data.get('product'))
        execution = data.get('execution') or {}
        if isinstance(execution, dict):
            result['execution_id'] = self.remote_id(result['execution_id'], execution.get('id'))
            result['execution_name'] = result['execution_name'] or plain_text(execution.get('name'))[:200]
        story = data.get('story')
        if isinstance(story, dict):
            result['story_id'] = self.remote_id(result['story_id'], story.get('id'))
            result['story'] = result['story'] or plain_text(story.get('title'))
        result.update(requirement_fields(self.base, task, story if isinstance(story, dict) else {}))
        result['linked_bugs'] = linked_bug_ids(task.get('linkedBug'))
        return result

    def assigned(self, *, reuse=False):
        """Read all pages of My tasks. Check ownership even if the server ignores the filter."""
        return cached_list(self.base, self.account, 'assigned', self._assigned, reuse=reuse)

    def _assigned_items(self, kind):
        """Detect repeated raw pages before filtering other accounts and deleted assignments."""
        def fetch(page, total, size):
            data = self.view(f'/my-{kind}-assignedTo-id_desc-0-100-{page}.json')
            users = data.get('users') or {}
            if not isinstance(users, dict):
                raise ZenTaoError('禅道指派列表的用户信息异常。')
            rows = [dict(id=_required_id(item.get('id')), item=item, users=users)
                    for item in _catalog_rows(data.get(kind + 's'))]
            return rows, _pager(data, page, 100)

        for row in _unique_pages(fetch):
            item = row['item']
            if item.get('assignedTo') == self.account and str(item.get('deleted')) != '1':
                yield item, row['users']

    def _assigned(self):
        found = []
        for task, users in self._assigned_items('task'):
            project = {'id': task.get('projectID') or task.get('project'), 'name': task.get('projectName')}
            row = self.task_fields(task, users, project)
            row['assigned_date'] = str(task.get('assignedDate') or task.get('openedDate') or '')[:10]
            found.append(row)
        return found

    def worklog(self, key):
        path = f'/task-recordEstimate-{key}.json'
        data = self.view(path)
        if data.get('objectType') != 'task' or str(data.get('objectID')) != key:
            raise ZenTaoError(f'无法读取任务 #{key} 的工时日志。')
        entries = data.get('efforts')
        if isinstance(entries, dict):
            entries = entries.values()
        elif not isinstance(entries, list):
            raise ZenTaoError('禅道工时日志格式已变化。')
        return [
            {**line, 'task_id': key, 'work': unescape(str(line.get('work') or ''))}
            for line in entries
            if line.get('account') == self.account and str(line.get('deleted')) != '1'
        ]

    def verify_form(self, key):
        referer = f'/task-recordEstimate-{key}.html?onlybody=yes'
        destination = f'/effort-createForObject-task-{key}.html?onlybody=yes'
        form = self.request(referer)
        if not re.search(r'action=[\'"]' + re.escape(destination) + r'[\'"]', form):
            raise Rejected(f'任务 #{key} 的日志表单不可用，请打开禅道核对任务状态。')
        return destination, referer

    def record(self, form, key, day, row):
        destination, referer = form
        payload = {}
        for i in range(1, 4):
            values = dict(id=i, dates=day, objectType='task', objectID=key, consumed='', left='', work='')
            if i == 1:
                values.update(consumed=work_hours_text(row['hours']), left=work_hours_text(row['remaining']), work=row['work'])
            payload.update({f'{field}[{i}]': value for field, value in values.items()})
        result = self.request(destination, payload, referer=referer, ajax=True)
        if result.lstrip().startswith('{') and self.json(result).get('result') == 'fail':
            raise Rejected(f'禅道拒绝了任务 #{key} 的工时记录，请检查工时、剩余和任务状态。')

    def verify_finish_form(self, key):
        path = f'/task-finish-{key}.html?onlybody=yes'
        form = self.request(path)
        if not all(re.search(r'''name=['"]''' + name + r'''['"]''', form) for name in
                   ('currentConsumed', 'assignedTo', 'finishedDate', 'reviewLink', 'reviewId', 'finishedByAI', 'comment')):
            raise Rejected(f'任务 #{key} 的完成表单不可用，请核对任务状态。')
        return path

    def finish(self, form, row):
        payload = {
            'currentConsumed': work_hours_text(row['hours']),
            'consumed': work_hours_text(row['base_consumed'] + row['hours']),
            'assignedTo': self.account, 'finishedDate': row['finished_at'] + ':00',
            'status': 'done', 'reviewLink': row['review_url'], 'reviewId': row['review_id'],
            'finishedByAI': f'A{row["ai"]}', 'comment': row['work'],
        }
        result = self.request(form, payload, referer=form, ajax=True)
        if result.lstrip().startswith('{') and self.json(result).get('result') == 'fail':
            raise Rejected('禅道拒绝了完成请求，请核对耗时、完成时间和交付物。')

    # ---- create task -------------------------------------------------------------
    CREATE_TYPES = {'devel': '开发', 'test': '测试', 'design': '设计', 'study': '研究',
                    'discuss': '讨论', 'affair': '事务', 'misc': '管理', 'story': '需求', 'install': '实施'}

    def create_form(self, project):
        """GET the create page to learn the execution's modules and confirm the form is available."""
        path = f'/task-create-{project}-0-0.html'
        form = self.request(path, referer='/my-task-assignedTo.html')
        if not re.search(r'<form[^>]*id=[\'"]dataform[\'"]', form) or 'name=\'name\'' not in form:
            raise Rejected(f'禅道项目 #{project} 的建任务表单不可用，请确认项目编号和权限。')
        modules = {}
        for value, label in re.findall(r'<option[^>]*value=[\'"](\d+)[\'"][^>]*>([^<]*)</option>',
                                       (re.search(r'<select[^>]*name=[\'"]module[\'"][^>]*>(.*?)</select>', form, re.S) or ['', ''])[1]):
            modules[value] = label.strip()
        return path, modules

    def create_task(self, project, row):
        """POST a new task. ``row`` carries name/type/pri/module/story/estimate/estStarted/deadline/assignedTo/desc."""
        path, modules = self.create_form(project)
        if row.get('module') and row['module'] not in modules and row['module'] != '0':
            raise Rejected('所属模块不在该项目的可选范围内，请重新选择。')
        payload = {
            'project': project, 'module': row.get('module') or '0', 'type': row.get('type') or 'devel',
            'pri': str(row.get('pri') or 3), 'story': row.get('story') or '0',
            'assignedTo[]': row.get('assignedTo') or self.account, 'estimate': work_hours_text(row['estimate']),
            'estStarted': row.get('estStarted') or '', 'deadline': row.get('deadline') or '',
            'name': row['name'], 'desc': row.get('desc') or '', 'status': 'wait', 'multiple': '0',
            'uid': f'{int(time.time() * 1000)}{random.randint(1000, 9999)}',
        }
        result = self.request(path, payload, referer=path, ajax=True)
        try:
            reply = self.json(result)
        except ZenTaoError:
            reply = {}
        if reply.get('result') != 'success':
            raise Rejected(reply.get('message') or '禅道拒绝了新建任务，请核对必填项和权限。')
        ident = re.search(r'task-view-(\d+)', json.dumps(reply, ensure_ascii=False))
        if not ident:
            raise Rejected('任务已提交，但未返回任务编号，请到禅道核对。')
        return ident.group(1)

    # ---- bugs -------------------------------------------------------------------
    # Severity / priority / status as ZenTao names them; kept as short Chinese so the task card
    # and the AI prompt read naturally without a lookup table on the other side.
    BUG_SEVERITY = {'1': '致命', '2': '严重', '3': '一般', '4': '轻微'}
    BUG_PRI = {'1': 'P1', '2': 'P2', '3': 'P3', '4': 'P4'}
    BUG_STATUS = {'active': '激活', 'resolved': '已解决', 'closed': '已关闭', 'notrepro': '无法重现'}

    def bug_fields(self, bug, users, product):
        key = str(bug['id'])
        result = {
            'id': key,
            'url': f'{self.base}/bug-view-{key}.html',
            'title': plain_text(bug.get('title'))[:500],
            'steps': plain_text(bug.get('steps'))[:12000],
            'severity': self.BUG_SEVERITY.get(str(bug.get('severity')), str(bug.get('severity') or '')),
            'pri': self.BUG_PRI.get(str(bug.get('pri')), str(bug.get('pri') or '')),
            'status': self.BUG_STATUS.get(str(bug.get('status')), str(bug.get('status') or '')),
            'raw_status': str(bug.get('status') or ''),
            'resolution': str(bug.get('resolution') or ''),
            'opened_by': users.get(str(bug.get('openedBy')), str(bug.get('openedBy') or '')),
            'assigned_to': users.get(str(bug.get('assignedTo')), str(bug.get('assignedTo') or '')),
            'opened_at': str(bug.get('openedDate') or '')[:10],
            'product': str((product or {}).get('name') or ''),
            'product_id': self.remote_id(bug.get('productID'), bug.get('product'), (product or {}).get('id')),
            'story_id': self.remote_id(bug.get('storyID'), bug.get('story')),
            'project_id': self.remote_id(bug.get('projectID'), bug.get('project')),
            'project': plain_text(bug.get('projectName'))[:200],
            'execution_id': self.remote_id(bug.get('executionID'), bug.get('execution')),
            'execution_name': plain_text(bug.get('executionName'))[:200],
            'module': str(bug.get('moduleTitle') or (bug.get('module') if isinstance(bug.get('module'), str) else '')),
            'os': str(bug.get('os') or ''), 'browser': str(bug.get('browser') or ''),
        }
        return result

    def bug_details(self, key):
        """Read one Bug: title, reproduction steps, severity, status and who is involved."""
        data = self.view(f'/bug-view-{key}.json')
        bug = data.get('bug') or {}
        if str(bug.get('id')) != key or str(bug.get('deleted')) == '1':
            raise ZenTaoError(f'找不到 Bug #{key}。')
        users = data.get('users') or {}
        product = data.get('product') or {}
        result = self.bug_fields(bug, users, product)
        # Reproduction steps often link to screenshots or a build; keep them as upstream links.
        parser = PlainText()
        parser.feed(str(bug.get('steps') or ''))
        links = []
        for value in parser.links:
            if not value or len(value) > 3000 or value.startswith('#') or len(links) >= 24:
                continue
            try:
                link = urljoin(self.base, value.strip())
                parsed = urlsplit(link)
                if parsed.scheme in ('http', 'https') and parsed.hostname and not parsed.username \
                        and not parsed.password and link not in links:
                    links.append(link)
            except ValueError:
                continue
        result['upstream_links'] = links
        # The latest history entries help the AI see what has already been tried.
        actions = data.get('actions')
        if isinstance(actions, dict):
            actions = list(actions.values())
        result['history'] = [
            {'who': users.get(str(a.get('actor')), str(a.get('actor') or '')), 'action': str(a.get('action') or ''),
             'when': str(a.get('date') or '')[:16], 'note': plain_text(a.get('comment'))[:500]}
            for a in (actions or []) if isinstance(a, dict)][-20:]
        return result

    def bugs(self, *, reuse=False):
        return cached_list(self.base, self.account, 'bugs', self._bugs, reuse=reuse)

    def _bugs(self):
        """Every Bug assigned to the signed-in account (``我的地盘 → 我的 Bug``).

        The list rows do not carry product / module display names on this ZenTao build, so those
        stay empty and are filled in by ``bug_details`` when a Bug is opened.
        """
        found = []
        for bug, users in self._assigned_items('bug'):
            row = self.bug_fields(bug, users, {'name': bug.get('productName') or ''})
            row['assigned_date'] = str(bug.get('assignedDate') or bug.get('openedDate') or '')[:10]
            row['last_edited'] = str(bug.get('lastEditedDate') or '')[:16]
            deadline = str(bug.get('deadline') or '')
            row['deadline'] = '' if deadline.startswith('0000') else deadline[:10]
            row['opened_account'] = str(bug.get('openedBy') or '')
            row['module_id'] = str(bug.get('module') or '')
            row['type'] = str(bug.get('type') or '')
            row['duplicate_bug'] = str(bug.get('duplicateBug') or '')
            found.append(row)
        return found

    def task_comment(self, key, text):
        """Append a note to a ZenTao task's history (the note box on the task page).

        The page form carries the editor's ``uid``; older builds ignore it. Both the JSON
        endpoints and the page form answer a successful comment with HTML or a result JSON.
        """
        referer = f'/task-view-{key}.html'
        path = f'/action-comment-task-{key}.html?onlybody=yes'
        form = self.request(path, referer=referer)
        uid = re.search(r'''name=['"]uid['"][^>]*value=['"]([^'"]*)''', form) \
            or re.search(r'''\buid\s*[:=]\s*['"]([^'"]*)''', form)
        # Newer builds read ``actioncomment``, older ones ``comment``; sending both keeps either working.
        payload = {'comment': text, 'actioncomment': text, 'uid': uid[1] if uid else ''}
        result = self.request(path, payload, referer=referer, ajax=True)
        body = result.lstrip()
        if body.startswith('{'):
            try:
                reply = self.json(result)
            except ZenTaoError:
                reply = {}
            if reply.get('result') in ('fail', 'error') or reply.get('status') == 'fail':
                raise Rejected(reply.get('message') or str(reply.get('locate') or '')
                               or f'禅道拒绝了任务 #{key} 的备注写入。')
        elif re.search(r'js::error|alert\s*\(', result):
            message = re.search(r'''(?:js::error|alert)\s*\(\s*['"]([^'"]+)''', result)
            raise Rejected(message[1] if message else f'禅道拒绝了任务 #{key} 的备注写入。')

    def bug_worklog_form(self, key):
        """Confirm the Bug's effort form exists and return (post target, referer)."""
        referer = f'/bug-view-{key}.html'
        destination = f'/effort-createForObject-bug-{key}.html?onlybody=yes'
        form = self.request(destination, referer=referer)
        if not re.search(r'action=[\'"]' + re.escape(destination) + r'[\'"]', form) \
                or not re.search(r'''name=['"]consumed\[1\]['"]''', form):
            raise Rejected(f'Bug #{key} 的工时表单不可用，请核对 Bug 状态和权限。')
        return destination, referer

    def bug_record(self, form, key, day, hours, work):
        """Write one effort row on a Bug. Unlike a task, the Bug form has no remaining (left) field."""
        destination, referer = form
        payload = {}
        for i in range(1, 4):
            values = dict(id=i, dates=day, consumed='', objectType='bug', objectID=key, work='')
            if i == 1:
                values.update(consumed=work_hours_text(hours), work=work)
            payload.update({f'{field}[{i}]': value for field, value in values.items()})
        result = self.request(destination, payload, referer=referer, ajax=True)
        if result.lstrip().startswith('{') and self.json(result).get('result') == 'fail':
            raise Rejected(f'禅道拒绝了 Bug #{key} 的工时记录，请检查日期、工时和 Bug 状态。')

    def bug_resolve(self, key, row):
        """Mark a Bug resolved with a comment. ``row`` carries resolution / resolvedBuild / comment / assignedTo."""
        path = f'/bug-resolve-{key}.html?onlybody=yes'
        form = self.request(path)
        if not re.search(r'''name=['"]resolution['"]''', form):
            raise Rejected(f'Bug #{key} 的解决表单不可用，请核对 Bug 状态和权限。')
        payload = {
            'resolution': row.get('resolution') or 'fixed',
            'resolvedBuild': row.get('resolvedBuild') or 'trunk',
            'assignedTo': row.get('assignedTo') or '',
            'comment': row.get('comment') or '',
        }
        result = self.request(path, payload, referer=path, ajax=True)
        if result.lstrip().startswith('{'):
            try:
                reply = self.json(result)
            except ZenTaoError:
                reply = {}
            if reply.get('result') == 'fail':
                raise Rejected(reply.get('message') or '禅道拒绝了 Bug 解决请求，请核对解决版本和备注。')
        return path

    # ---- competence score -------------------------------------------------------
    # Same request the team dashboard sends. Period ids follow the site's own
    # convention: 2026-Q01 / 2026-M03 / 2026-H01 / 2026-A01, dates as YYYYMMDD.
    SCORE_FIELDS = ('TaskCompletionPerUnitTime', 'TaskCompletionGrowthRate', 'TaskOnTimeCompletionRate',
                    'TaskReworkRate', 'CodingDefectRate', 'BugNonOneTimeResolutionRate', 'AIAssistedTaskRate')

    def scores(self, role='Development', period='quarter', account=None, start=None, end=None):
        """Read-only competence score for one account from the team dashboard endpoint.

        ``account`` defaults to the signed-in user. Standard periods (month /
        quarter / year) go through the scoring endpoint, which publishes a period
        only after it closes, so an empty period falls back to the most recent one
        with data (Q4 → Q3 → Q2 → Q1 → last year). A custom ``start``/``end``
        range is not scored by ZenTao, so it is read from the per-user metrics
        endpoint and scored locally against the role baseline.
        """
        account = account or self.account
        today = datetime.now(TZ).date()
        if start or end:
            if not (start and end):
                raise ZenTaoError('自定义时间段需要同时填写开始和结束日期。')
            try:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
            except ValueError as error:
                raise ZenTaoError('日期格式应为 YYYY-MM-DD。') from error
            if first > last:
                raise ZenTaoError('开始日期不能晚于结束日期。')
            if first < METRICS_SINCE:
                raise ZenTaoError(f'禅道的度量数据从 {METRICS_SINCE.isoformat()} 开始留存，开始日期不能更早。')
            if last < METRICS_SINCE:
                raise ZenTaoError(f'结束日期需不早于 {METRICS_SINCE.isoformat()}。')
            return self._score_custom(role, account, first, last)
        candidates = self._period_candidates(period, today)
        last_error = None
        for period_type, begin, finish in candidates:
            try:
                result = self._score_period(role, period_type, begin, finish, account)
            except ZenTaoError as error:
                last_error = error
                continue
            if result:
                return result
        raise ZenTaoError(f'禅道中没有 {account} 在近期周期的能力评分。' if last_error is None
                          else f'查询 {account} 的评分失败：{last_error}')

    @staticmethod
    def _period_candidates(period, today, count=None):
        """Closed periods of ``period`` type ending at ``today``, newest first.

        ``count`` limits how many are returned (used by the trend view, which walks
        back a fixed number of periods instead of falling back until one has data).
        """
        if period == 'month':
            year, month = today.year, today.month
            total = count or 13
            out = []
            for _ in range(total):
                last = date(year, month, monthrange(year, month)[1])
                out.append(('Month', date(year, month, 1), min(last, today)))
                year, month = (year - 1, 12) if month == 1 else (year, month - 1)
            return out
        if period == 'quarter':
            month = (today.month - 1) // 3 * 3 + 1
            year = today.year
            out = []
            for _ in range(count or 6):
                end_month = month + 2
                last = date(year, end_month, monthrange(year, end_month)[1])
                out.append(('Quarter', date(year, month, 1), min(last, today)))
                year, month = (year - 1, 10) if month == 1 else (year, month - 3)
            return out
        if period == 'year':
            return [('Annual', date(today.year - i, 1, 1), today if i == 0 else date(today.year - i, 12, 31))
                    for i in range(count or 3)]
        raise ZenTaoError('统计周期无效。')

    def competence(self, period='quarter', trend=4, project=None, current_only=False):
        """Company-wide competence data for the admin "capability view".

        One call to the scoring endpoint already carries every member of every role
        together with their metric values and scores, so the whole team view
        (ranking, per-role and per-project breakdowns) is built from that single
        response. ``trend`` adds the previous closed periods so the UI can draw a
        line per metric; each extra period costs one more request.

        ``project`` narrows the query to one project. ``current_only`` asks for the
        period that is still running (month-to-date etc.); ZenTao has not scored it,
        so the numbers are read per person from the real-time endpoint and scored
        locally against the latest baseline (labelled as a reference in the UI).
        """
        today = datetime.now(TZ).date()
        project = str(project) if project else None
        if current_only:
            return self._competence_current(period, today, project)
        candidates = self._period_candidates(period, today, 6)
        current, last_error = None, None
        for period_type, begin, finish in candidates:
            try:
                current = self._competence_period(period_type, begin, finish, project=project)
            except ZenTaoError as error:
                last_error = error
                continue
            if current:
                break
        if not current:
            raise ZenTaoError('禅道中还没有可用的能力评分。' if last_error is None
                              else f'读取能力评分失败：{last_error}')
        # Trend: walk back from the period that has data, skipping the one we already have.
        history = []
        if trend and trend > 1:
            begin = date.fromisoformat(current['period']['start'])
            extra = self._period_candidates(period, begin - timedelta(days=1), trend - 1)
            for period_type, start, end in extra:
                try:
                    item = self._competence_period(period_type, start, end, project=project, light=True)
                except ZenTaoError:
                    item = None
                if item:
                    history.append(item)
        # Trend: the older periods first, then the current one, so the UI can draw left → right.
        points = [dict(period=item['period'], totals=item['totals'], roles=item['role_totals'],
                       dimensions=item['dimension_totals']) for item in reversed(history)]
        points.append(dict(period=current['period'], totals=current['totals'], roles=current['role_totals'],
                           dimensions=current['dimension_totals']))
        return dict({k: v for k, v in current.items() if k != '_internal'}, trend=points)

    def _competence_period(self, period_type, start, end, project=None, light=False):
        """Fetch one closed period for everybody and aggregate it by role, dimension and project."""
        pid = {'Quarter': f'{start.year}-Q0{(start.month - 1) // 3 + 1}',
               'Month': f'{start.year}-M{start.month:02d}', 'Annual': f'{start.year}-A01'}[period_type]
        payload = {
            'dateRange[periodType]': period_type, 'dateRange[periodId]': pid,
            'dateRange[startDate]': start.strftime('%Y%m%d'), 'dateRange[endDate]': end.strftime('%Y%m%d'),
            'project[level]': 'none', 'type': 'role', 'role': 'all',
        }
        if project:
            # Project-scoped query: the site's own link encodes the project this way.
            payload.update({'type': 'project', 'role': 'All', 'project[level]': 'project',
                            'project[project][id]': str(project)})
        raw = self.request('/dashboard-ajaxGetMetricData-overallperformancescoreget.html', payload,
                           referer='/dashboard-team.html', timeout=90, ajax=True)
        data = self.json(raw).get('data') or {}
        users = data.get('usersWithProjects') or []
        if not users:
            return None
        role_config = data.get('roleWithUsers') or {}
        # The response keys metric specs by role; every role has its own metric set, weights and
        # μ/σ (研发/测试/产品 each differ). ``roleWithUsers`` is keyed "Role" → {roleCode, config}.
        specs = {}
        for role, block in role_config.items():
            if isinstance(block, dict) and isinstance(block.get('config'), dict):
                specs[str(block.get('roleCode') or role)] = block['config']
        # Fallback: some builds put the config under ``roleConfig``.
        if not specs and isinstance(data.get('roleConfig'), dict):
            specs = {k: v for k, v in data.get('roleConfig').items() if isinstance(v, dict)}
        # Metric keys across roles (each role has its own set), in the site's config order.
        metric_keys, metric_meta = [], {}
        for role, config in specs.items():
            for key, spec in config.items():
                if not isinstance(spec, dict):
                    continue
                if key not in metric_meta:
                    metric_keys.append(key)
                entry = metric_meta.setdefault(key, {'key': key, 'names': {}, 'dimensions': {}, 'roles': {}})
                name = str(spec.get('DisplayName') or key)
                dimension = str(spec.get('Dimension') or '')
                entry['names'][name] = entry['names'].get(name, 0) + 1
                if dimension:
                    entry['dimensions'][dimension] = entry['dimensions'].get(dimension, 0) + 1
                entry['roles'][role] = {'weight': spec.get('Weight', 0), 'name': name, 'dimension': dimension,
                                        'direction': str(spec.get('Direction') or ''), 'unit': str(spec.get('Unit') or '')}
        people = []
        for user in users:
            role = str(user.get('roleCode') or user.get('role') or '')
            metrics_data = user.get('metricsData') or {}
            config = specs.get(role) or {}
            metrics = {}
            for key in metric_keys:
                if key not in config and key not in metrics_data:
                    continue
                item = metrics_data.get(key) or {}
                spec = config.get(key) or {}
                metrics[key] = {'value': item.get('value'), 'score': item.get('score'),
                                'weight': spec.get('Weight', 0),
                                'name': str(spec.get('DisplayName') or item.get('name') or key),
                                'dimension': str(spec.get('Dimension') or ''),
                                'direction': str(spec.get('Direction') or ''),
                                'unit': str(spec.get('Unit') or ''),
                                'steps': [{'value': s.get('value'), 'desc': s.get('desc')} for s in item.get('steps') or []],
                                'process': '' if light else plain_text(item.get('scoreCalculateProcess'))[:600]}
            projects = [str(p.get('projectName') or '') for p in user.get('projects') or []]
            people.append({
                'account': user.get('userName'), 'name': user.get('realName') or user.get('userName'),
                'role': role, 'score': user.get('score'), 'metrics': metrics,
                'total_process': '' if light else plain_text(user.get('totalScoreProcess'))[:1500],
                'projects': [p for p in projects if p],
                'project_ids': sorted({str(p.get('projectId')) for p in user.get('projects') or []}),
            })
        # Drop entries ZenTao lists without a score (new accounts, inactive).
        people = [p for p in people if p['account'] and isinstance(p['score'], (int, float))]
        people.sort(key=lambda p: (-p['score'], p['name']))
        for index, person in enumerate(people, 1):
            person['rank'] = index
        role_totals, dimension_totals, project_list = self._competence_aggregate(people, metric_meta)
        totals = self._competence_totals(people, project_list, role_totals, metric_meta)
        if light:
            return {'period': {'type': period_type, 'id': pid, 'start': start.isoformat(), 'end': end.isoformat()},
                    'totals': totals, 'role_totals': role_totals, 'dimension_totals': dimension_totals}
        # Metric metadata merged across roles: each role has its own display names and dimensions,
        # so the view needs the union (key → every name/dimension/weight seen, keyed by role).
        metrics_out = []
        for key in metric_keys:
            entry = metric_meta[key]
            metrics_out.append({'key': key,
                                'name': max(entry['names'], key=entry['names'].get) if entry['names'] else key,
                                'dimension': max(entry['dimensions'], key=entry['dimensions'].get) if entry['dimensions'] else '',
                                'names': sorted(entry['names']), 'dimensions': sorted(entry['dimensions']),
                                'roles': entry['roles'],
                                'scored': any(v.get('weight') for v in entry['roles'].values())})
        projects_of, project_ids_of = {}, {}
        for person in people:
            projects_of[person['account']] = person['projects']
            project_ids_of[person['account']] = person['project_ids']
        return {'period': {'type': period_type, 'id': pid, 'start': start.isoformat(), 'end': end.isoformat()},
                'people': people, 'projects': project_list, 'totals': totals,
                'role_totals': role_totals, 'dimension_totals': dimension_totals,
                'metric_order': metric_keys, 'metrics': metrics_out, 'project_filter': project,
                '_internal': {'metrics_by_role': {r: {k: {'weight': v.get('Weight', 0),
                                                          'name': str(v.get('DisplayName') or k),
                                                          'dimension': str(v.get('Dimension') or ''),
                                                          'direction': str(v.get('Direction') or '')}
                                                      for k, v in c.items() if isinstance(v, dict)}
                                             for r, c in specs.items()},
                              'metric_meta': metric_meta,
                              'projects_of': projects_of, 'project_ids_of': project_ids_of}}

    def _competence_aggregate(self, people, metric_meta):
        """Role × metric means, dimension means and per-project roll-ups for a scored roster."""
        role_totals = {}
        for person in people:
            bucket = role_totals.setdefault(person['role'] or '未分组', {'count': 0, 'score': 0.0, 'metrics': {}})
            bucket['count'] += 1
            bucket['score'] += person['score']
            for key, metric in person['metrics'].items():
                if not isinstance(metric['score'], (int, float)) or metric['score'] <= 0:
                    continue
                slot = bucket['metrics'].setdefault(key, {'sum': 0.0, 'count': 0})
                slot['sum'] += metric['score']
                slot['count'] += 1
        for role, bucket in role_totals.items():
            bucket['score'] = round(bucket['score'] / bucket['count'], 2)
            bucket['metrics'] = {key: {'score': round(slot['sum'] / slot['count'], 2), 'count': slot['count']}
                                 for key, slot in bucket['metrics'].items()}
        # Dimensions (效率与产出 / 质量 / AI应用) come from the spec; group metric keys by them.
        dimension_keys = {}
        for person in people:
            for key, metric in person['metrics'].items():
                if metric['dimension']:
                    dimension_keys.setdefault(metric['dimension'], set()).add(key)
        dimension_totals = {}
        for dimension, keys in dimension_keys.items():
            total, count = 0.0, 0
            for person in people:
                scores = [person['metrics'][key]['score'] for key in keys
                          if key in person['metrics'] and isinstance(person['metrics'][key]['score'], (int, float))
                          and person['metrics'][key]['score'] > 0]
                if scores:
                    total += sum(scores) / len(scores)
                    count += 1
            dimension_totals[dimension] = {'score': round(total / count, 2) if count else None, 'count': count,
                                           'metrics': {key: next((p['metrics'][key]['name'] for p in people
                                                                  if key in p['metrics'] and p['metrics'][key]['name']), key)
                                                       for key in sorted(keys)}}
        # Per-project: who is on it, how many, and the mean total score.
        projects = {}
        for person in people:
            for name, ident in zip(person['projects'], person['project_ids']):
                project = projects.setdefault(name, {'id': ident, 'name': name, 'count': 0, 'score': 0.0, 'people': []})
                project['count'] += 1
                project['score'] += person['score']
                project['people'].append(person['account'])
        for project in projects.values():
            project['score'] = round(project['score'] / project['count'], 2)
        project_list = sorted(projects.values(), key=lambda p: (-p['score'], p['name']))
        return role_totals, dimension_totals, project_list

    @staticmethod
    def _competence_totals(people, project_list, role_totals, metric_meta):
        """Headline numbers: averages, grade distribution and AI adoption across roles."""
        totals = {'people': len(people), 'roles': len(role_totals), 'projects': len(project_list),
                  'score': round(sum(p['score'] for p in people) / len(people), 2) if people else None,
                  'excellent': sum(1 for p in people if p['score'] >= 85),
                  'good': sum(1 for p in people if 75 <= p['score'] < 85),
                  'average': sum(1 for p in people if 60 <= p['score'] < 75),
                  'poor': sum(1 for p in people if p['score'] < 60)}
        # AI adoption: every role measures it with a different key, so look for any metric whose
        # key, name or dimension mentions AI and has a positive value.
        ai_keys = {key for key, entry in metric_meta.items()
                   if 'AI' in key or 'AI' in ''.join(entry.get('dimensions', {})) or 'AI' in ''.join(entry.get('names', {}))}
        totals['ai_users'] = sum(1 for p in people if any(
            (ZenTao._number(p['metrics'].get(key, {}).get('value')) or 0) > 0 for key in ai_keys))
        return totals

    def _competence_current(self, period, today, project=None):
        """The still-running period, scored locally because ZenTao only scores closed periods.

        The roster and the μ/σ baseline come from the latest scored period; the metric values
        come from the per-user real-time endpoint for ``period start → today``, fetched with a
        small thread pool (781 people take roughly a minute at 5 concurrent requests).
        """
        from concurrent.futures import ThreadPoolExecutor

        closed = None
        for period_type, begin, finish in self._period_candidates(period, today, 6):
            try:
                closed = self._competence_period(period_type, begin, finish, project=project)
            except ZenTaoError:
                closed = None
            if closed:
                break
        if not closed:
            raise ZenTaoError('禅道中还没有已出分的周期，无法计算当前周期的参考分。')
        start = self._period_candidates(period, today, 1)[0][1]
        end = today
        internal = closed.get('_internal') or {}
        role_of = {p['account']: p['role'] for p in closed['people']}
        baseline = {}
        for role in {r for r in role_of.values() if r}:
            baseline[role] = self._score_baseline(role)
        accounts = list(role_of)
        # ``userperformance`` answers for one account; keep the pool small so the site is not flooded.
        def fetch(account):
            raw = self.request('/report-ajaxcompetencebuild-userperformance.html',
                               {'account': account, 'timep[period]': 'Custom',
                                'timep[startDate]': start.isoformat(), 'timep[endDate]': end.isoformat()},
                               referer='/report-competence.html', ajax=True, timeout=60)
            result = self.json(raw)
            if result.get('result') != 'success':
                raise ZenTaoError(f'禅道没有返回 {account} 的度量数据。')
            return account, result

        def safe_fetch(account):
            try:
                return fetch(account)
            except ZenTaoError:
                return account, None

        with ThreadPoolExecutor(max_workers=5) as pool:
            fetched = list(pool.map(safe_fetch, accounts))

        def build(account, result):
            if not result:
                return None
            role = role_of.get(account) or ''
            current_block = ((result.get('data') or {}).get('current') or {})
            info = current_block.get('UserInfo') or {}
            data = {m.get('field'): m for m in current_block.get('MetricsData') or [] if isinstance(m, dict)}
            if not data:
                return None
            spec = {m.get('FieldName'): m for m in current_block.get('MetricsConfig') or [] if isinstance(m, dict)}
            role_spec = internal.get('metrics_by_role', {}).get(role) or {}
            base = baseline.get(role) or {}
            metrics = {}
            for key, item in data.items():
                cfg = spec.get(key) or {}
                rspec = role_spec.get(key) or {}
                number = self._number(item.get('value'))
                score, z = None, None
                mu, sigma = base.get(key, {}).get('mu'), base.get(key, {}).get('sigma')
                direction = str(rspec.get('direction') or cfg.get('Direction') or 'Positive')
                if number is not None and mu is not None and sigma:
                    score = self.zscore(number, mu, sigma, direction == 'Negative')
                    z = round((number - mu) / sigma, 4)
                    if direction == 'Negative':
                        z = -z
                metrics[key] = {'value': item.get('value'), 'score': round(score, 2) if score is not None else None,
                                'weight': rspec.get('weight', cfg.get('Weight', 0)),
                                'name': str(rspec.get('name') or cfg.get('DisplayName') or key),
                                'dimension': str(rspec.get('dimension') or cfg.get('Dimension') or ''),
                                'direction': direction, 'unit': str(cfg.get('Unit') or ''),
                                'steps': [{'value': s.get('value'), 'desc': s.get('desc')} for s in item.get('steps') or []],
                                'process': ''}
            weighted = [m['score'] * m['weight'] for m in metrics.values()
                        if isinstance(m['score'], (int, float)) and m['weight']]
            if not weighted:
                return None
            total = sum(weighted) / sum(m['weight'] for m in metrics.values()
                                       if isinstance(m['score'], (int, float)) and m['weight'])
            return {'account': account, 'name': str(info.get('RealName') or account),
                    'role': role, 'score': round(total, 2), 'metrics': metrics, 'total_process': '',
                    'projects': list(internal.get('projects_of', {}).get(account) or []),
                    'project_ids': list(internal.get('project_ids_of', {}).get(account) or [])}

        people = [p for p in (build(a, r) for a, r in fetched) if p]
        people.sort(key=lambda p: (-p['score'], p['name']))
        for index, person in enumerate(people, 1):
            person['rank'] = index
        # Reuse the same aggregation as the closed-period path.
        metric_meta = internal.get('metric_meta') or {}
        role_totals, dimension_totals, project_list = self._competence_aggregate(people, metric_meta)
        totals = self._competence_totals(people, project_list, role_totals, metric_meta)
        period_type = {'month': 'Month', 'quarter': 'Quarter', 'year': 'Annual'}[period]
        pid = {'Quarter': f'{start.year}-Q0{(start.month - 1) // 3 + 1}',
               'Month': f'{start.year}-M{start.month:02d}', 'Annual': f'{start.year}-A01'}[period_type]
        return {'period': {'type': period_type, 'id': pid, 'start': start.isoformat(), 'end': end.isoformat(),
                           'partial': True},
                'people': people, 'projects': project_list, 'totals': totals,
                'role_totals': role_totals, 'dimension_totals': dimension_totals,
                'metric_order': [m['key'] for m in closed['metrics']], 'metrics': closed['metrics'],
                'project_filter': project, 'custom': True,
                'baseline_period': closed['period']}

    def _score_period(self, role, period_type, start, end, account=None):
        """Score one closed period for ``account`` (default: self) and return the roster too."""
        account = account or self.account
        pid = {'Quarter': f'{start.year}-Q0{(start.month - 1) // 3 + 1}',
               'Month': f'{start.year}-M{start.month:02d}', 'Annual': f'{start.year}-A01'}[period_type]
        payload = {
            'dateRange[periodType]': period_type, 'dateRange[periodId]': pid,
            'dateRange[startDate]': start.strftime('%Y%m%d'), 'dateRange[endDate]': end.strftime('%Y%m%d'),
            'project[level]': 'none', 'type': 'role', 'role': role,
        }
        raw = self.request('/dashboard-ajaxGetMetricData-overallperformancescoreget.html', payload,
                           referer='/dashboard-team.html', ajax=True, timeout=90)
        data = self.json(raw).get('data') or {}
        users = data.get('usersWithProjects') or []
        if not users:
            return None
        me = next((u for u in users if u.get('userName') == account), None)
        if not me:
            return None
        ranked = sorted(users, key=lambda u: -(u.get('score') or 0))
        config = ((data.get('roleWithUsers') or {}).get(role) or {}).get('config') or {}
        metrics = []
        for key in self.SCORE_FIELDS:
            item = (me.get('metricsData') or {}).get(key) or {}
            spec = config.get(key) or {}
            process = plain_text(item.get('scoreCalculateProcess')).replace('{ScoreFormulaDescriptionPositive}', '').replace('{ScoreFormulaDescriptionNegative}', '').replace('{ScoreSpecialRulesDescription}', '')
            mu = re.search(r'均值\(μ\)：\s*(-?[\d.]+)', process)
            sigma = re.search(r'标准差\(σ\)：\s*(-?[\d.]+)', process)
            z = re.search(r'=\s*\(\s*\(?-?[\d.]+\)?\s*-\s*\(?-?[\d.]+\)?\s*\)\s*/\s*-?[\d.]+\s*=\s*(-?[\d.]+)', process)
            metrics.append({
                'field': key, 'name': str(spec.get('DisplayName') or item.get('name') or key),
                'dimension': str(spec.get('Dimension') or ''), 'value': item.get('value'),
                'score': item.get('score'), 'weight': spec.get('Weight', 0),
                'status': item.get('scoreStatus'), 'direction': str(spec.get('Direction') or ''),
                'formula': plain_text(spec.get('Spec') or spec.get('FormulaDesc') or ''),
                'mu': float(mu[1]) if mu else None, 'sigma': float(sigma[1]) if sigma else None,
                'z': float(z[1]) if z else None, 'process': process[:1200],
            })
        # Others who share a project with the target, for the project-level comparison.
        mine = {str(p.get('projectId')) for p in me.get('projects') or []}
        peers = [{'name': u.get('realName'), 'score': u.get('score')} for u in users
                 if u is not me and mine & {str(p.get('projectId')) for p in u.get('projects') or []}]
        peers.sort(key=lambda p: -(p['score'] or 0))
        rank = ranked.index(me) + 1
        # Rank among peers strictly by score, so ties resolve the same way as the global list.
        peer_rank = (sum(1 for p in peers if (p['score'] or 0) > (me.get('score') or 0)) + 1) if peers else None
        roster = sorted([{'account': u.get('userName'), 'name': u.get('realName') or u.get('userName'),
                          'score': u.get('score')} for u in users], key=lambda p: -(p['score'] or 0))
        # Keep the roster so a later custom-range query can still offer the full people picker.
        self.__dict__.setdefault('_roster_cache', {})[role] = roster
        return {
            'period': {'type': period_type, 'id': pid, 'start': start.isoformat(), 'end': end.isoformat()},
            'score': me.get('score'), 'rank': rank, 'total': len(users),
            'metrics': metrics, 'peers': peers[:20],
            'peer_rank': peer_rank,
            'peer_total': len(peers), 'role': role, 'account': account,
            'name': str(me.get('realName') or ''),
            'projects': [str(p.get('projectName') or '') for p in me.get('projects') or []],
            'total_process': plain_text(me.get('totalScoreProcess'))[:1500],
            # Full roster so the UI can offer a people picker without another round trip.
            'roster': roster,
            'baselines': {k: {'mu': m['mu'], 'sigma': m['sigma']} for k, m in zip(self.SCORE_FIELDS, metrics)},
        }

    def _score_custom(self, role, account, start, end):
        """Metrics for an arbitrary date range. ZenTao does not score custom ranges, so the
        numbers are read from the per-user endpoint and scored locally with the role baseline
        taken from the most recent scored quarter. The UI labels this as a reference score."""
        raw = self.request('/report-ajaxcompetencebuild-userperformance.html',
                           {'account': account, 'timep[period]': 'Custom',
                            'timep[startDate]': start.isoformat(), 'timep[endDate]': end.isoformat()},
                           referer='/report-competence.html', ajax=True, timeout=60)
        result = self.json(raw)
        if result.get('result') != 'success':
            raise ZenTaoError(f'禅道没有返回 {account} 在该时间段的度量数据。')
        current = ((result.get('data') or {}).get('current') or {})
        info = current.get('UserInfo') or {}
        data = {m.get('field'): m for m in current.get('MetricsData') or [] if isinstance(m, dict)}
        if not data:
            raise ZenTaoError(f'{info.get("RealName") or account} 在该时间段没有度量数据。')
        spec = {m.get('FieldName'): m for m in current.get('MetricsConfig') or [] if isinstance(m, dict)}
        # Baseline μ/σ comes from the scoring endpoint; it is identical for every member of the role.
        baseline = self._score_baseline(role)
        metrics = []
        for key in self.SCORE_FIELDS:
            item = data.get(key) or {}
            cfg = spec.get(key) or {}
            base = baseline.get(key) or {}
            value = item.get('value')
            number = self._number(value)
            score = None
            z = None
            mu, sigma = base.get('mu'), base.get('sigma')
            if number is not None and mu is not None and sigma:
                score = self.zscore(number, mu, sigma, str(cfg.get('Direction') or 'Positive') == 'Negative')
                z = round((number - mu) / sigma, 4)
                if str(cfg.get('Direction') or 'Positive') == 'Negative':
                    z = -z
            metrics.append({
                'field': key, 'name': str(cfg.get('DisplayName') or key),
                'dimension': str(cfg.get('Dimension') or ''), 'value': value,
                'score': round(score, 2) if score is not None else None, 'weight': cfg.get('Weight', 0),
                'status': None, 'direction': str(cfg.get('Direction') or ''),
                'formula': plain_text(cfg.get('Spec') or cfg.get('FormulaDesc') or ''),
                'mu': mu, 'sigma': sigma, 'z': z, 'process': '',
                'steps': [{'value': s.get('value'), 'desc': s.get('desc')} for s in item.get('steps') or []],
            })
        total = sum(m['score'] * m['weight'] for m in metrics
                    if isinstance(m['score'], (int, float)) and m['weight']) or None
        projects = []
        for p in (result.get('data') or {}).get('projects') or []:
            eff = p.get('ProjectEffective')
            name = (eff.get('zt_project_name') if isinstance(eff, dict) else None) or ''
            if name and name not in projects:
                projects.append(name)
        return {
            'period': {'type': 'Custom', 'id': f'{start.isoformat()}~{end.isoformat()}',
                       'start': start.isoformat(), 'end': end.isoformat()},
            'score': round(total, 2) if total is not None else None,
            'rank': None, 'total': None, 'metrics': metrics, 'peers': [],
            'peer_rank': None, 'peer_total': 0, 'role': role, 'account': account,
            'name': str(info.get('RealName') or account), 'projects': projects,
            'total_process': '', 'custom': True,
            # Custom ranges are not ranked, but the picker still needs the roster so it does not
            # collapse to a single option after a query. Reuse the cached one from the scoring endpoint.
            'roster': self.__dict__.get('_roster_cache', {}).get(role, []),
        }

    def _score_baseline(self, role):
        """μ/σ per metric for ``role`` from the most recent scored quarter (cached per instance)."""
        cache = self.__dict__.setdefault('_baseline_cache', {})
        if role in cache:
            return cache[role]
        today = datetime.now(TZ).date()
        month = (today.month - 1) // 3 * 3 + 1
        year = today.year
        for _ in range(6):
            end_month = month + 2
            last = date(year, end_month, monthrange(year, end_month)[1])
            try:
                raw = self.request('/dashboard-ajaxGetMetricData-overallperformancescoreget.html', {
                    'dateRange[periodType]': 'Quarter', 'dateRange[periodId]': f'{year}-Q0{(month - 1) // 3 + 1}',
                    'dateRange[startDate]': f'{year}{month:02d}01', 'dateRange[endDate]': last.strftime('%Y%m%d'),
                    'project[level]': 'none', 'type': 'role', 'role': role,
                }, referer='/dashboard-team.html', ajax=True, timeout=90)
            except ZenTaoError:
                year, month = (year - 1, 10) if month == 1 else (year, month - 3)
                continue
            users = (self.json(raw).get('data') or {}).get('usersWithProjects') or []
            if users:
                sample = users[0].get('metricsData') or {}
                baseline = {}
                for key in self.SCORE_FIELDS:
                    process = plain_text((sample.get(key) or {}).get('scoreCalculateProcess'))
                    mu = re.search(r'均值\(μ\)：\s*(-?[\d.]+)', process)
                    sigma = re.search(r'标准差\(σ\)：\s*(-?[\d.]+)', process)
                    baseline[key] = {'mu': float(mu[1]) if mu else None, 'sigma': float(sigma[1]) if sigma else None}
                cache[role] = baseline
                # Same response carries everyone's score; keep it for the people picker.
                self.__dict__.setdefault('_roster_cache', {})[role] = sorted(
                    [{'account': u.get('userName'), 'name': u.get('realName') or u.get('userName'), 'score': u.get('score')}
                     for u in users], key=lambda p: -(p['score'] or 0))
                return baseline
            year, month = (year - 1, 10) if month == 1 else (year, month - 3)
        cache[role] = {}
        return {}

    @staticmethod
    def _number(value):
        """Parse metric values like ``3.4``, ``90.48%`` or ``/`` into a float when possible."""
        if isinstance(value, (int, float)):
            return float(value)
        match = re.match(r'^\s*(-?[\d.]+)\s*%?\s*$', str(value or ''))
        return float(match[1]) if match else None

    @staticmethod
    def zscore(value, mu, sigma, negative=False):
        """ZenTao's piecewise mapping from a Z-score to 0-100 (negative metrics are inverted)."""
        if not sigma:
            return None
        z = (value - mu) / sigma
        if negative:
            z = -z
        z = max(-3.0, min(3.0, z))
        if z < -2: return 60 + (z + 3) * 10
        if z < -1: return 70 + (z + 2) * 10
        if z < 1: return 80 + (z + 1) * 5
        if z < 2: return 90 + (z - 1) * 5
        return 95 + (z - 2) * 5
