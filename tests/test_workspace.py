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
from ai_work_tasks.workspace import Workspace, commit_step
from ai_work_tasks.work_task_evidence import git
from ai_work_tasks.workspace_ai import Runs
from ai_work_tasks.workspace_labels import LABEL_RULES
from bind_fixture import bind_open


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
        body = self.rfile.read(int(self.headers['Content-Length'])).decode()
        if self.path == '/user-login.html':
            return self.reply({'result': 'success'})
        if self.path == '/task-create-101-0-0.html':
            fields = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
            self.server.created.append(fields)
            return self.reply({'result': 'success', 'id': 62720, 'locate': '/task-view-62720.html'})
        if self.path.startswith('/bug-resolve-'):
            self.server.resolved.append({k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()})
            return self.reply({'result': 'success', 'locate': '/bug-view-77.html'})
        self.reply({'result': 'fail'})

    def do_GET(self):
        task = dict(id=18, name=self.server.title, assignedTo='alice', status='doing',
                    projectID=1, desc='<p>任务说明</p><a href="https://www.figma.com/design/demo">设计</a>'
                                      '<a href="javascript:alert(1)">跳过</a>')
        if self.path == '/user-login.html':
            return self.reply('<input name="verifyRand" value="abc">')
        if self.path == '/task-create-101-0-0.html':
            return self.reply("<form id='dataform' method='post'>"
                              "<select name='module'><option value='0'>/</option><option value='4135'>/统一监控</option></select>"
                              "<input name='name'><select name='type'></select></form>")
        if self.path == '/bug-resolve-77.html?onlybody=yes':
            return self.reply("<form id='dataform' method='post'><select name='resolution'></select>"
                              "<textarea name='comment'></textarea></form>")
        if self.path == '/bug-view-77.json':
            data = dict(bug=dict(id=77, title='登录后白屏', steps='<p>输入账号密码后<br/>页面一片空白</p>'
                                                      '<a href="https://zentao.test/file/77.png">截图</a>',
                                 severity=2, pri=1, status='active', openedBy='bob', assignedTo='alice',
                                 openedDate='2026-12-20 10:00:00', moduleTitle='登录'),
                        users=dict(bob='鲍勃', alice='爱丽丝'), product=dict(name='示例商城'),
                        actions=[dict(actor='bob', action='opened', date='2026-12-20 10:00:00', comment='')])
        elif self.path.startswith('/my-task-assignedTo-'):
            data = dict(tasks=[task, dict(task, id=19, assignedTo='bob'),
                               dict(task, id=20, deadline='2020-01-01')], pager={'pageTotal': 1})
        elif self.path == '/task-view-18.json':
            data = dict(task=task, project=dict(id=1, name='项目'),
                        story=dict(title='需求标题', spec='<p>需求正文</p>', verify='<p>通过条件</p>'))
        elif self.path == '/task-recordEstimate-18.json':
            data = dict(objectType='task', objectID=18, efforts=[
                dict(id=81, account='alice', date=now().date().isoformat(), consumed='2', left='3', work='核对设计')
            ])
        else:
            return self.reply({'status':'fail'})
        self.reply({'status':'success', 'data':json.dumps(data)})


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        bind_open(self, self.root)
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

    def use_zentao(self, fixture, account='alice'):
        from ai_work_tasks import binding
        address = 'http://127.0.0.1:' + str(fixture.server_port)
        local = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
        local.update(zentao_url=address, zentao_account=account)
        (self.root / 'local.json').write_text(json.dumps(local), encoding='utf-8')
        owner = self.root / '.company' / 'workspace-owner.json'
        if owner.exists():
            payload = json.loads(owner.read_text(encoding='utf-8'))
            payload.update(zentao_url=address, zentao_account=account)
            owner.write_text(json.dumps(payload), encoding='utf-8')
        binding.invalidate(self.root)
        binding.ensure(self.root, live=True)
        self.ws.runs.cancel()
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.ws.action('role', {'role': self.role})
        return address

    def profile_action(self, action, ident):
        return self.call(action, id=ident, revision=self.ws.read()['profiles'][ident]['revision'])

    def switch(self, role):
        self.role = role
        self.call('role')

    def test_first_load_and_http_authorization(self):
        with serving(TaskServer(0, self.root / 'client')) as server:
            def get(path):
                with urlopen(server.address + path, timeout=3) as reply:
                    return reply.read().decode()

            for path in ('/workspace','/workspace.js','/workspace.css'):
                self.assertTrue(get(path))
            with self.assertRaises(HTTPError) as blocked:
                get('/daily/tasks')
            self.assertEqual(blocked.exception.code, 403)
            first = json.loads(get('/api/workspace?summary=1'))
            self.assertEqual(first['role'], '')
            self.assertEqual(first['tasks'], [])
            self.assertFalse(first['binding']['ready'])
            self.assertIsNone(first['library'])
            request = Request(server.address+'/api/workspace/role', data=b'{"role":"dev"}')
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 403)
            request.add_header('X-Notebook-Token', first['token'])
            with self.assertRaises(HTTPError) as denied:
                urlopen(request,timeout=3)
            self.assertEqual(denied.exception.code, 403)
            bind_open(self, self.root / 'client')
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
             patch('ai_work_tasks.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')), \
             patch('ai_work_tasks.workspace.Workspace.inspect', return_value={'head': 'abc123', 'status': '', 'stat': '', 'issue': ''}):
            task = self.call('save', task, name='本机任务', tool='cli', local_path='/tmp/bugfix-repo')['task']
            fixture.posts, fixture.title, fixture.created, fixture.resolved = [], '上游标题', [], []
            address = self.use_zentao(fixture)
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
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
                 patch('ai_work_tasks.workspace.ai.launch_desktop', return_value='已请求打开 Codex'):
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
            with patch('ai_work_tasks.workspace.commit_step', return_value=''), \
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
        main = self.call('profile-save', project='Storefront', stack='Vue', branch='dev')['id']
        # A main project registers repositories only; the branch it posted is not kept.
        self.assertEqual(self.ws.read()['profiles'][main]['branch'], '')
        sub = self.call('profile-save', project='订单管理', release='2.3', parent_id=main, zentao_id='7')['id']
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
        self.call('profile-save', project='订单管理', release='2.3', parent_id='')
        # A main project with children cannot be removed; the sub project can.
        with self.assertRaises(ValueError):
            self.call('profile-delete', **profiles[main])
        self.call('profile-delete', **profiles[sub])
        # Sub project inherits unset fields from the main project; its own branch is kept (branches are per sub project / task).
        sub = self.call('profile-save', project='订单管理', parent_id=main, zentao_id='7', branch='dev')['id']
        task = self.call('save', name='子项目任务', profile_id=sub)['task']
        self.assertEqual((task['stack'], task['branch']), ('Vue', 'dev'))
        # A pasted ZenTao project link is reduced to its numeric id.
        linked = self.call('profile-save', project='链接子项', parent_id=main,
                           zentao_id='https://tasks.example.test/project-task-101-unclosed.html')
        self.assertEqual(self.ws.read()['profiles'][linked['id']]['zentao_id'], '101')
        with self.assertRaises(ValueError):
            self.call('profile-save', project='坏链接', parent_id=main, zentao_id='not-a-project')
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
        with patch('ai_work_tasks.workspace.local_project', return_value=(self.root, self.root, '')):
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
        with patch('ai_work_tasks.workspace.local_project', return_value=(self.root, self.root, '')):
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
        from ai_work_tasks.work_task_plan import gitlab_repositories
        # No token anywhere: the endpoint must answer with a hint, not drop the connection.
        with patch('ai_work_tasks.work_task_plan.gitlab_api', return_value=None):
            result = gitlab_repositories(self.root, refresh=True)
        self.assertEqual(result['projects'], [])
        self.assertIn('GitLab', result['warnings'][0])

    def test_gitlab_repository_list_merges_local_checkouts(self):
        from ai_work_tasks.work_task_plan import gitlab_repositories
        (self.root / 'client-repo').mkdir()
        rows = [{'id': 1, 'name': 'shop-ui', 'path_with_namespace': 'demo/shop-ui', 'web_url': 'http://gl/demo/shop-ui',
                 'default_branch': 'master'},
                {'id': 2, 'name': 'other', 'path_with_namespace': 'x/other', 'web_url': 'http://gl/x/other'}]

        def api(path):
            if path == 'user':
                return {'username': 'alice'}
            return rows if path.startswith('projects') else []
        with patch('ai_work_tasks.work_task_plan.gitlab_api', return_value=api), \
                patch('ai_work_tasks.work_task_plan.local_checkouts', return_value={'demo/shop-ui': '/code/shop-ui'}):
            result = gitlab_repositories(self.root, refresh=True)
        self.assertEqual(result['account'], 'alice')
        # Repositories with a local checkout sort first so they are quick to pick.
        self.assertEqual([p['path'] for p in result['projects']], ['demo/shop-ui', 'x/other'])
        self.assertEqual(result['projects'][0]['local_path'], '/code/shop-ui')
        self.assertEqual(result['projects'][1]['local_path'], '')

    def test_missing_required_fields_are_listed_for_projects_and_tasks(self):
        # A main project with both sides but only a frontend repository is missing the backend one.
        with patch('ai_work_tasks.workspace.local_project', return_value=(self.root, self.root, '')):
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
        self.assertEqual(profiles[sid]['missing'], ['禅道项目'])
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

        with patch('ai_work_tasks.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            full = self.call('profile-save', project='全栈', sides=['frontend', 'backend'], stack='Vue',
                             local_path='/tmp/web', gitlab='http://git.example.test/a/web', branch='dev',
                             backend=dict(stack='Java', rules='服务端约定', repos=[
                                 dict(name='demo-auth', local_path='/tmp/demo-auth', branch='1.0/dev'),
                                 dict(name='demo-gateway', gitlab='http://git.example.test/a/gateway'),
                                 dict(name='空行')]))['id']
            project = self.ws.read()['profiles'][full]
            self.assertEqual(project['sides'], ['frontend', 'backend'])
            # A main project registers repositories only: branches posted for it are dropped.
            self.assertEqual((project['branch'], [r.get('branch') for r in project['backend']['repos']]),
                             ('', [None, None, None]))
            self.assertEqual([r['name'] for r in project['backend']['repos']], ['demo-auth', 'demo-gateway', '空行'])
            # Invalid input is rejected as a whole.
            with self.assertRaises(ValueError):
                self.call('profile-save', project='坏', sides=['mobile'])
            with self.assertRaises(ValueError):
                self.call('profile-save', **dict(project, revision=project['revision'],
                                                 backend=dict(repos=[dict(local_path='/tmp/a'), dict(local_path='/tmp/a')])))

        # Personal defaults carry a backend side too: a fallback branch plus the usual stack / rules.
        self.call('defaults-save', revision=self.ws.read().get('defaults', {}).get('revision'), stack='Vue', tool='codex',
                  backend=dict(branch='master', repos=[]))
        self.assertEqual(self.ws.read()['defaults']['backend']['branch'], 'master')
        # Sub projects choose a branch per side; everything else comes from the main project.
        with patch('ai_work_tasks.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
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
                         ('Java', '服务端约定', '', 'http://git.example.test/a/gateway'))
        # The backend repository name never leaks into the task's own name (regression).
        self.assertEqual((back['name'], gate['name'], gate['repo_name']), ('鉴权接口', '网关接口', 'demo-auth'))
        # Branches: repo rows on the main project are ignored; the personal backend default fills in.
        self.assertEqual((gate['local_path'], gate['branch'], back['branch']), ('/tmp/demo-auth', 'master', 'master'))
        # Sub project tasks take the branch of that sub project (per repository), tasks may still override.
        sub_front = self.call('save', name='子页面', profile_id=sub, side='frontend')['task']
        sub_gate = self.call('save', name='子网关', profile_id=sub, side='backend', repo_index=0)['task']
        sub_other = self.call('save', name='子其他', profile_id=sub, side='backend', repo_index=1)['task']
        overridden = self.call('save', name='子覆盖', profile_id=sub, side='backend', repo_index=0, branch='hotfix')['task']
        self.assertEqual((sub_front['branch'], sub_gate['local_path'], sub_gate['branch'], sub_other['branch'], overridden['branch']),
                         ('feature/x', '/tmp/demo-auth', '1.0/sub', 'master', 'hotfix'))
        # The sub project's backend block only carries branches, so stack / rules must still come
        # from the main project (regression: a non-empty ``backend`` used to shadow the parent's).
        self.assertEqual((sub_gate['stack'], sub_gate['rules']), ('Java', '服务端约定'))
        # Placeholder rows (name only) are kept in settings but never offered to tasks.
        self.assertEqual([r['name'] for r in gate['repos']], ['demo-auth', 'demo-gateway'])
        # A side the project does not configure falls back to its first side; index is clamped.
        wrong = self.call('save', name='越界', profile_id=full, side='frontend', repo_index=9)['task']
        self.assertEqual((wrong['side'], wrong['repo_index']), ('frontend', 0))
        only = self.call('save', name='旧项目后端', profile_id=legacy, side='backend')['task']
        self.assertEqual(only['side'], 'frontend')
        # The AI prompt carries the configuration of the chosen side only.
        self.assertIn('## 技术栈\nJava', self.call('preview', back)['prompt'])
        self.assertNotIn('/tmp/web', self.call('preview', back)['prompt'])
        self.assertIn('/tmp/web', self.call('preview', front)['prompt'])
        self.assertNotIn('demo-auth', self.call('preview', front)['prompt'])
        # Deselecting the backend drops its data rather than hiding it; the frontend checkout stays.
        with patch('ai_work_tasks.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), '')):
            self.call('profile-save', **dict(project, revision=project['revision'], sides=['frontend']))
        trimmed = self.ws.read()['profiles'][full]
        self.assertEqual((trimmed['sides'], trimmed.get('backend')), (['frontend'], {}))
        self.assertEqual((trimmed['local_path'], trimmed['gitlab']), ('/tmp/web', 'http://git.example.test/a/web'))

    def test_dashboard_address_saved_as_root_and_preserves_credentials(self):
        saved = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
        zentao, gitlab = saved['zentao_url'], saved['gitlab_url']
        secrets = {}
        with patch('ai_work_tasks.workspace_connections.vault') as vault:
            vault.return_value.set_password.side_effect = lambda key, account, value: secrets.update({(key, account): value})
            vault.return_value.get_password.side_effect = lambda key, account: secrets[key, account]
            result = self.call('connections-save', zentao_url=zentao + '/my',
                               zentao_account='alice', zentao_password='mock-password',
                               gitlab_url=gitlab + '/', gitlab_account='alice')
            self.assertEqual(result['settings']['zentao_url'], zentao)
            self.assertEqual(result['settings']['gitlab_url'], gitlab)
            self.assertTrue(result['settings']['has_password'])
            self.assertNotIn('mock-password', (self.root / 'local.json').read_text())
            self.assertNotIn('mock-password', json.dumps(result))
            for path in ('/my/', '/my.html', '/my-index.html', '/my?from=login#home'):
                result = self.call('connections-save', zentao_url=zentao + path)
                self.assertEqual(result['settings']['zentao_url'], zentao)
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
        saved = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
        self.assertNotIn('work.example.test', json.dumps(saved))
        self.assertNotIn('gitlab.example.test', json.dumps(saved))

    def test_project_finish_archive_and_task_delete(self):
        main = self.call('profile-save', project='Storefront', stack='Vue')['id']
        sub = self.call('profile-save', project='订单管理', release='2.3', parent_id=main)['id']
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
            address = self.use_zentao(fixture)
            self.call('connections-save', zentao_url=address + '/my', zentao_account='alice')
            form = self.call('zentao-form', project='101')
            self.assertEqual(form['modules']['4135'], '/统一监控')
            with self.assertRaisesRegex(ValueError, '请先为子项目绑定禅道项目'):
                self.call('zentao-create', confirmed=True, project='', name='x')
            with self.assertRaisesRegex(ValueError, '请填写任务名称'):
                self.call('zentao-create', confirmed=True, project='101', name='')
            result = self.call('zentao-create', confirmed=True, project='101', name='新建的禅道任务', type='devel', pri=2,
                               module='4135', estimate=8, estStarted='2026-12-14', deadline='2026-12-20')
            self.assertEqual((result['id'], result['url']), ('62720', '/task-view-62720.html'))
            sent = fixture.created[0]
            self.assertEqual((sent['name'], sent['type'], sent['pri'], sent['module'], sent['estimate']),
                             ('新建的禅道任务', 'devel', '2', '4135', '8'))
            self.assertEqual(sent['assignedTo[]'], 'alice')

    def test_delete_zentao_task_purges_every_local_trace(self):
        with patch('ai_work_tasks.workspace_connections.ZenTao') as client:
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
        with patch('ai_work_tasks.workspace_connections.ZenTao') as client:
            remote = client.return_value
            remote.assigned.return_value = [dict(id='42', name='删除我', project='项目')]
            result = self.call('sync')
        self.assertEqual(result['keys'], [])
        self.assertNotIn('zt-42', {t['key'] for t in self.ws.state()['tasks']})

    def test_loopback_sync_preserves_configuration_and_does_not_write_upstream(self):
        with serving(ThreadingHTTPServer(('127.0.0.1',0),ZenTaoFixture)) as fixture, \
             patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock',no_proxy='127.0.0.1'):
            fixture.posts=[]
            fixture.title='上游标题'
            address=self.use_zentao(fixture)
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
            self.assertTrue(fixture.posts)
            self.assertTrue(all(path == '/user-login.html' for path in fixture.posts))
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
        from ai_work_tasks.zentao_tasks import ZenTao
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
        with patch('ai_work_tasks.zentao_tasks.datetime') as clock:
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
        from ai_work_tasks.zentao_tasks import ZenTao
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
        with patch('ai_work_tasks.zentao_tasks.datetime') as clock:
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
        with patch('ai_work_tasks.workspace_connections.ZenTao') as client:
            client.return_value.competence.return_value = {'people': []}
            with self.assertRaisesRegex(FileExistsError, '仅管理员'):
                self.call('zentao-competence')
            from company_fixture import authorized_workspace
            self.ws = authorized_workspace(self, self.root)
            self.role = self.ws.state(summary=True)['role']
            self.assertEqual(self.role, 'admin')
            with patch('ai_work_tasks.workspace_connections.settings') as settings:
                settings.return_value = {'zentao_ready': False}
                with self.assertRaisesRegex(ValueError, '尚未连接禅道'):
                    self.call('zentao-competence')
                settings.return_value = {'zentao_ready': True}
                with self.assertRaisesRegex(ValueError, '统计周期'):
                    self.call('zentao-competence', period='custom')
                with self.assertRaisesRegex(ValueError, '趋势周期数'):
                    self.call('zentao-competence', trend=20)
                result = self.call('zentao-competence', period='month', trend=0)
            self.assertEqual(result, {'people': []})
            client.return_value.competence.assert_called_with(period='month', trend=0, project=None, current_only=False)
            with patch('ai_work_tasks.workspace_connections.settings') as settings:
                settings.return_value = {'zentao_ready': True}
                with self.assertRaisesRegex(ValueError, '项目编号'):
                    self.call('zentao-competence', project='abc')
                self.call('zentao-competence', period='month', trend=0, project='695', current='1')
            client.return_value.competence.assert_called_with(period='month', trend=0, project='695', current_only=True)


if __name__ == '__main__':
    unittest.main()
