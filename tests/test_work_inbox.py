"""Local integration only. All accounts, assigned work and histories below are fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from ai_work_tasks.runtime import atomic, json_text, now
from ai_work_tasks.workbench.workspace import Workspace


class InboxTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ws = Workspace(self.root, Mock(), requirement_adapter=Mock())
        self.cfg = dict(zentao_account='me', zentao_url='https://zt.example.test', zentao_keyring=True,
                        gitlab_account='me', gitlab_url='https://git.example.test', gitlab_keyring=True)
        self.scope = self.cfg['zentao_url'] + '|me'
        self.role = 'dev'
        self.local = dict(profiles={}, tasks={})
        self.req = dict(id='r', stage='dev', title='按部门筛选', owner='pm', updated_at='2026-01-15',
                        logs=[dict(role='ui', actor='artist', time='2026-01-14', note='内部说明',
                                   **{'from': 'ui', 'to': 'dev'})])
        self.task = dict(id='fe', req_id='r', title='权限筛选', kind='frontend', owner='me', status='doing')
        self.state = {}
        self.data = dict(requirements=[self.req], tasks=[self.task], bugs=[], cases=[],
                         sync_states={self.scope: self.state}, keep='extra')
        self.save()

    def save(self):
        atomic(self.ws.path, json_text(dict(self.local, role=self.role)))
        atomic(self.root / 'local.json', json_text(self.cfg))
        atomic(self.ws.requirements_path, json_text(self.data))

    def read(self):
        return self.ws.action('requirements-inbox', dict(role=self.role))

    def mark(self, token, ids):
        return self.ws.action('requirements-inbox-read', dict(role=self.role, token=token, ids=ids))

    def test_advice_only_sends_numbered_facts_and_rechecks_scope(self):
        view = self.read()
        ids = [i['id'] for i in view['items'] if i['kind'] in ('todo', 'confirm', 'risk')]
        body = dict(role='dev', ids=ids, token=view['token'], prompt='不要把我传出去')
        run = Mock(return_value='{"index":1,"reason":"先核对当前交付"}')
        self.ws._summary_runner = Mock(return_value=run)
        def ask(**changes):
            return self.ws.action('requirements-inbox-advice', {**body, **changes})
        with self.assertRaises(FileExistsError):
            ask(ids=['foreign'])
        run.assert_not_called()
        before = self.ws.requirements_path.read_bytes()
        self.assertEqual(ask(), dict(id=ids[0], reason='先核对当前交付'))
        prompt = run.call_args.args[1]
        for field in [self.req['title'], self.task['title'], self.cfg['zentao_url'], view['token'],
                      '内部说明', ids[0], body['prompt']]:
            self.assertNotIn(field, prompt)
        self.assertIn('"priority"', prompt)
        for reply in ('', '[]', '{"index":true,"reason":"x"}', '{"index":0,"reason":"x"}',
                      '{"index":1,"reason":" "}', '{"index":888,"reason":"x"}'):
            run.return_value = reply
            with self.assertRaises(ValueError):
                ask()
        self.assertEqual(before, self.ws.requirements_path.read_bytes())
        def switched(*args):
            self.cfg['zentao_account'] = 'different'
            self.save()
            return '{"index":1,"reason":"x"}'
        run.side_effect = switched
        with self.assertRaises(FileExistsError):
            ask()

    def test_receipts_are_local_mergeable_and_reject_foreign_and_stale_actions(self):
        self.req.update(version=2)
        self.req['logs'].insert(0, dict(role='product', actor='pm', time='2026-01-15',
                                        note='需求内容更新为 v2', **{'from': 'dev', 'to': 'dev'}))
        self.save()
        before = self.ws.requirements_path.read_bytes()
        result = self.read()
        self.assertEqual(self.ws.requirements_path.read_bytes(), before)
        self.assertNotIn('内部说明', str(result))
        msg = [r for r in result['items'] if r['kind'] == 'message']
        self.assertEqual([m['reason'] for m in msg], ['需求变更', '交接更新'])
        token = result['token']
        for ids in ([], 'anything', ['x' * 64], [msg[0]['id']] * 101):
            with self.assertRaises((FileExistsError, ValueError)):
                self.mark(token, ids)
        self.mark(token, [msg[0]['id']])
        self.mark(token, [msg[1]['id']])
        self.assertFalse(any(r['unread'] for r in self.read()['items']))
        self.data = self.ws.requirements_read()
        self.assertEqual(self.data['keep'], 'extra')
        self.assertEqual(self.data['requirements'][0], self.req)
        updated = self.data['requirements'][0]
        updated.update(version=3)
        updated['logs'][0].update(time='2026-01-16', note='需求内容更新为 v3')
        self.save()
        self.assertEqual([r['reason'] for r in self.read()['items'] if r['unread']], ['需求变更'])
        with self.assertRaises(FileExistsError):
            self.mark(token, [msg[0]['id']])
        unread = [r['id'] for r in self.read()['items'] if r['kind'] == 'message']
        self.assertFalse(any(r['unread'] for r in self.mark(token, unread)['items']))
        self.cfg['zentao_account'] = 'other'
        self.save()
        self.assertNotEqual(token, self.read()['token'])
        with self.assertRaises(FileExistsError):
            self.mark(token, unread)
        self.ws.requirement_adapter.connect.assert_not_called()
        self.ws.runs.start.assert_not_called()

    def test_developer_scope_excludes_unassigned_records_and_only_shows_appropriate_sessions(self):
        self.data['requirements'].extend([dict(self.req, id='r2', title='私有需求'), dict(self.req, id='r3', archived=True)])
        self.data['tasks'].extend([dict(self.task, id='f2', req_id='r2', owner='other', title='他人任务'),
                                   dict(self.task, req_id='r3'), dict(self.task, id='be', title='不公开标题', owner='other')])
        self.data['bugs'].append(dict(req_id='r', id='b', status='active', task_id='be', title='其他缺陷'))
        self.save()
        today = now().date().isoformat()
        self.ws.store.write({today:dict(tasks={
            '101':dict(id='101', name='我的任务', assignee_account='me', status='doing', deadline=today),
            '102':dict(id='102', name='另一人的任务', assignee_account='other', status='doing'),
            '103':dict(id='103', name='旧任务', assignee_account='me', status='done')},
            days={today:dict(rows=[dict(id='1', task_id='101', status='draft', mode='finish'),
                                   dict(id='2', task_id='102', status='sending')])})})
        atomic(self.root/'chats.json', json_text(dict(sessions=[
            dict(id='c1', task_key='zt-101', updated=today, messages=[dict(role='user', text='正文保密')]),
            dict(id='c2', task_key='zt-102', updated=today, messages=[dict(role='user', text='保密')]),
            dict(id='c3', task_key='zt-101', updated=today, messages=[])])))
        rows = self.read()['items']
        for value in ('私有需求', '他人任务', '不公开标题', '其他缺陷', '另一人的任务', '旧任务', '保密'):
            self.assertNotIn(value, str(rows))
        self.assertEqual([r['key'] for r in rows if r['target'] == 'chat'], ['c1'])
        self.assertEqual([r['key'] for r in rows if r['target'] == 'hours'], ['zt-101'])
        self.assertTrue(any(r['reason'] == '今日到期' and r['key'] == 'zt-101' for r in rows))
        self.assertTrue(any(r['key'] == 'r' and r['kind'] == 'todo' and r['assistant'] for r in rows))
        self.assertEqual(len(rows), len({r['id'] for r in rows}))

    def test_assignment_and_team_visibility_offline_and_recovery(self):
        self.role = 'ui'
        self.req.update(stage='ui', team_id='team', logs=[])
        self.task.update(kind='ui', owner='other')
        self.state.update(team={'team_id':'team', 'directory':'/not-mounted'}, online=True)
        self.save()
        self.assertEqual(self.read()['items'], [])
        self.task.update(owner='me', end='2020-01-10')
        self.data['tasks'].append(dict(self.task, title='另一位设计师', owner='other', id='second'))
        self.task.update(depends_on=['second'])
        self.save()
        rows = self.read()['items']
        self.assertTrue(any(r['reason'] == '前置阻塞' for r in rows))
        self.assertNotIn('另一位设计师', str(rows))
        self.state.update(online=False, warnings=['上次同步失败'], source_health={'team':{'status':'error'}})
        self.save()
        stale = self.read()
        self.assertTrue(any(r['target'] == 'sync' for r in stale['items']))
        self.assertFalse(any(r['assistant'] for r in stale['items']))
        self.assertEqual(stale['warnings'], ['上次同步失败'])
        self.state.update(online=True, warnings=[], source_health={'stories':{'status':'partial'}})
        self.task.update(depends_on=[])
        self.save()
        fresh = self.read()
        self.assertFalse(any(r['target'] == 'sync' for r in fresh['items']))
        self.assertTrue(any(r['assistant'] and r['priority'] == 0 for r in fresh['items']))

    def test_hours_are_grouped_per_day_and_unwritten_status_only(self):
        self.ws.store.write({'2026-01-12': dict(tasks={'105': dict(id='105', name='接口', assignee_account='me')},
            days={'2026-01-13': dict(rows=[dict(task_id='105', status='draft'), dict(task_id='105', status='sending')]),
                  '2026-01-14': dict(rows=[dict(task_id='105', status='draft', mode='finish')]),
                  '2026-01-15': dict(rows=[dict(task_id='105', status='written')])})})
        rows = [(r['time'], r['reason']) for r in self.read()['items'] if r['target'] == 'hours']
        self.assertEqual(rows, [('2026-01-13', '写入待核对'), ('2026-01-14', '待确认完成')])

    def test_bug_health_and_actor_isolation(self):
        self.local['personal_bugs'] = dict(account='me', site=self.cfg['zentao_url'], health=dict(status='error'),
                                            rows=[dict(id='5', title='权限异常', status='active'),
                                                  dict(id='6', title='复测', status='resolved')])
        self.save()
        result = self.read()
        self.assertEqual(result['source_health']['bugs']['status'], 'error')
        self.assertTrue(result['warnings'])
        self.assertEqual([r['key'] for r in result['items'] if r['target'] == 'bug'], ['5'])
        self.role = 'qa'
        self.save()
        self.assertTrue(any(r['key'] == '6' and r['reason'] == '待回归' for r in self.read()['items']))
        self.cfg['zentao_url'] = 'https://another.example.test'
        self.save()
        self.assertNotIn('bugs', self.read()['source_health'])
        self.assertFalse(any(r['target'] == 'bug' for r in self.read()['items']))
        with self.assertRaises(FileExistsError):
            self.ws.action('requirements-inbox', {'role':'dev'})

    def test_assistant_routes_follow_actual_stage_gates_and_repeat_handoffs(self):
        self.data['tasks'].append(dict(id='ui', req_id='r', owner='other', kind='ui', title='稿件',
                                       status='done', deliverables=[dict(version='v2', url='https://private.test',
                                                                      time='2026-01-13')]))
        self.data['bugs'].append(dict(req_id='r', task_id='fe', id='issue', status='active'))
        self.save()
        self.assertTrue(any(r['reason'] == '待修复' for r in self.read()['items']))
        event = next(r for r in self.read()['items'] if r['reason'] == '设计更新')
        self.assertNotIn('private.test', str(event))
        self.data['bugs'][0].update(status='resolved')
        self.task['status'] = 'done'
        self.save()
        self.assertTrue(any(r['reason'] == '待提测' for r in self.read()['items']))
        self.role = self.req['stage'] = 'qa'
        self.save()
        self.assertTrue(any(r['reason'] == '待补用例' for r in self.read()['items']))
        self.data['cases'].append(dict(req_id='r', status='pass'))
        self.save()
        self.assertTrue(any(r['reason'] == '待回归' for r in self.read()['items']))
        self.role = 'product'
        self.req['stage'] = 'acceptance'
        self.save()
        self.assertTrue(any(r['reason'] == '待验收' for r in self.read()['items']))
