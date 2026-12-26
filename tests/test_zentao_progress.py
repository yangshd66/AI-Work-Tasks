"""ZenTao close / assign writes, story-number safety, and the ZenTao-backed progress view.

Every request terminates on a loopback mock: a private ZenTao and a private GitLab. No real
service, personal configuration or model is touched. Temporary directories hold all data.
"""
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs
from urllib.request import Request, urlopen

from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.admin_session import AccessDenied
from ai_work_tasks.runtime import now
from ai_work_tasks.work_progress import progress as run_progress
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs
from ai_work_tasks.zentao_tasks import ZenTaoError

from company_fixture import GitLab, assert_auth_reads, authorized_workspace, install
from test_workspace import serving
from bind_fixture import bind_company, bind_open

TODAY = now().date().isoformat()


class MockZenTao(BaseHTTPRequestHandler):
    """Loopback ZenTao: login, one task, its close / assign forms and a project-task listing."""

    def log_message(self, *args):
        pass

    def reply(self, value, mime='application/json'):
        body = (value if isinstance(value, str) else json.dumps(value)).encode()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def task(self):
        site = self.server
        day = date.fromisoformat(TODAY)
        task = dict(id=18, name='登录页改造', assignedTo=site.assigned or 'alice', assignedToRealName='', openedBy=site.creator,
                    status=site.status, pri=2, estStarted=TODAY, deadline=(day + timedelta(days=6)).isoformat(),
                    estimate='8', consumed='3', left='5', storyTitle='统一登录', story=501,
                    type='devel', lastEditedDate=TODAY + ' 10:00:00', finishedDate='',
                    finishedBy='', finishedByAI='0', reviewLink=site.mr_link, reviewId='',
                    projectID=site.project_id, desc='<p>改造登录页</p>')
        return dict(task, **site.task_fields)

    def do_POST(self):
        site = self.server
        body = self.rfile.read(int(self.headers['Content-Length'])).decode()
        fields = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
        site.posts.append((self.path, fields))
        if self.path == '/user-login.html':
            return self.reply({'result': 'success'})
        if self.path == '/task-create-42-0-0.html':
            site.created.append(fields)
            ident = 62719 + len(site.created)
            return self.reply({'result': 'success', 'id': ident, 'locate': f'/task-view-{ident}.html'})
        if self.path.startswith('/task-close-'):
            if site.refuse_close:
                return self.reply({'result': 'fail', 'message': '没有权限关闭该任务'})
            if site.apply_close:
                site.status = 'closed'
            return self.reply({'result': 'success', 'locate': '/task-view-18.html'})
        if self.path.startswith('/task-assign-'):
            if site.refuse_assign:
                return self.reply({'result': 'fail', 'message': '没有权限指派该任务'})
            if not site.apply_assign:
                # Accepted but silently ignored: the read-back below will not show the change.
                return self.reply({'result': 'success'})
            site.assigned = fields.get('assignedTo[]') or fields.get('assignedTo')
            return self.reply({'result': 'success'})
        return self.reply({'result': 'fail'})

    def do_GET(self):
        site = self.server
        site.gets.append(self.path)
        if self.path == '/user-login.html':
            return self.reply('<input name="verifyRand" value="abc">', 'text/html')
        if self.path.startswith('/my-task-assignedTo-'):
            return self.reply({'status': 'success', 'data': json.dumps(dict(
                tasks=[self.task()], pager={'pageID': 1, 'pageTotal': 1, 'recTotal': 1, 'recPerPage': 100},
                users={'alice': '爱丽丝', 'bob': '鲍勃'}))})
        if self.path == '/task-recordEstimate-18.json':
            return self.reply({'status': 'success', 'data': json.dumps(dict(
                objectType='task', objectID=18, efforts=[]))})
        if self.path in site.forms:
            return self.reply(site.forms[self.path], 'text/html')
        for ident, created in enumerate(site.created, start=62720):
            if self.path == f'/task-view-{ident}.json':
                task = dict(self.task(), id=ident, name=created['name'], type=created['type'],
                            assignedTo=created['assignedTo[]'], story=created['story'], status='wait')
                task.update(site.created_fields)
                return self.reply(dict(status='success', data=dict(task=task, project=dict(id=42))))
            if self.path == f'/task-recordEstimate-{ident}.json':
                return self.reply(dict(status='success', data=dict(objectType='task', objectID=ident, efforts=[])))
        if self.path == '/task-create-42-0-0.html':
            return self.reply("<form id='dataform' method='post'><input name='name'>"
                              "<select name='module'><option value='0'>/</option></select></form>", 'text/html')
        if self.path == '/task-close-18.html?onlybody=yes':
            if site.before_form:
                site.before_form()
            if site.status == 'closed' or site.hide_close_form:
                return self.reply('<p>任务已关闭</p>', 'text/html')
            return self.reply("<form id='dataform'><input name='status'><textarea name='comment'></textarea></form>",
                              'text/html')
        if self.path == '/task-assign-18.html?onlybody=yes':
            if site.hide_assign_form:
                return self.reply('<p>没有权限</p>', 'text/html')
            required = 'required' if site.require_comment else ''
            return self.reply("<form id='dataform'><select name='assignedTo[]'></select>"
                              f"<textarea name='comment' {required}></textarea></form>", 'text/html')
        if self.path == '/task-view-18.json':
            task = self.task()
            if any(p.startswith(('/task-close-', '/task-assign-')) for p, _ in site.posts):
                if site.before_readback:
                    site.before_readback()
                if site.readback is None:
                    return self.reply({'status': 'fail'})
                task.update(site.readback)
            return self.reply({'status': 'success', 'data': json.dumps(dict(
                task=task, users={'alice': '爱丽丝', 'bob': '鲍勃'}, project=dict(id=site.project_id, name='统一平台'),
                story=dict(title='统一登录', spec='<p>正文</p>', verify='<p>通过</p>')))})
        if self.path.startswith('/project-task-'):
            number, page = self.path.split('-')[2], int(self.path.rsplit('-', 1)[1].split('.')[0])
            if (number, page) in site.pages:
                data = site.pages[number, page]
                if data is None:
                    return self.reply(dict(status='fail', data='no privilege'))
                return self.reply(dict(status='success', data=data))
            # Default listing includes two stories and a deleted row.
            rows = [dict(self.task(), id=101, story=501, type='story', assignedTo='p1', openedBy='p1',
                         status='done', deadline='2026-12-10', lastEditedDate='2026-12-09 09:00:00'),
                    dict(self.task(), id=102, story=501, type='design', assignedTo='u1', openedBy='p1',
                         status='doing', deadline=(date.fromisoformat(TODAY) - timedelta(days=1)).isoformat(),
                         lastEditedDate=(date.fromisoformat(TODAY) - timedelta(days=30)).isoformat()),
                    dict(self.task(), id=103, story=501, type='devel', assignedTo='alice', openedBy='p1',
                         status='doing', deadline='2026-12-30', lastEditedDate='2026-12-24 09:00:00'),
                    dict(self.task(), id=104, story=502, type='devel', assignedTo='bob', openedBy='p1',
                         status='wait', deadline='', lastEditedDate='2026-12-20 09:00:00'),
                    dict(self.task(), id=105, story=502, type='devel', assignedTo='bob', openedBy='p1',
                         status='doing', deleted=1)]
            if site.deny_project:
                return self.reply({'status': 'fail', 'data': 'no privilege'})
            return self.reply({'status': 'success', 'data': json.dumps(dict(
                tasks=rows, pager={'pageID': 1, 'pageTotal': 1, 'recTotal': len(rows), 'recPerPage': 100},
                users={'p1': '产品甲', 'u1': '设计乙', 'alice': '爱丽丝', 'bob': '鲍勃'},
                project=dict(id=site.project_id, name='统一平台')))})
        return self.reply({'status': 'fail'})


