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
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


from .company import addresses, bound_settings
from .runtime import TZ, configuration, local_path, service_hosts, service_url


class ZenTaoError(RuntimeError):
    pass


# ZenTao started keeping per-user metrics on this date; the custom-range endpoint rejects anything earlier.
METRICS_SINCE = date(2025, 12, 1)


class Rejected(ZenTaoError):
    """The worklog endpoint explicitly rejected the form."""


class UnconfirmedWrite(ZenTaoError):
    """The write may have reached ZenTao, but the result cannot be treated as success."""


class SameSiteRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(req.full_url)[:2] != urlsplit(newurl)[:2]:
            raise ZenTaoError('禅道跳转到了其他站点。')
        if req.get_method() == 'POST' and code in (307, 308):
            raise ZenTaoError('禅道返回了需要重新发送的请求。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def zentao_number(value):
    """Only an explicit, complete identifier can link two ZenTao records."""
    text = str(value).strip()
    return text if re.fullmatch(r'[1-9][0-9]{0,9}', text) else ''


def same_site(base, url):
    """True only when ``url`` stays on the configured ZenTao origin."""
    try:
        left, right = urlsplit(base), urlsplit(url)
    except ValueError:
        return False
    return (left.scheme in ('http', 'https') and right.scheme == left.scheme
            and left.netloc.casefold() == right.netloc.casefold()
            and not right.username and not right.password)


def form_action_ok(base, path, action):
    """Accept the current form URL, with or without the onlybody query."""
    if not action or action.lower().startswith(('javascript:', 'data:')):
        return False
    target = urljoin(base + path, action)
    if not same_site(base, target):
        return False
    wanted, got = urlsplit(base + path), urlsplit(target)
    return got.path.rstrip('/') == wanted.path.rstrip('/')


EXTRA_AUTH = re.compile(
    r'captcha|验证码|二次验证|二次认证|two[- ]?factor|needverify|动态口令|短信验证|安全验证', re.I)


def extra_auth_text(value):
    return bool(EXTRA_AUTH.search(str(value or '')))


class TaskForm(HTMLParser):
    """Only enabled controls inside the requested same-task form grant a write path."""

    def __init__(self, html, base, path):
        super().__init__()
        self.base = base
        self.path = path
        self.target = base + path
        self.fields = {}
        self.action = ''
        self.active = self.complete = False
        self.disabled = 0
        self.form_id = 'dataform'
        self.select = ''
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == 'form':
            action = urljoin(self.target, attr.get('action') or self.path)
            ident = attr.get('id') or ''
            named = ident in ('', 'dataform', 'hiddenwin')
            self.active = (not self.complete and named
                           and (attr.get('method') or 'post').lower() == 'post'
                           and form_action_ok(self.base, self.path, action)
                           and 'disabled' not in attr)
            self.controls = {}
            self.form_id = ident or 'dataform'
            self.action = urlsplit(action).path + (('?' + urlsplit(action).query) if urlsplit(action).query else '')
            if self.action.startswith(self.base):
                self.action = self.action[len(self.base):]
        elif self.active and tag == 'fieldset':
            if self.disabled or 'disabled' in attr:
                self.disabled += 1
        elif self.active and not self.disabled and tag in ('input', 'select', 'textarea') and attr.get('name') \
                and 'disabled' not in attr and attr.get('form', self.form_id) in (self.form_id, 'dataform', ''):
            self.controls[attr['name']] = attr
            if tag == 'select':
                self.select = attr['name']
        elif self.active and not self.disabled and tag == 'option' and self.select:
            current = self.controls.get(self.select, {})
            if 'selected' in attr or 'value' not in current:
                current = dict(current, value=attr.get('value', ''))
                if 'selected' in attr:
                    current['selected'] = 'selected'
                self.controls[self.select] = current

    def handle_endtag(self, tag):
        if tag == 'fieldset' and self.disabled:
            self.disabled -= 1
        if tag == 'select':
            self.select = ''
        if tag == 'form' and self.active:
            self.fields = self.controls
            self.active, self.complete = False, True


def form_value(fields, name, default=''):
    item = fields.get(name) or {}
    value = item.get('value')
    return default if value in (None, '') else str(value)


def hidden_payload(fields):
    payload = {}
    for name, attr in fields.items():
        if (attr.get('type') or '').lower() == 'hidden' and name not in payload:
            payload[name] = attr.get('value', '')
    return payload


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
    hosts = service_hosts(addresses(root)['zentao_url'], settings.get('zentao_aliases', []), service='zentao')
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
    hosts = service_hosts(addresses(root)['zentao_url'], settings.get('zentao_aliases', []), service='zentao')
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
    def __init__(self, root, *, settings=None, password=None):
        if settings is None:
            try:
                settings = bound_settings(root, 'zentao')
            except ValueError as error:
                raise ZenTaoError(str(error)) from error
        base = settings.get('zentao_url')
        self.account = settings.get('zentao_account')
        credential_file = settings.get('zentao_login_file')
        if password is None:
            password = os.environ.get('WORK_TASK_ZENTAO_PASSWORD', '')
            if settings.get('zentao_keyring'):
                from .workspace_connections import stored_secret
                try:
                    password = stored_secret(settings, 'zentao')
                except ValueError as error:
                    raise ZenTaoError(str(error)) from error
            elif credential_file:
                address, account, secret = login_file(root, credential_file)
                if ((address and base and service_url(address, service='zentao') != service_url(base, service='zentao'))
                        or (account and self.account and account != self.account)):
                    raise ZenTaoError('禅道登录文件的站点或账号与本机配置不一致。')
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
        self._list_route = {}
        login_path = '/user-login.html'
        login_page = self.request(login_path)
        if extra_auth_text(login_page) and re.search(r'name=[\'"]captcha[\'"]', login_page, re.I):
            raise ZenTaoError('禅道登录需要额外认证，已停止。请在禅道完成验证后再连接。')
        rand = self.login_rand(login_page)
        hashed = hashlib.md5((hashlib.md5(password.encode()).hexdigest() + rand).encode()).hexdigest()
        reply = self.request(login_path, {
            'account': self.account, 'password': hashed, 'verifyRand': rand,
            'passwordStrength': 1, 'referer': '/', 'keepLogin': 0,
        }, ajax=True)
        self.confirm_login(reply)

    def login_rand(self, login_page):
        """Keep the in-page verifyRand; otherwise follow the official same-site refreshRandom flow."""
        challenge = re.search(r'name=[\'"]verifyRand[\'"][^>]*value=[\'"]([^\'"]+)', login_page)
        if not challenge:
            challenge = re.search(r'verifyRand[\'"]?\s*[:=]\s*[\'"]([^\'"]+)', login_page)
        if challenge and challenge[1].strip():
            return challenge[1].strip()
        last_error = None
        for path in ('/user-refreshRandom.html', '/index.php?m=user&f=refreshRandom'):
            try:
                raw = self.request(path, referer='/user-login.html', ajax=True).strip()
            except ZenTaoError as error:
                last_error = error
                continue
            if extra_auth_text(raw):
                raise ZenTaoError('禅道登录需要额外认证，已停止。请在禅道完成验证后再连接。')
            token = raw.strip().strip('"')
            if re.fullmatch(r'[0-9A-Za-z]{1,32}', token):
                return token
            try:
                parsed = self.json(raw)
            except ZenTaoError:
                parsed = {}
            token = str(parsed.get('rand') or parsed.get('data') or parsed.get('verifyRand') or '').strip()
            if re.fullmatch(r'[0-9A-Za-z]{1,32}', token):
                return token
        raise ZenTaoError('禅道登录页面格式已变化。' if last_error is None
                          else '无法读取禅道登录随机数，已停止登录。')

    def confirm_login(self, reply):
        text = str(reply or '')
        if extra_auth_text(text):
            raise ZenTaoError('禅道登录需要额外认证，已停止。请在禅道完成验证后再连接。')
        try:
            result = self.json(text)
        except ZenTaoError:
            if extra_auth_text(text) or re.search(r'user-login|refreshRandom', text, re.I):
                raise ZenTaoError('禅道登录失败，请核对本机登录配置。')
            raise ZenTaoError('禅道登录失败，请核对本机登录配置。')
        locate = str(result.get('locate') or result.get('location') or '')
        if extra_auth_text(result) or extra_auth_text(locate) or re.search(
                r'two[-_]?factor|verify|captcha|deny', locate, re.I):
            raise ZenTaoError('禅道登录需要额外认证，已停止。请在禅道完成验证后再连接。')
        if result.get('result') == 'success' or result.get('status') == 'success':
            return
        raise ZenTaoError(result.get('message') or '禅道登录失败，请核对本机登录配置。')

    def request(self, path, data=None, *, referer='/user-login.html', ajax=False, timeout=20):
        headers = {'User-Agent': 'Mozilla/5.0', 'Referer': self.base + referer}
        if ajax:
            headers['X-Requested-With'] = 'XMLHttpRequest'
        request = Request(self.base + path, data=None if data is None else urlencode(data).encode(), headers=headers)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                return response.read().decode('utf-8', 'replace')
        except HTTPError as error:
            if error.code in (401, 403):
                raise ZenTaoError('禅道要求重新登录或本人没有访问权限。') from error
            raise ZenTaoError(f'禅道请求失败（HTTP {error.code}）。') from error
        except (OSError, ValueError, HTTPException) as error:
            raise ZenTaoError('无法连接禅道，请检查网络后重试。') from error

    @staticmethod
    def json(raw):
        try:
            result = json.loads(raw) if not isinstance(raw, (dict, list)) else raw
            for _ in range(2):
                if isinstance(result, str):
                    result = json.loads(result)
                else:
                    break
            if isinstance(result, dict):
                return result
        except (TypeError, ValueError):
            pass
        raise ZenTaoError('禅道返回了无法识别的响应。')

    def decode_data(self, data):
        if isinstance(data, dict):
            return data
        if not isinstance(data, str):
            raise ZenTaoError('禅道未返回任务数据。')
        try:
            parsed = json.loads(data)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
        except (TypeError, ValueError) as error:
            raise ZenTaoError('禅道返回了无法识别的响应。') from error
        if not isinstance(parsed, dict):
            raise ZenTaoError('禅道未返回任务数据。')
        return parsed

    def view(self, path):
        response = self.json(self.request(path))
        data = response.get('data')
        if response.get('status') != 'success' or not isinstance(data, (str, dict)):
            if re.search(r'无权|没有权限|denied|no privilege|forbidden', str(data), re.I):
                raise ZenTaoError('禅道账号没有访问权限。')
            raise ZenTaoError('禅道未返回任务数据。')
        result = self.decode_data(data)
        if 'locate' in result:
            raise ZenTaoError('禅道要求重新登录或没有权限查看该任务。')
        return result

    def task_fields(self, task, users, project):
        key = str(task['id'])
        users = users if isinstance(users, dict) else {}
        project = project if isinstance(project, dict) else {}
        field = {
            'name': 'name', 'assignee': 'assignedToRealName', 'creator': 'openedBy',
            'assignee_account': 'assignedTo', 'status': 'status', 'priority': 'pri',
            'start': 'estStarted', 'deadline': 'deadline', 'estimate': 'estimate',
            'consumed': 'consumed', 'remaining': 'left', 'story': 'storyTitle',
            'finished_at': 'finishedDate', 'finished_by': 'finishedBy',
            'review_url': 'reviewLink', 'review_id': 'reviewId', 'ai': 'finishedByAI',
            'task_type': 'type', 'task_side': 'side',
            'updated_at': 'lastEditedDate', 'creator_account': 'openedBy',
        }
        result = {name: str(task[source]) if task.get(source) is not None else ''
                  for name, source in field.items()}

        def display_name(account):
            display = users.get(account)
            if isinstance(display, dict):
                display = display.get('realname')
            return display if isinstance(display, str) and display else account

        result['creator'] = display_name(result['creator'])
        account = result['assignee_account']
        if not result['assignee'] or result['assignee'] == account:
            result['assignee'] = display_name(account)
        result['owner'] = result['assignee']
        if account == 'closed':
            result['owner'] = display_name(result['finished_by'])
        story = task.get('storyID') if task.get('storyID') not in (None, '') else task.get('story')
        result['zentao_story_id'] = zentao_number(story)
        result['task_type_raw'] = result['task_type']
        result['task_type'] = self.CREATE_TYPES.get(result['task_type'], result['task_type'])
        result['updated_at'] = result['updated_at'][:19]
        started = str(task.get('realStarted') or '')
        result.update(
            id=key, url=f'{self.base}/task-view-{key}.html', project=str(project.get('name') or ''),
            project_id=zentao_number(project.get('id') or task.get('projectID') or task.get('project')),
            execution_id=zentao_number(task.get('execution') or task.get('executionID')
                                       or project.get('execution') or ''),
            real_started='' if started.startswith('0000') else started[:19],
            description=plain_text(task.get('desc') or task.get('storySpec'))[:1500],
        )
        return result

    def details(self, key):
        data = self.view(f'/task-view-{key}.json')
        task = data.get('task') or {}
        if not isinstance(task, dict) or str(task.get('id')) != key or task.get('deleted') in (1, '1'):
            raise ZenTaoError(f'找不到任务 #{key}。')
        result = self.task_fields(task, data.get('users') or {}, data.get('project') or {})
        if task.get('projectID') and zentao_number(task['projectID']) != result['project_id']:
            raise ZenTaoError(f'任务 #{key} 的项目编号不一致。')
        story = data.get('story')
        if isinstance(story, dict):
            if not result['story']:
                result['story'] = plain_text(story.get('title'))
            if task.get('story') in (None, '') and task.get('storyID') in (None, ''):
                result['zentao_story_id'] = zentao_number(story.get('id'))
        result.update(requirement_fields(self.base, task, story if isinstance(story, dict) else {}))
        return result

    def listing_paths(self, kind, ident, page):
        if kind == 'my':
            return (f'/my-task-assignedTo-id_desc-0-100-{page}.json',
                    f'/my-task-assignedTo-0-id_desc-0-100-{page}.json')
        if kind == 'execution':
            return (f'/execution-task-{ident}-all-0-id_desc-0-100-{page}.json',)
        return (f'/project-task-{ident}-allTasks-id_desc-0-100-{page}.json',
                f'/project-task-{ident}-allTasks-0-id_desc-0-100-{page}.json',
                f'/project-task-{ident}-all-0-id_desc-0-100-{page}.json')

    def listing_score(self, data, page, requested=100):
        """Score a listing page. Misaligned PATH_INFO often reports recPerPage equal to the page number."""
        rows = data.get('tasks')
        pager = data.get('pager') or data
        score = 0
        if str(pager.get('pageID', page)) == str(page):
            score += 4
        try:
            size = int(pager['recPerPage']) if pager.get('recPerPage') not in (None, '') else None
            total = int(pager['recTotal']) if pager.get('recTotal') not in (None, '') else None
        except (TypeError, ValueError):
            size = total = None
        if size in (20, 50, requested, 200):
            score += 3
        if size == page and size != requested and (total or 0) > size:
            score -= 5
        score += min(len(rows), 3)
        return score

    def listing_ready(self, data, page, requested=100):
        pager = data.get('pager') or data
        rows = data.get('tasks')
        if str(pager.get('pageID', page)) != str(page) or not rows:
            return False
        try:
            size = int(pager['recPerPage']) if pager.get('recPerPage') not in (None, '') else None
            total = int(pager['recTotal']) if pager.get('recTotal') not in (None, '') else None
        except (TypeError, ValueError):
            return True
        return not (size == page and size != requested and (total or 0) > size)

    def read_page(self, kind, ident, page):
        """Pick a listing route from explicit config or a readable first page. Never guess an execution id."""
        cached = self._list_route.get((kind, ident))
        paths = (cached.replace('{page}', str(page)),) if cached else self.listing_paths(kind, ident, page)
        last_error = None
        empty = None
        chosen = None
        for path in paths:
            try:
                data = self.view(path)
            except ZenTaoError as error:
                last_error = error
                continue
            rows = data.get('tasks')
            pager = data.get('pager') or data
            if not isinstance(rows, (dict, list)) or not isinstance(pager, dict):
                last_error = ZenTaoError('禅道任务列表格式已变化。')
                continue
            count = len(rows)
            total = pager.get('recTotal')
            if count == 0 and str(total or '0') in ('0', '') and not cached:
                empty = empty or (path, data)
                continue
            if cached or self.listing_ready(data, page):
                self._list_route[(kind, ident)] = re.sub(r'-\d+\.json$', '-{page}.json', path)
                return data
            if chosen is None or self.listing_score(data, page) > self.listing_score(chosen[1], page):
                chosen = (path, data)
        if chosen:
            path, data = chosen
            self._list_route[(kind, ident)] = re.sub(r'-\d+\.json$', '-{page}.json', path)
            return data
        if empty:
            path, data = empty
            self._list_route[(kind, ident)] = re.sub(r'-\d+\.json$', '-{page}.json', path)
            return data
        if last_error:
            raise last_error
        raise ZenTaoError('禅道未返回任务数据。')

    def page_window(self, pager, page, rows):
        if str(pager.get('pageID', page)) != str(page):
            raise ZenTaoError('禅道任务分页异常，请重试。')
        try:
            size = int(pager['recPerPage']) if pager.get('recPerPage') not in (None, '') else (len(rows) or 20)
            if 'pageTotal' in pager:
                pages = int(pager['pageTotal'])
            else:
                pages = (int(pager.get('recTotal', len(rows))) + size - 1) // size
            total = int(pager['recTotal']) if pager.get('recTotal') not in (None, '') else None
        except (TypeError, ValueError, ZeroDivisionError) as error:
            raise ZenTaoError('无法读取禅道任务分页信息。') from error
        if size <= 0:
            raise ZenTaoError('无法读取禅道任务分页信息。')
        return size, pages, total

    def assigned(self):
        """Read all pages of My tasks. Check ownership even if the server ignores the filter."""
        found, seen_pages = {}, set()
        for page in range(1, 101):
            data = self.read_page('my', '', page)
            rows = data.get('tasks')
            pager = data.get('pager') or data
            if not isinstance(rows, (dict, list)) or not isinstance(pager, dict):
                raise ZenTaoError('禅道中「指派给我」的任务格式已变化。')
            size, pages, total = self.page_window(pager, page, rows)
            keys = []
            for task in rows.values() if isinstance(rows, dict) else rows:
                if not isinstance(task, dict) or not re.fullmatch(r'[1-9]\d{0,9}', str(task.get('id'))):
                    raise ZenTaoError('禅道返回了无效的任务。')
                keys.append(str(task.get('id')))
                if task.get('assignedTo') != self.account or str(task.get('deleted')) == '1':
                    continue
                project = {'id': task.get('projectID') or task.get('project'), 'name': task.get('projectName')}
                row = self.task_fields(task, data.get('users') or {}, project)
                row['assigned_date'] = str(task.get('assignedDate') or task.get('openedDate') or '')[:10]
                found[row['id']] = row
            marker = tuple(keys)
            if marker in seen_pages:
                raise ZenTaoError('禅道任务分页异常，请重试。')
            seen_pages.add(marker)
            if page >= pages:
                return list(found.values())
            if not rows or (pager.get('recPerPage') not in (None, '') and len(rows) > size):
                raise ZenTaoError('禅道任务分页异常，请重试。')
        raise ZenTaoError('禅道返回的任务页数过多，请先用链接导入。')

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

    def verify_finish_form(self, key, *, require_review=True):
        """Accept only enabled controls on the requested task's own finish form."""
        path = f'/task-finish-{key}.html?onlybody=yes'
        parser = TaskForm(self.request(path), self.base, path)
        fields = parser.fields
        required = {'currentConsumed', 'assignedTo', 'finishedDate', 'comment'}
        review = {'reviewLink', 'reviewId'}
        if require_review:
            required.update(review)
        elif any('required' in fields.get(k, {}) for k in review):
            raise Rejected('禅道要求填写合并请求，请核对任务类型和完成权限。')
        if (not parser.complete or not required.issubset(fields)
                or fields.get('taskID', {}).get('value', key) != key):
            raise Rejected(f'任务 #{key} 的完成表单不可用，请核对任务状态和权限。')
        if 'realStarted' in fields and 'required' in fields['realStarted'] and not form_value(fields, 'realStarted'):
            started = ''
            try:
                started = self.details(key).get('real_started') or ''
            except ZenTaoError:
                started = ''
            if not started:
                raise Rejected(f'任务 #{key} 的完成表单需要实际开始时间，且没有可核验的已有时间。')
        return parser

    def finish(self, form, row, *, require_review=True):
        if require_review and not (row.get('review_url') and row.get('review_id')):
            raise Rejected('缺少可核验的交付物合并请求，未提交完成。')
        fields = form.fields
        assigned = form_value(fields, 'assignedTo', self.account) or self.account
        payload = hidden_payload(fields)
        payload.update({
            'currentConsumed': work_hours_text(row['hours']),
            'assignedTo': assigned, 'finishedDate': row['finished_at'] + ':00', 'comment': row['work'],
        })
        if 'realStarted' in fields:
            started = form_value(fields, 'realStarted') or row.get('real_started') or ''
            if not started or str(started).startswith('0000'):
                try:
                    started = self.details(self.task_key(form)).get('real_started') or ''
                except (ZenTaoError, AttributeError, ValueError):
                    started = ''
            if not started or str(started).startswith('0000'):
                raise Rejected('完成表单需要实际开始时间，且没有可核验的已有时间，未提交完成。')
            payload['realStarted'] = str(started)[:19]
        optional = {
            'consumed': work_hours_text(row['base_consumed'] + row['hours']), 'status': 'done',
            'reviewLink': row.get('review_url', ''), 'reviewId': row.get('review_id', ''),
            'finishedByAI': f'A{row["ai"]}',
        }
        payload.update({k: v for k, v in optional.items() if k in fields})
        destination = form.action or form.path
        if not form_action_ok(self.base, form.path, destination):
            raise Rejected('完成表单提交地址无效，未写入禅道。')
        result = self.request(destination, payload, referer=form.path, ajax=True)
        if extra_auth_text(result) or re.search(r'confirm\s*\(', result):
            raise UnconfirmedWrite('禅道完成请求需要额外确认，结果未确认，请勿重复提交。')
        if result.lstrip().startswith('{') and self.json(result).get('result') == 'fail':
            raise Rejected('禅道拒绝了完成请求，请核对耗时、完成时间和交付物。')

    @staticmethod
    def task_key(form):
        match = re.search(r'task-finish-([1-9]\d{0,9})', form.path)
        if not match:
            raise ValueError('完成表单任务编号无效。')
        return match[1]

    # ---- create task -------------------------------------------------------------
    CREATE_TYPES = {'devel': '开发', 'test': '测试', 'design': '设计', 'study': '研究',
                    'discuss': '讨论', 'affair': '事务', 'misc': '管理', 'story': '需求', 'install': '实施'}

    def create_scope(self, project, execution=''):
        project = zentao_number(project)
        execution = zentao_number(execution) if execution else ''
        if execution:
            return execution, 'execution', project
        if not project:
            raise ValueError('请先为子项目绑定禅道项目。')
        return project, 'project', project

    def create_target_ok(self, path, target):
        clean = urlsplit(path).path if '://' in str(path) else str(path).split('?')[0]
        return bool(re.match(rf'/task-create-{re.escape(target)}(?:-|$)', clean))

    def confirm_create_form(self, parsed, path, project, execution=''):
        """Reject mismatched project/execution forms before any create POST."""
        target, kind, project = self.create_scope(project, execution)
        if not parsed.complete or 'name' not in parsed.fields:
            label = '执行' if kind == 'execution' else '项目'
            raise Rejected(f'禅道{label} #{target} 的建任务表单不可用，请确认编号和权限。')
        if not self.create_target_ok(path, target):
            raise Rejected('建任务表单地址与目标项目或执行不一致，未写入禅道。')
        destination = parsed.action or path
        if not form_action_ok(self.base, path, destination):
            raise Rejected('建任务表单提交地址无效，未写入禅道。')
        action_path = urlsplit(urljoin(self.base + path, destination)).path
        if not self.create_target_ok(action_path, target):
            raise Rejected('建任务表单提交地址与目标项目或执行不一致，未写入禅道。')
        fields = parsed.fields
        has_execution = any(name in fields for name in ('execution', 'executionID', 'execution_id'))
        if has_execution and not execution:
            raise Rejected('禅道建任务表单需要执行号。请先在项目中绑定禅道执行，不能把项目号当作执行号。')
        if execution and not has_execution:
            raise Rejected('已绑定禅道执行，但当前建任务表单不是执行表单，未写入禅道。')
        for name in ('execution', 'executionID', 'execution_id'):
            value = zentao_number(form_value(fields, name))
            if value and (not execution or value != execution):
                raise Rejected('建任务表单中的执行号与已绑定执行不一致，未写入禅道。')
        for name in ('project', 'projectID', 'project_id'):
            value = zentao_number(form_value(fields, name))
            if value and value != project:
                raise Rejected('建任务表单中的项目号与目标项目不一致，未写入禅道。')
        return target, kind, project

    def create_form(self, project, execution=''):
        """GET the create page to learn the execution's modules and confirm the form is available."""
        target, kind, project = self.create_scope(project, execution)
        path = f'/task-create-{target}-0-0.html'
        form = self.request(path, referer='/my-task-assignedTo.html')
        parsed = TaskForm(form, self.base, path)
        self.confirm_create_form(parsed, path, project, execution)
        modules = {}
        for value, label in re.findall(r'<option[^>]*value=[\'"](\d+)[\'"][^>]*>([^<]*)</option>',
                                       (re.search(r'<select[^>]*name=[\'"]module[\'"][^>]*>(.*?)</select>', form, re.S) or ['', ''])[1]):
            modules[value] = label.strip()
        self._create_form = parsed
        return path, modules

    def receipt_task_id(self, locate):
        """Accept only a same-site task-view locate. Never guess ids from HTML or other pages."""
        text = str(locate or '').strip()
        if not text:
            return ''
        if text.lower().startswith(('javascript:', 'data:')):
            raise UnconfirmedWrite('禅道创建回执无法核验，请勿重复提交。')
        target = urljoin(self.base + '/', text)
        if not same_site(self.base, target):
            raise UnconfirmedWrite('禅道创建回执指向其他站点，结果未确认，请勿重复提交。')
        match = re.fullmatch(r'/task-view-([1-9][0-9]{0,9})(?:\.html)?', urlsplit(target).path)
        return match[1] if match else ''

    def create_receipt(self, raw):
        """Read a create receipt without executing scripts. Missing or conflicting ids stay unconfirmed."""
        text = str(raw or '')
        if extra_auth_text(text) or re.search(r'confirm\s*\(', text):
            raise UnconfirmedWrite('禅道创建需要额外确认，结果未确认，请勿重复提交。')
        if not text.lstrip().startswith('{'):
            raise UnconfirmedWrite('禅道创建回执不是可核验的结构化结果，请勿重复提交。')
        try:
            reply = self.json(text)
        except ZenTaoError as error:
            raise UnconfirmedWrite('禅道创建回执无法核验，请勿重复提交。') from error
        if extra_auth_text(reply):
            raise UnconfirmedWrite('禅道创建需要额外确认，结果未确认，请勿重复提交。')
        if reply.get('result') == 'fail':
            raise Rejected(reply.get('message') or '禅道拒绝了新建任务，请核对必填项和权限。')
        ident = zentao_number(reply.get('id'))
        locate = str(reply.get('locate') or reply.get('location') or '')
        located = self.receipt_task_id(locate)
        if located and ident and ident != located:
            raise UnconfirmedWrite('禅道返回的任务编号不一致，创建结果未确认，请勿重复提交。')
        if not ident:
            ident = located
        if locate and not located and not ident:
            raise UnconfirmedWrite('任务已提交，但回执没有有效任务号，请勿重复提交。')
        if reply.get('result') not in (None, 'success') and not ident:
            raise Rejected(reply.get('message') or '禅道拒绝了新建任务，请核对必填项和权限。')
        if not ident:
            raise UnconfirmedWrite('任务已提交，但未返回有效任务编号，请勿重复提交。')
        return ident

    def create_task(self, project, row, execution=''):
        """POST a new task. ``row`` carries name/type/pri/module/story/estimate/estStarted/deadline/assignedTo/desc."""
        path, modules = self.create_form(project, execution)
        parsed = getattr(self, '_create_form', None) or TaskForm('', self.base, path)
        target, kind, project_id = self.confirm_create_form(parsed, path, project, execution)
        if row.get('module') and row['module'] not in modules and row['module'] != '0':
            raise Rejected('所属模块不在该项目的可选范围内，请重新选择。')
        fields = parsed.fields
        assigned = row.get('assignedTo') or self.account
        payload = hidden_payload(fields)
        payload.update({
            'module': row.get('module') or '0', 'type': row.get('type') or 'devel',
            'pri': str(row.get('pri') or 3), 'story': row.get('story') or '0',
            'estimate': work_hours_text(row['estimate']),
            'estStarted': row.get('estStarted') or '', 'deadline': row.get('deadline') or '',
            'name': row['name'], 'desc': row.get('desc') or '', 'status': 'wait', 'multiple': '0',
            'uid': payload.get('uid') or f'{int(time.time() * 1000)}{random.randint(1000, 9999)}',
        })
        if execution:
            payload['execution'] = execution
        if 'project' in fields or kind == 'project' or execution:
            payload['project'] = project_id
        if 'assignedTo[]' in fields or 'assignedTo' not in fields:
            payload['assignedTo[]'] = assigned
        if 'assignedTo' in fields:
            payload['assignedTo'] = assigned
        destination = parsed.action or path
        if not form_action_ok(self.base, path, destination) or not self.create_target_ok(destination, target):
            raise Rejected('建任务表单提交地址无效，未写入禅道。')
        try:
            result = self.request(destination, payload, referer=path, ajax=True)
        except ZenTaoError as error:
            raise UnconfirmedWrite(f'禅道创建请求结果未知，请勿重复提交。{error}') from error
        return self.create_receipt(result)

    def write_form(self, key, kind, task=None):
        """GET candidate forms for this task. POST is never retried on another route."""
        task = task or {}
        paths = [f'/task-{kind}-{key}.html?onlybody=yes']
        if kind == 'assign':
            paths[0] = f'/task-assign-{key}.html?onlybody=yes'
            execution = zentao_number(task.get('execution_id'))
            project = zentao_number(task.get('project_id'))
            for scope in ((execution,) if execution else (project,)):
                if zentao_number(scope):
                    paths.append(f'/task-assignto-{scope}-{key}.html?onlybody=yes')
                    paths.append(f'/task-assignTo-{scope}-{key}.html?onlybody=yes')
        seen = []
        for path in paths:
            if path in seen:
                continue
            seen.append(path)
            try:
                html = self.request(path)
            except ZenTaoError:
                continue
            parser = TaskForm(html, self.base, path)
            if parser.complete and parser.fields:
                return path, parser
        label = '关闭' if kind == 'close' else '指派'
        raise Rejected(f'任务 #{key} 的{label}表单不可用，请打开禅道核对任务状态和本人权限。')

    def change_task(self, key, kind, account, comment, check_revision):
        """Use the signed-in user's live form and POST only to this task's own endpoint."""
        task = self.details(key)
        path, parser = self.write_form(key, kind, task)
        fields = parser.fields
        label = '关闭' if kind == 'close' else '指派'
        target = 'assignedTo[]' if 'assignedTo[]' in fields else 'assignedTo'
        field = 'status' if kind == 'close' else target
        task_field = fields.get('taskID', {}).get('value') or fields.get('id', {}).get('value') or key
        if (field not in fields or 'comment' not in fields or str(task_field) != key):
            raise Rejected(f'任务 #{key} 的{label}表单不可用，请打开禅道核对任务状态和本人权限。')
        self.confirm_write_scope(key, kind, path, fields, task)
        if extra_auth_text(fields) or any('confirm' in str(attr).lower() for attr in fields.values()):
            raise Rejected(f'任务 #{key} 的{label}表单需要额外确认，未写入禅道。')
        if 'required' in fields['comment'] and not comment:
            raise ValueError('禅道要求填写备注。')
        payload = hidden_payload(fields)
        payload.update({field: 'closed' if kind == 'close' else account, 'comment': comment})
        if kind == 'assign':
            if 'assignedTo' in fields:
                payload['assignedTo'] = account
            if 'assignedTo[]' in fields:
                payload['assignedTo[]'] = account
            if 'left' in fields and 'left' not in payload:
                payload['left'] = form_value(fields, 'left', '')
            if 'status' in fields and 'status' not in payload:
                payload['status'] = form_value(fields, 'status', '')
        destination = parser.action or path
        if not form_action_ok(self.base, path, destination):
            raise Rejected(f'任务 #{key} 的{label}表单提交地址无效。')
        check_revision()
        try:
            raw = self.request(destination, payload, referer=path, ajax=True)
        except ZenTaoError as error:
            raise UnconfirmedWrite(f'禅道{label}请求结果未知，请勿重复提交。{error}') from error
        if extra_auth_text(raw) or re.search(r'confirm\s*\(', raw):
            raise UnconfirmedWrite(f'禅道{label}需要额外确认，结果未确认，请勿重复提交。')
        if str(raw).lstrip().startswith('{'):
            result = self.json(raw)
            if result.get('result') != 'success':
                raise Rejected(result.get('message') or f'禅道拒绝了{label}任务 #{key}，请核对任务状态和本人权限。')
        # HTML/JS receipts are ignored; the caller confirms by reading the task back.

    def confirm_write_scope(self, key, kind, path, fields, task):
        """Live assign/close forms must stay on this task's project and execution."""
        label = '关闭' if kind == 'close' else '指派'
        execution = zentao_number(task.get('execution_id'))
        project = zentao_number(task.get('project_id'))
        scoped = re.search(rf'task-assign(?:to|To)-([1-9]\d{{0,9}})-{re.escape(key)}', path)
        if scoped:
            expected = execution or project
            if not expected or scoped[1] != expected:
                raise Rejected(f'任务 #{key} 的{label}表单执行范围不一致，未写入禅道。')
        for name in ('execution', 'executionID', 'execution_id'):
            value = zentao_number(form_value(fields, name))
            if value and (not execution or value != execution):
                raise Rejected(f'任务 #{key} 的{label}表单执行号不一致，未写入禅道。')
        for name in ('project', 'projectID', 'project_id'):
            value = zentao_number(form_value(fields, name))
            if value and project and value != project:
                raise Rejected(f'任务 #{key} 的{label}表单项目号不一致，未写入禅道。')

    def task_scope_ok(self, task, project, execution=''):
        if any(zentao_number(task[k]) != project for k in ('projectID', 'project', 'project_id')
               if task.get(k) not in (None, '')):
            return False
        if execution and any(zentao_number(task[k]) != execution for k in ('execution', 'executionID', 'execution_id')
                             if task.get(k) not in (None, '')):
            return False
        return True

    def project_tasks(self, project, execution=None):
        """Keep readable rows, but only confirm a consistent, fully enumerated project."""
        project = zentao_number(project)
        execution = zentao_number(execution) if execution else ''
        if not project:
            raise ValueError('项目编号只能是正整数。')
        kind, ident = ('execution', execution) if execution else ('project', project)
        rows, seen, seen_pages = {}, set(), set()
        expected = None
        valid = True
        for page in range(1, 101):
            try:
                data = self.read_page(kind, ident, page)
            except ZenTaoError:
                if page == 1:
                    raise
                break
            info = data.get('project') or data.get('execution') or {}
            if not isinstance(info, dict):
                if page == 1:
                    raise ZenTaoError('禅道返回的项目编号与所选项目不一致。')
                break
            if execution:
                execution_info = data.get('execution') if isinstance(data.get('execution'), dict) else {}
                exec_ids = [execution_info.get('id'), data.get('executionID')]
                if any(zentao_number(value) != execution for value in exec_ids if value not in (None, '')):
                    if page == 1:
                        raise ZenTaoError('禅道返回的执行编号与所选执行不一致。')
                    break
                project_ids = [data.get('projectID'), (data.get('project') or {}).get('id')
                               if isinstance(data.get('project'), dict) else None,
                               execution_info.get('project')]
                if any(zentao_number(value) != project for value in project_ids if value not in (None, '')):
                    if page == 1:
                        raise ZenTaoError('禅道返回的项目编号与所选项目不一致。')
                    break
            elif any(zentao_number(value) != project for value in (info.get('id'), data.get('projectID'))
                     if value not in (None, '')):
                if page == 1:
                    raise ZenTaoError('禅道返回的项目编号与所选项目不一致。')
                break
            tasks = data.get('tasks')
            pager = data.get('pager', data)
            if not isinstance(tasks, (dict, list)) or not isinstance(pager, dict):
                break
            if str(pager.get('pageID', page)) != str(page):
                break
            page_keys = []
            for task in tasks.values() if isinstance(tasks, dict) else tasks:
                key = zentao_number(task.get('id')) if isinstance(task, dict) else ''
                page_keys.append(key)
                if not key or key in seen:
                    valid = False
                    continue
                seen.add(key)
                if task.get('deleted') in (1, '1'):
                    continue
                if not self.task_scope_ok(task, project, execution):
                    valid = False
                    continue
                row = self.task_fields(task, data.get('users'), dict(info, id=project))
                row.update(project_start=info.get('begin') or info.get('start'), project_end=info.get('end'))
                rows[key] = row
            marker = tuple(page_keys)
            if marker in seen_pages:
                break
            seen_pages.add(marker)
            if not ('pageTotal' in pager or 'recTotal' in pager) or any(
                    not re.fullmatch('[0-9]{1,10}', str(pager[k]))
                    for k in ('recPerPage', 'pageTotal', 'recTotal') if k in pager):
                break
            size = int(pager['recPerPage']) if 'recPerPage' in pager else (len(tasks) or 20)
            if not size or len(tasks) > size or (page > 1 and not tasks):
                break
            total = int(pager['recTotal']) if 'recTotal' in pager else None
            pages = int(pager['pageTotal']) if 'pageTotal' in pager else (total + size - 1) // size
            if ((pages == 0 and (tasks or total))
                    or (expected is not None and expected != (size, total, pages))):
                break
            expected = (size, total, pages)
            if total is not None:
                if max(1, pages) != max(1, (total + size - 1) // size):
                    break
                if len(tasks) != min(size, total - (page - 1) * size):
                    break
            if page >= pages:
                complete = valid and (total is None or len(seen) == total)
                # A single configured execution is not proof that the whole project was listed.
                return list(rows.values()), complete and not execution
            if not tasks or ('recPerPage' in pager and len(tasks) != size):
                break
        return list(rows.values()), False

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
