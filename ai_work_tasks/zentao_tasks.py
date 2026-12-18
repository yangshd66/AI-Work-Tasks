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


from .runtime import TZ, configuration, local_path, service_hosts, service_url


class ZenTaoError(RuntimeError):
    pass


class Rejected(ZenTaoError):
    """The worklog endpoint explicitly rejected the form."""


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
            from .workspace_connections import stored_secret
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
        if response.get('status') != 'success' or not isinstance(data, (str, dict)):
            raise ZenTaoError('禅道未返回任务数据。')
        result = self.json(data) if isinstance(data, str) else data
        if 'locate' in result:
            raise ZenTaoError('禅道要求重新登录或没有权限查看该任务。')
        return result

    def task_fields(self, task, users, project):
        key = str(task['id'])
        field = {
            'name': 'name', 'assignee': 'assignedToRealName', 'creator': 'openedBy',
            'assignee_account': 'assignedTo', 'status': 'status', 'priority': 'pri',
            'start': 'estStarted', 'deadline': 'deadline', 'estimate': 'estimate',
            'consumed': 'consumed', 'remaining': 'left', 'story': 'storyTitle',
            'finished_at': 'finishedDate', 'finished_by': 'finishedBy',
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
            project_id=str(project.get('id') or ''),
            description=plain_text(task.get('desc') or task.get('storySpec'))[:1500],
        )
        return result

    def details(self, key):
        data = self.view(f'/task-view-{key}.json')
        task = data.get('task') or {}
        if str(task.get('id')) != key or str(task.get('deleted')) == '1':
            raise ZenTaoError(f'找不到任务 #{key}。')
        result = self.task_fields(task, data.get('users') or {}, data.get('project') or {})
        story = data.get('story')
        if isinstance(story, dict) and not result['story']:
            result['story'] = plain_text(story.get('title'))
        result.update(requirement_fields(self.base, task, story if isinstance(story, dict) else {}))
        return result

    def assigned(self):
        """Read all pages of My tasks. Check ownership even if the server ignores the filter."""
        found = {}
        for page in range(1, 101):
            data = self.view(f'/my-task-assignedTo-id_desc-0-100-{page}.json')
            rows = data.get('tasks')
            pager = data.get('pager') or data
            if not isinstance(rows, (dict, list)) or not isinstance(pager, dict):
                raise ZenTaoError('禅道中「指派给我」的任务格式已变化。')
            if str(pager.get('pageID', page)) != str(page):
                raise ZenTaoError('禅道任务分页异常，请重试。')
            for task in rows.values() if isinstance(rows, dict) else rows:
                if not isinstance(task, dict) or not re.fullmatch(r'[1-9]\d{0,9}', str(task.get('id'))):
                    raise ZenTaoError('禅道返回了无效的任务。')
                if task.get('assignedTo') != self.account or str(task.get('deleted')) == '1':
                    continue
                project = {'id': task.get('projectID') or task.get('project'), 'name': task.get('projectName')}
                row = self.task_fields(task, data.get('users') or {}, project)
                row['assigned_date'] = str(task.get('assignedDate') or task.get('openedDate') or '')[:10]
                found[row['id']] = row
            try:
                if 'pageTotal' in pager:
                    pages = int(pager['pageTotal'])
                else:
                    size = int(pager.get('recPerPage', 100))
                    pages = (int(pager.get('recTotal', len(rows))) + size - 1) // size
            except (TypeError, ValueError, ZeroDivisionError) as error:
                raise ZenTaoError('无法读取禅道任务分页信息。') from error
            if page >= pages:
                return list(found.values())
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

    # ---- competence score -------------------------------------------------------
    # Same request the team dashboard sends. Period ids follow the site's own
    # convention: 2026-Q01 / 2026-M03 / 2026-H01 / 2026-A01, dates as YYYYMMDD.
    SCORE_FIELDS = ('TaskCompletionPerUnitTime', 'TaskCompletionGrowthRate', 'TaskOnTimeCompletionRate',
                    'TaskReworkRate', 'CodingDefectRate', 'BugNonOneTimeResolutionRate', 'AIAssistedTaskRate')

    def scores(self, role='Development', period='quarter'):
        """Read-only competence score for the current account from the team dashboard endpoint.

        ZenTao publishes a period only after it closes, so an empty period falls
        back to the most recent one that has data (Q4 → Q3 → Q2 → Q1 → last year).
        """
        today = datetime.now(TZ).date()
        candidates = []
        if period == 'month':
            year, month = today.year, today.month
            for _ in range(13):
                last = date(year, month, monthrange(year, month)[1])
                candidates.append(('Month', date(year, month, 1), min(last, today)))
                year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        elif period == 'quarter':
            first = (today.month - 1) // 3 * 3 + 1
            year, month = today.year, first
            for _ in range(6):
                end_month = month + 2
                last = date(year, end_month, monthrange(year, end_month)[1])
                candidates.append(('Quarter', date(year, month, 1), min(last, today)))
                year, month = (year - 1, 10) if month == 1 else (year, month - 3)
        elif period == 'year':
            candidates = [('Annual', date(today.year - i, 1, 1), today if i == 0 else date(today.year - i, 12, 31))
                          for i in range(3)]
        else:
            raise ZenTaoError('统计周期无效。')
        for period_type, start, end in candidates:
            result = self._score_period(role, period_type, start, end)
            if result:
                return result
        raise ZenTaoError('禅道尚未生成近期周期的能力评分，请稍后再试。')

    def _score_period(self, role, period_type, start, end):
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
        me = next((u for u in users if u.get('userName') == self.account), None)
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
        # Others who share a project with me, for the project-level comparison.
        mine = {str(p.get('projectId')) for p in me.get('projects') or []}
        peers = [{'name': u.get('realName'), 'score': u.get('score')} for u in users
                 if u is not me and mine & {str(p.get('projectId')) for p in u.get('projects') or []}]
        peers.sort(key=lambda p: -(p['score'] or 0))
        rank = ranked.index(me) + 1
        # Rank among peers strictly by score, so ties resolve the same way as the global list.
        peer_rank = (sum(1 for p in peers if (p['score'] or 0) > (me.get('score') or 0)) + 1) if peers else None
        return {
            'period': {'type': period_type, 'id': pid, 'start': start.isoformat(), 'end': end.isoformat()},
            'score': me.get('score'), 'rank': rank, 'total': len(users),
            'metrics': metrics, 'peers': peers[:20],
            'peer_rank': peer_rank,
            'peer_total': len(peers), 'role': role, 'account': self.account,
            'name': str(me.get('realName') or ''),
            'projects': [str(p.get('projectName') or '') for p in me.get('projects') or []],
            'total_process': plain_text(me.get('totalScoreProcess'))[:1500],
        }