class MockGitLab(GitLab):
    """Use the same mock for GitLab login, company config and read-only MR requests."""

    def do_GET(self):
        if '/merge_requests/' not in self.path:
            return super().do_GET()
        site = self.server
        site.requests.append((self.path, self.headers.get('PRIVATE-TOKEN')))
        if site.offline:
            return self.send_error(503)
        result = dict(iid=7, state=site.mr_state, web_url=site.url + '/team/web/-/merge_requests/7')
        payload = json.dumps(result).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def listing(project, rows, page=1, total=None, size=100):
    total = len(rows) if total is None else total
    return dict(project=dict(id=project, name='项目' + project, begin='2026-01-01', end='2026-12-31'),
                tasks=rows, pager=dict(pageID=page, pageTotal=(total + size - 1) // size,
                                       recTotal=total, recPerPage=size))


def start_zentao(test):
    stack = ExitStack()
    test.addCleanup(stack.close)
    site = stack.enter_context(serving(ThreadingHTTPServer(('127.0.0.1', 0), MockZenTao)))
    site.posts, site.gets, site.created = [], [], []
    site.status, site.assigned, site.creator = 'doing', '', 'alice'
    site.refuse_close = site.refuse_assign = False
    site.apply_assign = site.require_comment = True
    site.hide_close_form = site.hide_assign_form = False
    site.mr_link = ''
    site.project_id = '42'
    site.deny_project = False
    site.apply_close = True
    site.before_form = site.before_readback = None
    site.forms, site.pages, site.task_fields, site.readback, site.created_fields = {}, {}, {}, {}, {}
    return site


