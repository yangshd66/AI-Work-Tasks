"""ZenTao compatibility: classic projects, executions, forms, receipts and paging.

Every request stays on a loopback mock. Temporary directories hold credentials and data.
"""
import json
import os
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from ai_work_tasks.company_config import validate
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs
from ai_work_tasks.zentao_tasks import Rejected, UnconfirmedWrite, ZenTao, ZenTaoError

from test_workspace import serving
from bind_fixture import bind_open


def page(tasks, page=1, total=None, size=20, **extra):
    total = len(tasks) if total is None else total
    data = dict(tasks=tasks, pager=dict(pageID=page, pageTotal=max(1, (total + size - 1) // size) if size else 0,
                                        recTotal=total, recPerPage=size), **extra)
    return data


class CompatZenTao(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, mime='application/json'):
        body = (value if isinstance(value, str) else json.dumps(value)).encode()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def task(self, ident=18, **extra):
        site = self.server
        row = dict(id=ident, name='兼容任务', assignedTo=site.assigned, openedBy='alice', status=site.status,
                   type='devel', story=501, project=site.project, projectID=site.project,
                   execution=site.execution, consumed='3', left='5', realStarted=site.real_started,
                   lastEditedDate='2026-12-20 10:00:00')
        row.update(extra)
        return row

    def wrap(self, data, double=False):
        encoded = json.dumps(data)
        if double or self.server.double_json:
            encoded = json.dumps(encoded)
        payload = dict(status='success', data=encoded)
        if self.server.double_outer:
            return json.dumps(json.dumps(payload))
        return payload

    def do_POST(self):
        site = self.server
        body = self.rfile.read(int(self.headers['Content-Length'])).decode()
        from urllib.parse import parse_qs
        fields = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
        site.posts.append((self.path, fields))
        if self.path == '/user-login.html':
            if site.login_fail:
                return self.reply({'result': 'fail', 'message': '登录失败'})
            if site.login_extra:
                return self.reply({'result': 'fail', 'locate': '/user-twofactor.html', 'message': '需要二次验证'})
            return self.reply({'result': 'success'})
        if self.path.startswith('/task-create-'):
            site.created.append(fields)
            if site.create_receipt is not None:
                return self.reply(site.create_receipt)
            ident = 700 + len(site.created)
            site.created_ids.append(ident)
            return self.reply({'result': 'success', 'id': ident, 'locate': f'/task-view-{ident}.html'})
        if '/task-assign' in self.path or self.path.startswith('/task-close-'):
            if 'assign' in self.path:
                site.assigned = fields.get('assignedTo[]') or fields.get('assignedTo') or site.assigned
            if site.js_receipt:
                return self.reply("<script>parent.location='/task-view-18.html'</script>", 'text/html')
            if site.confirm_receipt:
                return self.reply("<script>confirm('continue')</script>", 'text/html')
            if 'close' in self.path:
                site.status = 'closed'
            return self.reply({'result': 'success'})
        if self.path.startswith('/task-finish-'):
            site.finished.append(fields)
            site.status = 'done'
            return self.reply({'result': 'success'})
        return self.reply({'result': 'fail'})

    def do_GET(self):
        site = self.server
        site.gets.append(self.path)
        if self.path == '/user-login.html':
            if site.login_captcha:
                return self.reply('<input name="captcha"><p>请输入验证码</p>', 'text/html')
            if site.verify_rand:
                return self.reply('<input name="verifyRand" value="abc">', 'text/html')
            return self.reply('<form><input name="account"></form>', 'text/html')
        if self.path in ('/user-refreshRandom.html', '/index.php?m=user&f=refreshRandom'):
            site.refreshed += 1
            return self.reply('654321', 'text/plain')
        if self.path.startswith('/my-task-assignedTo-0-'):
            if site.my_route == 'legacy':
                return self.reply(self.wrap(page([], total=0)))
            if site.my_route == 'shifted':
                page_no = int(self.path.rsplit('-', 1)[1].split('.')[0])
                start = (page_no - 1) * 20
                rows = [self.task(100 + i) for i in range(start, min(start + 20, site.my_total))]
                return self.reply(self.wrap(page(rows, page_no, site.my_total, 20)))
            return self.reply(self.wrap(page([self.task()], size=site.page_size), double=True))
        if self.path.startswith('/my-task-assignedTo-id_desc-'):
            if site.my_route == 'official':
                return self.reply(self.wrap(page([], total=0)))
            if site.my_route == 'shifted':
                page_no = int(self.path.rsplit('-', 1)[1].split('.')[0])
                return self.reply(self.wrap(page([self.task(100)], page_no, site.my_total, page_no)))
            rows = [self.task()]
            if site.page_size == 20 and site.my_total > 20:
                page_no = int(self.path.rsplit('-', 1)[1].split('.')[0])
                start = (page_no - 1) * 20
                rows = [self.task(100 + i) for i in range(start, min(start + 20, site.my_total))]
                return self.reply(self.wrap(page(rows, page_no, site.my_total, 20)))
            return self.reply(self.wrap(page(rows, size=100)))
        if self.path.startswith('/project-task-') or self.path.startswith('/execution-task-'):
            return self.reply(self.wrap(site.listing(self.path)))
        if self.path.startswith('/task-recordEstimate-'):
            ident = self.path.split('-')[2].split('.')[0]
            return self.reply(self.wrap(dict(objectType='task', objectID=ident, efforts=[])))
        if self.path.startswith('/task-view-'):
            ident = self.path.split('-')[2].split('.')[0]
            task = self.task(int(ident) if ident.isdigit() else 18)
            if ident.isdigit() and int(ident) >= 701:
                created = site.created[int(ident) - 701]
                task.update(name=created.get('name', task['name']), assignedTo=created.get('assignedTo[]')
                            or created.get('assignedTo') or 'alice', story=created.get('story', '501'),
                            type=created.get('type', 'devel'), status='wait')
            return self.reply(self.wrap(dict(task=task, project=dict(id=site.project, name='项目'),
                                            users={'alice': '爱丽丝', 'bob': '鲍勃'})))
        if self.path.startswith('/task-create-'):
            if self.path in site.forms:
                return self.reply(site.forms[self.path], 'text/html')
            target = self.path.split('-')[2]
            execution = ("<input name='execution' value='%s'>" % target) if target != site.project else ''
            return self.reply("<form id='dataform' method='post'><input name='name'>"
                              "<input type='hidden' name='uid' value='u1'>"
                              "<select name='module'><option value='0'>/</option></select>"
                              "<input name='assignedTo[]'><input name='project' value='%s'>%s</form>"
                              % (site.project, execution), 'text/html')
        if self.path in site.forms:
            return self.reply(site.forms[self.path], 'text/html')
        if self.path.startswith('/task-assign-') or self.path.startswith('/task-assignto-') \
                or self.path.startswith('/task-assignTo-'):
            if site.legacy_assign:
                return self.reply("<form method='post'><input type='hidden' name='uid' value='h1'>"
                                  "<select name='assignedTo'><option value='alice' selected>A</option></select>"
                                  "<input name='left' value='5'><input name='status' value='doing'>"
                                  "<textarea name='comment'></textarea></form>", 'text/html')
            return self.reply("<form id='dataform'><select name='assignedTo[]'></select>"
                              "<textarea name='comment'></textarea></form>", 'text/html')
        if self.path.startswith('/task-close-'):
            return self.reply("<form id='dataform'><input name='status'><textarea name='comment'></textarea></form>",
                              'text/html')
        if self.path.startswith('/task-finish-'):
            assigned = site.finish_assigned
            started = site.form_started
            return self.reply(
                "<form id='dataform'><input name='currentConsumed'>"
                f"<input name='realStarted' value='{started}'>"
                f"<select name='assignedTo'><option value='{assigned}' selected>Owner</option>"
                "<option value='alice'>Alice</option></select>"
                "<input name='finishedDate'><textarea name='comment'></textarea>"
                "<input type='hidden' name='uid' value='f1'></form>", 'text/html')
        return self.reply({'status': 'fail'})


class CompatTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        env = patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1')
        env.start()
        self.addCleanup(env.stop)
        self.site = serving(ThreadingHTTPServer(('127.0.0.1', 0), CompatZenTao))
        self.server = self.site.__enter__()
        self.addCleanup(self.site.__exit__, None, None, None)
        self.server.posts, self.server.gets, self.server.created = [], [], []
        self.server.created_ids, self.server.finished = [], []
        self.server.verify_rand = True
        self.server.login_fail = self.server.login_extra = self.server.login_captcha = False
        self.server.double_json = self.server.double_outer = False
        self.server.my_route = 'legacy'
        self.server.page_size, self.server.my_total = 100, 1
        self.server.project, self.server.execution = '42', '88'
        self.server.project_route = 'custom'
        self.server.assigned, self.server.status = 'alice', 'doing'
        self.server.real_started = '2026-12-18 09:00:00'
        self.server.form_started, self.server.finish_assigned = '2026-12-18 09:00:00', 'bob'
        self.server.legacy_assign = False
        self.server.js_receipt = self.server.confirm_receipt = False
        self.server.create_receipt = None
        self.server.forms = {}
        self.server.refreshed = 0
        self.server.listing = self.default_listing
        address = f'http://127.0.0.1:{self.server.server_port}'
        (self.root / 'local.json').write_text(json.dumps(dict(
            zentao_url=address, zentao_account='alice')), encoding='utf-8')
        self.address = address

    def default_listing(self, path):
        site = self.server
        page_no = int(path.rsplit('-', 1)[1].split('.')[0])
        if path.startswith('/execution-task-88-'):
            rows = [dict(id=201, name='执行任务', assignedTo='alice', project=42, projectID=42,
                         execution=88, type='devel', story=501, status='doing')]
            return page(rows, page_no, 1, 20, execution=dict(id=88, project=42, name='迭代'),
                        project=dict(id=42, name='项目'))
        if '-allTasks-' in path and '-allTasks-0-' not in path and site.project_route == 'classic':
            return page([], total=0, project=dict(id=42))
        if '-allTasks-0-' in path and site.project_route != 'custom-param':
            return page([], total=0, project=dict(id=42))
        if '-all-0-' in path and site.project_route in ('custom', 'custom-param'):
            return page([], total=0, project=dict(id=42))
        if '-allTasks-' in path and '-allTasks-0-' not in path and site.project_route == 'custom-param':
            return page([], total=0, project=dict(id=42))
        rows = [dict(id=101, name='项目任务', assignedTo='alice', project=42, projectID=42,
                     type='devel', story=501, status='doing')]
        return page(rows, page_no, 1, site.page_size, project=dict(id=42, name='项目'))

    def client(self):
        return ZenTao(self.root)

    def workspace(self):
        bind_open(self, self.root, zentao_url=self.address)
        ws = Workspace(self.root, Runs())
        self.addCleanup(ws.runs.cancel)
        ws.action('role', {'role': 'dev'})
        ws.action('connections-save', dict(role='dev', zentao_url=self.address, zentao_account='alice'))
        return ws

    def test_login_keeps_verify_rand_and_falls_back_to_refresh_random(self):
        self.client()
        self.assertEqual(self.server.refreshed, 0)
        self.assertEqual(self.server.posts[0][1]['verifyRand'], 'abc')
        self.server.verify_rand = False
        self.server.posts.clear()
        self.client()
        self.assertGreaterEqual(self.server.refreshed, 1)
        self.assertEqual(self.server.posts[0][1]['verifyRand'], '654321')

    def test_login_failure_and_extra_auth_stop_without_writes(self):
        self.server.login_fail = True
        with self.assertRaisesRegex(ZenTaoError, '登录失败'):
            self.client()
        self.server.login_fail = False
        self.server.login_extra = True
        with self.assertRaisesRegex(ZenTaoError, '额外认证'):
            self.client()
        self.server.login_extra = False
        self.server.login_captcha = True
        with self.assertRaisesRegex(ZenTaoError, '额外认证'):
            self.client()
        self.assertFalse(any(path.startswith('/task-') for path, _ in self.server.posts))

    def test_double_encoded_json_and_official_or_legacy_my_tasks(self):
        self.server.double_json = True
        self.server.my_route = 'legacy'
        rows = self.client().assigned()
        self.assertEqual([row['id'] for row in rows], ['18'])
        self.assertTrue(any(path.startswith('/my-task-assignedTo-id_desc-') for path in self.server.gets))
        self.server.gets.clear()
        self.server.my_route = 'official'
        self.server.double_outer = True
        rows = self.client().assigned()
        self.assertEqual([row['id'] for row in rows], ['18'])
        self.assertTrue(any(path.startswith('/my-task-assignedTo-0-') for path in self.server.gets))
        self.server.gets.clear()
        self.server.my_route = 'shifted'
        self.server.my_total = 21
        self.server.double_outer = False
        rows = self.client().assigned()
        self.assertEqual(len(rows), 21)
        self.assertTrue(any(path.startswith('/my-task-assignedTo-0-') for path in self.server.gets))

    def test_my_tasks_follow_actual_page_size_twenty(self):
        self.server.page_size = 20
        self.server.my_total = 21
        rows = self.client().assigned()
        self.assertEqual(len(rows), 21)
        pages = [path for path in self.server.gets if path.startswith('/my-task-assignedTo-id_desc-')]
        self.assertEqual(pages, ['/my-task-assignedTo-id_desc-0-100-1.json',
                                 '/my-task-assignedTo-id_desc-0-100-2.json'])

    def test_classic_and_custom_project_routes_and_execution_scope(self):
        self.server.project_route = 'custom'
        rows, complete = self.client().project_tasks('42')
        self.assertEqual([row['id'] for row in rows], ['101'])
        self.assertTrue(complete)
        self.assertEqual([path for path in self.server.gets if path.startswith('/project-task-')],
                         ['/project-task-42-allTasks-id_desc-0-100-1.json'])
        self.server.gets.clear()
        self.server.project_route = 'classic'
        rows, complete = self.client().project_tasks('42')
        self.assertEqual([row['id'] for row in rows], ['101'])
        self.assertTrue(complete)
        self.assertIn('/project-task-42-all-0-id_desc-0-100-1.json', self.server.gets)
        self.server.gets.clear()
        self.server.project_route = 'custom-param'
        rows, complete = self.client().project_tasks('42')
        self.assertEqual([row['id'] for row in rows], ['101'])
        self.assertTrue(complete)
        self.assertIn('/project-task-42-allTasks-0-id_desc-0-100-1.json', self.server.gets)
        self.server.gets.clear()
        rows, complete = self.client().project_tasks('42', '88')
        self.assertEqual([row['id'] for row in rows], ['201'])
        self.assertFalse(complete)
        self.assertEqual([path for path in self.server.gets if 'task-' in path and path.endswith('.json')],
                         ['/execution-task-88-all-0-id_desc-0-100-1.json'])
        self.assertFalse(any('execution-task-42-' in path for path in self.server.gets))

    def test_duplicate_pages_and_foreign_execution_are_not_confirmed(self):
        def listing(path):
            page_no = int(path.rsplit('-', 1)[1].split('.')[0])
            row = dict(id=101, project=42, projectID=42, type='test', status='doing', story=1)
            return page([row], page_no, 2, 1, project=dict(id=42))
        self.server.listing = listing
        self.server.project_route = 'custom'
        rows, complete = self.client().project_tasks('42')
        self.assertEqual([row['id'] for row in rows], ['101'])
        self.assertFalse(complete)

        def foreign(path):
            row = dict(id=301, project=42, projectID=42, execution=99, type='devel', status='doing')
            return page([row], 1, 1, 20, execution=dict(id=88, project=42), project=dict(id=42))
        self.server.listing = foreign
        rows, complete = self.client().project_tasks('42', '88')
        self.assertEqual(rows, [])
        self.assertFalse(complete)

    def test_assign_uses_real_task_scope_and_legacy_form_without_retrying_writes(self):
        ws = self.workspace()
        ws.action('sync', dict(role='dev', links='18'))
        task = ws.action('detail', dict(role='dev', key='zt-18'))['task']
        self.server.forms['/task-assign-18.html?onlybody=yes'] = '<p>无表单</p>'
        self.server.legacy_assign = True
        result = ws.action('zentao-assign', dict(role='dev', key='zt-18', revision=task['revision'],
                                                 confirmed=True, assignedTo='bob', comment='转交'))
        self.assertTrue(result['confirmed'])
        posts = [path for path, _ in self.server.posts if 'assign' in path]
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0].startswith('/task-assignto-88-18') or posts[0].startswith('/task-assign-18'))
        self.assertEqual(self.server.posts[-1][1].get('assignedTo') or self.server.posts[-1][1].get('assignedTo[]'),
                         'bob')

    def test_cross_site_and_confirm_forms_are_rejected_without_post(self):
        ws = self.workspace()
        ws.action('sync', dict(role='dev', links='18'))
        task = ws.action('detail', dict(role='dev', key='zt-18'))['task']
        cross = ("<form id='dataform' action='https://other.example.test/task-assign-18.html'>"
                 "<input name='assignedTo'><textarea name='comment'></textarea></form>")
        for path in ('/task-assign-18.html?onlybody=yes',
                     '/task-assignto-88-18.html?onlybody=yes',
                     '/task-assignTo-88-18.html?onlybody=yes',
                     '/task-assignto-42-18.html?onlybody=yes',
                     '/task-assignTo-42-18.html?onlybody=yes'):
            self.server.forms[path] = cross
        self.server.legacy_assign = False
        with self.assertRaisesRegex(ZenTaoError, '表单不可用'):
            ws.action('zentao-assign', dict(role='dev', key='zt-18', revision=task['revision'],
                                            confirmed=True, assignedTo='bob', comment='转交'))
        self.assertFalse(any('assign' in path for path, _ in self.server.posts))

    def test_js_receipt_is_not_executed_and_readback_confirms(self):
        ws = self.workspace()
        ws.action('sync', dict(role='dev', links='18'))
        task = ws.action('detail', dict(role='dev', key='zt-18'))['task']
        self.server.js_receipt = True
        result = ws.action('zentao-assign', dict(role='dev', key='zt-18', revision=task['revision'],
                                                 confirmed=True, assignedTo='bob', comment='转交'))
        self.assertTrue(result['confirmed'])
        self.assertEqual(result['task']['assignee_account'], 'bob')
        self.assertEqual(len([path for path, _ in self.server.posts if 'assign' in path]), 1)

    def test_create_without_valid_id_is_unconfirmed_and_not_retried(self):
        ws = self.workspace()
        self.server.create_receipt = {'result': 'success', 'locate': '/project-task-42.html'}
        result = ws.action('zentao-create', dict(role='dev', confirmed=True, project='42', name='无编号'))
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['keys'], [])
        self.assertIn('请勿重复', result['warning'])
        self.assertEqual(len(self.server.created), 1)
        self.server.create_receipt = {'result': 'success', 'id': '701', 'locate': '/task-view-702.html'}
        result = ws.action('zentao-create', dict(role='dev', confirmed=True, project='42', name='编号矛盾'))
        self.assertFalse(result['confirmed'])
        self.assertIn('请勿重复', result['warning'])
        self.assertEqual(len(self.server.created), 2)

    def test_create_keeps_local_story_separate_and_uses_bound_execution(self):
        ws = self.workspace()
        main = ws.action('profile-save', dict(role='dev', project='主项目'))['id']
        ws.action('profile-save', dict(role='dev', project='子项目', parent_id=main, zentao_id='42',
                                       zentao_execution_id='88'))
        with self.assertRaisesRegex(ValueError, '执行号'):
            ws.action('zentao-create', dict(role='dev', confirmed=True, project='42', name='猜执行',
                                            zentao_execution_id='99'))
        result = ws.action('zentao-create', dict(role='dev', confirmed=True, project='42', name='执行任务',
                                                 zentao_story_id='501', story_id='123'))
        self.assertTrue(result['confirmed'])
        self.assertEqual(self.server.created[0]['execution'], '88')
        self.assertEqual(self.server.created[0]['story'], '501')
        self.assertTrue(any(path.startswith('/task-create-88-') for path, _ in self.server.posts))
        imported = ws.action('detail', dict(role='dev', key=result['keys'][0]))['task']
        self.assertEqual((imported['zentao_story_id'], imported['story_id']), ('501', ''))

    def test_finish_uses_form_started_time_and_default_assignee(self):
        client = self.client()
        form = client.verify_finish_form('18', require_review=False)
        client.finish(form, dict(hours=1, finished_at='2026-12-20 18:00', work='完成说明',
                                 base_consumed=3, ai='80'), require_review=False)
        payload = self.server.finished[0]
        self.assertEqual(payload['realStarted'], '2026-12-18 09:00:00')
        self.assertEqual(payload['assignedTo'], 'bob')
        self.assertEqual(payload['uid'], 'f1')
        self.assertNotIn('reviewLink', payload)
        self.server.form_started = ''
        self.server.real_started = ''
        form = client.verify_finish_form('18', require_review=False)
        with self.assertRaisesRegex(Rejected, '实际开始时间'):
            client.finish(form, dict(hours=1, finished_at='2026-12-20 18:00', work='完成说明',
                                     base_consumed=3, ai='80'), require_review=False)
        self.assertEqual(len(self.server.finished), 1)

    def test_company_and_personal_bindings_keep_project_and_execution_apart(self):
        source = dict(gitlab_url='https://git.example.test', project='team/settings',
                      file='conf/company.json', branch='main')
        config = dict(sites=dict(gitlab_url=source['gitlab_url'], zentao_url='https://tasks.example.test'),
                      members=[dict(gitlab_id=11, gitlab_account='alice', zentao_account='alice', role='dev')],
                      projects=[dict(id='sub', project='子项目', parent_id='main', zentao_id='42',
                                     zentao_execution_id='88'),
                                dict(id='main', project='主项目')])
        self.assertEqual(validate(config, source)['projects'][0]['zentao_execution_id'], '88')
        with self.assertRaises(ValueError):
            validate(dict(config, projects=[dict(id='sub', project='子项目', parent_id='main',
                                                 zentao_id='42', zentao_execution_id='x')]), source)
        ws = self.workspace()
        main = ws.action('profile-save', dict(role='dev', project='主项目'))['id']
        saved = ws.action('profile-save', dict(role='dev', project='子项目', parent_id=main, zentao_id='42',
                                               zentao_execution_id='https://tasks.example.test/execution-task-88-all.html'))
        profile = ws.read()['profiles'][saved['id']]
        self.assertEqual((profile['zentao_id'], profile['zentao_execution_id']), ('42', '88'))
        with self.assertRaisesRegex(ValueError, '执行'):
            ws.action('profile-save', dict(role='dev', project='误填', parent_id=main,
                                           zentao_id='https://tasks.example.test/execution-task-88.html'))
        old = ws.action('profile-save', dict(role='dev', project='旧项目', parent_id=main, zentao_id='7'))
        self.assertEqual(ws.read()['profiles'][old['id']].get('zentao_execution_id', ''), '')

    def test_create_execution_form_without_binding_is_rejected_before_post(self):
        ws = self.workspace()
        self.server.forms['/task-create-42-0-0.html'] = (
            "<form id='dataform' method='post'><input name='name'>"
            "<input type='hidden' name='uid' value='u1'>"
            "<select name='module'><option value='0'>/</option></select>"
            "<input name='assignedTo[]'><input name='project' value='42'>"
            "<input name='execution'></form>")
        with self.assertRaisesRegex(ZenTaoError, '执行'):
            ws.action('zentao-create', dict(role='dev', project='42', name='Scope check',
                                            confirmed=True, zentao_story_id='501'))
        self.assertFalse(any(path.startswith('/task-create-') for path, _ in self.server.posts))
        self.assertEqual(self.server.created, [])

    def test_create_readback_execution_mismatch_is_unconfirmed(self):
        ws = self.workspace()
        main = ws.action('profile-save', dict(role='dev', project='主项目'))['id']
        ws.action('profile-save', dict(role='dev', project='子项目', parent_id=main, zentao_id='42',
                                       zentao_execution_id='88'))
        self.server.execution = '91'
        result = ws.action('zentao-create', dict(role='dev', project='42', name='Scope check',
                                                 confirmed=True, zentao_story_id='501'))
        self.assertEqual(self.server.created[0]['execution'], '88')
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['keys'], [])
        self.assertIn('请勿重复', result['warning'])
        self.assertFalse(any(row.get('key') == 'zt-701' for row in ws.action('pipeline-state', dict(role='dev'))['rows']))

    def test_create_html_receipt_does_not_guess_old_task_id(self):
        ws = self.workspace()
        self.server.create_receipt = "<html>失败页仍显示旧任务 <a href='/task-view-18.html'>#18</a></html>"
        result = ws.action('zentao-create', dict(role='dev', confirmed=True, project='42', name='HTML回执'))
        self.assertFalse(result['confirmed'])
        self.assertEqual(result['keys'], [])
        self.assertNotEqual(result.get('id'), '18')
        self.assertEqual(len(self.server.created), 1)

    def test_assign_readback_rejects_changed_execution_scope(self):
        ws = self.workspace()
        ws.action('sync', dict(role='dev', links='18'))
        task = ws.action('detail', dict(role='dev', key='zt-18'))['task']
        self.server.execution = '91'
        with self.assertRaisesRegex((ZenTaoError, FileExistsError), '变化|执行|不一致'):
            ws.action('zentao-assign', dict(role='dev', key='zt-18', revision=task['revision'],
                                            confirmed=True, assignedTo='bob', comment='转交'))
        self.assertFalse(any('assign' in path for path, _ in self.server.posts))


if __name__ == '__main__':
    unittest.main()
