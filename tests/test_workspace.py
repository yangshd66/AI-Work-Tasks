"""Exercise the local workspace with temporary files and a loopback-only ZenTao."""
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import parse_qs

from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.runtime import TZ, now
from ai_work_tasks.workbench.workspace import Workspace, commit_step
from ai_work_tasks.tasks.work_task_evidence import git
from ai_work_tasks.integrations.workspace_ai import Runs
from ai_work_tasks.integrations.zentao_tasks import ZenTao, ZenTaoError
from ai_work_tasks.core.workspace_labels import LABEL_RULES

# Captured before any test patches it: setUp() neutralises the Gatekeeper probe for the whole
# suite (it depends on the real machine), and the one test that exercises the probe needs the original.
_REAL_GATEKEEPER = __import__('ai_work_tasks.integrations.workspace_agents', fromlist=['x']).gatekeeper_verdict


@contextmanager
def serving(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(2)


def state_today():
    return now().date().isoformat()


class ZenTaoFixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value):
        body = (value if isinstance(value, str) else json.dumps(value)).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.server.posts.append(self.path)
        body = self.rfile.read(int(self.headers['Content-Length'])).decode()
        if self.path == '/user-login.html':
            return self.reply({'result': 'success'})
        if self.path == '/task-create-831-0-0.html':
            fields = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
            self.server.created.append(fields)
            return self.reply({'result': 'success', 'id': 62720, 'locate': '/task-view-62720.html'})
        if self.path.startswith('/bug-resolve-'):
            self.server.resolved.append({k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()})
            return self.reply({'result': 'success', 'locate': '/bug-view-77.html'})
        if self.path.startswith('/effort-createForObject-bug-'):
            self.server.bug_efforts.append({k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()})
            return self.reply({'result': 'success'})
        if self.path.startswith('/action-comment-task-'):
            self.server.task_comments.append((self.path, {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}))
            if getattr(self.server, 'comment_fail', False):
                return self.reply({'result': 'fail', 'message': '没有权限操作该任务'})
            return self.reply({'status': 'success', 'closeModal': True})
        self.reply({'result': 'fail'})

    def do_GET(self):
        if getattr(self.server, 'gets', None) is not None:
            self.server.gets.append(self.path)
        task = dict(id=18, name=self.server.title, assignedTo='alice', status='doing',
                    projectID=1, desc='<p>任务说明</p><a href="https://www.figma.com/design/demo">设计</a>'
                                      '<a href="javascript:alert(1)">跳过</a>')
        if self.path == '/user-login.html':
            return self.reply('<input name="verifyRand" value="abc">')
        if self.path == '/task-create-831-0-0.html':
            return self.reply("<form id='dataform' method='post'>"
                              "<select name='module'><option value='0'>/</option><option value='4135'>/统一监控</option></select>"
                              "<input name='name'><select name='type'></select></form>")
        if self.path.startswith('/action-comment-task-'):
            return self.reply("<form method='post'><input name='uid' value='editor-uid'></form>")
        if self.path == '/bug-resolve-77.html?onlybody=yes':
            return self.reply("<form id='dataform' method='post'><select name='resolution'></select>"
                              "<textarea name='comment'></textarea></form>")
        if self.path == '/effort-createForObject-bug-77.html?onlybody=yes':
            return self.reply("<form method='post' action='/effort-createForObject-bug-77.html?onlybody=yes'>"
                              "<input name='id[1]' value='1'><input name='dates[1]' value=''>"
                              "<input name='consumed[1]'><input name='work[1]'></form>"
                              "<input name='dates[1]'><input name='consumed[1]'><input name='work[1]'>")
        elif self.path.startswith('/my-bug-assignedTo-'):
            data = dict(bugs=[dict(id=77, title='登录后白屏', severity=2, pri=1, status='active', openedBy='bob',
                                assignedTo='alice', openedDate='2026-12-20 10:00:00', module=3525, product=3,
                                lastEditedDate='2026-12-21 09:00:00', assignedDate='2026-12-20 10:00:00',
                                deleted='0'),
                           dict(id=78, title='别人的 Bug', severity=3, pri=2, status='active', openedBy='bob',
                                assignedTo='bob', openedDate='2026-12-20 10:00:00', deleted='0')],
                     users=dict(bob='鲍勃', alice='爱丽丝'), pager={'pageTotal': 1, 'pageID': 1})
        elif self.path == '/bug-view-77.json':
            data = dict(bug=dict(id=77, title='登录后白屏', steps='<p>输入账号密码后<br/>页面一片空白</p>'
                                                      '<a href="https://zentao.test/file/77.png">截图</a>',
                                 severity=2, pri=1, status='active', openedBy='bob', assignedTo='alice',
                                 openedDate='2026-12-20 10:00:00', moduleTitle='登录'),
                        users=dict(bob='鲍勃', alice='爱丽丝'), product=dict(name='智算平台'),
                        actions=[dict(actor='bob', action='opened', date='2026-12-20 10:00:00', comment='')])
        elif self.path.startswith('/my-task-assignedTo-'):
            if getattr(self.server, 'multi_product_project', False):
                task['storyID'] = 80
            data = dict(tasks=[task, dict(task, id=19, assignedTo='bob'),
                               dict(task, id=20, deadline='2020-01-01'),
                               dict(task, id=21, status='closed'),
                               dict(task, id=22, status='pause', name='已暂停的任务'),
                               *getattr(self.server, 'extra_tasks', [])], pager={'pageTotal': 1})
        elif self.path == '/story-view-80.json':
            data = dict(story=dict(id=80, title='需求', product=3, projects=[dict(project=1)]))
        elif self.path == '/task-view-18.json':
            data = dict(task=dict(task, linkedBug='77', executionID=831), project=dict(id=1, name='项目'),
                        product=dict(id=3, name='智算平台'), execution=dict(id=831, name='智算一体化 2.3'),
                        story=dict(title='需求标题', spec='<p>需求正文</p>', verify='<p>通过条件</p>'))
        elif self.path == '/task-recordEstimate-62720.json':
            data = dict(objectType='task', objectID=62720, efforts=[])
        elif self.path == '/task-view-62720.json':
            # The task the wizard fixture creates: the template row, scoped to execution 831.
            data = dict(task=dict(task, id=62720, executionID=831), project=dict(id=1, name='项目'),
                        product=dict(id=3, name='智算平台'), execution=dict(id=831, name='智算一体化 2.3'))
        elif self.path == '/task-recordEstimate-18.json':
            data = dict(objectType='task', objectID=18, efforts=[
                dict(id=81, account='alice', date=now().date().isoformat(), consumed='2', left='3', work='核对设计')
            ])
        # Product tree for the admin workflow: one product, two executions, a handful of tasks.
        elif self.path == '/project-view-1.json':
            data = dict(project=dict(id=1, name='研发项目'), products={'3': dict(id=3, name='智算平台')})
            if getattr(self.server, 'multi_product_project', False):
                data['products']['9'] = dict(id=9, name='旧产品')
        elif self.path == '/execution-view-831.json':
            # ZenTao 15+: an execution belongs to a project (tasks opened on the project carry only that id).
            data = dict(execution=dict(id=831, name='智算一体化 2.3', project=1, product='3'))
        elif self.path == '/execution-view-832.json':
            data = dict(execution=dict(id=832, name='运维迭代', project=1, product='3'))
        elif self.path == '/product-all.json':
            data = dict(products={'3': dict(id=3, name='智算平台', status='normal'),
                                  '9': dict(id=9, name='<b>旧产品</b>', status='closed')})
        elif self.path == '/product-browse-3.json':
            data = dict(productID=3, executions={'831': dict(id=831, name='智算一体化 2.3', status='doing',
                                                           begin='2026-12-01', end='2027-01-15'),
                                                 '832': dict(id=832, name='运维迭代', status='wait',
                                                           begin='2027-01-01', end='2027-02-01')},
                        executionStats={'831': dict(taskCount=3, doneTaskCount=1, totalConsumed='12.5')})
        elif self.path.startswith('/execution-task-831-'):
            data = dict(tasks=[dict(id=18, name='登录页开发', assignedTo='alice', status='doing', type='devel',
                                    projectID=831, deadline='2020-01-01', estimate='8', consumed='6', left='2',
                                    lastEditedDate='2026-12-20 10:00:00'),
                               dict(id=19, name='登录页设计', assignedTo='bob', status='wait', type='design',
                                    projectID=831, estimate='4', consumed='0', left='4'),
                               dict(id=20, name='登录用例', assignedTo='carol', status='done', type='test',
                                    projectID=831, estimate='2', consumed='2', left='0')],
                        users=dict(alice='爱丽丝', bob='鲍勃', carol='卡罗尔'), pager={'pageTotal': 1})
        elif self.path.startswith('/execution-task-832-'):
            data = dict(tasks={}, users={}, pager={'pageTotal': 1})
        else:
            return self.reply({'status':'fail'})
        self.reply({'status':'success', 'data':json.dumps(data)})


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.role = 'dev'
        # The tests must not depend on which agents happen to be signed in on the machine running
        # them: default the login probe to "signed in"; tests about login state patch it themselves.
        probe = patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('in', ''))
        probe.start()
        self.addCleanup(probe.stop)
        # Same for Gatekeeper: whether the real codex on this Mac is notarised must not leak into
        # the suite. Tests about the blocked state patch ``gatekeeper_verdict`` themselves.
        gate = patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict',
                     return_value=dict(ok=True, reason='', path='', fix=''))
        gate.start()
        self.addCleanup(gate.stop)
        self.ws.action('role', {'role': self.role})
        # Most tests exercise the workbench behind the first-run gate. Mark both services as
        # configured through external credential files (no keyring in tests); individual tests that
        # need the gate closed build their own Workspace on a fresh directory.
        self.configure()

    def configure(self, zentao='http://zentao.example.test', gitlab='http://gitlab.example.test:6883', root=None):
        """Pretend the first-run setup is complete: both services carry an external credential file."""
        from ai_work_tasks.runtime import atomic, json_text
        root = root or self.root
        (root / 'login.md').write_text('## 登录地址\nhttp://zentao.example.test\n\n## 账号\nalice\n\n## 密码\nsecret\n',
                                       encoding='utf-8')
        (root / 'token.txt').write_text('mock-token\n', encoding='utf-8')
        cfg = {'zentao_url': zentao, 'zentao_account': 'alice', 'zentao_login_file': 'login.md',
               'gitlab_url': gitlab, 'gitlab_account': 'alice', 'gitlab_token_file': 'token.txt'}
        # External AI tools are off unless the user enables them; tests that launch a tool opt in.
        cfg['agents'] = {'codex': True, 'cursor': True}
        atomic(root / 'local.json', json_text(cfg))

    def call(self, action, task=None, **params):
        if task:
            params.update(key=task['key'], revision=task['revision'])
        return self.ws.action(action, dict(role=self.role, **params))

    def create(self, **params):
        return self.call('save', name='本机任务', requirement='展示用户', acceptance='输入可以清空', **params)['task']

    def profile_action(self, action, ident):
        return self.call(action, id=ident, revision=self.ws.read()['profiles'][ident]['revision'])

    def switch(self, role):
        """Another role's workstation picks up the same task store.

        Roles are locked per data directory, so the API refuses a change; this helper models
        the real situation where each role is a separate installation that has already chosen
        its role. ``test_role_is_chosen_once_and_locked`` covers the refusal itself.
        """
        from ai_work_tasks.runtime import atomic, json_text
        self.role = role
        local = self.ws.read()
        local['role'] = role
        atomic(self.root / 'workspace.json', json_text(local))

    def test_role_is_chosen_once_and_locked(self):
        # The API accepts the first choice, then refuses any other role for this directory.
        fresh = self.root / 'locked'
        fresh.mkdir()
        ws = Workspace(fresh, Runs())
        self.addCleanup(ws.runs.cancel)
        self.assertFalse(ws.setup()['ready'])
        self.assertEqual(ws.setup()['roles'], ['product', 'ui', 'dev', 'qa'])
        ws.action('role', {'role': 'dev'})
        self.assertTrue(ws.role_locked())
        with self.assertRaisesRegex(FileExistsError, '角色已设定'):
            ws.action('role', {'role': 'qa'})
        # Roles of the other product are never accepted here.
        with self.assertRaisesRegex(ValueError, '不属于当前产品'):
            ws.action('role', {'role': 'admin'})
        # Everything except the setup actions stays closed until both connections are configured.
        with self.assertRaisesRegex(FileExistsError, '首次配置'):
            ws.action('save', {'role': 'dev', 'name': '任务'})
        # --reset-role is the only way back, and only on an empty directory.
        from ai_work_tasks.__main__ import reset_role
        reset_role(fresh)
        self.assertFalse(ws.role_locked())
        self.assertEqual(ws.state(summary=True)['setup']['role'], '')

    def test_setup_gate_requires_role_then_both_connections(self):
        fresh = self.root / 'gate'
        fresh.mkdir()
        ws = Workspace(fresh, Runs())
        self.addCleanup(ws.runs.cancel)
        from ai_work_tasks.runtime import atomic, json_text
        self.assertEqual(ws.setup(), dict(role='', role_locked=False, roles=['product', 'ui', 'dev', 'qa'],
                                         zentao=False, gitlab=False, ready=False))
        ws.action('role', {'role': 'qa'})
        self.assertFalse(ws.setup()['ready'])
        # One service alone is not enough.
        (fresh / 'token.txt').write_text('t\n', encoding='utf-8')
        atomic(fresh / 'local.json', json_text(dict(gitlab_url='http://gitlab.example.test', gitlab_account='a',
                                                   gitlab_token_file='token.txt')))
        self.assertEqual({k: ws.setup()[k] for k in ('zentao', 'gitlab', 'ready')},
                         dict(zentao=False, gitlab=True, ready=False))
        with self.assertRaisesRegex(FileExistsError, '首次配置'):
            ws.action('detail', {'role': 'qa', 'key': 'zt-1'})
        # Connections may still be saved and tested while the gate is closed.
        with patch('ai_work_tasks.core.workspace_connections.ZenTao'):
            ws.action('connections-test', {'service': 'zentao'})
        self.assertEqual(ws.action('setup-state', {})['setup']['role'], 'qa')

    def test_manage_app_offers_only_the_admin_role(self):
        fresh = self.root / 'manage'
        fresh.mkdir()
        ws = Workspace(fresh, Runs(), app='manage')
        self.addCleanup(ws.runs.cancel)
        self.assertEqual(ws.setup()['roles'], ['admin'])
        with self.assertRaisesRegex(ValueError, '不属于当前产品'):
            ws.action('role', {'role': 'dev'})
        ws.action('role', {'role': 'admin'})
        self.assertEqual(ws.state(summary=True)['app'], 'manage')
        self.assertTrue(ws.role_locked())

    def test_first_load_and_http_authorization(self):
        with serving(TaskServer(0, self.root / 'client')) as server:
            def get(path):
                with urlopen(server.address + path, timeout=3) as reply:
                    return reply.read().decode()

            for path in ('/workspace','/workspace.js','/workspace.css','/daily/tasks'):
                self.assertTrue(get(path))
            first = json.loads(get('/api/workspace?summary=1'))
            self.assertEqual(first['role'], '')
            self.assertIsNone(first['library'])
            request = Request(server.address+'/api/workspace/role', data=b'{"role":"dev"}')
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 403)
            request.add_header('X-Notebook-Token', first['token'])
            with urlopen(request,timeout=3) as reply:
                self.assertEqual(reply.status, 200)
            self.assertEqual(json.loads(get('/api/workspace?summary=1'))['role'], 'dev')

    def test_work_index_uses_assigned_ids_and_explicit_project_products(self):
        fixture = ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)
        fixture.multi_product_project = True
        fixture.extra_tasks = [dict(id=23, projectID=1, assignedTo='alice', status='doing', name='无需求的任务')]
        fixture.title = '实际任务名称'
        fixture.posts, fixture.created, fixture.resolved, fixture.bug_efforts, fixture.task_comments = [], [], [], [], []
        url = f'http://127.0.0.1:{fixture.server_port}'
        self.configure(zentao=url)
        # Login file must point to the same fixture; do not contact a real server.
        (self.root / 'login.md').write_text(f'## 登录地址\n{url}\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
        before = self.store_snapshot()
        with serving(fixture):
            result = self.call('work-index')
            again = self.call('work-index')
        keys = [row['key'] for row in result['items']]
        self.assertIn('task:18', keys)
        self.assertIn('bug:77', keys)
        self.assertNotIn('task:19', keys)
        self.assertNotIn('bug:78', keys)
        self.assertEqual(keys, [row['key'] for row in again['items']])
        self.assertEqual(len(keys), len(set(keys)))
        items = {row['key']: row for row in result['items']}
        self.assertEqual(items['task:18']['product_ids'], ['3'])
        self.assertEqual(items['task:18']['relationship'], 'confirmed')
        self.assertEqual(items['task:18']['project_id'], '1')
        self.assertEqual(items['task:23']['product_ids'], [])
        self.assertEqual(items['task:23']['relationship'], 'unknown')
        self.assertEqual({g['id'] for g in result['groups']}, {'3', ''})
        self.assertCountEqual([k for g in result['groups'] for c in g['projects'] for k in c['item_keys']], keys)
        self.assertEqual(items['bug:77']['product_ids'], ['3'])
        self.assertEqual(items['bug:77']['relationship'], 'product-only')
        self.assertEqual(set(fixture.posts), {'/user-login.html'})
        self.assertEqual(before, self.store_snapshot())

    def test_project_sync_mirrors_zentao_hierarchy_and_links_tasks(self):
        """产品 → 主项目、项目 → 节点，按远端编号去重；本地配置与人工绑定不被改写。"""
        fixture = ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)
        fixture.multi_product_project = True
        fixture.title = '实际任务名称'
        fixture.posts, fixture.created, fixture.resolved, fixture.bug_efforts, fixture.task_comments = [], [], [], [], []
        url = f'http://127.0.0.1:{fixture.server_port}'
        self.configure(zentao=url)
        (self.root / 'login.md').write_text(f'## 登录地址\n{url}\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
        # A product the user bound himself, with a repository and a stack; and a task he bound to it.
        mine = self.call('profile-save', project='我的产品', product_id='3', stack='Vue', sides=['frontend'],
                         repositories=[dict(side='frontend', name='ui', path='a/ui', url='http://gitlab.example.test:6883/a/ui')])['id']
        local_task = self.create(project='本机项目')
        with serving(fixture), patch.dict(os.environ, no_proxy='127.0.0.1'):
            result = self.call('project-sync')
            again = self.call('project-sync')
            synced = self.call('sync')
        profiles = self.ws.read()['profiles']
        by_product = {p['product_id']: p for p in profiles.values() if not p.get('parent_id')}
        by_node = {p['zentao_id']: p for p in profiles.values() if p.get('parent_id')}
        # Only product #3 is verified by the story; no assigned work confirmed product #9.
        self.assertEqual(by_product['3']['id'], mine)
        self.assertEqual(by_product['3']['project'], '我的产品')
        self.assertEqual((by_product['3']['repositories'][0]['path'], by_product['3']['stack']), ('a/ui', 'Vue'))
        self.assertNotIn('auto', by_product['3'])
        self.assertNotIn('9', by_product)
        self.assertEqual(by_node['1']['project'], '研发项目')
        self.assertTrue(by_node['1']['auto'])
        self.assertEqual(by_node['1']['parent_id'], mine)
        # Syncing twice changes nothing; IDs are the dedupe key.
        self.assertEqual((len(result['created_products']), len(result['created_nodes'])), (0, 1))
        self.assertEqual((again['created_products'], again['created_nodes']), ([], []))
        self.assertEqual(len(profiles), 2)
        # The imported ZenTao task is pointed at the node for its project; the user's own task is untouched.
        self.assertEqual(synced['keys'], ['zt-18'])
        task = self.call('detail', key='zt-18')['task']
        self.assertEqual(task['profile_id'], by_node['1']['id'])
        # It resolves through that node's product, so the repository / stack inheritance is the same
        # as for any hand-bound node.
        self.assertEqual(task['stack'], 'Vue')
        own = self.call('detail', key=local_task['key'])['task']
        self.assertEqual(own['profile_id'], '')
        # ZenTao was only read: no status, hour or Bug write.
        self.assertEqual(set(fixture.posts), {'/user-login.html'})

    def store_snapshot(self):
        return sorted((str(p.relative_to(self.root)), p.read_bytes()) for p in self.root.rglob('*.json')
                      if not p.name.startswith('.'))

    def test_pipeline_and_rework(self):
        self.switch('product')
        task = self.create()
        with self.assertRaises(ValueError):
            self.call('transition', task, target='dev')
        task = self.call('transition', task, target='ui')['task']
        self.switch('ui')
        with self.assertRaises(ValueError):
            self.call('transition', task, target='dev')
        task = self.call('save', task, name=task['name'], requirement='需求', acceptance='核对结果',
                         resources=[dict(label='Figma',value='https://www.figma.com/design/demo')])['task']
        task = self.call('transition', task, target='dev')['task']
        self.switch('dev')
        with self.assertRaises(ValueError):
            self.call('transition', task, target='qa')
        task = self.call('save', task, name=task['name'], requirement='需求', acceptance='核对结果',
                         evidence='检查页面', cases=[dict(title='核对结果',status='pending')])['task']
        task = self.call('transition', task, target='qa')['task']
        self.switch('qa')
        with self.assertRaises(ValueError):
            self.call('transition', task, target='release')
        with self.assertRaises(ValueError):
            self.call('transition', task, target='dev')
        task = self.call('transition', task, target='dev', note='补充边界条件')['task']
        self.assertEqual(task['cases'][0]['status'], 'pending')
        self.assertIn('补充边界条件', task['history'][0]['text'])

    def test_attachments_revision_and_archive(self):
        task = self.create()
        body = dict(role='dev', key=task['key'], revision=task['revision'])
        with self.assertRaises(ValueError):
            self.ws.upload(body, BytesIO(b'abc'), 3, '../bad')
        current = self.ws.upload(body, BytesIO(b'abc'), 3, '资料.md')['task']
        with self.assertRaises(FileExistsError):
            self.call('archive',task)
        file = current['attachments'][0]
        self.assertEqual(self.ws.attachment(task['key'], file['id']).read_bytes(), b'abc')
        updated = self.call('attachment-remove', current, id=file['id'])['task']
        self.assertEqual(updated['attachments'], [])
        self.assertEqual(next((self.root/'清理备份').rglob('资料.md')).read_bytes(), b'abc')
        archived = self.call('archive', updated)['task']
        with self.assertRaises(ValueError):
            self.call('save', archived, name='不能修改')
        self.assertFalse(self.call('restore',archived)['task']['archived'])
        summary = self.ws.state(summary=True)
        self.assertIsNone(summary['library'])
        self.assertNotIn('requirement',summary['tasks'][0])

    def test_archify_task_skill_is_opt_in_and_can_be_restored(self):
        rules = self.call('skills')['skills']
        skill = next(row for row in rules if row['id'] == 'archify')
        self.assertNotIn('archify.mjs', self.call('preview', self.create())['prompt'])
        task = self.create(selected=['archify'])
        self.assertIn(skill['content'], self.call('preview', task)['prompt'])
        removed = self.call('skill-delete', id='archify', version=skill['version'])
        with self.assertRaisesRegex(ValueError, '已移除'):
            self.call('preview', task)
        archived = next(row for row in removed['deleted'] if row['id'] == 'archify')
        self.call('skill-restore', id='archify', version=archived['version'])
        self.assertIn('archify.mjs', self.call('preview', task)['prompt'])

    def test_shared_rules_and_preview_seal(self):
        shared = self.root / 'team'
        shared.mkdir()
        state = self.call('skills-directory', directory=str(shared))
        self.assertFalse(list(shared.iterdir()))
        skill = state['skills'][0]
        task = self.create(selected=[skill['id']])
        preview = self.call('preview', task)
        self.assertIn(skill['content'], preview['prompt'])
        changes = dict(id=skill['id'],version=skill['version'],name='规范',description='用途',content='新版内容')
        state = self.call('skill-save', **changes)
        with self.assertRaises(FileExistsError):
            self.call('skill-save', **changes)
        with self.assertRaises(FileExistsError):
            self.call('launch', task, seal=preview['seal'])
        self.assertIn('新版内容', self.call('preview', task)['prompt'])
        state = self.call('skill-delete', id=skill['id'],version=state['skills'][0]['version'])
        self.assertEqual(len(state['deleted']), 1)
        state = self.call('skill-restore', id=skill['id'],version=state['deleted'][0]['version'])
        self.assertEqual(state['skills'][0]['content'],'新版内容')
        self.switch('qa')
        self.assertNotIn('新版内容',self.call('preview',task)['prompt'])

    def test_task_labels_validate_and_shape_the_prompt(self):
        # No label = plain task, nothing extra in the prompt.
        plain = self.create()
        self.assertEqual((plain['labels'], '## 任务标签' in self.call('preview', plain)['prompt']), ([], False))
        # Unknown labels and the dev / bug pair are rejected; optimize combines with either or stands alone.
        with self.assertRaises(ValueError):
            self.create(labels=['urgent'])
        with self.assertRaises(ValueError):
            self.create(labels=['dev', 'bug'])
        dev = self.create(labels=['dev', 'optimize'])
        bug = self.create(labels=['bug'])
        self.assertEqual((dev['labels'], bug['labels']), (['dev', 'optimize'], ['bug']))
        # Order is normalised so the same set always reads the same (each save feeds the next revision).
        bug = self.call('save', bug, name='修复', labels=['bug'])['task']
        self.assertEqual(bug['labels'], ['bug'])
        # The rules of the chosen labels — and only those — are injected into the AI prompt.
        dev_prompt, bug_prompt = self.call('preview', dev)['prompt'], self.call('preview', bug)['prompt']
        self.assertIn('## 任务标签 · 开发、优化', dev_prompt)
        self.assertIn(LABEL_RULES['dev'], dev_prompt)
        self.assertIn(LABEL_RULES['optimize'], dev_prompt)
        self.assertNotIn(LABEL_RULES['bug'], dev_prompt)
        self.assertIn('## 任务标签 · 修 Bug', bug_prompt)
        self.assertIn(LABEL_RULES['bug'], bug_prompt)
        self.assertNotIn(LABEL_RULES['dev'], bug_prompt)
        # Saving without ``labels`` keeps what the task had (other edits do not wipe the label).
        self.assertEqual(self.call('save', bug, name='改名')['task']['labels'], ['bug'])
        # Labels are exposed in the task list summary.
        self.assertIn(bug['key'], [t['key'] for t in self.ws.state(summary=True)['tasks'] if t.get('labels')])

    def test_bug_fix_task_binds_zentao_bug_and_steps_in_order(self):
        # Only a task labelled ``bug`` may bind a ZenTao Bug.
        plain = self.create()
        with self.assertRaisesRegex(ValueError, '修 Bug'):
            self.call('bug-bind', plain, bug='77')
        task = self.create(labels=['bug'], tool='cli')
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'), \
             patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')), \
             patch.object(self.ws, 'inspect', return_value={'head': 'abc123', 'status': '', 'stat': '', 'issue': ''}):
            task = self.call('save', task, name='本机任务', tool='cli', local_path='/tmp/bugfix-repo')['task']
            fixture.posts, fixture.title, fixture.created, fixture.resolved = [], '上游标题', [], []
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            self.unconfigured()
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
            self.reopen_gate()
            # Bind by id and by detail link; the task is renamed after the Bug.
            result = self.call('bug-bind', task, bug=address + '/bug-view-77.html')
            task = result['task']
            self.assertEqual(result['bug']['title'], '登录后白屏')
            self.assertEqual((result['bug']['severity'], result['bug']['status'], result['bug']['opened_by']),
                             ('严重', '激活', '鲍勃'))
            self.assertEqual(result['bug']['upstream_links'], ['https://zentao.test/file/77.png'])
            self.assertEqual(task['bugfix']['bug'], '77')
            self.assertEqual(task['bugfix']['step'], 'triage')
            self.assertTrue(task['name'].startswith('修复 Bug #77'))
            self.assertIn('已关联禅道 Bug #77', task['history'][0]['text'])
            # Steps must run in order: no skipping ahead.
            with self.assertRaisesRegex(ValueError, '请先完成「定位分析」'):
                self.call('bug-step', task, step='commit')
            with self.assertRaisesRegex(ValueError, '请选择有效的修复步骤'):
                self.call('bug-step', task, step='deploy')
            # Triage starts the local AI (mocked) with the Bug and the step rule in the prompt.
            launched = {}
            with patch.object(self.ws.runs, 'start', side_effect=lambda item, role, text, kind='task': launched.update(text=text, kind=kind, role=role)), \
                 patch('ai_work_tasks.workbench.workspace.ai.launch_desktop', return_value='已请求打开 Codex'):
                done = self.call('bug-step', task, step='triage')['task']
            self.assertEqual(launched['kind'], 'bug:triage')
            self.assertIn('修复禅道 Bug #77', launched['text'])
            self.assertIn('只读分析', launched['text'])
            self.assertIn('输入账号密码后', launched['text'])
            # The AI's report is reviewed before it becomes the step's record; triage feeds the evidence.
            with self.assertRaisesRegex(ValueError, '没有返回可采纳的结果'):
                self.call('bug-accept', done, result='   ')
            accepted = self.call('bug-accept', done, result='根因：token 过期后未跳转登录页，router 守卫抛错。')['task']
            self.assertEqual(accepted['bugfix']['step'], 'fix')
            self.assertEqual([r['step'] for r in accepted['bugfix']['records']], ['triage'])
            self.assertIn('token 过期', accepted['evidence'])
            # The fix prompt carries the confirmed root cause.
            with patch.object(self.ws.runs, 'start', side_effect=lambda item, role, text, kind='task': launched.update(text=text)):
                fixed = self.call('bug-step', accepted, step='fix')['task']
            self.assertIn('已确认的根因分析', launched['text'])
            self.assertIn('不要执行 Git 提交', launched['text'])
            fixed = self.call('bug-accept', fixed, result='已修改 router/index.js 的守卫逻辑；npm test 通过。')['task']
            self.assertEqual(fixed['bugfix']['step'], 'commit')
            # Committing without any code change since the step's baseline is refused.
            with patch('ai_work_tasks.workbench.workspace.commit_step', return_value=''), \
                 self.assertRaisesRegex(ValueError, '没有代码改动'):
                self.call('bug-step', fixed, step='commit')
            # Resolve writes the record back to ZenTao and finishes the steps.
            result = self.call('bug-resolve', fixed, comment='根因：守卫未处理 token 过期。\n改动：router/index.js。\n验证：登录过期后正确跳转。', resolvedBuild='2.3.1')
            task = result['task']
            self.assertEqual(task['bugfix']['step'], 'done')
            self.assertEqual(task['bugfix']['records'][-1]['step'], 'resolve')
            sent = fixture.resolved[0]
            self.assertEqual((sent['resolution'], sent['resolvedBuild'], sent['assignedTo']), ('fixed', '2.3.1', ''))
            self.assertIn('router/index.js', sent['comment'])
            self.assertEqual(task['summary']['bug'] if 'summary' in task else task['bug'], '77')
            # A finished fix cannot be stepped again.
            with self.assertRaisesRegex(ValueError, '已全部完成'):
                self.call('bug-step', task, step='commit')

    def test_bug_fix_commit_only_takes_changes_since_the_step_baseline(self):
        # A real repository: unrelated work committed before the step must stay untouched, and the
        # commit message carries the Bug id.
        repo = self.root / 'repo'
        repo.mkdir()
        git(repo, 'init', '-q', '-b', 'main')
        git(repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'base')
        base = git(repo, 'rev-parse', 'HEAD').strip()
        (repo / 'unrelated.txt').write_text('already dirty before the step', encoding='utf-8')
        message = commit_step(repo, base, 'fix(bug #77): 登录后白屏')
        # The unrelated file was not part of the diff from baseline, but it is untracked: it IS
        # picked up. That is intended — the commit step shows the user the file list first.
        self.assertTrue(message)
        self.assertIn('fix(bug #77)', git(repo, 'log', '-1', '--format=%s'))
        self.assertEqual(git(repo, 'show', '--name-only', '--format=', 'HEAD').strip(), 'unrelated.txt')
        # Nothing new since the baseline: nothing to commit.
        self.assertEqual(commit_step(repo, git(repo, 'rev-parse', 'HEAD').strip(), 'x'), '')

    def test_profile_revision_and_delete(self):
        self.call('profile-save', project='项目',release='2.0',stack='Python',tool='cli',model='local')
        current = self.ws.state(summary=True)['profiles'][0]
        with self.assertRaises(ValueError):
            self.call('profile-save', project='项目',release='2.0')
        self.call('profile-save', **dict(current, stack='Java'))
        with self.assertRaises(FileExistsError):
            self.call('profile-delete', **current)
        self.call('profile-delete', **self.ws.state(summary=True)['profiles'][0])
        self.assertFalse(self.ws.state(summary=True)['profiles'])

    def test_main_and_sub_projects(self):
        main = self.call('profile-save', project='SACP', stack='Vue', branch='dev')['id']
        # A main project registers repositories only; the branch it posted is not kept.
        self.assertEqual(self.ws.read()['profiles'][main]['branch'], '')
        sub = self.call('profile-save', project='智算一体化', release='2.3', parent_id=main, zentao_id='7')['id']
        profiles = self.ws.read()['profiles']
        self.assertEqual((profiles[sub]['parent_id'], profiles[main].get('parent_id', '')), (main, ''))
        # No third level, no self parent, no unknown parent.
        with self.assertRaises(ValueError):
            self.call('profile-save', project='三级', parent_id=sub)
        with self.assertRaises(ValueError):
            self.call('profile-save', **dict(profiles[main], parent_id=main))
        with self.assertRaises(ValueError):
            self.call('profile-save', project='孤儿', parent_id='missing')
        # Same name is fine under a different parent.
        self.call('profile-save', project='智算一体化', release='2.3', parent_id='')
        # A main project with children cannot be removed; the sub project can.
        with self.assertRaises(ValueError):
            self.call('profile-delete', **profiles[main])
        self.call('profile-delete', **profiles[sub])
        # Sub project inherits unset fields from the main project; its own branch is kept (branches are per sub project / task).
        sub = self.call('profile-save', project='智算一体化', parent_id=main, zentao_id='7', branch='dev')['id']
        task = self.call('save', name='子项目任务', profile_id=sub)['task']
        self.assertEqual((task['stack'], task['branch']), ('Vue', 'dev'))
        # A pasted ZenTao project link is reduced to its numeric id.
        linked = self.call('profile-save', project='链接子项', parent_id=main,
                           zentao_id='http://hpczentao.sugon.com/project-task-831-unclosed.html')
        self.assertEqual(self.ws.read()['profiles'][linked['id']]['zentao_id'], '831')
        with self.assertRaises(ValueError):
            self.call('profile-save', project='坏链接', parent_id=main, zentao_id='not-a-project')
        # The hierarchy mirrors ZenTao: the product (main project) binds a ZenTao product, the
        # execution (sub project) binds a ZenTao execution and never carries a product of its own.
        sap = self.call('profile-save', project='SACP 平台', stack='Vue',
                        product_id='http://zentao.test/product-browse-3.html')['id']
        self.assertEqual(self.ws.read()['profiles'][sap]['product_id'], '3')
        node = self.call('profile-save', project='SACP 2.3', parent_id=sap, zentao_id='832', product_id='9')['id']
        stored = self.ws.read()['profiles'][node]
        self.assertEqual((stored['product_id'], stored['execution_id']), ('', '832'))
        other = self.call('profile-save', project='别的产品')['id']
        with self.assertRaisesRegex(ValueError, '禅道产品已绑定'):
            self.call('profile-save', project=other, product_id='3')
        with self.assertRaisesRegex(ValueError, '禅道产品编号'):
            self.call('profile-save', project=other, product_id='abc')
        # A file written before products existed gains ``product_id`` on read, without touching the disk.
        from ai_work_tasks.runtime import atomic, json_text
        local = self.ws.read()
        del local['profiles'][other]['product_id']
        atomic(self.root / 'workspace.json', json_text(local))
        self.assertEqual(self.ws.read()['profiles'][other]['product_id'], '')
        # Multiple code roots and the AI tool preference are device-level settings.
        roots = self.call('connections-save', git_roots=[str(self.root), str(self.root.parent)],
                          tool_order=['cursor', 'codex'])['settings']
        self.assertEqual((roots['git_roots'], roots['git_root'], roots['tool_order']),
                         ([str(self.root), str(self.root.parent)], str(self.root), ['cursor', 'codex']))
        with self.assertRaises(ValueError):
            self.call('connections-save', git_roots=['/definitely/not/here'])
        with self.assertRaises(ValueError):
            self.call('connections-save', tool_order=['nonsense'])

    def test_project_inheritance_and_weekly_hours(self):
        with patch('ai_work_tasks.workbench.workspace.local_project', return_value=(self.root, self.root, '')):
            self.call('defaults-save', stack='Vue', local_path=str(self.root), tool='cursor', branch='dev')
        pid = self.call('profile-save', project='平台', zentao_id='42', branch='dev')['id']
        project = self.ws.read()['profiles'][pid]
        # Branches live on sub projects / tasks / personal defaults, never on a main project.
        self.assertEqual(project['branch'], '')
        self.call('story-save', id=pid, revision=project['revision'], title='查询', requirement='按名称筛选',
                  acceptance='可清空')
        story = self.ws.read()['profiles'][pid]['stories'][0]
        task = self.call('save', name='实现页面', profile_id=pid, story_id=story['id'], tool='cli')['task']
        self.assertEqual((task['requirement'], task['stack'], task['tool']), ('按名称筛选', 'Vue', 'cli'))
        self.assertIn('可清空', self.call('preview', task)['prompt'])
        defaults = self.ws.read()['defaults']
        self.call('defaults-save', revision=defaults['revision'], stack='Java', tool='codex', branch='dev',
                  backend=dict(branch='master'))
        refreshed = self.call('detail', key=task['key'])['task']
        self.assertEqual((refreshed['stack'], refreshed['tool']), ('Java', 'cli'))
        data = {}
        week = self.ws.store.week(data, now().date())
        week['tasks']['80'] = dict(id='80', name='本周任务', project='平台一期', project_id='42', active=True)
        self.ws.store.write(data)
        project = self.ws.read()['profiles'][pid]
        with patch('ai_work_tasks.workbench.workspace.local_project', return_value=(self.root, self.root, '')):
            self.call('profile-save', **dict(project, local_path=str(self.root)))
        daily = self.ws.store.state()
        self.assertFalse(daily['generation_blockers'])
        self.assertEqual(daily['tasks'][0]['local_path'], str(self.root))
        self.assertEqual(self.call('detail', key='zt-80')['task']['branch'], 'dev')
        self.assertNotIn('local_path', self.ws.store.task_for(self.ws.store.read(), now().date(), '80'))

    def test_task_schedule_comes_from_zentao_until_overridden_locally(self):
        data = {}
        week = self.ws.store.week(data, now().date())
        week['tasks']['81'] = dict(id='81', name='排期任务', project='平台', project_id='42', active=True,
                                  start='2026-12-21 09:00:00', deadline='2026-12-27 18:00:00')
        self.ws.store.write(data)
        # ZenTao's estStarted / deadline are the default window; nothing is stored locally yet.
        task = self.call('detail', key='zt-81')['task']
        self.assertEqual((task['start'], task['end']), ('2026-12-21', '2026-12-27'))
        self.assertEqual((task['zentao_start'], task['zentao_end']), ('2026-12-21', '2026-12-27'))
        self.assertNotIn('start', self.ws.store.task_for(self.ws.store.read(), now().date(), '81').get('workspace', {}))
        # A local view wins once saved; the ZenTao dates stay available for 从禅道获取.
        task = self.call('save', task, start='2026-12-23', end='2026-12-25')['task']
        self.assertEqual((task['start'], task['end']), ('2026-12-23', '2026-12-25'))
        self.assertEqual((task['zentao_start'], task['zentao_end']), ('2026-12-21', '2026-12-27'))
        # Dates must be well-formed and in order.
        with self.assertRaisesRegex(ValueError, '日期'):
            self.call('save', task, start='2026/12/23')
        with self.assertRaisesRegex(ValueError, '早于'):
            self.call('save', task, start='2026-12-26', end='2026-12-24')

    def test_gitlab_repository_list_reports_missing_credentials_instead_of_failing(self):
        from ai_work_tasks.tasks.work_task_plan import gitlab_repositories
        # No token anywhere: the endpoint must answer with a hint, not drop the connection.
        with patch('ai_work_tasks.tasks.work_task_plan.gitlab_api', return_value=None):
            result = gitlab_repositories(self.root, refresh=True)
        self.assertEqual(result['projects'], [])
        self.assertIn('GitLab', result['warnings'][0])

    def test_gitlab_repository_list_merges_local_checkouts(self):
        from ai_work_tasks.tasks.work_task_plan import gitlab_repositories
        (self.root / 'client-repo').mkdir()
        rows = [{'id': 1, 'name': 'sacp-ui', 'path_with_namespace': 'aui/sacp-ui', 'web_url': 'http://gl/aui/sacp-ui',
                 'default_branch': 'master'},
                {'id': 2, 'name': 'other', 'path_with_namespace': 'x/other', 'web_url': 'http://gl/x/other'}]

        def api(path):
            if path == 'user':
                return {'username': 'yangshd'}
            return rows if path.startswith('projects') else []
        with patch('ai_work_tasks.tasks.work_task_plan.gitlab_api', return_value=api), \
                patch('ai_work_tasks.tasks.work_task_plan.local_checkouts', return_value={'aui/sacp-ui': '/code/sacp-ui'}):
            result = gitlab_repositories(self.root, refresh=True)
        self.assertEqual(result['account'], 'yangshd')
        # Repositories with a local checkout sort first so they are quick to pick.
        self.assertEqual([p['path'] for p in result['projects']], ['aui/sacp-ui', 'x/other'])
        self.assertEqual(result['projects'][0]['local_path'], '/code/sacp-ui')
        self.assertEqual(result['projects'][1]['local_path'], '')

    def test_missing_required_fields_are_listed_for_projects_and_tasks(self):
        # A main project with both sides but only a frontend repository is missing the backend one.
        with patch('ai_work_tasks.workbench.workspace.local_project', return_value=(self.root, self.root, '')):
            pid = self.call('profile-save', project='平台', sides=['frontend', 'backend'],
                            repositories=[dict(id='fe', side='frontend', name='ui', path='g/ui', url='http://gl/g/ui',
                                               local_path=str(self.root), branch='', note='')])['id']
        self.assertEqual({p['id']: p['missing'] for p in self.ws.state(summary=True)['profiles']}[pid], ['后端仓库'])
        # A sub project inherits the parent's repositories, so it is complete once it has a ZenTao id.
        sid = self.call('profile-save', project='平台一期', parent_id=pid, zentao_id='42')['id']
        profiles = {p['id']: p for p in self.ws.state(summary=True)['profiles']}
        self.assertEqual(profiles[sid]['missing'], [])
        # Without the ZenTao binding the sub project is incomplete.
        self.call('profile-save', **dict(profiles[sid], revision=profiles[sid]['revision'], zentao_id=''))
        profiles = {p['id']: p for p in self.ws.state(summary=True)['profiles']}
        self.assertEqual(profiles[sid]['missing'], ['禅道节点'])
        # Restore the ID for the task assertions below. A matching title is not a binding.
        self.call('profile-save', **dict(profiles[sid], zentao_id='42'))
        # Tasks: a label, a window and a project are required; a 修 Bug task also needs the Bug.
        data = {}
        week = self.ws.store.week(data, now().date())
        week['tasks']['90'] = dict(id='90', name='新任务', project='平台', project_id='42', active=True, status='doing')
        week['tasks']['91'] = dict(id='91', name='修 Bug', project='平台', project_id='42', active=True, status='doing',
                                  start='2026-12-21 09:00:00', workspace={'labels': ['bug']})
        week['tasks']['92'] = dict(id='92', name='已完成', project='平台', project_id='42', active=True, status='done')
        self.ws.store.write(data)
        tasks = {t['id']: t for t in self.ws.state(summary=True)['tasks']}
        # ZenTao task #90 is matched to the sub project by its project id, so only the local fields are missing.
        self.assertEqual(tasks['90']['missing'], ['任务标签', '开始日期', '结束日期'])
        self.assertEqual(tasks['91']['missing'], ['结束日期', '禅道 Bug'])
        # Finished tasks are complete by definition; nothing to nag about.
        self.assertEqual(tasks['92']['missing'], [])

    def test_project_sides_split_frontend_and_backend_configuration(self):
        # Legacy projects have no ``sides``: they count as frontend-only and keep working.
        legacy = self.call('profile-save', project='旧项目', stack='Vue')['id']
        self.assertEqual(self.ws.read()['profiles'][legacy]['sides'], ['frontend'])
        self.assertEqual(self.call('save', name='旧任务', profile_id=legacy)['task']['side'], 'frontend')

        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            full = self.call('profile-save', project='全栈', sides=['frontend', 'backend'], stack='Vue',
                             local_path='/tmp/web', gitlab='http://git.example.test/a/web', branch='dev',
                             backend=dict(stack='Java', rules='ACX 约定', repos=[
                                 dict(name='acx-auth', local_path='/tmp/acx-auth', branch='1.0/dev'),
                                 dict(name='acx-gateway', gitlab='http://git.example.test/a/gateway'),
                                 dict(name='空行')]))['id']
            project = self.ws.read()['profiles'][full]
            self.assertEqual(project['sides'], ['frontend', 'backend'])
            # A main project registers repositories only: branches posted for it are dropped.
            self.assertEqual((project['branch'], [r.get('branch') for r in project['backend']['repos']]),
                             ('', [None, None, None]))
            self.assertEqual([r['name'] for r in project['backend']['repos']], ['acx-auth', 'acx-gateway', '空行'])
            # Invalid input is rejected as a whole.
            with self.assertRaises(ValueError):
                self.call('profile-save', project='坏', sides=['mobile'])
            with self.assertRaises(ValueError):
                self.call('profile-save', **dict(project, revision=project['revision'],
                                                 backend=dict(repos=[dict(local_path='/tmp/a'), dict(local_path='/tmp/a')])))

        # Personal defaults no longer carry a backend side: branches belong to sub projects and tasks.
        self.call('defaults-save', revision=self.ws.read().get('defaults', {}).get('revision'), stack='Vue', tool='codex')
        self.assertNotIn('backend', self.ws.read()['defaults'])
        # Sub projects choose a branch per side; everything else comes from the main project.
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            sub = self.call('profile-save', project='全栈 2.3', parent_id=full, branch='feature/x',
                            backend=dict(repos=[dict(branch='1.0/sub'), dict(branch='')]))['id']
            self.assertEqual(self.ws.read()['profiles'][sub]['branch'], 'feature/x')
            self.assertEqual([r['branch'] for r in self.ws.read()['profiles'][sub]['backend']['repos']], ['1.0/sub', ''])

        # Frontend task sees the frontend checkout; backend task picks one of the repositories.
        front = self.call('save', name='页面', profile_id=full, side='frontend')['task']
        back = self.call('save', name='鉴权接口', profile_id=full, side='backend', repo_index=1)['task']
        gate = self.call('save', name='网关接口', profile_id=full, side='backend', repo_index=0)['task']
        self.assertEqual((front['stack'], front['local_path'], front['gitlab']), ('Vue', '/tmp/web', 'http://git.example.test/a/web'))
        self.assertEqual((back['stack'], back['rules'], back['local_path'], back['gitlab']),
                         ('Java', 'ACX 约定', '', 'http://git.example.test/a/gateway'))
        # The backend repository name never leaks into the task's own name (regression).
        self.assertEqual((back['name'], gate['name'], gate['repo_name']), ('鉴权接口', '网关接口', 'acx-auth'))
        # Branches: repo rows on the main project are ignored and the personal defaults carry none,
        # so a main-project backend task has no branch until a sub project or the task names one.
        self.assertEqual((gate['local_path'], gate['branch'], back['branch']), ('/tmp/acx-auth', '', ''))
        # Sub project tasks take the branch of that sub project (per repository), tasks may still override.
        sub_front = self.call('save', name='子页面', profile_id=sub, side='frontend')['task']
        sub_gate = self.call('save', name='子网关', profile_id=sub, side='backend', repo_index=0)['task']
        sub_other = self.call('save', name='子其他', profile_id=sub, side='backend', repo_index=1)['task']
        overridden = self.call('save', name='子覆盖', profile_id=sub, side='backend', repo_index=0, branch='hotfix')['task']
        self.assertEqual((sub_front['branch'], sub_gate['local_path'], sub_gate['branch'], sub_other['branch'], overridden['branch']),
                         ('feature/x', '/tmp/acx-auth', '1.0/sub', '', 'hotfix'))
        # The sub project's backend block only carries branches, so stack / rules must still come
        # from the main project (regression: a non-empty ``backend`` used to shadow the parent's).
        self.assertEqual((sub_gate['stack'], sub_gate['rules']), ('Java', 'ACX 约定'))
        # Placeholder rows (name only) are kept in settings but never offered to tasks.
        self.assertEqual([r['name'] for r in gate['repos']], ['acx-auth', 'acx-gateway'])
        # A side the project does not configure falls back to its first side; index is clamped.
        wrong = self.call('save', name='越界', profile_id=full, side='frontend', repo_index=9)['task']
        self.assertEqual((wrong['side'], wrong['repo_index']), ('frontend', 0))
        only = self.call('save', name='旧项目后端', profile_id=legacy, side='backend')['task']
        self.assertEqual(only['side'], 'frontend')
        # The AI prompt carries the configuration of the chosen side only.
        self.assertIn('## 技术栈\nJava', self.call('preview', back)['prompt'])
        self.assertNotIn('/tmp/web', self.call('preview', back)['prompt'])
        self.assertIn('/tmp/web', self.call('preview', front)['prompt'])
        self.assertNotIn('acx-auth', self.call('preview', front)['prompt'])
        # Deselecting the backend drops its data rather than hiding it; the frontend checkout stays.
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            self.call('profile-save', **dict(project, revision=project['revision'], sides=['frontend']))
        trimmed = self.ws.read()['profiles'][full]
        self.assertEqual((trimmed['sides'], trimmed.get('backend')), (['frontend'], {}))
        self.assertEqual((trimmed['local_path'], trimmed['gitlab']), ('/tmp/web', 'http://git.example.test/a/web'))

    def test_frontend_repository_index_follows_product_sub_project_and_task(self):
        """A product with several frontend repositories: the task's ``repo_index`` picks the checkout on
        every consumer (task form, saved task, reopened task, summary for the session page), and a sub
        project without rows of its own inherits the product's repositories untouched."""
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            product = self.call('profile-save', project='多仓产品', sides=['frontend'], stack='Vue',
                                repositories=[
                                    dict(name='主站', side='frontend', path='aui/portal', local_path='/tmp/portal',
                                         url='http://git.example.test/aui/portal', note='主站约定'),
                                    dict(name='大屏', side='frontend', path='aui/screen', local_path='/tmp/screen',
                                         url='http://git.example.test/aui/screen', note='大屏约定'),
                                    dict(name='占位', side='frontend')])['id']
            # The sub project posts no repositories of its own: it inherits the product's list as is.
            sub = self.call('profile-save', project='多仓 2.3', parent_id=product, zentao_id='9', branch='release/2.3')['id']
        profiles = self.ws.read()['profiles']
        self.assertEqual([r['name'] for r in profiles[sub]['repositories']] if profiles[sub].get('repositories') else [], [])
        # Placeholder rows are never offered; the picker lists two frontend repositories for both.
        rows = self.call('save', name='探针', profile_id=product)['task']['repos']
        self.assertEqual([r['name'] for r in rows], ['主站', '大屏'])
        # The second frontend repository is a real choice, not a silent fallback to the first one.
        first = self.call('save', name='主站页面', profile_id=product, side='frontend', repo_index=0)['task']
        second = self.call('save', name='大屏页面', profile_id=product, side='frontend', repo_index=1)['task']
        self.assertEqual((first['local_path'], first['gitlab'], first['repo_name'], first['rules']),
                         ('/tmp/portal', 'http://git.example.test/aui/portal', '主站', '主站约定'))
        self.assertEqual((second['local_path'], second['gitlab'], second['repo_name'], second['rules'], second['repo_index']),
                         ('/tmp/screen', 'http://git.example.test/aui/screen', '大屏', '大屏约定', 1))
        # Reopening the saved task keeps the choice; the summary (session page, task list) resolves the same checkout.
        reopened = self.call('detail', key=second['key'])['task']
        self.assertEqual((reopened['local_path'], reopened['repo_index'], reopened['branch']), ('/tmp/screen', 1, ''))
        summary = next(t for t in self.ws.state(summary=True)['tasks'] if t['key'] == second['key'])
        self.assertEqual((summary['local_path'], summary['side'], summary['repo_index'], len(summary['repos'])),
                         ('/tmp/screen', 'frontend', 1, 2))
        # A task on the sub project inherits the product's repositories and takes the sub project's branch.
        sub_task = self.call('save', name='子项目大屏', profile_id=sub, side='frontend', repo_index=1)['task']
        self.assertEqual((sub_task['local_path'], sub_task['gitlab'], sub_task['branch'], sub_task['repo_name']),
                         ('/tmp/screen', 'http://git.example.test/aui/screen', 'release/2.3', '大屏'))
        # A sub project may pick a branch per inherited repository by GitLab path, and add one of its own.
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            self.call('profile-save', **dict(profiles[sub], revision=profiles[sub]['revision'], repositories=[
                dict(side='frontend', path='aui/portal', branch='release/2.3-portal'),
                dict(side='frontend', path='aui/screen', branch='release/2.3-screen'),
                dict(name='子项目专属', side='frontend', path='aui/extra', local_path='/tmp/extra')]))
        chained = self.call('save', name='链式', profile_id=sub, side='frontend', repo_index=2)['task']
        # The sub project's own repository carries no branch of its own, so the sub project's default branch applies.
        self.assertEqual((chained['repo_name'], chained['local_path'], chained['branch'], len(chained['repos'])),
                         ('子项目专属', '/tmp/extra', 'release/2.3', 3))
        portal = self.call('save', name='链式首项', profile_id=sub, side='frontend', repo_index=0)['task']
        self.assertEqual((portal['repo_name'], portal['branch']), ('主站', 'release/2.3-portal'))
        # Out of range falls back to the first row and the save path clamps the stored index.
        self.assertEqual(self.call('save', name='越界', profile_id=product, side='frontend', repo_index=9)['task']['repo_index'], 1)
        # The AI prompt carries the chosen repository only — never the first one.
        prompt = self.call('preview', second)['prompt']
        self.assertIn('/tmp/screen', prompt)
        self.assertNotIn('/tmp/portal', prompt)

    def test_project_changes_are_offered_to_tasks_as_old_to_new(self):
        """A sub project edit shows on its tasks as 「项目值 → 任务值」 until the user accepts or keeps."""
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            main = self.call('profile-save', project='主项目', sides=['frontend'], stack='Vue', tool='codex',
                             model='gpt-4', local_path='/tmp/web', gitlab='http://git.example.test/a/web')['id']
            sub = self.call('profile-save', project='子项目 2.3', parent_id=main, branch='main',
                            model='gpt-4-mini')['id']
        # Two tasks on the sub project: one follows it, one carries its own branch.
        follower = self.call('save', name='跟随', profile_id=sub)['task']
        own = self.call('save', name='自带分支', profile_id=sub, branch='hotfix')['task']
        self.assertEqual((follower['branch'], follower['drift']), ('main', []))
        # The task's own branch differs from the project's: that is a difference, not an error.
        self.assertEqual([(d['field'], d['own'], d['project'], d['followed']) for d in own['drift']],
                         [('branch', 'hotfix', 'main', False)])

        # The sub project moves to another branch.
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            sub_row = self.ws.read()['profiles'][sub]
            self.call('profile-save', **dict(sub_row, revision=sub_row['revision'], branch='feature/x'))
        follower = self.call('detail', task=follower)['task']
        own = self.call('detail', task=own)['task']
        # A task without a value of its own followed the project: say so, old → new.
        self.assertEqual((follower['branch'], [(d['field'], d['own'], d['project'], d['followed']) for d in follower['drift']]),
                         ('feature/x', [('branch', 'main', 'feature/x', True)]))
        # A task with its own value still differs from the project's new value: offer the choice.
        self.assertEqual([(d['field'], d['own'], d['project'], d['followed']) for d in own['drift']],
                         [('branch', 'hotfix', 'feature/x', False)])

        # 接受: drop the task's own value; it now follows the project and nothing is left to decide.
        own = self.call('accept-project', task=own, field='branch', choice='accept')['task']
        self.assertEqual((own['branch'], own['drift']), ('feature/x', []))
        self.assertNotIn('branch', own['overrides'])
        # 保留: the task keeps its value and the row goes away until the project changes again.
        other = self.call('save', name='保留', profile_id=sub, branch='release')['task']
        other = self.call('accept-project', task=other, field='branch', choice='keep')['task']
        self.assertEqual((other['branch'], other['drift']), ('release', []))
        self.assertEqual(other['overrides']['branch'], 'release')
        # The declined row returns only when the project moves to yet another value.
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            sub_row = self.ws.read()['profiles'][sub]
            self.call('profile-save', **dict(sub_row, revision=sub_row['revision'], branch='release/2.4'))
        other = self.call('detail', task=other)['task']
        self.assertEqual([(d['field'], d['own'], d['project']) for d in other['drift']], [('branch', 'release', 'release/2.4')])
        # A followed row (no value of its own) has nothing to accept or keep: it is only information.
        follower = self.call('detail', task=follower)['task']
        with self.assertRaisesRegex(ValueError, '无需处理'):
            self.call('accept-project', task=follower, field='branch', choice='accept')
        # Unknown fields and unknown choices are refused.
        with self.assertRaisesRegex(ValueError, '配置项'):
            self.call('accept-project', task=other, field='name', choice='accept')
        with self.assertRaisesRegex(ValueError, '接受项目配置'):
            self.call('accept-project', task=other, field='branch', choice='maybe')

        # Switching the checkout through 接受 invalidates the Git baseline like a save would.
        with patch('ai_work_tasks.workbench.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            moved = self.call('save', name='目录例外', profile_id=main, local_path='/tmp/mine')['task']
        from ai_work_tasks.runtime import atomic, json_text
        local = self.ws.read()
        local['tasks'][moved['id']]['workspace']['baseline'] = 'abc123'
        atomic(self.root / 'workspace.json', json_text(local))
        moved = self.call('detail', task=moved)['task']
        self.assertEqual([(d['field'], d['own'], d['project']) for d in moved['drift']], [('local_path', '/tmp/mine', '/tmp/web')])
        moved = self.call('accept-project', task=moved, field='local_path', choice='accept')['task']
        self.assertEqual(moved['local_path'], '/tmp/web')
        self.assertNotIn('baseline', self.ws.read()['tasks'][moved['id']]['workspace'])

    def test_dashboard_address_saved_as_root_and_preserves_credentials(self):
        # Connection edits start from an unconfigured directory: switching sites while an
        # external credential file is present is refused by design.
        self.unconfigured()
        with patch('ai_work_tasks.core.workspace_connections.vault') as vault:
            result = self.call('connections-save', zentao_url='http://work.example.test/my',
                               zentao_account='alice', zentao_password='mock-password',
                               gitlab_url='http://gitlab.example.test:6883/', gitlab_account='alice')
            self.assertEqual(result['settings']['zentao_url'], 'http://work.example.test')
            self.assertEqual(result['settings']['gitlab_url'], 'http://gitlab.example.test:6883')
            self.assertTrue(result['settings']['has_password'])
            self.assertNotIn('mock-password', (self.root / 'local.json').read_text())
            self.assertNotIn('mock-password', json.dumps(result))
            for path in ('/my/', '/my.html', '/my-index.html', '/my?from=login#home'):
                result = self.call('connections-save', zentao_url='http://work.example.test' + path)
                self.assertEqual(result['settings']['zentao_url'], 'http://work.example.test')
                self.assertTrue(result['settings']['has_password'])
            vault.return_value.set_password.assert_called_once()
            vault.return_value.delete_password.assert_not_called()

    def test_keyring_secret_is_read_once_per_process_and_refreshed_after_save(self):
        """Repeated syncs reuse the cached secret so macOS Keychain does not prompt on every read."""
        from ai_work_tasks.core import workspace_connections as connections
        connections.forget_secret('zentao')
        cfg = {'zentao_keyring': 'k1', 'zentao_account': 'alice', 'zentao_url': 'http://zentao.example.test'}
        with patch('ai_work_tasks.core.workspace_connections.vault') as vault:
            vault.return_value.get_password.return_value = 'first'
            self.assertEqual(connections.stored_secret(cfg, 'zentao'), 'first')
            self.assertEqual(connections.stored_secret(cfg, 'zentao'), 'first')
            vault.return_value.get_password.assert_called_once()
            # Saving a new credential drops the cached value so the next read sees the new secret.
            self.unconfigured()
            self.call('connections-save', zentao_url='http://work.example.test', zentao_account='alice',
                      zentao_password='second', gitlab_url='http://gitlab.example.test:6883', gitlab_account='alice')
            vault.return_value.get_password.return_value = 'second'
            cfg = {'zentao_keyring': 'k2', 'zentao_account': 'alice', 'zentao_url': 'http://work.example.test'}
            self.assertEqual(connections.stored_secret(cfg, 'zentao'), 'second')
            self.assertEqual(connections.stored_secret(cfg, 'zentao'), 'second')
            self.assertEqual(vault.return_value.get_password.call_count, 2)
        connections.forget_secret('zentao')

    def test_invalid_address_identifies_service_without_saving(self):
        self.unconfigured()
        for field, value, name in (
                ('zentao_url', 'http://work.example.test/unrelated/my', '禅道'),
                ('zentao_url', 'http://alice:secret@work.example.test/my', '禅道'),
                ('zentao_url', 'http://work.example.test:invalid/my', '禅道'),
                ('gitlab_url', 'http://gitlab.example.test/my', 'GitLab'),
                ('gitlab_url', 'http://gitlab.example.test:6883/project', 'GitLab')):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, name):
                self.call('connections-save', **{field: value})
        # Nothing from the rejected request reached the configuration file.
        self.assertFalse((self.root / 'local.json').exists())

    def unconfigured(self):
        """Drop the pretend setup so connection-saving tests start from a clean directory."""
        for name in ('local.json', 'login.md', 'token.txt'):
            (self.root / name).unlink(missing_ok=True)

    def reopen_gate(self, gitlab=True):
        """Mark GitLab configured again after a test saved its own ZenTao URL (password via env)."""
        from ai_work_tasks.runtime import atomic, json_text
        if not gitlab:
            return
        (self.root / 'token.txt').write_text('mock-token\n', encoding='utf-8')
        cfg = json.loads((self.root / 'local.json').read_text(encoding='utf-8')) if (self.root / 'local.json').exists() else {}
        cfg.update(gitlab_url='http://gitlab.example.test:6883', gitlab_account='alice', gitlab_token_file='token.txt',
                   agents={'codex': True, 'cursor': True})
        atomic(self.root / 'local.json', json_text(cfg))

    def test_project_finish_archive_and_task_delete(self):
        main = self.call('profile-save', project='SACP', stack='Vue')['id']
        sub = self.call('profile-save', project='智算一体化', release='2.3', parent_id=main)['id']
        task = self.create(profile_id=sub)
        # Sub project cannot finish while a bound task is open.
        with self.assertRaisesRegex(ValueError, '请先完结相关绑定任务'):
            self.profile_action('profile-finish', sub)
        # Main project archives only when its sub projects' tasks are done too.
        with self.assertRaisesRegex(ValueError, '请先完结相关绑定任务'):
            self.profile_action('profile-archive', main)
        with self.assertRaisesRegex(ValueError, '归档只用于主项目'):
            self.profile_action('profile-archive', sub)
        with self.assertRaisesRegex(ValueError, '子项目才需要完结'):
            self.profile_action('profile-finish', main)
        # Detach the task, then both operations succeed.
        self.call('task-delete', task)
        self.assertEqual(self.profile_action('profile-finish', sub)['status'], 'done')
        self.assertEqual(self.profile_action('profile-archive', main)['status'], 'archived')
        self.assertEqual(self.profile_action('profile-reopen', sub)['status'], '')
        # Editing a project keeps its status.
        saved = self.call('profile-save', **dict(self.ws.read()['profiles'][sub], stack='React'))
        self.assertEqual(self.ws.read()['profiles'][saved['id']]['status'], '')
        # A hard delete leaves nothing behind: not in the active list and not in a recovery store.
        self.assertNotIn(task['key'], self.ws.read()['tasks'])
        self.assertNotIn('removed_tasks', self.ws.read())
        with self.assertRaisesRegex(ValueError, '任务已移出工作台'):
            self.call('task-delete', task)

    def test_create_task_in_zentao(self):
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            fixture.posts = []
            fixture.title = '上游标题'
            fixture.created = []
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            self.unconfigured()
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
            self.reopen_gate()
            form = self.call('zentao-form', project='831')
            self.assertEqual(form['modules']['4135'], '/统一监控')
            with self.assertRaisesRegex(ValueError, '请先选择禅道项目 / 执行'):
                self.call('zentao-create', project='', name='x')
            with self.assertRaisesRegex(ValueError, '请填写任务名称'):
                self.call('zentao-create', project='831', name='')
            result = self.call('zentao-create', project='831', name='新建的禅道任务', type='devel', pri=2,
                               module='4135', estimate=8, estStarted='2026-12-14', deadline='2026-12-20')
            self.assertEqual((result['id'], result['url']), ('62720', '/task-view-62720.html'))
            sent = fixture.created[0]
            self.assertEqual((sent['name'], sent['type'], sent['pri'], sent['module'], sent['estimate']),
                             ('新建的禅道任务', 'devel', '2', '4135', '8'))
            self.assertEqual(sent['assignedTo[]'], 'alice')

    def test_create_task_for_unbound_node_binds_product_and_node(self):
        """Picking a product / execution the account may see in ZenTao but has not bound locally is
        enough to create a task: the product and node are mirrored into the local tree by remote ID
        (no duplicates on a second run), the imported task is bound to the node, and nothing requires
        a repository — the task starts without a checkout. Nothing is written to ZenTao."""
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            fixture.posts, fixture.created = [], []
            fixture.title = '上游标题'
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            self.configure(zentao=address)
            (self.root / 'login.md').write_text(f'## 登录地址\n{address}\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
            result = self.call('zentao-create', project='831', name='未绑定节点上的任务', type='devel', pri=3,
                               product='9', product_name='旧产品', execution_name='新迭代')
            self.assertEqual(result['id'], '62720')
            self.assertTrue(result['binding']['created'])
            local = self.ws.read()
            product = next(p for p in local['profiles'].values() if p.get('product_id') == '9')
            node = next(p for p in local['profiles'].values() if p.get('zentao_id') == '831')
            self.assertEqual((node['parent_id'], node['project'], node['repositories']), (product['id'], '新迭代', []))
            self.assertEqual(result['binding']['profile_id'], node['id'])
            # The imported copy is bound to the new node and has no checkout.
            detail = self.call('detail', key='zt-62720')['task']
            self.assertEqual((detail['profile_id'], detail['local_path']), (node['id'], ''))
            self.assertEqual(result['binding']['linked'], ['62720'])
            # A second task in the same node reuses the binding instead of creating a second copy.
            again = self.call('zentao-create', project='831', name='第二个任务', product='9', product_name='旧产品', execution_name='新迭代')
            self.assertFalse(again['binding']['created'])
            self.assertEqual(again['binding']['profile_id'], node['id'])
            self.assertEqual(len([p for p in self.ws.read()['profiles'].values() if p.get('zentao_id') == '831']), 1)
            # The local-only path binds the node the same way before saving.
            bound = self.call('node-bind', id='832', name='运维迭代', product='9', product_name='旧产品')
            self.assertEqual(bound['created_nodes'], [bound['profile_id']])
            self.assertEqual(self.ws.read()['profiles'][bound['profile_id']]['project'], '运维迭代')
            with self.assertRaisesRegex(ValueError, '请先选择禅道产品与项目'):
                self.call('node-bind', id='832', product='')
            with self.assertRaisesRegex(ValueError, '请先选择禅道项目 / 执行'):
                self.call('zentao-create', project='', name='x')

    def test_new_task_wizard_reads_accessible_products_and_project_level_tasks(self):
        """The wizard's two reads: every ZenTao product the account may see (not only the bound ones)
        with its executions and the local bindings, and the user's open tasks for one node — tasks
        opened directly on a project (``project_id`` only, no ``execution_id``) included."""
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, no_proxy='127.0.0.1'):
            fixture.title = '登录页开发'
            fixture.posts, fixture.created = [], []
            # Iteration tasks carry their execution: #23 belongs to execution 832 only, although its
            # project (1) is the same as execution 831's.
            fixture.extra_tasks = [dict(id=23, name='运维迭代任务', assignedTo='alice', status='doing', type='devel',
                                        projectID=1, executionID=832, deadline='2026-12-28')]
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            # configure() writes a fixed site into login.md; point it at the fixture afterwards.
            self.configure(zentao=address)
            (self.root / 'login.md').write_text(f'## 登录地址\n{address}\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
            # One product and one node are already bound locally; product 9 and execution 832 are not.
            product = self.call('profile-save', project='智算平台', product_id='3')['id']
            node = self.call('profile-save', project='智算一体化 2.3', parent_id=product, zentao_id='831')['id']
            tree = self.call('zentao-wizard-tree')
            by_id = {p['id']: p for p in tree['products']}
            self.assertEqual(set(by_id), {'3', '9'})
            self.assertEqual(by_id['3']['profile_id'], product)
            self.assertEqual([(e['id'], e['profile_id']) for e in by_id['3']['executions']], [('831', node), ('832', '')])
            # A product the account cannot see any more stays listed with its bound nodes.
            offline = self.call('profile-save', project='离线产品', product_id='77')['id']
            self.call('profile-save', project='离线节点', parent_id=offline, zentao_id='770')
            by_id = {p['id']: p for p in self.call('zentao-wizard-tree')['products']}
            self.assertIn('77', by_id)
            self.assertEqual([e['id'] for e in by_id['77']['executions']], ['770'])
            # Tasks assigned to me for the bound execution, by deadline: #18 (projectID 1, no execution)
            # is a project-level task and must be listed for node 831 as well; closed / other people's are not.
            tasks = self.call('zentao-my-open', execution='831')['tasks']
            self.assertEqual([t['id'] for t in tasks], ['20', '18', '22'])
            self.assertEqual(tasks[1]['execution_id'], '')
            self.assertEqual(self.call('zentao-my-open', product='3')['tasks'][0]['id'], '20')
            # The sibling execution of the same project sees the same project-level tasks (they belong
            # to the project), but NOT #23, which carries execution 832: an iteration task is matched
            # by its execution only, so two executions of one project never mix their tasks.
            self.assertEqual([t['id'] for t in self.call('zentao-my-open', execution='832')['tasks']], ['20', '23', '18', '22'])
            self.assertEqual([t['id'] for t in self.call('zentao-my-open', project='1')['tasks']], ['20', '18', '22'])
            # A node the account cannot resolve still lists execution-bound tasks of that execution and
            # falls back to the execution id alone for project-level tasks (none here).
            with patch.object(ZenTao, 'project_relation', side_effect=ZenTaoError('x')), \
                 patch.object(ZenTao, 'view', side_effect=ZenTaoError('x')):
                self.assertEqual([t['id'] for t in self.call('zentao-my-open', execution='832')['tasks']], ['23'])
                self.assertEqual(self.call('zentao-my-open', execution='831')['tasks'], [])
            with self.assertRaisesRegex(ValueError, '禅道项目编号无效'):
                self.call('zentao-my-open', execution='abc')
            with self.assertRaisesRegex(ValueError, '禅道产品编号无效'):
                self.call('zentao-my-open', product='abc')

    def test_delete_zentao_task_purges_every_local_trace(self):
        with patch('ai_work_tasks.core.workspace_connections.ZenTao') as client:
            remote = client.return_value
            remote.assigned.return_value = [dict(id='42')]
            remote.details.return_value = dict(id='42', name='删除我', project='项目')
            remote.worklog.return_value = []
            self.call('sync')
            task = self.call('detail', key='zt-42')['task']
            self.call('save', task, requirement='本机补充')
        # Leave traces in a weekly bucket: a draft hour row, an hour log and the task copy.
        data = self.ws.store.read()
        week = next(iter(data))
        data[week]['days'][week] = {'rows': [dict(id='r1', task_id='42', hours=100, status='draft', mode='finish', work='x')], 'note': '', 'version': 'approved'}
        data[week]['logs']['l1'] = dict(id='l1', task_id='42', date='2026-12-15', hours=2, work='x', status='written')
        self.ws.store.write(data)
        materials = self.ws.store.materials.task_directory('42')
        materials.mkdir(parents=True)
        (materials / '任务资料.md').write_text('# 42')
        self.call('task-delete', self.call('detail', key='zt-42')['task'])
        data = self.ws.store.read()
        self.assertNotIn('42', data[week]['tasks'])
        self.assertNotIn('l1', data[week]['logs'])
        self.assertEqual(data[week]['days'][next(iter(data[week]['days']))]['rows'], [])
        self.assertEqual(data[week]['days'][next(iter(data[week]['days']))]['version'], '')
        self.assertFalse(materials.exists())
        self.assertNotIn('zt-42', self.ws.read()['tasks'])
        # Only the id is remembered, so an automatic sync does not resurrect the deleted task.
        self.assertEqual(self.ws.read().get('dismissed'), ['42'])
        with patch('ai_work_tasks.core.workspace_connections.ZenTao') as client:
            remote = client.return_value
            remote.assigned.return_value = [dict(id='42', name='删除我', project='项目')]
            result = self.call('sync')
        self.assertEqual(result['keys'], [])
        self.assertNotIn('zt-42', {t['key'] for t in self.ws.state()['tasks']})

    def test_loopback_sync_preserves_configuration_and_does_not_write_upstream(self):
        self.unconfigured()
        with serving(ThreadingHTTPServer(('127.0.0.1',0),ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock',no_proxy='127.0.0.1'):
            fixture.posts=[]
            fixture.title='上游标题'
            address='http://127.0.0.1:'+str(fixture.server_port)
            self.call('connections-save',zentao_url=address+'/my',zentao_account='alice')
            self.reopen_gate()
            result=self.call('sync')
            self.assertEqual(result['keys'], ['zt-18'])
            task=self.call('detail',key='zt-18')['task']
            self.assertEqual(task['story_verify'], '通过条件')
            self.assertEqual(task['upstream_links'],['https://www.figma.com/design/demo'])
            task=self.call('save',task, design='本机补充', selected=['java'], branch='1.0/dev',
                           routes='/user',resources=[dict(label='接口',value='文档')])['task']
            fixture.title='新标题'
            self.call('sync',links='18, '+address+'/task-view-18.html')
            latest=self.call('detail',key='zt-18')['task']
            self.assertEqual(latest['name'],'新标题')
            self.assertEqual(latest['design'],'本机补充')
            self.assertEqual(latest['branch'],'1.0/dev')
            self.assertIn('需求正文', self.call('preview', latest)['prompt'])
            self.assertEqual(self.ws.store.state()['logs'][0]['hours'],2)
            self.assertEqual(self.ws.store.state()['tasks'][0]['routes'],['/user'])
            self.call('connections-save',zentao_url=address+'/my/')
            with self.assertRaisesRegex(ValueError, '更换站点'):
                self.call('connections-save',zentao_url='http://other.example.test/my')
            self.assertEqual(fixture.posts,['/user-login.html']*2)
            self.assertNotIn('mock',(self.root/'local.json').read_text())

    def test_slow_sync_allows_concurrent_edits(self):
        with patch('ai_work_tasks.core.workspace_connections.ZenTao') as client:
            remote=client.return_value
            remote.assigned.return_value=[dict(id='42')]
            remote.details.return_value=dict(id='42',name='before',project='项目')
            remote.worklog.return_value=[]
            self.call('sync')
            task=self.call('detail',key='zt-42')['task']
            done=threading.Event()

            def fetch(_key):
                def edit():
                    self.call('save',task,requirement='同步时的编辑')
                    done.set()
                threading.Thread(target=edit,daemon=True).start()
                self.assertTrue(done.wait(2),'network request must not hold the write lock')
                return dict(id='42',name='after',project='项目')

            remote.details.side_effect=fetch
            self.call('sync')
            latest=self.call('detail',key='zt-42')['task']
            self.assertEqual(latest['name'],'after')
            self.assertEqual(latest['requirement'],'同步时的编辑')

    def test_dev_launch_needs_project_review_and_clean_handoff(self):
        task = self.create(tool='cli', selected=['vue'])
        with self.assertRaisesRegex(ValueError, '本地代码目录'):
            self.call('launch', task, seal=self.call('preview', task)['seal'])
        with patch('ai_work_tasks.workbench.workspace.local_project', return_value=(self.root, self.root, '')):
            task = self.call('save', task, name='开发任务', tool='cli', local_path=str(self.root),
                             branch='main', requirement='开发页面', acceptance='验收', evidence='已检查',
                             selected=['vue'])['task']
        preview = self.call('preview', task)
        with patch.object(self.ws.runs, 'start') as start, patch.object(self.ws, 'inspect') as inspect:
            with self.assertRaises(FileExistsError):
                self.call('launch', task, seal='stale')
            start.assert_not_called()
            inspect.return_value = {'head': 'a' * 40, 'issue': ''}
            task = self.call('launch', task, seal=preview['seal'])['task']
            start.assert_called_once()
            self.assertEqual(start.call_args.args[1:], ('dev', preview['prompt']))
            self.assertEqual(task['baseline'], 'a' * 40)
            inspect.return_value = {'head': 'a' * 40, 'issue': 'trailing whitespace'}
            with self.assertRaisesRegex(ValueError, 'Git 检查'):
                self.call('transition', task, target='qa')

    def test_cli_uses_reviewed_input_and_preserves_result_only_in_memory(self):
        self.switch('qa')
        task=self.create(tool='cli',model='test-model')
        seal=self.call('preview',task)['seal']
        script=self.root/'fake-cli.py'
        script.write_text("""import pathlib, sys
assert sys.argv[1] == 'exec'
assert 'read-only' in sys.argv and 'test-model' in sys.argv
assert '展示用户' in sys.stdin.buffer.read().decode()
pathlib.Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text('用例一',encoding='utf-8')
""",encoding='utf-8')
        with patch('ai_work_tasks.integrations.workspace_ai.codex_command',return_value=[sys.executable,str(script),'app-server']):
            self.call('launch',task,seal=seal)
            for _ in range(100):
                job=self.call('runs')['runs'][0]
                if job['state']!='running':
                    break
                time.sleep(.03)
        self.assertEqual(job['state'],'finished')
        self.assertEqual(job['result'],'用例一')
        self.assertNotIn('用例一',self.ws.path.read_text(encoding='utf-8'))

    def _competence_fixture(self):
        """Two roles, three people, two projects: the shape ZenTao's scoring endpoint returns.

        Mirrors the real payload: users carry ``roleCode``; ``roleWithUsers`` is keyed by role
        name and holds ``{roleCode, config}``; each role has its own metric set, including
        reference metrics with weight 0 that must still be shown.
        """
        def metric(value, score):
            return dict(value=value, score=score, scoreStatus='scored')
        config = {'Development': {'TaskCompletionPerUnitTime': {'Weight': .3, 'Dimension': '效率与产出', 'DisplayName': '单位时间任务完成率', 'Unit': ''},
                                 'TaskOnTimeCompletionRate': {'Weight': .2, 'Dimension': '效率与产出', 'DisplayName': '任务按时完成率', 'Unit': '%'},
                                 'CodingDefectRate': {'Weight': .3, 'Dimension': '质量', 'DisplayName': '代码缺陷密度', 'Direction': 'Negative'},
                                 'AIAssistedTaskRate': {'Weight': .2, 'Dimension': 'AI应用', 'DisplayName': 'AI辅助任务率'},
                                 'PlanTaskCount': {'Weight': 0, 'Dimension': '效率与产出', 'DisplayName': '计划任务数'}},
                  'Test': {'BugNonOneTimeResolutionRate': {'Weight': 1, 'Dimension': '质量', 'DisplayName': 'Bug非一次性解决率', 'Direction': 'Negative'},
                           'TestCaseExecutionPerUnitTime': {'Weight': 0, 'Dimension': '效率与产出', 'DisplayName': '单位时间执行用例数'}}}
        users = [
            dict(userName='alice', realName='甲', roleCode='Development', score=92.4, projects=[{'projectId': 3, 'projectName': 'HPCNET'}],
                 metricsData={'TaskCompletionPerUnitTime': metric('1.2', 95), 'TaskOnTimeCompletionRate': metric('98%', 90),
                              'CodingDefectRate': metric('0.1', 93), 'AIAssistedTaskRate': metric('40%', 91), 'PlanTaskCount': metric(12, None)}),
            dict(userName='bob', realName='乙', roleCode='Development', score=75.0, projects=[{'projectId': 3, 'projectName': 'HPCNET'}, {'projectId': 9, 'projectName': 'EFILE'}],
                 metricsData={'TaskCompletionPerUnitTime': metric('0.8', 78), 'TaskOnTimeCompletionRate': metric('80%', 72),
                              'CodingDefectRate': metric('0.4', 74), 'AIAssistedTaskRate': metric(0, 76), 'PlanTaskCount': metric(5, None)}),
            dict(userName='carol', realName='丙', roleCode='Test', score=61.5, projects=[{'projectId': 9, 'projectName': 'EFILE'}],
                 metricsData={'BugNonOneTimeResolutionRate': metric('5%', 61.5), 'TestCaseExecutionPerUnitTime': metric('3', None)}),
            dict(userName='dave', realName='丁', roleCode='Development', score=None, projects=[], metricsData={}),  # unscored: dropped
        ]
        return dict(usersWithProjects=users,
                    roleWithUsers={role: {'roleCode': role, 'config': cfg} for role, cfg in config.items()})

    def test_competence_view_aggregates_roles_dimensions_and_projects(self):
        from ai_work_tasks.integrations.zentao_tasks import ZenTao
        client = ZenTao.__new__(ZenTao)
        client.account = 'admin'
        replies = []

        def request(path, data=None, **kwargs):
            replies.append(data)
            period = data['dateRange[periodId]']
            # Only the current quarter has data; older ones return nothing (trend falls back gracefully).
            users = self._competence_fixture()['usersWithProjects'] if period == '2026-Q01' else []
            roles = self._competence_fixture()['roleWithUsers'] if period == '2026-Q01' else {}
            return json.dumps({'data': {'usersWithProjects': users, 'roleWithUsers': roles}})
        client.request = request
        with patch('ai_work_tasks.integrations.zentao_tasks.datetime') as clock:
            clock.now.return_value = datetime(2026, 3, 31, tzinfo=TZ)
            result = client.competence(period='quarter', trend=2)
        people = {p['account']: p for p in result['people']}
        self.assertEqual(set(people), {'alice', 'bob', 'carol'})          # unscored people are dropped
        self.assertEqual([p['account'] for p in result['people']], ['alice', 'bob', 'carol'])
        self.assertEqual([p['rank'] for p in result['people']], [1, 2, 3])
        self.assertEqual(people['bob']['projects'], ['HPCNET', 'EFILE'])
        # Role means: Development = (92.4 + 75.0) / 2, Test = 61.5.
        self.assertEqual(result['role_totals']['Development']['score'], 83.7)
        self.assertEqual(result['role_totals']['Development']['count'], 2)
        self.assertAlmostEqual(result['role_totals']['Development']['metrics']['TaskCompletionPerUnitTime']['score'], 86.5)
        # Dimension mean is per person first, then averaged: alice = (95+90)/2 = 92.5, bob = 75 → 83.75.
        self.assertAlmostEqual(result['dimension_totals']['效率与产出']['score'], 83.75)
        self.assertEqual(result['dimension_totals']['AI应用']['count'], 2)  # carol has no AI metric
        # Project totals and ordering.
        projects = {p['name']: p for p in result['projects']}
        self.assertEqual(projects['HPCNET']['count'], 2)
        self.assertEqual(projects['HPCNET']['score'], 83.7)
        self.assertEqual([p['name'] for p in result['projects']], ['HPCNET', 'EFILE'])
        # Company totals and grade buckets.
        totals = result['totals']
        self.assertEqual((totals['people'], totals['excellent'], totals['good'], totals['average'], totals['poor']), (3, 1, 1, 1, 0))
        self.assertAlmostEqual(totals['score'], 76.3)
        self.assertEqual(totals['ai_users'], 1)                           # bob's AI value is 0 → not a user
        self.assertEqual(result['period']['id'], '2026-Q01')
        # Trend = current period only, because older periods returned no users.
        self.assertEqual(len(result['trend']), 1)
        self.assertEqual(result['trend'][0]['period']['id'], '2026-Q01')
        # One request for the current period, then (trend - 1) for the older ones.
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[0]['type'], 'role')
        self.assertEqual(replies[0]['role'], 'all')
        # Roles come from ``roleCode`` and each role shows its own metric set (incl. weight-0 references).
        self.assertEqual({p['role'] for p in result['people']}, {'Development', 'Test'})
        self.assertIn('PlanTaskCount', people['alice']['metrics'])
        self.assertEqual(people['alice']['metrics']['PlanTaskCount']['weight'], 0)
        self.assertEqual(people['alice']['metrics']['PlanTaskCount']['value'], 12)
        self.assertNotIn('BugNonOneTimeResolutionRate', people['alice']['metrics'])
        self.assertIn('TestCaseExecutionPerUnitTime', people['carol']['metrics'])
        self.assertEqual(people['alice']['metrics']['TaskOnTimeCompletionRate']['unit'], '%')
        metrics = {m['key']: m for m in result['metrics']}
        self.assertEqual(metrics['CodingDefectRate']['roles']['Development']['weight'], .3)
        self.assertFalse(metrics['PlanTaskCount']['scored'])
        self.assertTrue(metrics['TaskCompletionPerUnitTime']['scored'])
        # Project cards carry the ZenTao id so the UI can drill into one project.
        self.assertEqual(projects['HPCNET']['id'], '3')
        # ``_internal`` is only for the server's own reuse; strip it before the client sees it.
        self.assertNotIn('_internal', result)

    def test_competence_scopes_to_project_and_marks_partial_period(self):
        from ai_work_tasks.integrations.zentao_tasks import ZenTao
        client = ZenTao.__new__(ZenTao)
        client.account = 'admin'
        replies = []

        def request(path, data=None, **kwargs):
            replies.append((path, data))
            if 'userperformance' in path:
                # The real-time endpoint: metrics for the requested account over the custom range.
                if data['account'] == 'carol':
                    # carol is a tester: she has no Development metrics, so nothing can be scored.
                    return json.dumps({'result': 'success', 'data': {'current': {
                        'UserInfo': {'RealName': '丙'}, 'MetricsData': [{'field': 'TestCaseExecutionPerUnitTime', 'value': '3'}],
                        'MetricsConfig': [{'FieldName': 'TestCaseExecutionPerUnitTime', 'Direction': 'Positive'}]}}})
                weak = data['account'] == 'bob'
                return json.dumps({'result': 'success', 'data': {'current': {
                    'UserInfo': {'RealName': {'alice': '甲', 'bob': '乙'}[data['account']]},
                    'MetricsData': [{'field': 'TaskCompletionPerUnitTime', 'value': '0.5' if weak else '1.5'},
                                    {'field': 'TaskOnTimeCompletionRate', 'value': '60%' if weak else '120%'},
                                    {'field': 'CodingDefectRate', 'value': '1.5' if weak else '0.5'},
                                    {'field': 'AIAssistedTaskRate', 'value': '20%'}],
                    'MetricsConfig': [{'FieldName': 'TaskCompletionPerUnitTime', 'Direction': 'Positive'},
                                      {'FieldName': 'TaskOnTimeCompletionRate', 'Direction': 'Positive'},
                                      {'FieldName': 'CodingDefectRate', 'Direction': 'Negative'},
                                      {'FieldName': 'AIAssistedTaskRate', 'Direction': 'Positive'}]}}})
            fixture = self._competence_fixture()
            users, roles = fixture['usersWithProjects'], fixture['roleWithUsers']
            if data.get('role') != 'all':
                # The baseline request for one role: every metric carries μ/σ in its calculation text.
                for u in users:
                    for m in (u.get('metricsData') or {}).values():
                        m['scoreCalculateProcess'] = '均值(μ)： 1.0 标准差(σ)： 0.5 z = (x - 1.0) / 0.5 = 0'
            if data.get('project[level]') == 'project':
                # Only the people on project 3 are returned for a project-scoped query.
                users = [u for u in users if any(p['projectId'] == 3 for p in u['projects'])]
            return json.dumps({'data': {'usersWithProjects': users, 'roleWithUsers': roles}})
        client.request = request
        with patch('ai_work_tasks.integrations.zentao_tasks.datetime') as clock:
            clock.now.return_value = datetime(2026, 3, 31, tzinfo=TZ)
            scoped = client.competence(period='quarter', trend=0, project='3')
            partial = client.competence(period='month', trend=0, current_only=True)
        # Project scope: the request is encoded the way the site's own link does it.
        self.assertEqual(replies[0][1]['type'], 'project')
        self.assertEqual(replies[0][1]['role'], 'All')
        self.assertEqual(replies[0][1]['project[level]'], 'project')
        self.assertEqual(replies[0][1]['project[project][id]'], '3')
        self.assertEqual({p['account'] for p in scoped['people']}, {'alice', 'bob'})
        self.assertEqual(scoped['project_filter'], '3')
        self.assertNotIn('_internal', scoped)
        # Partial (still-running) period: roster + baseline from the closed period, values per person.
        self.assertTrue(partial['custom'])
        self.assertTrue(partial['period']['partial'])
        # carol's only scored metric has no baseline-free value → she is dropped, the others are ranked.
        self.assertEqual({p['account'] for p in partial['people']}, {'alice', 'bob'})
        # 2026-03-31 is mocked as "today": March is closed and scored, so it is the baseline.
        self.assertEqual(partial['baseline_period']['id'], '2026-M03')
        self.assertEqual(partial['period']['id'], '2026-M03')
        self.assertTrue(all(p['score'] is not None for p in partial['people']))
        self.assertEqual([p['account'] for p in partial['people']], ['alice', 'bob'])
        self.assertNotIn('_internal', partial)

    def test_competence_action_is_admin_only_and_validates_input(self):
        # The admin console is the ``manage`` product; its only role is admin.
        folder = self.root / 'manage-data'
        folder.mkdir()
        self.configure(root=folder)
        manage = Workspace(folder, Runs(), app='manage')
        self.addCleanup(manage.runs.cancel)
        manage.action('role', {'role': 'admin'})

        def call(action, **params):
            return manage.action(action, dict(role='admin', **params))

        with patch('ai_work_tasks.core.workspace_connections.ZenTao') as client:
            client.return_value.competence.return_value = {'people': []}
            # The personal workbench never reaches the admin capability view.
            with self.assertRaisesRegex(FileExistsError, '仅管理员'):
                self.call('zentao-competence')
            with patch('ai_work_tasks.core.workspace_connections.settings') as settings:
                # The mock also feeds the first-run gate, so keep GitLab marked as configured.
                settings.return_value = {'zentao_ready': False, 'gitlab_ready': True}
                with self.assertRaisesRegex(ValueError, '尚未连接禅道'):
                    call('zentao-competence')
                settings.return_value = {'zentao_ready': True, 'gitlab_ready': True}
                with self.assertRaisesRegex(ValueError, '统计周期'):
                    call('zentao-competence', period='custom')
                with self.assertRaisesRegex(ValueError, '趋势周期数'):
                    call('zentao-competence', trend=20)
                result = call('zentao-competence', period='month', trend=0)
            self.assertEqual(result, {'people': []})
            client.return_value.competence.assert_called_with(period='month', trend=0, project=None, current_only=False)
            with patch('ai_work_tasks.core.workspace_connections.settings') as settings:
                settings.return_value = {'zentao_ready': True, 'gitlab_ready': True}
                with self.assertRaisesRegex(ValueError, '项目编号'):
                    call('zentao-competence', project='abc')
                call('zentao-competence', period='month', trend=0, project='695', current='1')
            client.return_value.competence.assert_called_with(period='month', trend=0, project='695', current_only=True)

    def test_external_agents_detect_and_toggle_locally(self):
        """External agents are detected but stay OFF until the user explicitly enables them."""
        def which(name):
            return {'codex': '/usr/local/bin/codex', 'claude': '/usr/local/bin/claude'}.get(name)
        versions = {'/usr/local/bin/codex': 'codex-cli 0.180.0\n', '/usr/local/bin/claude': '2.1.158 (Claude Code)\n'}
        with patch('ai_work_tasks.integrations.workspace_agents.shutil.which', side_effect=which), \
             patch('ai_work_tasks.integrations.workspace_agents._run_version', side_effect=lambda path: versions.get(path, '').strip()), \
             patch('ai_work_tasks.integrations.workspace_agents._app_path', return_value=''), \
             patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('unknown', '')):
            # configure() enabled both for launch tests; a fresh install has no preference stored.
            from ai_work_tasks.runtime import atomic, json_text, configuration
            cfg = configuration(self.root)
            cfg.pop('agents', None)
            atomic(self.root / 'local.json', json_text(cfg))
            state = self.call('agents-state')
            rows = {row['id']: row for row in state['agents']}
            self.assertEqual((state['installed'], state['enabled']), (2, 0))
            self.assertTrue(rows['codex']['installed'] and not rows['codex']['enabled'])
            self.assertEqual(rows['codex']['version'], 'codex-cli 0.180.0')
            self.assertIn('npm install -g @openai/codex@latest', rows['codex']['install'])
            self.assertFalse(rows['cursor']['installed'])
            # Nothing can start an agent that the user has not explicitly enabled.
            from ai_work_tasks.integrations import workspace_agents
            with self.assertRaisesRegex(ValueError, '默认停用'):
                workspace_agents.require_ready(self.root, 'codex')
            with self.assertRaisesRegex(ValueError, '未知的外部智能体'):
                self.call('agent-toggle', id='nonsense', enabled=True)
            on = self.call('agent-toggle', id='codex', enabled=True)
            self.assertEqual((on['installed'], on['enabled']), (2, 1))
            self.assertEqual(next(r for r in on['agents'] if r['id'] == 'codex')['enabled'], True)
            stored = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
            self.assertEqual(stored['agents'], {'codex': True})
            with self.assertRaisesRegex(ValueError, '开关状态'):
                self.call('agent-toggle', id='codex', enabled='no')
        # Update check uses the injected lookup and caches the result.
        with patch('ai_work_tasks.integrations.workspace_agents._npm_latest', return_value='0.181.0'), \
             patch('ai_work_tasks.integrations.workspace_agents.detect',
                   return_value=[dict(id='codex', name='Codex', installed=True, package='@openai/codex',
                                      version='0.180.0', enabled=True, login='in', login_account='',
                                      tools=[], hint='', command='', path='', app='', app_path='',
                                      install='', upgrade='', login_cmd='', login_hint='', docs='',
                                      latest='', outdated=False)]):
            checked = self.call('agents-check')
        self.assertTrue(checked['agents'][0]['outdated'])
        later = self.call('agents-state')
        self.assertEqual(later['agents'][0]['latest'], '0.181.0')

    def test_accounts_bind_models_and_never_return_secrets(self):
        state = self.call('accounts-state')
        # Nothing bound yet: only virtual cards derived from the tools' own logins.
        self.assertFalse([a for a in state['accounts'] if a['id']])
        state = self.call('account-save', agent='codex', label='工作账号', email='me@example.test')
        codex = next(a for a in state['accounts'] if a['agent'] == 'codex' and a['id'])
        self.assertTrue(codex['active'])
        state = self.call('account-save', agent='claude', label='备用 Claude')
        self.assertEqual(sum(1 for a in state['accounts'] if a['agent'] == 'claude'), 1)
        # A manual usage percent is stored and clamped; out-of-range input is rejected.
        state = self.call('account-usage', id=codex['id'], percent=42, reset_at='2026-12-31')
        codex = next(a for a in state['accounts'] if a['id'] == codex['id'])
        self.assertEqual(codex['usage']['percent'], 42)
        with self.assertRaisesRegex(ValueError, '0–100'):
            self.call('account-usage', id=codex['id'], percent=120)
        # Auto-switch toggle is remembered.
        state = self.call('accounts-autoswitch', enabled=True)
        self.assertTrue(state['autoSwitch'])
        # Custom provider requires a base URL and model; API key is never echoed back.
        with self.assertRaisesRegex(ValueError, 'API 地址'):
            self.call('account-save', agent='custom', label='私有网关', model='glm-5.4')
        with self.assertRaisesRegex(ValueError, '模型'):
            self.call('account-save', agent='custom', label='私有网关', base_url='https://api.example.test/v1')
        with patch('ai_work_tasks.integrations.workspace_accounts._set_secret') as set_secret:
            state = self.call('account-save', agent='custom', label='私有网关',
                              base_url='https://api.example.test/v1', model='glm-5.4', api_key='sk-secret')
            set_secret.assert_called_once()
        custom = next(a for a in state['accounts'] if a['agent'] == 'custom')
        self.assertTrue(custom['has_key'])
        self.assertNotIn('sk-secret', json.dumps(state, ensure_ascii=False))
        # Deleting the active account moves the active pointer or clears it.
        state = self.call('account-delete', id=custom['id'])
        self.assertNotIn(custom['id'], [a['id'] for a in state['accounts']])

    def test_account_switch_requires_the_real_cli_identity(self):
        """「设为当前」for Codex / Claude / Cursor only records a preference; the CLI keeps
        answering as whoever is signed in. A row that is the signed-in account switches, a row
        naming another account is refused with the way to really switch (re-login), and a row
        whose account cannot be verified is refused too — never a pretend switch."""
        from ai_work_tasks.integrations import workspace_usage as usage
        # The tool is signed in as me@example.test (identity read from its credential file).
        with patch.object(usage, 'identity', return_value='me@example.test'):
            state = self.call('account-save', agent='codex', label='我', email='me@example.test')
            mine = next(a for a in state['accounts'] if a['agent'] == 'codex' and a['id'])
            self.assertIs(mine['identity_match'], True)
            self.assertEqual(mine['identity'], 'me@example.test')
            other = self.call('account-save', agent='codex', label='别人', email='other@example.test')
            theirs = next(a for a in other['accounts'] if a['agent'] == 'codex' and a['label'] == '别人')
            self.assertIs(theirs['identity_match'], False)
            # First bound row became active; make the other one current → refused.
            self.call('account-use', id=mine['id'])
            with self.assertRaisesRegex(ValueError, '不能代替工具切换登录身份'):
                self.call('account-use', id=theirs['id'])
            self.assertTrue(next(a for a in self.call('accounts-state')['accounts'] if a['id'] == mine['id'])['active'])
            # A row without an e-mail cannot be verified → refused, with the fix spelled out.
            blank = self.call('account-save', agent='codex', label='无邮箱')
            row = next(a for a in blank['accounts'] if a['label'] == '无邮箱')
            self.assertIsNone(row['identity_match'])
            with self.assertRaisesRegex(ValueError, '无法确认'):
                self.call('account-use', id=row['id'])
            # The tool signed out: nothing can be verified, so no switch is allowed.
            with patch('ai_work_tasks.integrations.workspace_agents.account_meta',
                       return_value=dict(agent_name='Codex', login='out', login_account='', login_cmd='', login_hint='', docs='')):
                with self.assertRaisesRegex(ValueError, '无法确认'):
                    self.call('account-use', id=theirs['id'])
        # Custom providers switch freely: their key is the account.
        with patch('ai_work_tasks.integrations.workspace_accounts._set_secret'):
            first = self.call('account-save', agent='custom', label='A', base_url='https://a.example.test', model='m', api_key='k')
            a_id = next(a['id'] for a in first['accounts'] if a['agent'] == 'custom')
            second = self.call('account-save', agent='custom', label='B', base_url='https://b.example.test', model='m', api_key='k')
            b_id = next(a['id'] for a in second['accounts'] if a['agent'] == 'custom' and a['label'] == 'B')
            self.call('account-use', id=b_id)
            self.assertTrue(next(a for a in self.call('accounts-state')['accounts'] if a['id'] == b_id)['active'])
            self.assertFalse(next(a for a in self.call('accounts-state')['accounts'] if a['id'] == a_id)['active'])

    def test_startup_refreshes_usage_of_signed_in_accounts_in_background(self):
        """On application start the usage of the accounts signed in right now is read once in
        the background — without a visit to Settings and without a page asking for it.
        Signed-out tools are not probed; the refresh never raises; it runs once per process."""
        from ai_work_tasks.integrations import workspace_accounts as accounts, workspace_usage as usage
        accounts._PRIMED = False
        self.addCleanup(setattr, accounts, '_PRIMED', False)
        probed = []
        metas = {'codex': 'in', 'claude': 'out', 'cursor': 'in'}

        def fake_reading(agent, ident='', home=None, force=False):
            probed.append((agent, ident, force))
            return usage.decorate(usage._done(agent, []))
        with patch.object(accounts.agents, 'account_meta', side_effect=lambda a: dict(login=metas.get(a, 'out'))), \
             patch.object(usage, 'identity', return_value='whoever'), \
             patch.object(usage, 'reading', side_effect=fake_reading):
            accounts.start_prime(self.root)
            accounts.start_prime(self.root)  # second call is a no-op
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and len(probed) < 2:
                time.sleep(0.02)
        self.assertEqual(sorted(p[0] for p in probed), ['codex', 'cursor'])
        self.assertNotIn('claude', [p[0] for p in probed])
        self.assertTrue(all(p[2] for p in probed))
        # A reader that raises is swallowed: the next page load shows the cached state.
        accounts._PRIMED = False
        with patch.object(accounts.agents, 'account_meta', return_value=dict(login='in')), \
             patch.object(usage, 'identity', return_value=''), \
             patch.object(usage, 'reading', side_effect=RuntimeError('vendor down')):
            accounts.prime(self.root)
        # The HTTP action only schedules; accounts-state itself still never probes.
        with patch.object(usage, 'reading', side_effect=AssertionError('accounts-state must not probe')) as spy:
            accounts._PRIMED = False
            self.call('accounts-prime')
            self.call('accounts-state')

    def test_archify_command_checks_before_saving_and_preserves_the_message(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        skill = self.root / '.agents/skills/archify'
        text = '/archify 画出登录流程\n包含失败分支'
        body = dict(agent='codex', cwd=project.name, text=text)
        with patch.object(chat, '_usable_agent', return_value={}), patch.object(chat, 'ARCHIFY_DIR', str(skill)):
            for override, reason in [({'text': '/archify'}, '描述'), ({'agent': 'custom'}, '本地智能体'),
                                     ({'mode': 'plan'}, 'Agent 模式'), ({'cwd': ''}, '项目工作区'),
                                     ({}, '未找到完整')]:
                with self.subTest(override=override), self.assertRaisesRegex(ValueError, reason):
                    self.call('chat-send', **{**body, **override})
            self.assertEqual(self.call('chat-brief')['count'], 0)
            (skill / 'bin').mkdir(parents=True)
            (skill / 'SKILL.md').touch()
            (skill / 'bin/archify.mjs').touch()
            with patch.object(chat.threading, 'Thread') as worker:
                sent = self.call('chat-send', **body)['session']
                self.addCleanup(chat._JOBS.pop, sent['id'], None)
                prompt = worker.call_args.kwargs['args'][2]['_prompt']
                self.assertIn('archify.mjs', prompt)
                self.assertTrue(prompt.endswith('画出登录流程\n包含失败分支'))
                self.assertEqual(sent['messages'][0]['text'], text)
        for plain in ('讨论 /archify', '/archify-other', '/archify/file'):
            self.assertEqual(chat._chat_request(self.root, {}, plain), plain)

    def test_chat_sessions_run_local_agent_and_resume_the_thread(self):
        """A chat session runs the signed-in local CLI, stores the reply, and resumes the thread next turn."""
        from ai_work_tasks.integrations import workspace_chat as chat
        script = self.root / 'fake-agent.py'
        script.write_text("""import json, sys
thread = 'thread-abc-123'
args = sys.argv[1:]
assert args[0] == 'exec' and '--json' in args and '--skip-git-repo-check' in args
first = 'resume' not in args
if first:
    assert '--cd' in args and '-m' in args and args[args.index('-m') + 1] == 'gpt-test'
else:
    assert 'resume' in args and args[-2] == thread
prompt = sys.stdin.read()
assert ('你好' in prompt) if first else ('继续' in prompt)
print(json.dumps({'type': 'thread.started', 'thread_id': thread}), flush=True)
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '收到' if first else '继续'}}), flush=True)
print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 3}}), flush=True)
""", encoding='utf-8')
        with patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat, '_codex_models', return_value=[dict(id='gpt-test', name='GPT Test', note='')]), \
             patch.object(chat, 'build_chat_command', side_effect=lambda ident, session, model, cwd, mode, first, exe='':
                          [sys.executable, str(script), 'exec', '--json', '--skip-git-repo-check',
                           *( ['--cd', cwd, '-m', model] if first else ['resume', session.get('thread') or '', '-'] )]):
            providers = self.call('chat-state')['providers']
            codex = next(p for p in providers if p['id'] == 'codex')
            self.assertTrue(codex['usable'])
            self.assertTrue(any(m['id'] == 'gpt-test' for m in codex['models']))
            sent = self.call('chat-send', text='你好', agent='codex', model='gpt-test', cwd=str(self.root))
            sid = sent['session']['id']
            for _ in range(200):
                polled = self.call('chat-poll', id=sid)
                if not polled['pending']:
                    break
                time.sleep(0.03)
            self.assertIsNone(polled['pending'])
            session = polled['session']
            self.assertEqual([m['role'] for m in session['messages']], ['user', 'assistant'])
            self.assertEqual(session['messages'][1]['text'], '收到')
            self.assertEqual(session['thread'], 'thread-abc-123')
            self.assertEqual(session['title'], '你好')
            again = self.call('chat-send', id=sid, text='继续', agent='codex', model='gpt-test')
            for _ in range(200):
                polled = self.call('chat-poll', id=sid)
                if not polled['pending']:
                    break
                time.sleep(0.03)
            self.assertEqual(polled['session']['messages'][-1]['text'], '继续')
            self.assertEqual(self.call('chat-brief')['count'], 1)
            # Deleting removes the session and its stored messages.
            self.call('chat-delete', id=sid)
            self.assertEqual(self.call('chat-brief')['count'], 0)

    def test_codex_terminal_event_unblocks_reply_before_cli_shutdown(self):
        """An explicit terminal event persists the reply, while late CLI output is isolated."""
        from ai_work_tasks.integrations import workspace_chat as chat
        script = self.root / 'fake-slow-shutdown.py'
        gate = self.root / 'release-first-turn'
        script.write_text("""import json, pathlib, sys, time
prompt = sys.stdin.read()
first = sys.argv[1] == 'first'
if not first:
    assert sys.argv[1] == 'thread-slow-1'
def emit(event):
    print(json.dumps(event), flush=True)
emit({'type':'thread.started','thread_id':'thread-slow-1'})
emit({'type':'item.completed','item':{'type':'agent_message','text':'第一轮' if first else '第二轮'}})
if first:
    gate = pathlib.Path(sys.argv[2])
    deadline = time.monotonic() + 5
    while not gate.exists() and time.monotonic() < deadline:
        time.sleep(.01)
emit({'type':'turn.completed','usage':{'input_tokens':12,'output_tokens':4}})
emit({'type':'item.completed','item':{'type':'agent_message','text':'不应出现的迟到内容'}})
time.sleep(8)
""", encoding='utf-8')
        def command(ident, session, model, cwd, mode, first, exe=''):
            return [sys.executable, str(script), 'first' if first else session['thread'], str(gate)]

        def wait_for(sid, predicate, timeout=3):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                result = self.call('chat-poll', id=sid)
                if predicate(result):
                    return result
                time.sleep(.02)
            self.fail('模拟回合未及时进入预期状态')

        with patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat, '_usable_agent', return_value={}), \
             patch.object(chat, 'build_chat_command', side_effect=command), \
             patch.object(chat, 'COMPLETED_PROCESS_GRACE', 2.0):
            sent = self.call('chat-send', text='first', agent='codex', cwd=str(self.root))
            sid = sent['session']['id']
            running = wait_for(sid, lambda x: x['pending'] and x['pending']['text'] == '第一轮')
            first_job = chat._JOBS[sid]
            first_proc = first_job['_process']
            self.addCleanup(chat._stop_process, first_proc)
            self.assertEqual(running['pending']['state'], 'running')
            self.assertTrue(running['pending']['id'])
            self.assertIsNone(first_proc.poll())
            started = time.monotonic()
            gate.touch()
            done = wait_for(sid, lambda x: not x['pending'])
            self.assertLess(time.monotonic() - started, 1.5)
            self.assertIsNone(first_proc.poll(), '旧进程尚在清理，不能阻塞回复')
            self.assertEqual(done['session']['thread'], 'thread-slow-1')
            self.assertEqual(done['session']['messages'][-1]['text'], '第一轮')
            self.assertEqual(done['session']['messages'][-1]['usage']['input_tokens'], 12)
            again = self.call('chat-send', id=sid, text='second', agent='codex')
            if again['session']['pending']:
                self.assertNotEqual(again['session']['pending']['id'], running['pending']['id'])
            next_done = wait_for(sid, lambda x: not x['pending'])
            self.assertEqual([m['text'] for m in next_done['session']['messages']],
                             ['first', '第一轮', 'second', '第二轮'])
            self.assertFalse(next_done['session']['messages'][-1].get('error'))
            first_proc.wait(timeout=5)
            self.assertIsNotNone(first_proc.returncode)
            deadline = time.monotonic() + 1
            while not first_proc.stdout.closed and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(first_proc.stdout.closed)

    def test_codex_failed_terminal_is_not_success_even_with_partial_text(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        script = self.root / 'fake-failed-chat.py'
        script.write_text("""import json, sys, time
sys.stdin.read()
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'部分回复'}}), flush=True)
print(json.dumps({'type':'turn.failed','error':{'message':'mock failure'}}), flush=True)
time.sleep(8)
""", encoding='utf-8')
        with patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat, '_usable_agent', return_value={}), \
             patch.object(chat, 'build_chat_command', return_value=[sys.executable, str(script)]), \
             patch.object(chat, 'COMPLETED_PROCESS_GRACE', .1):
            sent = self.call('chat-send', text='test failure', agent='codex', cwd=str(self.root))
            sid = sent['session']['id']
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                result = self.call('chat-poll', id=sid)
                if not result['pending']:
                    break
                time.sleep(.02)
            self.assertIsNone(result['pending'])
            message = result['session']['messages'][-1]
            self.assertEqual(message['text'], '部分回复')
            self.assertEqual(message['error'], 'mock failure')

    def test_codex_terminal_without_usage_and_late_events(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        job = {}
        chat._codex_event(job, {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '已完成'}})
        self.assertNotIn('_terminal', job)
        chat._codex_event(job, {'type': 'turn.completed'})
        self.assertEqual(job['_terminal'], 'finished')
        chat._codex_event(job, {'type': 'turn.failed', 'error': {'message': 'late error'}})
        chat._codex_event(job, {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'late text'}})
        self.assertNotIn('_err', job)
        self.assertEqual(job['text'], '已完成')

    def test_chat_refuses_agents_that_are_not_enabled_or_unknown(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        with self.assertRaisesRegex(ValueError, '支持对话'):
            self.call('chat-send', text='hi', agent='workbuddy')
        with self.assertRaisesRegex(ValueError, '请输入消息'):
            self.call('chat-send', agent='codex')
        with patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('out', '')):
            providers = self.call('chat-state')['providers']
            codex = next(p for p in providers if p['id'] == 'codex')
            self.assertFalse(codex['usable'])
            self.assertEqual(codex['state'], 'login')
            with self.assertRaisesRegex(ValueError, '尚未检测到'):
                self.call('chat-send', text='hi', agent='codex')
        # A custom provider with a bound model is usable and passed to the OpenAI-compatible call.
        with patch('ai_work_tasks.integrations.workspace_accounts._set_secret'):
            self.call('account-save', agent='custom', label='私有网关', base_url='https://api.example.test/v1',
                      model='glm-5.4', api_key='sk-secret')
        providers = self.call('chat-state')['providers']
        custom = next(p for p in providers if p['id'] == 'custom')
        self.assertTrue(custom['usable'])
        self.assertEqual([m['id'] for m in custom['models']], ['glm-5.4'])
        captured = {}

        class Reply:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n): return json.dumps({'choices': [{'message': {'content': '来自自定义模型'}}]}).encode()

        def fake_urlopen(request, timeout=0):
            captured['url'] = request.full_url
            captured['auth'] = request.headers.get('Authorization')
            captured['body'] = json.loads(request.data.decode())
            return Reply()
        with patch('ai_work_tasks.integrations.workspace_chat.urlrequest.urlopen', side_effect=fake_urlopen), \
             patch('ai_work_tasks.integrations.workspace_chat.accounts.secret', return_value='sk-secret'):
            sent = self.call('chat-send', text='自定义你好', agent='custom', cwd=str(self.root))
            sid = sent['session']['id']
            for _ in range(200):
                polled = self.call('chat-poll', id=sid)
                if not polled['pending']:
                    break
                time.sleep(0.03)
        self.assertEqual(polled['session']['messages'][-1]['text'], '来自自定义模型')
        self.assertEqual(captured['url'], 'https://api.example.test/v1/chat/completions')
        self.assertEqual(captured['auth'], 'Bearer sk-secret')
        self.assertEqual(captured['body']['model'], 'glm-5.4')
        self.assertEqual(captured['body']['messages'][-1], {'role': 'user', 'content': '自定义你好'})

    def test_revoked_legacy_codex_falls_back_before_any_launch(self):
        from subprocess import CompletedProcess
        from ai_work_tasks.integrations import workspace_agents as agents, workspace_chat as chat
        from ai_work_tasks.tasks.work_task_development import codex_command

        pkg = self.root / 'node_modules/@openai/codex'
        launcher = pkg / 'bin/codex.js'
        native = pkg / 'node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin/codex/codex'
        bundle = self.root / 'ChatGPT.app/Contents/Resources/codex-cli'
        wrapper = bundle / 'bin/codex'
        bundled = bundle / 'CodexCLI.app/Contents/MacOS/codex'
        for file in (launcher, native, wrapper, bundled):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        (pkg / 'package.json').write_text('{"version":"0.116.0"}')
        paths = {'codex': str(launcher), 'spctl': '/usr/sbin/spctl', str(wrapper): str(wrapper)}

        def run(args, **kwargs):
            if args[0] == paths['spctl']:
                if args[-1] == str(native):
                    return CompletedProcess(args, 1, '', 'CSSMERR_TP_CERT_REVOKED')
                self.assertEqual(args[-1], str(bundled))
                return CompletedProcess(args, 0, '', 'accepted')
            self.assertEqual(args, [str(wrapper), '--version'])
            return CompletedProcess(args, 0, 'codex-cli 0.180.0', '')

        with patch.object(agents.sys, 'platform', 'darwin'), patch.object(agents, 'APPS_DIR', self.root), \
             patch.object(agents, 'gatekeeper_verdict', _REAL_GATEKEEPER), \
             patch.object(agents, '_quarantined', return_value=False), \
             patch.object(agents.shutil, 'which', side_effect=paths.get), \
             patch.object(agents.subprocess, 'run', side_effect=run) as runner:
            agents.brief(self.root)
            runner.assert_not_called()
            row = agents.state(self.root)['agents'][0]
            self.assertEqual((row['path'], row['ready']), (str(wrapper), True))
            self.assertEqual(row['gatekeeper']['path'], str(bundled))
            self.assertEqual(chat._exe('codex'), str(wrapper))
            self.assertEqual(codex_command(), [str(wrapper), 'app-server'])
            # Without a fallback the revoked copy stays visible but cannot run, even for login.
            del paths[str(wrapper)]
            row = agents.state(self.root)['agents'][0]
            self.assertEqual((row['state'], row['version']), ('blocked', '0.116.0'))
            self.assertNotIn('fix_command', row['gatekeeper'])
            self.assertNotIn('xattr', row['gatekeeper']['fix'])
            with self.assertRaisesRegex(ValueError, '吊销'):
                chat.login_start(self.root, 'codex')
            with self.assertRaisesRegex(ValueError, '吊销'):
                agents.require_ready(self.root, 'codex')
            with self.assertRaisesRegex(ValueError, '吊销'):
                codex_command()
            provider = chat.provider_rows(self.root)[0]
            self.assertEqual((provider['state'], provider['usable']), ('blocked', False))
        self.assertNotIn('Gatekeeper', chat._exit_error('codex', -9))

    def test_codex_prefers_working_path_then_local_install(self):
        from ai_work_tasks.integrations import workspace_agents as agents
        spec = agents.BY_ID['codex']
        local = str(Path.home() / '.local/bin/codex')
        paths = {'codex': '/other/codex', local: local}
        with patch.object(agents.sys, 'platform', 'darwin'), \
             patch.object(agents.shutil, 'which', side_effect=paths.get):
            self.assertEqual(agents.checked_command(spec), '/other/codex')
            del paths['codex']
            self.assertEqual(agents.checked_command(spec), local)

    def test_gatekeeper_precheck_never_launches_a_blocked_codex(self):
        """For unnotarised binaries, check for quarantine in addition to the spctl result. Once the
        user has allowed it (quarantine flag removed) spctl keeps saying Unnotarized but the tool runs
        fine, so it must be reported as ok. Blocked binaries are never launched for version detection.
        Shell / Node launchers and "valid but not an app" binaries are never blocked."""
        from ai_work_tasks.integrations import workspace_agents as agents
        fake = self.root / 'codex'
        fake.write_bytes(b'\xcf\xfa\xed\xfe' + b'\0' * 32)
        self.assertTrue(agents._is_mach_o(fake))
        script = self.root / 'cursor-agent'
        script.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
        self.assertFalse(agents._is_mach_o(script))

        quarantined = {'on': True}
        def spctl(*args, **kwargs):
            class R:
                def __init__(self, code, text): self.returncode, self.stderr, self.stdout = code, text, ''
            return R(3, 'x: rejected\nsource=Unnotarized Developer ID\n')
        which = lambda n: '/usr/bin/spctl' if n == 'spctl' else None  # noqa: E731
        xattrs = lambda path: ['com.apple.quarantine'] if quarantined['on'] else ['com.apple.provenance']  # noqa: E731
        with patch('ai_work_tasks.integrations.workspace_agents.shutil.which', side_effect=which), \
             patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict', _REAL_GATEKEEPER), \
             patch('ai_work_tasks.integrations.workspace_agents.os.listxattr', side_effect=xattrs, create=True), \
             patch('ai_work_tasks.integrations.workspace_agents.subprocess.run', side_effect=spctl):
            agents._GATEKEEPER_CACHE.clear()
            blocked = agents.gatekeeper_verdict(str(fake))
            self.assertFalse(blocked['ok'])
            self.assertTrue(blocked['quarantined'] and not blocked['notarized'])
            self.assertIn('未经 Apple 公证', blocked['reason'])
            self.assertIn('xattr -dr com.apple.quarantine', blocked['fix'])
            # Cached per path.
            self.assertIs(blocked, agents.gatekeeper_verdict(str(fake)))
            # A launcher script is never assessed → never blocked.
            self.assertTrue(agents.gatekeeper_verdict(str(script))['ok'])
            # The user has allowed the binary (System Settings →「仍要打开」or xattr -dr): the
            # quarantine flag is gone. spctl still says Unnotarized, but Gatekeeper no longer stops
            # it — so it is usable, and the card says so instead of crying「被系统拦截」.
            agents._GATEKEEPER_CACHE.clear()
            quarantined['on'] = False
            allowed = agents.gatekeeper_verdict(str(fake))
            self.assertTrue(allowed['ok'])
            self.assertFalse(allowed['quarantined'])
            self.assertFalse(allowed['notarized'])
            self.assertEqual(allowed['fix'], '')
            # Version detection must not spawn an un-notarised binary even when allowed (a probe must
            # never be the thing that trips the system dialog); it falls back to package.json.
            # Real layout: <pkg>/bin/codex.js + <pkg>/package.json.
            pkg = self.root / '@openai' / 'codex' / 'package.json'
            pkg.parent.mkdir(parents=True)
            pkg.write_text('{"version": "0.180.0"}', encoding='utf-8')
            launcher = self.root / '@openai' / 'codex' / 'bin' / 'codex.js'
            launcher.parent.mkdir()
            launcher.write_text('// launcher', encoding='utf-8')
            agents._GATEKEEPER_CACHE.clear()
            with patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict', _REAL_GATEKEEPER), \
                 patch('ai_work_tasks.integrations.workspace_agents._codex_native_binary', return_value=str(fake)), \
                 patch('ai_work_tasks.integrations.workspace_agents.shutil.which', side_effect=which), \
                 patch('ai_work_tasks.integrations.workspace_agents.os.listxattr', side_effect=xattrs, create=True), \
                 patch('ai_work_tasks.integrations.workspace_agents.subprocess.run', side_effect=spctl):
                self.assertEqual(agents._run_version(str(launcher)), '0.180.0')
            # Blocked again (re-installed with the flag back): still never launched, never hidden.
            agents._GATEKEEPER_CACHE.clear()
            quarantined['on'] = True
            with patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict', _REAL_GATEKEEPER), \
                 patch('ai_work_tasks.integrations.workspace_agents._codex_native_binary', return_value=str(fake)), \
                 patch('ai_work_tasks.integrations.workspace_agents.shutil.which', side_effect=which), \
                 patch('ai_work_tasks.integrations.workspace_agents.os.listxattr', side_effect=xattrs, create=True), \
                 patch('ai_work_tasks.integrations.workspace_agents.subprocess.run', side_effect=spctl):
                self.assertEqual(agents._run_version(str(launcher)), '0.180.0')
            # "valid but does not seem to be an app" (Claude Code's bun binary) is fine.
            agents._GATEKEEPER_CACHE.clear()
            fine = self.root / 'claude.exe'
            fine.write_bytes(b'\xcf\xfa\xed\xfe' + b'\0' * 32)
            with patch('ai_work_tasks.integrations.workspace_agents.subprocess.run',
                       side_effect=lambda *a, **k: type('R', (), {'returncode': 3, 'stdout': '',
                                             'stderr': 'y: rejected (the code is valid but does not seem to be an app)'})()):
                self.assertTrue(agents.gatekeeper_verdict(str(fine))['ok'])
            # require_ready refuses to start a blocked tool with the fix in the message …
            from ai_work_tasks.runtime import atomic, json_text, configuration
            cfg = configuration(self.root)
            cfg['agents'] = {'codex': True}
            atomic(self.root / 'local.json', json_text(cfg))
            agents._GATEKEEPER_CACHE.clear()
            with patch('ai_work_tasks.integrations.workspace_agents._command_for', return_value=str(fake)), \
                 patch('ai_work_tasks.integrations.workspace_agents.shutil.which', side_effect=which), \
                 patch('ai_work_tasks.integrations.workspace_agents.os.listxattr', side_effect=xattrs, create=True), \
                 patch('ai_work_tasks.integrations.workspace_agents.subprocess.run', side_effect=spctl):
                with self.assertRaisesRegex(ValueError, '被 macOS 拦截'):
                    agents.require_ready(self.root, 'codex')
                # … and lets an allowed one through.
                quarantined['on'] = False
                agents._GATEKEEPER_CACHE.clear()
                with patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('in', 'me@example.test')):
                    ready = agents.require_ready(self.root, 'codex')
                self.assertEqual(ready['id'], 'codex')

    def test_usage_readers_parse_vendor_windows(self):
        """Live usage is read from the vendor's own endpoint with the token the CLI stored on this
        machine, and mapped onto window kinds the card can show. An API-key Claude sign-in has no
        windows and says so; a network failure becomes a reason, never a fake 0 %."""
        from ai_work_tasks.integrations import workspace_usage as usage
        usage._CACHE.clear()
        home = self.root
        # Codex: ChatGPT sign-in → 5-hour + weekly windows, plan name from the reply.
        (home / '.codex').mkdir()
        (home / '.codex' / 'auth.json').write_text(json.dumps({'tokens': {'access_token': 'tok', 'account_id': 'acc'}}), encoding='utf-8')
        replies = {'https://chatgpt.com/backend-api/wham/usage': {
            'plan_type': 'plus', 'rate_limit': {
                'primary_window': {'used_percent': 12.5, 'limit_window_seconds': 18000, 'reset_at': 1798500000},
                'secondary_window': {'used_percent': 40, 'limit_window_seconds': 604800, 'reset_at': 1799100000}}}}
        with patch.object(usage, '_get', side_effect=lambda url, headers, body=None: replies[url]):
            reading = usage.reading('codex', home=home, force=True)
        self.assertEqual(reading['plan'], 'plus')
        self.assertEqual([(w['kind'], w['used_percent']) for w in reading['windows']], [('session', 12.5), ('weekly', 40.0)])
        self.assertTrue(all(w['reset_at'] for w in reading['windows']))
        # Cached: a second call does not touch the network.
        with patch.object(usage, '_get', side_effect=AssertionError('must use the cache')):
            self.assertEqual(usage.reading('codex', home=home), reading)
        usage.invalidate('codex')
        # Codex with an API key: no quota to read — stated, not invented.
        (home / '.codex' / 'auth.json').write_text(json.dumps({'OPENAI_API_KEY': 'sk-x'}), encoding='utf-8')
        reading = usage.reading('codex', home=home, force=True)
        self.assertEqual(reading['windows'], [])
        self.assertIn('API Key', reading['reason'])
        # Claude with nothing on disk: signed out — stated, never a fake 0 %.
        (home / '.claude').mkdir()
        with patch.object(usage, '_keychain', return_value=''), patch.object(usage, '_darwin', return_value=False):
            reading = usage.reading('claude', home=home, force=True)
        self.assertEqual(reading['windows'], [])
        self.assertEqual(reading['status'], 'signed-out')
        self.assertIn('未登录', reading['reason'])
        # Claude with an API key in its credentials file: signed in, but no plan windows to read.
        (home / '.claude' / '.credentials.json').write_text(json.dumps({'claudeApi': 'sk-ant-x'}), encoding='utf-8')
        with patch.object(usage, '_keychain', return_value=''), patch.object(usage, '_darwin', return_value=False):
            reading = usage.reading('claude', home=home, force=True)
        self.assertEqual(reading['windows'], [])
        self.assertEqual(reading['status'], 'no-quota')
        self.assertIn('API Key', reading['reason'])
        # Cursor: one billing period, percent used.
        with patch.object(usage, '_keychain', return_value='ctok'), patch.object(usage, '_darwin', return_value=True), \
             patch.object(usage, '_get', return_value={'billingCycleStart': '1797217521000', 'billingCycleEnd': '1799895921000',
                                                        'planUsage': {'totalPercentUsed': 23.6}}):
            reading = usage.reading('cursor', home=home, force=True)
        self.assertEqual([(w['kind'], w['used_percent']) for w in reading['windows']], [('monthly', 23.6)])
        # Network failure → a reason, no numbers.
        import urllib.error
        with patch.object(usage, '_keychain', return_value='ctok'), patch.object(usage, '_darwin', return_value=True), \
             patch.object(usage, '_get', side_effect=urllib.error.URLError('offline')):
            reading = usage.reading('cursor', home=home, force=True)
        self.assertEqual(reading['windows'], [])
        self.assertIn('读取失败', reading['reason'])
        # Tools whose tokens we cannot read keep the manual path and say why.
        self.assertIn('手动', usage.reading('workbuddy')['reason'])
        # The accounts page hands the cached reading to the front end without touching the network.
        state = self.call('accounts-state')
        codex = next(a for a in state['accounts'] if a['agent'] == 'codex')
        self.assertEqual(codex['live']['agent'], 'codex')
        self.assertTrue(codex['live']['windows'] == [] or isinstance(codex['live']['windows'], list))
        # accounts-state never calls a reader; account-usage-refresh does (and refreshes what it can).
        with patch.object(usage, 'reading', wraps=usage.reading) as spy:
            self.call('accounts-state')
            self.assertEqual(spy.call_count, 0)
            self.call('account-usage-refresh', agent='cursor')
            self.assertEqual(spy.call_count, 1)
            self.call('account-usage-refresh')
            self.assertGreaterEqual(spy.call_count, 4)

    def test_usage_cache_is_per_account_and_reports_status(self):
        """Readings are keyed by (tool, account identity): a second account of the same tool
        never shows the first one's numbers, a changed sign-in drops the old reading, and the
        four states the UI must keep apart — not signed in, not read yet, unsupported, stale —
        each carry their own ``status`` instead of a fake 0 %."""
        from ai_work_tasks.integrations import workspace_usage as usage
        from ai_work_tasks.integrations import workspace_accounts as accounts
        usage._CACHE.clear()
        self.addCleanup(usage._CACHE.clear)
        home = self.root
        # Codex signed in as a@example.com (e-mail read from the id token's payload only).
        def token(email):
            import base64
            payload = base64.urlsafe_b64encode(json.dumps({'email': email}).encode()).decode().rstrip('=')
            return 'h.' + payload + '.s'
        (home / '.codex').mkdir()
        (home / '.codex' / 'auth.json').write_text(json.dumps({'tokens': {'access_token': 'tok', 'id_token': token('A@Example.com')}}), encoding='utf-8')
        self.assertEqual(usage.identity('codex', home), 'a@example.com')
        replies = {'https://chatgpt.com/backend-api/wham/usage': {
            'plan_type': 'plus', 'rate_limit': {
                'primary_window': {'used_percent': 10, 'limit_window_seconds': 18000, 'reset_at': 4102444800},
                'secondary_window': {'used_percent': 30, 'limit_window_seconds': 604800, 'reset_at': 4102444800}}}}
        with patch.object(usage, '_get', side_effect=lambda url, headers, body=None: replies[url]):
            first = usage.reading('codex', 'a@example.com', home=home, force=True)
        self.assertEqual((first['status'], first['stale'], [w['used_percent'] for w in first['windows']]), ('ok', False, [10.0, 30.0]))
        # Same tool, another account: nothing read for it yet — never the first account's numbers.
        other = usage.cached('codex', 'b@example.com')
        self.assertEqual((other['status'], other['windows']), ('never', []))
        self.assertIn('尚未', other['status_label'])
        # Not read at all vs. unsupported vs. signed out are different words.
        self.assertEqual(usage.cached('claude', '')['status'], 'never')
        self.assertEqual(usage.cached('workbuddy')['status'], 'unsupported')
        self.assertIn('手动', usage.cached('workbuddy')['reason'])
        (home / '.codex' / 'auth.json').unlink()
        self.assertEqual(usage.reading('codex', '', home=home, force=True)['status'], 'signed-out')
        # A reading older than STALE, or whose windows have all reset, is marked stale.
        old = dict(first, fetched_at=int(time.time()) - usage.STALE - 1)
        self.assertTrue(usage._stale(old))
        passed = dict(first, windows=[dict(first['windows'][0], reset_at='2000-01-01 00:00')])
        self.assertTrue(usage._stale(passed))
        # Reading as another identity drops what was held for the previous one.
        (home / '.codex' / 'auth.json').write_text(json.dumps({'tokens': {'access_token': 'tok', 'id_token': token('b@example.com')}}), encoding='utf-8')
        with patch.object(usage, '_get', return_value=replies['https://chatgpt.com/backend-api/wham/usage']):
            usage.reading('codex', usage.identity('codex', home), home=home, force=True)
        self.assertNotIn(('codex', 'a@example.com'), usage._CACHE)
        # The accounts page only hands a live reading to the row that is the signed-in account.
        state = accounts.state(self.root)
        codex_rows = [a for a in state['accounts'] if a['agent'] == 'codex']
        self.assertTrue(codex_rows)
        self.assertTrue(all(a['live']['status'] in ('ok', 'never') for a in codex_rows))

    def test_background_sync_reuses_assigned_and_bug_lists(self):
        """After sign-in the shell runs sync → project-sync → bugs-state back to back. With
        ``background`` set they reuse the「指派给我」reading made moments ago instead of paging
        ZenTao four times; a manual refresh (no flag) always reads fresh, and another account
        never sees this one's rows."""
        from ai_work_tasks.integrations import zentao_tasks
        zentao_tasks.forget_lists()
        self.addCleanup(zentao_tasks.forget_lists)
        fixture = ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)
        fixture.title = '指派任务'
        fixture.posts, fixture.created, fixture.resolved, fixture.bug_efforts, fixture.task_comments = [], [], [], [], []
        fixture.gets = []
        url = f'http://127.0.0.1:{fixture.server_port}'
        self.configure(zentao=url)
        (self.root / 'login.md').write_text(f'## 登录地址\n{url}\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
        with serving(fixture), patch.dict(os.environ, no_proxy='127.0.0.1'):
            def lists():
                return [p for p in fixture.gets if p.startswith(('/my-task-assignedTo-', '/my-bug-assignedTo-'))]

            # Manual sync pages the task list (bugs are not part of a task sync).
            self.call('sync')
            self.assertEqual([p for p in lists() if 'my-task' in p], ['/my-task-assignedTo-id_desc-0-100-1.json'])
            # The background chain right after it never pages「指派给我」tasks again; the Bug list,
            # which nothing had read yet, is paged once and then shared by project-sync and bugs-state.
            fixture.gets.clear()
            self.call('sync', background=True)
            self.call('project-sync', background=True)
            self.call('bugs-state', background=True)
            self.assertEqual([p for p in lists() if 'my-task' in p], [])
            self.assertEqual(len([p for p in lists() if 'my-bug' in p]), 1)
            # A manual refresh is not served from the cache.
            fixture.gets.clear()
            self.call('bugs-state')
            self.assertGreaterEqual(len(lists()), 2)
            # The cache is per account: another sign-in reads its own pages.
            fixture.gets.clear()
            from ai_work_tasks.runtime import atomic, json_text
            local = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
            local['zentao_account'] = 'bob'
            atomic(self.root / 'local.json', json_text(local))
            self.call('bugs-state', background=True)
            self.assertEqual(len([p for p in lists() if 'my-bug' in p]), 1)

    def test_accounts_page_hides_signed_in_agents_without_binding(self):
        """Antumi-style accounts page: every built-in agent gets a group with「添加账号」; a signed-in
        tool shows a virtual「当前 · 已登录」card from its own login record (nothing bound yet)."""
        state = self.call('accounts-state')
        # Virtual cards carry the tool's own login; they are not stored rows.
        virtual = [a for a in state['accounts'] if a.get('virtual')]
        self.assertEqual({a['agent'] for a in virtual}, {'codex', 'claude', 'cursor', 'dsh', 'codebuddy', 'workbuddy'})
        self.assertTrue(all(a['active'] and a['login'] == 'in' and a['id'] == '' for a in virtual))
        self.assertEqual([g['id'] for g in state['groups']],
                         ['codex', 'claude', 'cursor', 'dsh', 'codebuddy', 'workbuddy', 'custom'])
        self.assertEqual({s['id'] for s in state['standalone']}, {'codex', 'claude', 'cursor', 'dsh', 'codebuddy', 'workbuddy'})
        # Binding a real account to codex replaces its virtual card.
        state = self.call('account-save', agent='codex', label='工作账号', email='me@example.test')
        codex_rows = [a for a in state['accounts'] if a['agent'] == 'codex']
        self.assertEqual(len(codex_rows), 1)
        self.assertFalse(codex_rows[0].get('virtual'))
        self.assertEqual(state['groups'][0]['accounts'], [codex_rows[0]['id']])
        self.assertNotIn('codex', {s['id'] for s in state['standalone']})
        #「改名」on a virtual card materialises it into a bound row carrying the new name.
        state = self.call('account-rename', id='', agent='claude', label='我的 Claude')
        claude = next(a for a in state['accounts'] if a['agent'] == 'claude')
        self.assertEqual((claude['label'], claude['id'] != ''), ('我的 Claude', True))
        self.assertNotIn('claude', {s['id'] for s in state['standalone']})
        # Renaming a bound row only changes the label.
        state = self.call('account-rename', id=codex_rows[0]['id'], label='公司账号')
        self.assertEqual(next(a for a in state['accounts'] if a['id'] == codex_rows[0]['id'])['label'], '公司账号')
        with self.assertRaisesRegex(ValueError, '账号名称'):
            self.call('account-rename', id=codex_rows[0]['id'], label='   ')
        # Signed-out agents keep their group (with a login entry) but lose the virtual card.
        with patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('out', '')):
            state = self.call('accounts-state')
        self.assertEqual([g['id'] for g in state['groups']],
                         ['codex', 'claude', 'cursor', 'dsh', 'codebuddy', 'workbuddy', 'custom'])
        self.assertEqual(state['standalone'], [])
        self.assertFalse(any(a.get('virtual') for a in state['accounts']))
        self.assertEqual(state['groups'][2]['login'], 'out')
        self.assertTrue(state['groups'][2]['login_exec'])

    def test_agent_login_runs_command_and_streams_output(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        script = self.root / 'fake-login.py'
        script.write_text("""import sys, time
print('Starting local login server on http://localhost:1455.', flush=True)
print('If your browser did not open, navigate to this URL to authenticate:', flush=True)
print('https://auth.example.test/oauth/authorize?state=abc', flush=True)
time.sleep(0.05)
""", encoding='utf-8')
        opened = []
        with patch.object(chat, 'LOGIN_COMMANDS', {'codex': ['codex', str(script)]}), \
             patch.object(chat, '_exe', return_value=sys.executable), \
             patch('ai_work_tasks.integrations.workspace_chat.webbrowser.open', side_effect=lambda url: opened.append(url)), \
             patch('ai_work_tasks.integrations.workspace_chat.agents._login', return_value=('in', 'me@example.test')):
            started = self.call('agent-login-start', id='codex')
            self.assertTrue(started['supported'])
            self.assertEqual(started['state'], 'running')
            for _ in range(200):
                current = self.call('agent-login-state', id='codex')
                if current['state'] != 'running':
                    break
                time.sleep(0.03)
            self.assertEqual(current['state'], 'done')
            self.assertEqual(current['url'], 'https://auth.example.test/oauth/authorize?state=abc')
            self.assertEqual(opened, ['https://auth.example.test/oauth/authorize?state=abc'])
            self.assertIn('Starting local login server on http://localhost:1455.', '\n'.join(current['output']))
            self.assertEqual(current['login'], 'in')
        # Agents without a CLI login command are explained, not executed.
        state = self.call('agent-login-state', id='dsh')
        self.assertFalse(state['supported'])
        self.assertIn('DEEPSEEK_API_KEY', state['hint'])
        with self.assertRaisesRegex(ValueError, '未知的外部智能体'):
            self.call('agent-login-start', id='nope')

    def test_agent_login_accepts_pasted_code_and_cancels(self):
        """Login console: a waiting prompt asks for the code, pasting it reaches the process, cancel stops it."""
        from ai_work_tasks.integrations import workspace_chat as chat
        script = self.root / 'fake-code-login.py'
        script.write_text("""import sys, time
print('Paste code here if prompted >', flush=True)
line = sys.stdin.readline().strip()
if line == 'auth-code-123':
    print('Successfully logged in as demo@example.com', flush=True)
    sys.exit(0)
time.sleep(5)
sys.exit(1)
""", encoding='utf-8')
        with patch.object(chat, 'LOGIN_COMMANDS', {'codex': ['codex', str(script)]}), \
             patch.object(chat, '_exe', return_value=sys.executable), \
             patch('ai_work_tasks.integrations.workspace_chat.agents._login', return_value=('in', 'demo@example.com')):
            started = self.call('agent-login-start', id='codex')
            self.assertEqual(started['state'], 'running')
            for _ in range(200):
                current = self.call('agent-login-state', id='codex')
                if current['needs_input']:
                    break
                time.sleep(0.03)
            self.assertTrue(current['needs_input'])
            with self.assertRaisesRegex(ValueError, '请输入授权码'):
                self.call('agent-login-input', id='codex', text='  ')
            after = self.call('agent-login-input', id='codex', text='auth-code-123')
            self.assertFalse(after['needs_input'])
            self.assertIn('[已提交授权码]', after['output'])
            for _ in range(200):
                current = self.call('agent-login-state', id='codex')
                if current['state'] != 'running':
                    break
                time.sleep(0.03)
            self.assertEqual(current['state'], 'done')
            self.assertIn('Successfully logged in as demo@example.com', '\n'.join(current['output']))
        # Cancelling a running login command ends it as stopped instead of done.
        sleeper = self.root / 'fake-slow-login.py'
        sleeper.write_text("import time\nprint('waiting', flush=True)\ntime.sleep(30)\n", encoding='utf-8')
        with patch.object(chat, 'LOGIN_COMMANDS', {'codex': ['codex', str(sleeper)]}), \
             patch.object(chat, '_exe', return_value=sys.executable), \
             patch('ai_work_tasks.integrations.workspace_chat.agents._login', return_value=('out', '')):
            self.call('agent-login-start', id='codex')
            time.sleep(0.2)
            stopped = self.call('agent-login-stop', id='codex')
            for _ in range(200):
                current = self.call('agent-login-state', id='codex')
                if current['state'] != 'running':
                    break
                time.sleep(0.03)
            self.assertEqual(current['state'], 'stopped')
            self.assertTrue(stopped['supported'])
            with self.assertRaisesRegex(ValueError, '登录流程未在运行'):
                self.call('agent-login-input', id='codex', text='late')

    def test_bug_page_candidates_bind_remote_and_note_task(self):
        """Bug page: bind candidates (local 修 Bug + remote unfinished), resolve without hours,
        and append the handling record as a note on the bound ZenTao task (opt-out by default on)."""
        from ai_work_tasks.runtime import atomic, json_text
        task = self.create(labels=['bug'], tool='cli')
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            fixture.posts, fixture.title, fixture.created, fixture.resolved = [], '上游标题', [], []
            fixture.bug_efforts, fixture.task_comments, fixture.comment_fail = [], [], False
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            self.unconfigured()
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
            self.reopen_gate()
            listing = self.call('bugs-state')
            self.assertEqual([b['id'] for b in listing['bugs']], ['77'])
            self.assertEqual(listing['bugs'][0]['opened_by'], '鲍勃')
            # Candidates: the local 修 Bug task + remote tasks assigned to alice. Open ones are
            # selectable; done / paused / closed ones stay listed but are marked unselectable
            # (user rule: 已完成 and 已暂停 can never be picked). 19 belongs to bob → not listed.
            options = {row['key']: row for row in listing['tasks']}
            self.assertEqual(options[task['key']]['source'], 'local')
            self.assertTrue(options[task['key']]['selectable'])
            self.assertIn('zt-18', options)
            self.assertTrue(options['zt-18']['remote'])
            self.assertTrue(options['zt-18']['selectable'])
            self.assertIn('zt-20', options)
            self.assertNotIn('zt-19', options)
            self.assertIn('zt-21', options)
            self.assertEqual((options['zt-21']['status'], options['zt-21']['selectable']), ('closed', False))
            self.assertIn('zt-22', options)
            self.assertEqual((options['zt-22']['status'], options['zt-22']['selectable']), ('pause', False))
            # Binding to a closed / paused task is refused server-side, even if the client sends it.
            with self.assertRaisesRegex(ValueError, '已完成或已暂停'):
                self.call('bug-bind-task', id='77', key='zt-21')
            with self.assertRaisesRegex(ValueError, '已完成或已暂停'):
                self.call('bug-bind-task', id='77', key='zt-22')
            # A local 修 Bug task that has reached the「已发布」stage (done) is listed but unselectable.
            from ai_work_tasks.runtime import atomic as _a, json_text as _j
            local_data = self.ws.read()
            local_data['tasks'][task['key']]['workspace']['stage'] = 'done'
            _a(self.root / 'workspace.json', _j(local_data))
            again = self.call('bugs-state')
            row = next(r for r in again['tasks'] if r['key'] == task['key'])
            self.assertEqual((row['status'], row['selectable']), ('done', False))
            with self.assertRaisesRegex(ValueError, '已完成或已暂停'):
                self.call('bug-bind-task', id='77', key=task['key'])
            local_data['tasks'][task['key']]['workspace']['stage'] = 'dev'
            _a(self.root / 'workspace.json', _j(local_data))
            opened = self.call('bug-open', id='77')['bug']
            self.assertEqual(opened['title'], '登录后白屏')
            # Bind to the remote ZenTao task: it is imported into this week and becomes a 修 Bug task.
            bound = self.call('bug-bind-task', id='77', key='zt-18')
            self.assertEqual(bound['task']['bugfix']['bug'], '77')
            self.assertIn('bug', bound['task']['labels'])
            state = self.ws.state()
            self.assertIn('zt-18', {t['key'] for t in state['tasks']})
            self.assertEqual(listing['bugs'][0]['bound'], {})
            rebound = self.call('bugs-state')
            self.assertEqual(rebound['bugs'][0]['bound']['key'], 'zt-18')
            self.assertEqual(rebound['bugs'][0]['bound']['task_id'], '18')
            # Resolve without hours: Bug resolve posted, no effort posted, note written by default.
            result = self.call('bug-resolve-quick', id='77', comment='根因：token 过期未跳转。\n验证：已复测。',
                               resolvedBuild='2.3.1')
            self.assertIn('已回写禅道 Bug #77', result['message'])
            self.assertIn('已把处理记录写入禅道任务 #18 备注', result['message'])
            sent = fixture.resolved[-1]
            self.assertEqual((sent['resolution'], sent['resolvedBuild']), ('fixed', '2.3.1'))
            self.assertEqual(fixture.bug_efforts, [])
            path, note = fixture.task_comments[-1]
            self.assertEqual(path, '/action-comment-task-18.html?onlybody=yes')
            self.assertEqual(note['uid'], 'editor-uid')
            self.assertEqual(note['comment'], note['actioncomment'])
            self.assertIn('【Bug #77 修复记录】已解决', note['comment'])
            self.assertIn('根因：token 过期未跳转。', note['comment'])
            self.assertIn('解决版本：2.3.1', note['comment'])
            # Unticking the checkbox skips the task note.
            before = len(fixture.task_comments)
            off = self.call('bug-resolve-quick', id='77', comment='不再写任务备注', log_task='0')
            self.assertNotIn('备注', off['message'])
            self.assertEqual(len(fixture.task_comments), before)
            # A failed note keeps the Bug resolved but warns about the note.
            fixture.comment_fail = True
            failed = self.call('bug-resolve-quick', id='77', comment='任务备注会失败')
            self.assertIn('已回写禅道 Bug #77', failed['message'])
            self.assertIn('任务 #18 备注未写入', failed['message'])
            fixture.comment_fail = False
            # Missing handling record is rejected before talking to ZenTao; no hours or date checks.
            with self.assertRaisesRegex(ValueError, '处理记录'):
                self.call('bug-resolve-quick', id='77', comment=' ')
            with self.assertRaisesRegex(ValueError, '处理记录'):
                self.call('bug-resolve-quick', id='77', comment='   ', hours=99, date='2999-01-01')
            # Binding only a local task: resolving warns that no ZenTao task note was written.
            local = self.call('bug-bind-task', id='77', key=task['key'])
            self.assertIn('已绑定到任务', local['message'])
            local_done = self.call('bug-resolve-quick', id='77', comment='本地任务不写备注')
            self.assertIn('不是禅道任务', local_done['message'])
            # Creating a new task from the Bug page makes a 修 Bug task bound to it.
            created = self.call('bug-bind-task', id='77')
            self.assertEqual(created['task']['bugfix']['bug'], '77')
            self.assertEqual(created['task']['labels'], ['bug'])
            self.assertEqual(created['key'][:6], 'local-')
            # Unbinding every task leaves the warning that no task is bound.
            from ai_work_tasks.runtime import atomic as _atomic, json_text as _json_text
            local_data = self.ws.read()
            for item in local_data['tasks'].values():
                item.get('workspace', {}).pop('bugfix', None)
            _atomic(self.root / 'workspace.json', _json_text(local_data))
            week = self.ws.store.read()
            for bucket in week.values():
                for item in bucket.get('tasks', {}).values():
                    item.get('workspace', {}).pop('bugfix', None)
            self.ws.store.write(week)
            unbind = self.call('bug-resolve-quick', id='77', comment='未绑定也要提示')
            self.assertIn('未绑定禅道任务', unbind['message'])

    def test_admin_workflow_reads_zentao_product_tree(self):
        """The admin console walks ZenTao's own hierarchy: product → executions → task lanes."""
        folder = self.root / 'manage-flow'
        folder.mkdir()
        self.configure(root=folder)
        manage = Workspace(folder, Runs(), app='manage')
        self.addCleanup(manage.runs.cancel)
        manage.action('role', {'role': 'admin'})

        def call(action, **params):
            return manage.action(action, dict(role='admin', **params))

        # The personal workbench never reaches the admin flow.
        with self.assertRaisesRegex(FileExistsError, '仅管理员'):
            self.call('admin-overview')
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, no_proxy='127.0.0.1'):
            fixture.title = '登录页开发'
            fixture.posts = []
            fixture.created, fixture.resolved, fixture.bug_efforts, fixture.task_comments = [], [], [], []
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            # configure() rewrites login.md with a fixed site; rewrite it afterwards for the fixture.
            self.configure(zentao=address, root=folder)
            (folder / 'login.md').write_text(f'## 登录地址\n{address}\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
            listing = call('admin-overview')
            self.assertEqual([p['name'] for p in listing['products']], ['智算平台', '旧产品'])
            self.assertIsNone(listing['product'])
            self.assertEqual(listing['flow'], [])
            sap = listing['products'][0]
            self.assertEqual([e['name'] for e in sap['executions']], ['智算一体化 2.3', '运维迭代'])
            self.assertEqual((sap['open'], sap['overdue']), (2, 0))
            self.assertEqual(sap['executions'][0]['hours'], 12.5)
            # Picking a product reads that product's tasks and lays them out by stage.
            flow = call('admin-overview', product='3')
            self.assertEqual(flow['product']['id'], '3')
            first = next(f for f in flow['flow'] if f['id'] == '831')
            self.assertEqual((first['total'], first['done']), (3, 1))
            self.assertEqual([t['name'] for t in first['lanes']['dev']], ['登录页开发'])
            self.assertEqual([t['name'] for t in first['lanes']['ui']], ['登录页设计'])
            self.assertEqual([t['name'] for t in first['lanes']['qa']], [])
            self.assertEqual([t['name'] for t in first['lanes']['done']], ['登录用例'])
            # The overdue task is the stuck point of its execution.
            self.assertEqual((first['stuck']['name'], first['stuck']['stage']), ('登录页开发', 'dev'))
            self.assertEqual(flow['flow'][1]['total'], 0)
            # A product bound locally is flagged on the tree.
            manage.action('role', {'role': 'admin'})
            local = manage.read()
            local['profiles']['p1'] = dict(id='p1', project='智算平台', product_id='3', parent_id='', zentao_id='',
                                           repositories=[], stories=[], sides=['frontend'], status='')
            from ai_work_tasks.runtime import atomic, json_text
            atomic(folder / 'workspace.json', json_text(local))
            bound = call('admin-overview')
            self.assertEqual(bound['products'][0]['bound_profile'], 'p1')

    def test_vendor_assets_are_served_only_from_vendor_folder(self):
        """Third-party libraries live under web/vendor and are served by prefix, with the path
        confined to that folder. The page itself must be able to load every file it references."""
        from ai_work_tasks.workbench import workspace
        page = workspace.read_asset('workspace.html').decode('utf-8')
        referenced = [line.split('href="')[1].split('"')[0] for line in page.splitlines() if 'href="/' in line]
        referenced += [line.split('src="')[1].split('"')[0] for line in page.splitlines() if 'src="/' in line]
        for url in referenced:
            with self.subTest(url=url):
                self.assertTrue(url in workspace.ASSETS or url.startswith('/vendor/'), url)
                if url.startswith('/vendor/'):
                    payload, mime = workspace.vendor_asset(url)
                    self.assertTrue(payload and mime, url)
        # A vendor file: right MIME, and JS gets a charset.
        payload, mime = workspace.vendor_asset('/vendor/flatpickr/flatpickr.min.js')
        self.assertTrue(payload.startswith(b'/*') or b'flatpickr' in payload)
        self.assertTrue(mime.startswith('text/javascript'))
        # Icons are images, so no charset suffix.
        self.assertEqual(workspace.vendor_asset('/vendor/shoelace/assets/icons/x-lg.svg')[1], 'image/svg+xml')
        # Anything outside the vendor folder, or missing, is not served.
        self.assertIsNone(workspace.vendor_asset('/vendor/nope.js'))
        self.assertIsNone(workspace.vendor_asset('/workspace.js'))
        with self.assertRaises(ValueError):
            workspace.vendor_asset('/vendor/../workspace.css')
        # The CSP forbids remote scripts, which is why the libraries are vendored in the first place.
        with serving(TaskServer(0, self.root / 'client')) as server:
            def get(path):
                with urlopen(server.address + path, timeout=3) as reply:
                    return reply.status, dict(reply.headers)
            status, headers = get('/workspace')
            self.assertEqual(status, 200)
            self.assertIn("default-src 'self'", headers['Content-Security-Policy'])
            self.assertEqual(get('/vendor/shoelace/shoelace-autoloader.js')[0], 200)
            self.assertEqual(get('/vendor/flatpickr/l10n/zh.js')[0], 200)
            self.assertEqual(get('/vendor/shoelace/assets/icons/x-lg.svg')[1]['Content-Type'], 'image/svg+xml')
            # A traversal attempt is not a vendor file, so the server answers 404 rather than a file.
            with self.assertRaises(HTTPError) as error:
                get('/vendor/shoelace/..%2F..%2Fworkspace.css')
            self.assertEqual(error.exception.code, 404)

    # ---- Unified ZenTao synchronisation / Bug ownership ------------------------------------

    def _zentao(self):
        """Start the ZenTao fixture, point this workspace at it and reopen the first-run gate."""
        from ai_work_tasks.integrations import zentao_tasks
        zentao_tasks.forget_lists()
        self.addCleanup(zentao_tasks.forget_lists)
        fixture = ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)
        fixture.posts, fixture.title, fixture.created, fixture.resolved = [], '指派任务', [], []
        fixture.bug_efforts, fixture.task_comments, fixture.comment_fail = [], [], False
        fixture.gets = []
        address = 'http://127.0.0.1:' + str(fixture.server_port)
        self.unconfigured()
        self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
        self.reopen_gate()
        return fixture

    def test_linked_bug_ids_parses_every_zentao_shape(self):
        from ai_work_tasks.integrations.zentao_tasks import linked_bug_ids
        self.assertEqual(linked_bug_ids('77'), ['77'])
        self.assertEqual(linked_bug_ids(',77,78,'), ['77', '78'])
        self.assertEqual(linked_bug_ids('77， 78'), ['77', '78'])
        self.assertEqual(linked_bug_ids(['77', {'id': 78}]), ['77', '78'])
        self.assertEqual(linked_bug_ids({'77': {'id': 77}, '9': {'id': 9}}), ['77', '9'])
        self.assertEqual(linked_bug_ids('0,abc,-1,'), [])
        self.assertEqual(linked_bug_ids(None), [])

    def test_sync_all_shares_one_remote_read_and_records_summary(self):
        """``sync-all`` runs tasks → projects → Bugs with one ZenTao client: the assigned-task list
        and the Bug list are each paged once, the project tree is filled, and the summary + time are
        persisted so every page shows the same「最后更新」."""
        fixture = self._zentao()
        fixture.multi_product_project = True
        with serving(fixture), patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            result = self.call('sync-all', background=True)
            self.assertTrue(result['ok'], result['warnings'])
            self.assertEqual(set(result['steps']), {'tasks', 'projects', 'bugs'})
            self.assertEqual(result['steps']['tasks']['count'], 1)
            self.assertEqual(result['steps']['bugs']['count'], 1)
            lists = [p for p in fixture.gets if p.startswith(('/my-task-assignedTo-', '/my-bug-assignedTo-'))]
            self.assertEqual(len([p for p in lists if 'my-task' in p]), 1, lists)
            self.assertEqual(len([p for p in lists if 'my-bug' in p]), 1, lists)
            # The project lists products 3 and 9. Story 80 and the Bug both select product 3.
            local = self.ws.read()
            products = [p for p in local['profiles'].values() if not p.get('parent_id')]
            self.assertEqual([p['product_id'] for p in products], ['3'])
            self.assertEqual(fixture.gets.count('/story-view-80.json'), 1)
            self.assertNotIn('/product-all.json', fixture.gets)
            product3 = next(p for p in products if p['product_id'] == '3')
            # The assigned-task list row carries projectID 1 (no execution), so the node is the
            # ZenTao *project* 1; the task copy is bound to it through its project ID fallback.
            nodes = [p for p in local['profiles'].values() if p.get('parent_id')]
            self.assertEqual([(n['zentao_id'], n['parent_id']) for n in nodes], [('1', product3['id'])])
            stored = self.ws.store.read()
            week = next(iter(stored.values()))
            self.assertEqual(week['tasks']['18']['workspace']['profile_id'], nodes[0]['id'])
            self.assertEqual(week['tasks']['18']['execution_id'], '831')
            self.assertEqual(week['tasks']['18']['linked_bugs'], ['77'])
            # The summary is persisted and surfaced by ``state``.
            state = self.ws.state(summary=True)
            self.assertTrue(state['sync']['ok'])
            self.assertEqual(state['sync']['counts'], {'tasks': 1, 'bugs': 1})
            self.assertTrue(state['sync']['at'])
            # A second background run right afterwards reuses the cache: no list is paged again.
            fixture.gets.clear()
            again = self.call('sync-all', background=True)
            self.assertTrue(again['ok'])
            self.assertEqual([p for p in fixture.gets if p.startswith(('/my-task-assignedTo-', '/my-bug-assignedTo-'))], [])
            self.assertEqual(again['steps']['projects']['created_products'], [])
            # Nothing was written to ZenTao (logins aside, which are idempotent).
            self.assertEqual([p for p in fixture.posts if p != '/user-login.html'], [])
            self.assertEqual((fixture.created, fixture.resolved), ([], []))

    def test_bugs_state_annotates_owner_and_auto_binding(self):
        """Bug rows carry the product / node they belong to (by remote ID) and an ``auto`` binding to
        a task whose ZenTao ``linkedBug`` names them; a manual binding always wins."""
        from ai_work_tasks.runtime import atomic, json_text
        fixture = self._zentao()
        with serving(fixture), patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            self.call('sync-all', background=True)
            listing = self.call('bugs-state')
            bug = listing['bugs'][0]
            self.assertEqual(bug['id'], '77')
            self.assertEqual(bug['owner']['by'], 'product')
            self.assertEqual(self.ws.read()['profiles'][bug['owner']['profile_id']]['product_id'], '3')
            self.assertTrue(bug['bound'].get('auto'), bug['bound'])
            self.assertEqual(bug['bound']['key'], 'zt-18')
            self.assertEqual(bug['bound']['task_id'], '18')
            # A manual binding to a local 修 Bug task replaces the auto one (``auto`` is False).
            local_task = self.create(labels=['bug'], tool='cli')
            self.call('bug-bind-task', id='77', key=local_task['key'])
            listing = self.call('bugs-state')
            self.assertEqual(listing['bugs'][0]['bound']['key'], local_task['key'])
            self.assertFalse(listing['bugs'][0]['bound'].get('auto'))
            # Unbind resets the progress record and the auto binding shows through again.
            result = self.call('bug-unbind', id='77', key=local_task['key'])
            self.assertIn('已解除', result['message'])
            work = self.ws.read()['tasks'][local_task['key']]['workspace']
            self.assertEqual(work['bugfix']['bug'], '')
            self.assertEqual(work['bugfix']['step'], 'triage')
            listing = self.call('bugs-state')
            self.assertTrue(listing['bugs'][0]['bound'].get('auto'))
            # Unbinding a Bug that is not manually bound is refused.
            with self.assertRaises(ValueError):
                self.call('bug-unbind', id='77')

    def test_sync_all_partial_failure_keeps_previous_data(self):
        """When the Bug list cannot be read, the task + project steps still land, ``ok`` is False and
        the previous Bug rows stay readable through ``bugs-state``."""
        fixture = self._zentao()
        class BrokenBugs(ZenTaoFixture):
            def do_GET(self):
                if self.path.startswith('/my-bug-assignedTo-'):
                    self.server.gets.append(self.path)
                    return self.reply({'status': 'fail', 'message': '数据库繁忙'})
                return super().do_GET()
        fixture.RequestHandlerClass = BrokenBugs
        with serving(fixture), patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            result = self.call('sync-all', background=True)
            self.assertFalse(result['ok'])
            self.assertTrue(result['steps']['tasks']['ok'])
            self.assertTrue(result['steps']['projects']['ok'])
            self.assertFalse(result['steps']['bugs']['ok'])
            self.assertIn('Bug 同步失败', ''.join(result['warnings']))
            self.assertEqual(self.ws.state(summary=True)['sync']['ok'], False)

    def test_sync_all_without_zentao_refuses_and_writes_nothing(self):
        """Before ZenTao is configured ``sync-all`` refuses with a clear message, records nothing and
        leaves the store byte-for-byte unchanged (no silent「成功」with zero data)."""
        from ai_work_tasks.core import workspace_connections as connections_module
        real_settings = connections_module.settings
        with patch.object(connections_module, 'settings',
                         side_effect=lambda root: {**real_settings(root), 'zentao_ready': False}):
            before = self.ws.store.read()
            with self.assertRaises(ValueError) as caught:
                self.call('sync-all', background=True)
            self.assertIn('尚未连接禅道', str(caught.exception))
            self.assertEqual(self.ws.store.read(), before)
            self.assertFalse(self.ws.state(summary=True).get('sync'))

    # ---- 8.0 「开发」抽屉：多智能体绑定（任务 11） ----
    def test_dev_bind_lists_only_enabled_agents_and_binds_any_of_them(self):
        task = self.create()
        state = self.call('dev-bind-state', task)
        # local.json enables codex + cursor; claude / dsh / codebuddy / workbuddy stay hidden.
        self.assertEqual(sorted(a['id'] for a in state['agents']), ['codex', 'cursor'])
        self.assertFalse(state['thread'])
        # Binding a non-Codex agent stores the agent on the link so the drawer can launch it later.
        bound = self.call('dev-bind', task, agent='cursor', thread='sess-123')
        self.assertEqual(bound['thread']['agent'], 'cursor')
        self.assertEqual(bound['thread']['id'], 'sess-123')
        self.assertEqual(bound['agent'], 'cursor')
        # The daily page's file is the single source of truth: both pages read the same binding.
        from ai_work_tasks.application import agent_bind
        self.assertEqual(agent_bind.read(self.root)[task['id']]['thread']['agent'], 'cursor')
        # Re-binding another agent replaces the link instead of refusing (no stale duplicate).
        uuid = '3f2a9c1e-7b4d-4e8a-9c0d-5a6b7c8d9e0f'
        rebound = self.call('dev-bind', task, agent='codex', thread=uuid)
        self.assertEqual(rebound['thread']['id'], uuid)
        self.assertEqual(rebound['agent'], 'codex')
        # Unbinding requires the id the page saw; a stale id is rejected.
        with self.assertRaises(FileExistsError):
            self.call('dev-unbind-chat', task, expected='sess-123')
        cleared = self.call('dev-unbind-chat', task, expected=uuid)
        self.assertIsNone(cleared['thread'])

    def test_dev_bind_rejects_unknown_agent_or_empty_id(self):
        task = self.create()
        with self.assertRaises(ValueError):
            self.call('dev-bind', task, agent='grok', thread='x')
        with self.assertRaises(ValueError):
            self.call('dev-bind', task, agent='cursor', thread='   ')

    def test_dev_launch_routes_codex_to_url_and_others_to_session_page(self):
        task = self.create()
        # Codex: ids are UUIDs; the deep link opener is invoked with a codex:// URL.
        uuid = '3f2a9c1e-7b4d-4e8a-9c0d-5a6b7c8d9e0f'
        self.call('dev-bind', task, agent='codex', thread='codex://threads/' + uuid)
        with self.assertRaises(ValueError):
            self.call('dev-bind', task, agent='codex', thread='not-a-uuid')
        with patch('ai_work_tasks.tasks.work_task_development.open_codex') as opener:
            self.assertEqual(self.call('dev-launch', task)['mode'], 'url')
            self.assertEqual(opener.call_args.args[0], 'codex://threads/' + uuid)
        # Cursor: no URL scheme exists, so the drawer opens the in-app session page instead.
        self.call('dev-bind', task, agent='cursor', thread='sess-9')
        routed = self.call('dev-launch', task)
        self.assertEqual((routed['mode'], routed['agent'], routed['thread']), ('session', 'cursor', 'sess-9'))
        # Nothing bound yet → clear error rather than a silent no-op.
        self.call('dev-unbind-chat', task, expected='sess-9')
        with self.assertRaises(ValueError):
            self.call('dev-launch', task)

    def test_dev_resume_runs_the_original_cli_thread_then_reopens_its_transcript(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        from ai_work_tasks.integrations.agent_runtime.commands import build_chat_command
        task = self.create()
        cwd = self.root / 'checkout + 中文'
        cwd.mkdir()
        script = self.root / 'fake-chat.py'
        script.write_text("""import json, os, sys
sys.stdin.read()
args = sys.argv[1:]
print(json.dumps({'type':'result', 'result':json.dumps([os.getcwd(), args])}))
""", encoding='utf-8')

        def fake_command(*args, **kwargs):
            # Keep the actual CLI flags, substitute only the executable.
            return [sys.executable, str(script), *build_chat_command(*args, **kwargs)[1:]]

        class SlowInput(chat.subprocess.Popen):
            def __init__(self, args, **kwargs):
                super().__init__(args, **kwargs)
                if str(script) in args:
                    write = self.stdin.write

                    def delayed_write(text):
                        # The worker must survive polling before stdin finishes.
                        time.sleep(.04)
                        return write(text)

                    self.stdin.write = delayed_write

        def turn(**params):
            sid = self.call('chat-send', text='继续', **params)['session']['id']
            self.addCleanup(chat._JOBS.pop, sid, None)
            for _ in range(200):
                result = self.call('chat-poll', id=sid)
                if not result['pending']:
                    row = result['session']
                    self.assertFalse(row['messages'][-1].get('error'))
                    actual_cwd, flags = json.loads(row['messages'][-1]['text'])
                    self.assertEqual(actual_cwd, str(cwd))
                    return row, flags
                time.sleep(.02)
            self.fail('模拟会话未结束')

        with patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat, '_usable_agent', return_value={}), \
             patch.object(chat, '_warm'), patch.object(chat.subprocess, 'Popen', SlowInput), \
             patch.object(chat, 'build_chat_command', side_effect=fake_command):
            for agent in ('cursor', 'claude'):
                native = agent + '-native'
                self.call('dev-bind', task, agent=agent, thread=native, workspace=str(cwd))
                launch = self.call('dev-launch', task, agent=agent, expected=native)
                self.assertNotIn('session_id', launch)
                self.assertEqual(self.call('chat-brief')['count'], 0)
                row, flags = turn(agent=launch['agent'], task_key=task['key'], cwd=launch['workspace'],
                                  resume_thread=launch['thread'])
                self.assertEqual(flags[flags.index('--resume') + 1], native)
                self.assertEqual((row['thread'], row['task_key'], row['task_name']), (native, task['key'], task['name']))
                reopened = self.call('dev-launch', task)
                self.assertEqual(reopened['session_id'], row['id'])
                self.assertEqual(self.call('chat-open', id=row['id'])['session']['messages'], row['messages'])
                self.call('dev-unbind-chat', task, expected=native, agent=agent)
                self.call('dev-bind', task, agent=agent, thread=row['id'], workspace=str(cwd))
                self.assertEqual(self.call('dev-launch', task)['thread'], native)
                again, flags = turn(id=row['id'], agent=agent, cwd=str(cwd), resume_thread=native,
                                    task_key=task['key'])
                self.assertEqual(flags[flags.index('--resume') + 1], native)
                self.assertEqual(len(again['messages']), 4)
                # Switching provider starts a separate CLI thread even when both use Auto.
                other = 'claude' if agent == 'cursor' else 'cursor'
                switched, flags = turn(id=row['id'], agent=other, cwd=str(cwd))
                self.assertNotIn('--resume', flags)
                self.assertEqual(switched['thread'], '')
                with self.assertRaisesRegex(ValueError, '无法唯一匹配'):
                    self.call('dev-launch', task)
                self.call('dev-unbind-chat', task, expected=row['id'])
                self.call('chat-delete', id=row['id'])

    def test_dev_resume_rejects_stale_or_unsupported_bindings_before_starting_a_job(self):
        task = self.create()
        for agent, thread in [('workbuddy', 'desktop-only'), ('cursor', '--invalid'), ('claude', 'one\ntwo')]:
            with self.assertRaises(ValueError):
                self.call('dev-bind', task, agent=agent, thread=thread)
        with self.assertRaisesRegex(ValueError, '暂不支持'):
            self.call('dev-new-chat', task, agent='workbuddy')
        self.call('dev-bind', task, agent='cursor', thread='same', workspace=str(self.root))
        self.call('dev-bind', task, agent='claude', thread='same', workspace=str(self.root))
        for action in ('dev-launch', 'dev-unbind-chat'):
            with self.assertRaises(FileExistsError):
                self.call(action, task, expected='same', agent='cursor')
        for agent, thread, cwd in [('cursor', 'same', self.root), ('claude', 'old', self.root),
                                   ('claude', 'same', self.root.parent)]:
            with self.assertRaises(FileExistsError):
                self.call('chat-send', text='test', task_key=task['key'], agent=agent,
                          resume_thread=thread, cwd=str(cwd))
        self.assertEqual(self.call('chat-brief')['count'], 0)


if __name__ == '__main__':
    unittest.main()
