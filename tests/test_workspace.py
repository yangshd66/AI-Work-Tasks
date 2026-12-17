"""Exercise the local workspace with temporary files and a loopback-only ZenTao."""
from contextlib import contextmanager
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

from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import now
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs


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
        self.rfile.read(int(self.headers['Content-Length']))
        self.reply({'result': 'success' if self.path == '/user-login.html' else 'fail'})

    def do_GET(self):
        task = dict(id=18, name=self.server.title, assignedTo='alice', status='doing',
                    projectID=1, desc='<p>任务说明</p><a href="https://www.figma.com/design/demo">设计</a>'
                                      '<a href="javascript:alert(1)">跳过</a>')
        if self.path == '/user-login.html':
            return self.reply('<input name="verifyRand" value="abc">')
        if self.path.startswith('/my-task-assignedTo-'):
            data = dict(tasks=[task, dict(task, id=19, assignedTo='bob'),
                               dict(task, id=20, deadline='2020-01-01')], pager={'pageTotal': 1})
        elif self.path == '/task-view-18.json':
            data = dict(task=task, project=dict(id=1, name='项目'),
                        story=dict(title='需求标题', spec='<p>需求正文</p>', verify='<p>通过条件</p>'))
        elif self.path == '/task-recordEstimate-18.json':
            data = dict(objectType='task', objectID=18, efforts=[
                dict(id=81, account='alice', date=now().date().isoformat(), consumed='2', left='3', work='核对设计')
            ])
        elif self.path == '/project-view-7.json':
            data = dict(project=dict(id=7, name='禅道同步项目<b>', begin='2026-12-01',
                                     end='2027-01-31', status='doing'))
        elif self.path == '/project-task-7.json':
            data = dict(tasks={'101': [
                dict(id=101, name='前端页面<em>', assignedTo='alice', assignedToRealName='张三',
                     status='doing', pri=1, deadline='2026-12-20', estimate='5', consumed='2', left='3'),
                dict(id=102, name='接口联调', assignedTo='bob', status='wait',
                     pri=2, deadline='0000-00-00', estimate='3', consumed='0', left='3'),
                dict(id=103, name='已删除', deleted='1'),
            ]})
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
        self.ws.action('role', {'role': self.role})

    def call(self, action, task=None, **params):
        if task:
            params.update(key=task['key'], revision=task['revision'])
        return self.ws.action(action, dict(role=self.role, **params))

    def create(self, **params):
        return self.call('save', name='本机任务', requirement='展示用户', acceptance='输入可以清空', **params)['task']

    def switch(self, role):
        self.role = role
        self.call('role')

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

    def test_project_inheritance_and_weekly_hours(self):
        with patch('ai_work_tasks.workspace.local_project', return_value=(self.root, self.root, '')):
            self.call('defaults-save', stack='Vue', local_path=str(self.root), tool='cursor')
        pid = self.call('profile-save', project='平台', zentao_id='42', branch='dev')['id']
        project = self.ws.read()['profiles'][pid]
        self.call('story-save', id=pid, revision=project['revision'], title='查询', requirement='按名称筛选',
                  acceptance='可清空')
        story = self.ws.read()['profiles'][pid]['stories'][0]
        task = self.call('save', name='实现页面', profile_id=pid, story_id=story['id'], tool='cli')['task']
        self.assertEqual((task['requirement'], task['stack'], task['tool']), ('按名称筛选', 'Vue', 'cli'))
        self.assertIn('可清空', self.call('preview', task)['prompt'])
        defaults = self.ws.read()['defaults']
        self.call('defaults-save', revision=defaults['revision'], stack='Java', tool='codex')
        refreshed = self.call('detail', key=task['key'])['task']
        self.assertEqual((refreshed['stack'], refreshed['tool']), ('Java', 'cli'))
        data = {}
        week = self.ws.store.week(data, now().date())
        week['tasks']['80'] = dict(id='80', name='本周任务', project='平台一期', project_id='42', active=True)
        self.ws.store.write(data)
        project = self.ws.read()['profiles'][pid]
        with patch('ai_work_tasks.workspace.local_project', return_value=(self.root, self.root, '')):
            self.call('profile-save', **dict(project, local_path=str(self.root)))
        daily = self.ws.store.state()
        self.assertFalse(daily['generation_blockers'])
        self.assertEqual(daily['tasks'][0]['local_path'], str(self.root))
        self.assertEqual(self.call('detail', key='zt-80')['task']['branch'], 'dev')
        self.assertNotIn('local_path', self.ws.store.task_for(self.ws.store.read(), now().date(), '80'))

    def test_dashboard_address_saved_as_root_and_preserves_credentials(self):
        with patch('ai_work_tasks.workspace_connections.vault') as vault:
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

    def test_invalid_address_identifies_service_without_saving(self):
        for field, value, name in (
                ('zentao_url', 'http://work.example.test/unrelated/my', '禅道'),
                ('zentao_url', 'http://alice:secret@work.example.test/my', '禅道'),
                ('zentao_url', 'http://work.example.test:invalid/my', '禅道'),
                ('gitlab_url', 'http://gitlab.example.test/my', 'GitLab'),
                ('gitlab_url', 'http://gitlab.example.test:6883/project', 'GitLab')):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, name):
                self.call('connections-save', **{field: value})
        self.assertFalse((self.root / 'local.json').exists())

    def test_loopback_sync_preserves_configuration_and_does_not_write_upstream(self):
        with serving(ThreadingHTTPServer(('127.0.0.1',0),ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock',no_proxy='127.0.0.1'):
            fixture.posts=[]
            fixture.title='上游标题'
            address='http://127.0.0.1:'+str(fixture.server_port)
            self.call('connections-save',zentao_url=address+'/my',zentao_account='alice')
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
        with patch('ai_work_tasks.workspace_connections.ZenTao') as client:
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
        with patch('ai_work_tasks.workspace.local_project', return_value=(self.root, self.root, '')):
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
        with patch('ai_work_tasks.workspace_ai.codex_command',return_value=[sys.executable,str(script),'app-server']):
            self.call('launch',task,seal=seal)
            for _ in range(100):
                job=self.call('runs')['runs'][0]
                if job['state']!='running':
                    break
                time.sleep(.03)
        self.assertEqual(job['state'],'finished')
        self.assertEqual(job['result'],'用例一')
        self.assertNotIn('用例一',self.ws.path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()


class AdminOverviewTests(unittest.TestCase):
    """管理员角色：公司设置入口与项目周期总览。"""
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.role = 'admin'
        self.ws.action('role', {'role': self.role})

    def call(self, action, **params):
        return self.ws.action(action, dict(role=self.role, **params))

    def save(self, action, **params):
        """绕过 store.lock 之外的写路径：profile 动作需要真实走一遍。"""
        self.call(action, **params)

    def test_admin_creates_project_and_overview(self):
        self.call('profile-save', project='演示项目', release='V1.0',
                  start='2026-12-01', end='2026-12-31')
        self.call('profile-save', project='过期项目', release='V0.9',
                  start='2026-11-01', end='2026-11-30')
        overview = self.call('admin-overview')
        names = {p['name'] for p in overview['projects']}
        self.assertEqual(names, {'演示项目', '过期项目'})
        stale = next(p for p in overview['projects'] if p['name'] == '过期项目')
        self.assertTrue(stale['overdue'])
        fresh = next(p for p in overview['projects'] if p['name'] == '演示项目')
        self.assertFalse(fresh['overdue'])
        self.assertEqual(fresh['tasks'], 0)
        # 无任务时进度为 0，不出异常
        self.assertEqual(fresh['progress'], 0)

    def test_admin_schedule_updates_period(self):
        self.call('profile-save', project='周期项目', release='V2.0')
        before = self.call('admin-overview')['projects'][0]
        self.assertEqual(before['start'], '')
        self.call('admin-schedule', id=before['id'], start='2026-12-01', end='2027-01-15',
                  revision=before['revision'])
        after = self.call('admin-overview')['projects'][0]
        self.assertEqual((after['start'], after['end']), ('2026-12-01', '2027-01-15'))
        self.assertFalse(after['overdue'])

    def test_schedule_rejects_bad_range_and_stale_revision(self):
        self.call('profile-save', project='校验项目')
        target = self.call('admin-overview')['projects'][0]
        with self.assertRaises(ValueError):
            self.call('admin-schedule', id=target['id'], start='2026-12-31', end='2026-12-01',
                      revision=target['revision'])
        with self.assertRaises(FileExistsError):
            self.call('admin-schedule', id=target['id'], start='2026-12-01', end='2027-01-01',
                      revision='outdated')

    def test_non_admin_reads_overview_but_role_gate_keeps_write_path(self):
        # 总览是只读数据，任何已选角色都可以读（便于成员了解全公司节奏）
        self.ws.action('role', {'role': 'dev'})
        self.role = 'dev'
        overview = self.call('admin-overview')
        self.assertEqual(overview['projects'], [])
        # 调期是管理员专属：dev 角色走 admin-schedule 时项目不存在也会因 id 校验被拒
        with self.assertRaises(ValueError):
            self.call('admin-schedule', id='missing', start='', end='', revision='')

    def test_admin_import_project_from_zentao(self):
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            fixture.title = '上游标题'
            fixture.posts = []
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
            result = self.call('admin-import-project', project='7')
            self.assertIn('已导入', result['message'])
            overview = self.call('admin-overview')
            project = overview['projects'][0]
            self.assertEqual(project['name'], '禅道同步项目')
            self.assertEqual((project['start'], project['end']), ('2026-12-01', '2027-01-31'))
            self.assertFalse(project['overdue'])
            # 二次导入同一项目：更新已有卡片，不产生重复项目
            again = self.call('admin-import-project', project='7', revision=project['revision'])
            self.assertEqual(again['id'], project['id'])
            overview = self.call('admin-overview')
            self.assertEqual(len(overview['projects']), 1)
            self.assertEqual(overview['projects'][0]['name'], '禅道同步项目')
            # 旧 revision 再导入会被乐观锁拒绝
            with self.assertRaises(FileExistsError):
                self.call('admin-import-project', project='7', revision=project['revision'])
            # 非法编号被拒
            with self.assertRaises(ValueError):
                self.call('admin-import-project', project='abc')

    def test_admin_assign_upstream_task_to_role(self):
        with serving(ThreadingHTTPServer(('127.0.0.1', 0), ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            fixture.title = '上游标题'
            fixture.posts = []
            address = 'http://127.0.0.1:' + str(fixture.server_port)
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
            imported = self.call('admin-import-project', project='7')
            project_id = imported['id']
            overview = self.call('admin-overview')
            project = overview['projects'][0]
            upstream = overview['flow'][0]['upstream']
            self.assertEqual([t['id'] for t in upstream], ['101', '102'])
            self.assertFalse(upstream[0]['assigned'])
            # 分配 101 给研发
            result = self.call('admin-assign-task', profile_id=project_id,
                               task_id='101', stage='dev', revision=project['revision'])
            self.assertEqual(result['stage'], 'dev')
            self.assertIn('前端页面', result['name'])
            # 泳道与已分配标记更新
            flow = self.call('admin-overview')['flow'][0]
            self.assertTrue(flow['upstream'][0]['assigned'])
            dev_cards = flow['lanes']['dev']
            self.assertEqual(len(dev_cards), 1)
            self.assertEqual(dev_cards[0]['name'], result['name'])
            # 同一禅道任务不能重复分配
            overview = self.call('admin-overview')
            project = overview['projects'][0]
            with self.assertRaisesRegex(ValueError, '已分配'):
                self.call('admin-assign-task', profile_id=project_id, task_id='101',
                          stage='qa', revision=project['revision'])
            # 非法角色被拒
            with self.assertRaisesRegex(ValueError, '承接角色'):
                self.call('admin-assign-task', profile_id=project_id, task_id='102',
                          stage='release', revision=project['revision'])
            # 未知禅道任务被拒
            with self.assertRaisesRegex(ValueError, '未找到'):
                self.call('admin-assign-task', profile_id=project_id, task_id='999',
                          stage='dev', revision=project['revision'])

    def test_admin_import_requires_zentao_connection(self):
        with patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock'):
            with self.assertRaisesRegex(ZenTaoError, '禅道'):
                self.call('admin-import-project', project='7')