class ZentaoWriteTests(unittest.TestCase):
    """Employee path: closing and reassigning the user's own imported ZenTao task."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        env = patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1',
                         WORK_TASK_GITLAB_TOKEN='')
        env.start()
        self.addCleanup(env.stop)
        server = self.site = start_zentao(self)
        self.address = f'http://127.0.0.1:{server.server_port}'
        bind_open(self, self.root, zentao_url=self.address)
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.role = 'dev'
        self.ws.action('role', {'role': self.role})

    def call(self, action, **params):
        return self.ws.action(action, dict(role=self.role, **params))

    def connect(self):
        self.call('connections-save', zentao_url=self.address + '/my', zentao_account='alice')

    def imported(self):
        self.connect()
        self.call('sync')
        return self.call('detail', key='zt-18')['task']

    def test_summary_carries_zentao_fields_separate_from_local_story(self):
        task = self.imported()
        self.assertEqual((task['zentao_story_id'], task['task_type'], task['task_type_raw']),
                         ('501', '开发', 'devel'))
        self.assertEqual(task['owner'], '爱丽丝')
        self.assertEqual(task['zentao_updated'], TODAY + ' 10:00:00')
        # The local story_id is a profile-level serial and must never equal the ZenTao number.
        self.assertEqual(task['story_id'], '')
        row = next(t for t in self.ws.state(summary=True)['tasks'] if t['key'] == 'zt-18')
        self.assertEqual((row['zentao_story_id'], row['owner'], row['task_type']), ('501', '爱丽丝', '开发'))

    def test_close_requires_confirmation_revision_and_writes_then_reads_back(self):
        task = self.imported()
        with self.assertRaisesRegex(ValueError, '确认'):
            self.call('zentao-close', key='zt-18', revision=task['revision'])
        with self.assertRaisesRegex(ValueError, '已导入'):
            self.call('zentao-close', key='local-abc', revision='x', confirmed=True)
        with self.assertRaises(FileExistsError):
            self.call('zentao-close', key='zt-18', revision='stale', confirmed=True)
        result = self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True,
                           comment='已上线，关闭任务')
        self.assertTrue(result['confirmed'])
        self.assertEqual(result['task']['status'], 'closed')
        self.assertEqual(self.site.posts[-1][1]['comment'], '已上线，关闭任务')
        self.assertEqual(self.site.posts[-1][1]['status'], 'closed')
        updated = self.call('detail', key='zt-18')['task']
        self.assertEqual((updated['status'], updated['revision']), ('closed', result['task']['revision']))
        with self.assertRaises(FileExistsError):
            self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True)
        task = updated
        # A second close on the already-closed task is rejected, not reported as success.
        with self.assertRaisesRegex(ZenTaoError, '已关闭'):
            self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True)

    def test_close_is_rejected_by_upstream_and_never_reported_done(self):
        task = self.imported()
        self.site.refuse_close = True
        with self.assertRaisesRegex(ZenTaoError, '没有权限关闭'):
            self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True)
        # The local task copy is untouched: the write never fell through to the local draft.
        self.assertEqual(self.call('detail', key='zt-18')['task']['status'], 'doing')

    def test_close_without_readable_form_is_rejected(self):
        task = self.imported()
        self.site.hide_close_form = True
        with self.assertRaisesRegex(ZenTaoError, '表单不可用'):
            self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True)

    def test_assign_requires_account_comment_and_reads_back_new_owner(self):
        task = self.imported()
        with self.assertRaisesRegex(ValueError, '账号'):
            self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                      assignedTo='', comment='转交')
        with self.assertRaisesRegex(ValueError, '备注'):
            self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                      assignedTo='bob')
        with self.assertRaisesRegex(ZenTaoError, '已指派给'):
            self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                      assignedTo='alice', comment='自己')
        result = self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                           assignedTo='bob', comment='转交给鲍勃继续')
        self.assertTrue(result['confirmed'])
        self.assertEqual(result['task']['assignee_account'], 'bob')
        self.assertEqual(self.site.posts[-1][1]['assignedTo[]'], 'bob')

    def test_assign_accepted_but_not_applied_is_unconfirmed(self):
        task = self.imported()
        self.site.apply_assign = False
        result = self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                           assignedTo='bob', comment='转交')
        self.assertFalse(result['confirmed'])
        self.assertIn('未确认', result['warning'])
        self.assertEqual(result['task']['assignee_account'], 'alice')

    def test_assign_and_close_are_denied_for_someone_elses_task(self):
        self.connect()
        self.site.assigned = self.site.creator = 'bob'
        self.call('sync', links='18')
        task = self.call('detail', key='zt-18')['task']
        with self.assertRaisesRegex(ValueError, '已有禅道记录'):
            self.call('connections-save', zentao_url=self.address, zentao_account='bob')
        self.site.hide_close_form = self.site.hide_assign_form = True
        for action in ('zentao-close', 'zentao-assign'):
            with self.subTest(action=action), self.assertRaisesRegex(ZenTaoError, '表单不可用'):
                self.call(action, key='zt-18', revision=task['revision'], confirmed=True,
                          assignedTo='alice', comment='转交')
        self.assertFalse(any(path.startswith('/task-') for path, _ in self.site.posts))

    def test_create_requires_explicit_boolean_confirmation_before_login(self):
        self.connect()
        self.site.gets, self.site.posts, self.site.created = [], [], []
        for body in ({}, {'confirmed': False}, {'confirmed': 1}, {'confirmed': 'true'}, {'confirmed': None}):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, '确认'):
                self.call('zentao-create', project='42', name='未确认任务', **body)
        self.assertEqual((self.site.gets, self.site.posts, self.site.created), ([], [], []))
        self.assertFalse(self.ws.store.path.exists())

    def test_create_passes_only_the_zentao_story_number(self):
        self.connect()
        with self.assertRaisesRegex(ValueError, '数字'):
            self.call('zentao-create', confirmed=True, project='42', name='新任务', zentao_story_id='local-abc123')
        with self.assertRaisesRegex(ValueError, '数字'):
            self.call('zentao-create', confirmed=True, project='42', name='新任务', story='501x')
        result = self.call('zentao-create', confirmed=True, project='42', name='新任务', zentao_story_id='501',
                           type='test', module=0, pri=2, assignedTo='bob', estimate='1.5',
                           estStarted='2026-12-01', deadline='2026-12-02', desc='描述')
        self.assertTrue(result['confirmed'])
        self.assertEqual(result['keys'], ['zt-62720'])
        imported = self.call('detail', key='zt-62720')['task']
        self.assertEqual((imported['zentao_story_id'], imported['story_id'], imported['task_type_raw']),
                         ('501', '', 'test'))
        fields = self.site.created[0]
        for key, value in {'project': '42', 'type': 'test', 'module': '0', 'pri': '2', 'assignedTo[]': 'bob',
                           'estimate': '1.5', 'estStarted': '2026-12-01', 'deadline': '2026-12-02',
                           'desc': '描述', 'name': '新任务', 'status': 'wait'}.items():
            self.assertEqual(fields[key], value)
        self.call('zentao-create', confirmed=True, project='42', name='旧写法', story='77')
        # Even a numeric local story serial must never become a ZenTao association.
        self.call('zentao-create', confirmed=True, project='42', name='仅本机需求', story_id='123')
        sent = [p[1]['story'] for p in self.site.posts if p[0] == '/task-create-42-0-0.html']
        self.assertEqual(sent, ['501', '77', '0'])
        self.assertEqual(self.call('detail', key='zt-62722')['task']['zentao_story_id'], '')

    def test_others_task_is_writable_when_live_forms_allow_it_and_drafts_survive(self):
        self.connect()
        self.site.assigned = self.site.creator = 'bob'
        self.site.require_comment = False
        self.call('sync', links='18')
        data = self.ws.store.read()
        bucket = next(iter(data.values()))
        bucket['tasks']['18']['workspace'] = dict(requirement='本人草稿', stage='ui')
        bucket['days'][TODAY] = dict(rows=[dict(task_id='18', work='草稿', hours=2)], note='备注')
        bucket['logs']['87'] = dict(task_id='18', hours=1)
        self.ws.store.write(data)
        task = self.call('detail', key='zt-18')['task']
        result = self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                           assignedTo='alice')
        self.assertTrue(result['confirmed'])
        self.assertNotEqual(result['task']['revision'], task['revision'])
        row = self.ws.state(summary=True)['tasks'][0]
        self.assertEqual((row['assignee_account'], row['owner']), ('alice', '爱丽丝'))
        with self.assertRaisesRegex(ZenTaoError, '已指派给'):
            self.call('zentao-assign', key='zt-18', revision=result['task']['revision'], confirmed=True,
                      assignedTo='alice')
        with self.assertRaises(FileExistsError):
            self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True, assignedTo='bob')
        self.assertEqual(len([p for p, _ in self.site.posts if p.startswith('/task-assign-')]), 1)
        # Reimport a task with neither our name nor account as owner or creator.
        self.site.assigned = 'bob'
        self.call('sync', links='18')
        refreshed = self.call('detail', key='zt-18')['task']
        before = self.ws.store.read()[task['week']]
        closed = self.call('zentao-close', key='zt-18', revision=refreshed['revision'], confirmed=True)
        self.assertEqual(closed['task']['status'], 'closed')
        after = self.ws.store.read()[task['week']]
        self.assertEqual(after['tasks']['18']['workspace'], bucket['tasks']['18']['workspace'])
        self.assertEqual(after['days'], bucket['days'])
        self.assertEqual(after['logs'], before['logs'])

    def test_assign_requires_original_task_explicit_confirmation_and_live_revision(self):
        task = self.imported()
        params = dict(key='zt-18', revision=task['revision'], confirmed=True, assignedTo='bob', comment='转交')
        for changes, error in [({'confirmed': 'true'}, ValueError), ({'confirmed': 1}, ValueError),
                               ({'key': 'zt-99'}, ValueError), ({'id': '19'}, ValueError),
                               ({'revision': ''}, FileExistsError),
                               ({'revision': 'stale'}, FileExistsError)]:
            with self.subTest(changes=changes), self.assertRaises(error):
                self.call('zentao-assign', **dict(params, **changes))
        for changed in (dict(story=777), dict(assignedTo='other'), dict(name='任务已改'),
                        dict(lastEditedDate=TODAY + ' 20:00:00')):
            self.site.task_fields = changed
            with self.subTest(changed=changed), self.assertRaises(FileExistsError):
                self.call('zentao-assign', **params)
        self.site.task_fields = dict(id=19)
        with self.assertRaises(ZenTaoError):
            self.call('zentao-assign', **params)
        self.assertFalse(any(path.startswith('/task-') for path, _ in self.site.posts))

    def test_forms_must_belong_to_the_original_task_and_allow_the_action(self):
        task = self.imported()
        path = '/task-assign-18.html?onlybody=yes'
        for form in ("<form id='dataform'></form><input name='assignedTo[]'><input name='comment'>",
                     "<form id='dataform'><input name='assignedTo' disabled><input name='comment'></form>",
                     "<form id='dataform'><fieldset disabled><input name='assignedTo'></fieldset>"
                     "<input name='comment'></form>",
                     "<form id='dataform' action='/task-assign-19.html'><input name='assignedTo'>"
                     "<input name='comment'></form>",
                     "<form id='dataform' action='https://other.example.test/task-assign-18.html'>"
                     "<input name='assignedTo'><input name='comment'></form>"):
            self.site.forms[path] = form
            with self.subTest(form=form), self.assertRaisesRegex(ZenTaoError, '表单不可用'):
                self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                          assignedTo='bob', comment='转交')
        self.assertFalse(any(path.startswith('/task-') for path, _ in self.site.posts))
        self.site.forms.clear()
        self.site.refuse_assign = True
        with self.assertRaisesRegex(ZenTaoError, '没有权限指派'):
            self.call('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                      assignedTo='bob', comment='转交')
        self.assertEqual(self.call('detail', key='zt-18')['task']['revision'], task['revision'])

    def test_local_edits_during_form_loading_or_readback_are_preserved(self):
        task = self.imported()

        def edit(text):
            with self.ws.store.lock():
                data = self.ws.store.read()
                data[task['week']]['tasks']['18']['workspace'] = dict(requirement=text)
                self.ws.store.write(data)

        self.site.before_form = lambda: edit('表单打开期间保存的草稿')
        with self.assertRaises(FileExistsError):
            self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True)
        self.assertFalse(any(path.startswith('/task-close-') for path, _ in self.site.posts))
        self.site.before_form = None
        task = self.call('detail', key='zt-18')['task']
        self.assertEqual(task['requirement'], '表单打开期间保存的草稿')
        self.site.before_readback = lambda: edit('回读期间保存的草稿')
        result = self.call('zentao-close', key='zt-18', revision=task['revision'], confirmed=True)
        self.assertTrue(result['confirmed'])
        self.assertEqual((result['task']['status'], result['task']['requirement']), ('closed', '回读期间保存的草稿'))
        self.assertEqual(self.call('detail', key='zt-18')['task']['revision'], result['task']['revision'])

    def test_close_and_assign_readback_failure_or_mismatch_preserve_local_state(self):
        task = self.imported()
        original = self.ws.store.path.read_bytes()
        for action in ('zentao-assign', 'zentao-close'):
            for readback in (None, dict(id=19), dict(story=999), dict(status='doing', assignedTo='alice')):
                self.site.posts.clear()
                self.site.assigned, self.site.status = 'alice', 'doing'
                self.site.readback = readback
                with self.subTest(action=action, readback=readback):
                    result = self.call(action, key='zt-18', revision=task['revision'], confirmed=True,
                                       assignedTo='bob', comment='转交')
                    self.assertFalse(result['confirmed'])
                    self.assertIn('未确认', result['warning'])
                    self.assertEqual(self.ws.store.path.read_bytes(), original)
                    self.assertEqual(len([p for p, _ in self.site.posts if p.startswith('/task-')]), 1)

    def test_story_number_never_comes_from_titles(self):
        self.connect()
        for story, alternate, expected in (('需求标题 2026', None, ''), (0, None, ''), ('0', None, ''),
                                            ('产品 2.0', '701', '701'), (None, '99999999999', '')):
            self.site.task_fields = dict(story=story, storyID=alternate, storyTitle='需求 #19')
            self.call('sync', links='18')
            row = self.call('detail', key='zt-18')['task']
            self.assertEqual(row['zentao_story_id'], expected)
            self.assertEqual(row['story_id'], '')

    def test_create_validates_before_post_and_does_not_claim_unverified_import(self):
        self.connect()
        for change in (dict(project='0'), dict(day='invalid'), dict(pri=8), dict(type='unknown'),
                       dict(estimate=-1), dict(module=19), dict(assignedTo='invalid account'),
                       dict(deadline='2026-12-01', estStarted='2026-12-02')):
            with self.subTest(change=change), self.assertRaises((ValueError, ZenTaoError)):
                self.call('zentao-create', confirmed=True, **dict(dict(project='42', name='创建任务'), **change))
        self.assertFalse(self.site.created)
        self.site.created_fields = dict(story=502)
        result = self.call('zentao-create', confirmed=True, project='42', name='创建任务', zentao_story_id='501')
        self.assertFalse(result['confirmed'])
        self.assertIn('未确认', result['warning'])
        self.assertEqual(result['keys'], [])

    def test_http_task_revision_confirmation_and_summary_refresh(self):
        task = self.imported()
        with serving(TaskServer(0, self.root)) as server:
            url = server.address + '/api/workspace'

            def post(name, **kwargs):
                request = Request(url + '/' + name, data=json.dumps(dict(role='dev', **kwargs)).encode(),
                                  headers={'X-Notebook-Token': server.token})
                with urlopen(request, timeout=3) as response:
                    return json.load(response)

            for action, params, code in [('project-progress', {}, 403),
                                         ('zentao-assign', dict(key='zt-18', revision=task['revision']), 400),
                                         ('zentao-close', dict(key='zt-18', confirmed=True, revision='old'), 409)]:
                with self.assertRaises(HTTPError) as error:
                    post(action, **params)
                self.assertEqual(error.exception.code, code)
            result = post('zentao-assign', key='zt-18', revision=task['revision'], confirmed=True,
                          assignedTo='bob', comment='交接')
            closed = post('zentao-close', key='zt-18', revision=result['task']['revision'], confirmed=True)
            self.assertTrue(closed['confirmed'])
            with urlopen(url + '?summary=1', timeout=3) as response:
                row = json.load(response)['tasks'][0]
            self.assertEqual((row['status'], row['owner'], row['zentao_story_id']), ('closed', '鲍勃', '501'))

    def test_employee_cannot_reach_project_progress(self):
        self.imported()
        with self.assertRaises(AccessDenied):
            self.call('project-progress')
        with self.assertRaises(AccessDenied):
            self.call('admin-overview')


class ProgressTests(unittest.TestCase):
    """Management-only progress: ZenTao grouping, risks, bound MR state and unconfirmed scopes."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.site = install(self, self.root, handler=MockGitLab)
        self.site.config['projects'] = [
            dict(id='main', project='Company Main', repositories=[]),
            dict(id='sub', project='Company Sub', parent_id='main', zentao_id='42', branch='feature',
                 repositories=[dict(path='team/web', side='frontend', url=self.site.url + '/team/web')])]
        self.site.mr_state, self.site.offline = 'merged', False
        self.zentao = start_zentao(self)
        self.zentao.mr_link = self.site.url + '/team/web/-/merge_requests/7'
        self.zentao_address = f'http://127.0.0.1:{self.zentao.server_port}'
        self.site.config['sites']['zentao_url'] = self.zentao_address
        secrets = {}
        mock = patch('ai_work_tasks.workspace_connections.vault')
        vault = mock.start().return_value
        self.addCleanup(mock.stop)
        vault.set_password.side_effect = lambda key, user, value: secrets.update({(key, user): value})
        vault.get_password.side_effect = lambda key, user: secrets[key, user]

    def admin(self):
        bind_company(self, self.root, self.site, zentao=self.zentao)
        employee = Workspace(self.root, Runs())
        self.addCleanup(employee.runs.cancel)
        result = employee.action('connections-save', dict(role='dev', zentao_password='mock'))
        self.assertTrue(result['settings']['zentao_ready'])
        ws = authorized_workspace(self, self.root, site=self.site)
        self.assertEqual(ws.state(summary=True)['role'], 'admin')
        with self.assertRaises(AccessDenied):
            ws.action('connections-save', dict(role='admin', zentao_password='mock'))
        self.zentao.gets, self.zentao.posts = [], []
        return ws

    def call(self, ws, action, **params):
        return ws.action(action, dict(role='admin', **params))

    def test_progress_groups_by_project_story_and_task_with_risks_and_mr(self):
        ws = self.admin()
        result = self.call(ws, 'project-progress')
        self.assertTrue(result['confirmed'], result['unconfirmed'])
        self.assertEqual([p['zentao_id'] for p in result['projects']], ['42'])
        stories = {s['story']: s for s in result['stories']}
        self.assertEqual(set(stories), {'501', '502'})
        # Story 501 has product / ui / dev; qa is missing. Story 502 only has dev.
        self.assertEqual(set(stories['501']['stages']), {'product', 'ui', 'dev'})
        self.assertEqual(stories['501']['missing'], ['qa'])
        self.assertEqual(stories['502']['missing'], ['product', 'ui', 'qa'])
        # Task #102 is past its deadline and has not been edited for months: overdue and stale.
        self.assertIn('102', stories['501']['overdue'])
        self.assertIn('102', stories['501']['stale'])
        self.assertIn('102', [r['task'] for r in result['risks'] if r['kind'] == 'overdue'])
        self.assertIn('102', [r['task'] for r in result['risks'] if r['kind'] == 'stale'])
        self.assertIn(('missing', '501'), [(r['kind'], r['story']) for r in result['risks']])
        # The deleted task never appears.
        self.assertNotIn('105', [t['id'] for t in result['tasks']])
        owners = {t['id']: t['owner'] for t in result['tasks']}
        self.assertEqual(owners['102'], '设计乙')
        # Only the review link on the bound GitLab site is looked up; its state is reported.
        mr = next(t['mr'] for t in result['tasks'] if t['id'] == '103')
        self.assertEqual((mr['state'], mr['name']), ('merged', '已合并'))
        self.assertEqual([(p, token) for p, token in self.site.requests if '/merge_requests/' in p],
                         [('/api/v4/projects/team%2Fweb/merge_requests/7', 'mock-token')])

    def test_progress_is_unconfirmed_when_offline_or_denied(self):
        ws = self.admin()
        client = type('Client', (), {})()

        # ZenTao unreachable: the whole reply is unconfirmed with the reason, no fabricated rows.
        def offline(project):
            raise ZenTaoError('无法连接禅道，请检查网络后重试。')
        client.project_tasks = offline
        local = ws.read()
        result = run_progress(self.root, local, client=client, api=None)
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['projects'], [])
        self.assertIn('无法连接禅道', result['unconfirmed'][0]['reason'])

        # Project listing denied: that project is unconfirmed and nothing is invented.
        def denied(project):
            raise ZenTaoError('禅道要求重新登录或没有权限查看该任务。')
        client.project_tasks = denied
        result = run_progress(self.root, local, client=client, api=None)
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['tasks'], [])
        self.assertEqual(result['unconfirmed'][0]['scope'], 'project:42')

        # Partial paging: rows come back but the scope is still labelled unconfirmed.
        partial_row = dict(id='9', name='部分', owner='', status='doing', deadline='', updated_at='',
                           task_type_raw='devel', zentao_story_id='', review_url='', story='')
        client.project_tasks = lambda project: ([partial_row], False)
        result = run_progress(self.root, local, client=client, api=None)
        self.assertEqual([t['id'] for t in result['tasks']], ['9'])
        self.assertFalse(result['confirmed'])
        self.assertIn('分页', result['unconfirmed'][0]['reason'])

    def test_progress_marks_unreadable_mr_state_as_unconfirmed(self):
        ws = self.admin()
        local = ws.read()
        rows = [dict(id='103', name='研发', owner='爱丽丝', status='doing', deadline='2026-12-30',
                     updated_at='2026-12-24 09:00:00', task_type_raw='devel', zentao_story_id='501',
                     review_url='https://git.example.test/team/web/-/merge_requests/7', story='统一登录')]
        client = type('Client', (), {})()
        client.project_tasks = lambda project: (rows, True)
        # The link is not on the bound GitLab site, so its state is unknown and labelled as such.
        result = run_progress(self.root, local, client=client, api=None)
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['tasks'][0]['mr']['state'], 'unknown')
        self.assertIn('mr:103', [u['scope'] for u in result['unconfirmed']])

    def test_progress_with_gitlab_offline_reports_unconfirmed(self):
        ws = self.admin()
        local = ws.read()
        self.site.offline = True
        rows = [dict(id='103', name='研发', owner='爱丽丝', status='doing', deadline='',
                     updated_at='', task_type_raw='devel', zentao_story_id='', story='',
                     review_url=self.site.url + '/team/web/-/merge_requests/7')]
        client = type('Client', (), {})()
        client.project_tasks = lambda project: (rows, True)
        result = run_progress(self.root, local, client=client, api=None)
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['tasks'][0]['mr']['state'], 'unknown')
        self.assertIn('GitLab 服务暂不可用', result['tasks'][0]['mr']['reason'])

    def test_progress_ignores_foreign_mr_links(self):
        ws = self.admin()
        local = ws.read()
        rows = [dict(id='103', name='研发', owner='爱丽丝', status='doing', deadline='',
                     updated_at='', task_type_raw='devel', zentao_story_id='', story='',
                     review_url='https://evil.example.test/x/-/merge_requests/1')]
        client = type('Client', (), {})()
        client.project_tasks = lambda project: (rows, True)
        calls = []
        api = lambda path: calls.append(path) or {'state': 'opened'}
        result = run_progress(self.root, local, client=client, api=api)
        self.assertEqual(calls, [], 'a foreign link must never be queried with the token')
        self.assertEqual(result['tasks'][0]['mr']['state'], 'unknown')

    def test_project_progress_filters_one_project_and_rejects_bad_input(self):
        self.site.config['projects'].append(dict(id='other', project='Other', zentao_id='43'))
        ws = self.admin()
        self.zentao.pages['43', 1] = None
        requests = list(self.site.requests)
        for value in ('abc', '42项目', '0', 0, '０２', '   ', '12345678901'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '数字'):
                self.call(ws, 'project-progress', project=value)
        other = self.call(ws, 'project-progress', project='999')
        self.assertEqual((other['projects'], other['stories'], other['tasks']), ([], [], []))
        self.assertFalse(other['confirmed'])
        self.assertEqual(self.zentao.gets, [])
        assert_auth_reads(self, self.site, requests)
        result = self.call(ws, 'project-progress', project='42')
        self.assertTrue(result['confirmed'])
        self.assertEqual([p['zentao_id'] for p in result['projects']], ['42'])
        self.assertEqual([p for p in self.zentao.gets if p.startswith('/project-')],
                         ['/project-task-42-allTasks-id_desc-0-100-1.json'])
        self.assertEqual(self.zentao.posts[0][1]['account'], 'alice-zt')
        requests = list(self.site.requests)
        result = self.call(ws, 'project-progress', project=43)
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['projects'], [])
        self.assertEqual([u['scope'] for u in result['unconfirmed']], ['project:43'])
        assert_auth_reads(self, self.site, requests)

    def test_same_story_and_task_numbers_stay_with_each_project_and_unlinked_tasks_are_separate(self):
        self.site.config['projects'].append(dict(id='other', project='Other', zentao_id='43'))
        ws = self.admin()
        for number in ('42', '43'):
            row = dict(projectID=number, id=10, story=9, storyTitle='同名需求', name='任务 ' + number,
                       type='test', assignedTo='qa' + number, status='doing', consumed='2')
            others = [dict(row, id=11, story='0'), dict(row, id=12, story=None),
                      dict(row, id=13, story='同名需求 9'), dict(row, id=14, story=0)]
            self.zentao.pages[number, 1] = listing(number, [row, *others])
        result = self.call(ws, 'project-progress')
        self.assertEqual(len(result['tasks']), 10)
        self.assertEqual(len({t['key'] for t in result['tasks']}), 10)
        self.assertEqual([(s['project_id'], s['story'], s['tasks'], s['owners']) for s in result['stories']],
                         [('42', '9', ['10'], ['qa42']), ('43', '9', ['10'], ['qa43'])])
        missing = [r for r in result['risks'] if r.get('field') == 'zentao_story_id']
        self.assertEqual(len(missing), 8)
        self.assertTrue(all(r['task'] != '10' and r['story'] == '' for r in missing))
        self.assertEqual([p['stories'] for p in result['projects']], [['9'], ['9']])

    def test_valid_paging_classifies_roles_sides_and_pending_acceptance(self):
        ws = self.admin()
        base = dict(projectID='42', storyID=711, storyTitle='上线', status='doing', consumed='1')
        rows = [dict(base, id=1, type='product', assignedTo='alice', status='closed'),
                dict(base, id=2, type='design', assignedTo='designer', status='done'),
                dict(base, id=3, type='devel', assignedTo='bob', reviewLink=self.zentao.mr_link),
                dict(base, id=4, type='backend', assignedTo='server', status='pause'),
                dict(base, id=5, type='test', assignedTo='qa', deadline='0000-00-00'),
                dict(base, id=6, type='devel', assignedTo='unknown', name='前端 #7')]
        for page in (1, 2):
            self.zentao.pages['42', page] = listing('42', rows[3 * (page - 1):3 * page], page, 6, 3)
        result = self.call(ws, 'project-progress')
        self.assertTrue(result['confirmed'])
        story = result['stories'][0]
        self.assertEqual(story['missing'], [])
        self.assertEqual(story['stages'], dict(product=['1'], ui=['2'], dev=['3', '4', '6'], qa=['5']))
        self.assertEqual(story['sides'], dict(frontend=['3'], backend=['4'], unknown=['6']))
        self.assertEqual(story['pending_acceptance'], ['2'])
        self.assertFalse(story['closed'])
        self.assertEqual(story['done'], 2)
        self.assertEqual([(r['kind'], r['owner']) for r in result['risks']], [('pending_acceptance', 'designer')])
        self.assertEqual(result['tasks'][5]['side_name'], '待确认')
        self.assertEqual(result['projects'][0]['progress'], 33)
        self.assertEqual(result['projects'][0]['end'], '2026-12-31')
        self.assertEqual([path for path, _ in self.zentao.posts], ['/user-login.html'])

    def test_incomplete_pages_never_prove_progress_closure_or_missing_stages(self):
        ws = self.admin()
        row = dict(id='11', story=301, type='test', status='closed', projectID='42', consumed='2')
        self.zentao.pages['42', 1] = listing('42', [row], 1, 2, 1)
        for page in (None, listing('42', [], 2, 2, 1), listing('42', [row], 2, 2, 1),
                     listing('42', [row], 1, 2, 1), listing('43', [dict(row, id=12)], 2, 2, 1)):
            self.zentao.pages['42', 2] = page
            with self.subTest(page=page):
                result = self.call(ws, 'admin-overview')
                self.assertFalse(result['confirmed'])
                self.assertEqual([t['id'] for t in result['tasks']], ['11'])
                project = result['projects'][0]
                self.assertFalse(project['complete'])
                self.assertEqual((project['progress'], project['hours'], project['done']), (None, None, None))
                self.assertEqual(project['progress_text'], '未确认')
                story = result['progress']['stories'][0]
                self.assertIsNone(story['closed'])
                self.assertIsNone(story['missing'])
                self.assertEqual(result['progress']['risks'], [])
        for pager in ({}, dict(pageID=1, pageTotal=1, recPerPage=100, recTotal=2),
                      dict(pageID=1, pageTotal=1, recPerPage=0, recTotal=1)):
            self.zentao.pages['42', 1] = dict(tasks=[row], pager=pager)
            self.assertFalse(self.call(ws, 'project-progress')['confirmed'])

    def test_mismatched_project_and_invalid_rows_do_not_leak_or_trigger_mr_requests(self):
        ws = self.admin()
        row = dict(id='11', story=301, type='test', projectID='43', reviewLink=self.zentao.mr_link)
        requests = list(self.site.requests)
        for page in (listing('43', [row]), listing('42', [row]),
                     listing('42', [dict(row, projectID='42', id='标题11')])):
            self.zentao.pages['42', 1] = page
            result = self.call(ws, 'project-progress')
            self.assertFalse(result['confirmed'])
            self.assertFalse(result['tasks'])
            assert_auth_reads(self, self.site, requests)

    def test_unknown_type_status_owner_and_missing_fields_are_not_fabricated(self):
        ws = self.admin()
        self.zentao.pages['42', 1] = listing('42', [
            dict(id=17, story=420, name='开发 #17', type='misc', status='closed'),
            dict(id=18, story=420, type='test', status='', deadline='invalid', lastEditedDate='invalid'),
            dict(id=19, story=421, type='test', status='cancel')])
        result = self.call(ws, 'admin-overview')
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['projects'][0]['stages']['dev'], 0)
        self.assertIsNone(result['projects'][0]['progress'])
        self.assertIsNone(result['projects'][0]['hours'])
        self.assertIsNone(result['projects'][0]['overdue'])
        card = result['flow'][0]['lanes']['unknown'][0]
        self.assertEqual(card['owner'], '待确认')
        self.assertIsNone(card['age'])
        self.assertEqual(result['tasks'][0]['stage_name'], '待确认')
        stories = result['progress']['stories']
        self.assertIsNone(stories[0]['closed'])
        self.assertFalse(stories[1]['closed'])
        self.assertEqual(stories[1]['done'], 0)

    def test_bound_mr_without_api_and_untrusted_responses_remain_unknown(self):
        ws = self.admin()
        for response in (None, dict(state='invalid'), dict(state='merged', iid=8),
                         dict(state='merged', web_url='https://other.example.test/foreign')):
            api = (lambda path: response) if response else None
            with self.subTest(response=response), patch('ai_work_tasks.work_progress.gitlab_api', return_value=api):
                result = self.call(ws, 'project-progress')
                self.assertFalse(result['confirmed'])
                self.assertEqual(result['tasks'][0]['mr']['state'], 'unknown')
                self.assertNotIn('other.example.test', json.dumps(result))
                self.assertIsNone(result['projects'][0]['progress'])
        for state in ('opened', 'closed', 'locked', 'merged'):
            self.site.mr_state = state
            result = self.call(ws, 'project-progress')
            self.assertEqual(result['tasks'][0]['mr']['state'], state)
            self.assertEqual(result['projects'][0]['done'], 1)

    def test_foreign_or_invalid_links_never_reach_gitlab_or_the_overview(self):
        ws = self.admin()
        requests = list(self.site.requests)
        for suffix in ('@other.example.test/group/repo', '/group/../repo', '/group//repo', '/group/%2Fother'):
            self.zentao.mr_link = self.site.url + suffix + '/-/merge_requests/7'
            result = self.call(ws, 'admin-overview')
            self.assertFalse(result['confirmed'])
            self.assertNotIn(self.zentao.mr_link, json.dumps(result))
        assert_auth_reads(self, self.site, requests)

    def test_http_progress_requires_the_management_session(self):
        self.admin()
        with serving(TaskServer(0, self.root, admin_password='test passphrase')) as server:
            self.zentao.gets = []
            req = Request(server.address + '/api/workspace/project-progress',
                          data=b'{"role":"admin","project":"42"}', headers={'X-Notebook-Token': server.token})
            with self.assertRaises(HTTPError) as denied:
                urlopen(req, timeout=3)
            self.assertEqual(denied.exception.code, 403)
            self.assertEqual(self.zentao.gets, [])
            req.add_header('X-Admin-Token', server.admin_token)
            with urlopen(req, timeout=3) as response:
                report = json.load(response)
            self.assertTrue(report['confirmed'])
            self.assertEqual(report['projects'][0]['zentao_id'], '42')
            self.assertNotIn('mock-token', json.dumps(report))

    def test_admin_overview_keeps_legacy_shape_and_adds_progress(self):
        ws = self.admin()
        ws.path.write_text(json.dumps(dict(
            profiles={'personal': dict(id='personal', project='本机项目', zentao_id='91')},
            tasks={'private': dict(id='private', name='个人草稿', workspace=dict(stage='done'))})), encoding='utf-8')
        with patch('ai_work_tasks.workspace.TaskStore.read', side_effect=AssertionError('不应读取个人工时或任务')):
            result = self.call(ws, 'admin-overview')
        self.assertEqual(result['source'], 'zentao')
        self.assertEqual(result['projects'], result['progress']['projects'])
        self.assertNotIn('个人草稿', json.dumps(result, ensure_ascii=False))
        self.assertEqual([p['zentao_id'] for p in result['projects']], ['42'])
        self.assertEqual({t['id'] for t in result['tasks']}, {'101', '102', '103', '104'})
        project = result['projects'][0]
        self.assertEqual((project['tasks'], project['done'], project['hours'], project['progress']), (4, 1, 12, 25))
        flow = result['flow'][0]
        self.assertEqual(flow['stuck']['id'], '102')
        self.assertEqual(flow['lanes']['ui'][0]['owner'], '设计乙')
        self.assertEqual({t['key'] for t in result['tasks']},
                         {t['key'] for lane in flow['lanes'].values() for t in lane})
        self.assertEqual(sum(p.startswith('/project-task-') for p in self.zentao.gets), 1)
        self.zentao.deny_project = True
        denied = self.call(ws, 'admin-overview')
        self.assertFalse(denied['confirmed'])
        self.assertEqual((denied['projects'], denied['tasks'], denied['flow']), ([], [], []))
        for key in ('projects', 'flow', 'tasks', 'today', 'connections'):
            self.assertIn(key, result)
        self.assertIn('progress', result)
        self.assertIn('stories', result['progress'])
        self.assertIn('unconfirmed', result['progress'])


if __name__ == '__main__':
    unittest.main()
