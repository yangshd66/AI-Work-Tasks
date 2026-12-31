"""Personal plans through employee workspaces sharing a temporary team directory."""
from unittest import TestCase
from unittest.mock import Mock

from ai_work_tasks.runtime import atomic, configuration, json_text, now

if __package__:
    from . import test_requirement_handoffs as flow
else:
    import test_requirement_handoffs as flow


class PersonalPlanFlowTests(TestCase):
    def setUp(self):
        self.team = flow.HandoffTests()
        self.addCleanup(self.team.doCleanups)
        self.team.setUp()
        self.call = self.team.call
        for ws in self.team.devices.values():
            ws.requirement_adapter = Mock()
            ws._summary_runner = Mock(side_effect=AssertionError('Unexpected model request'))
            self.addCleanup(ws.requirement_adapter.connect.assert_not_called)
            self.addCleanup(ws.runs.start.assert_not_called)

    def inbox(self, user):
        ws = self.team.devices[user]

        def snapshot():
            return {path: path.read_bytes() for root in (ws.root, ws.root.parent / 'share')
                    for path in root.rglob('*.json')}

        before = snapshot()
        view = self.call(user, 'inbox')
        self.assertEqual(snapshot(), before)
        self.assertEqual(view['role'], self.team.roles[user])
        return view

    def receive(self, user, next_action):
        self.call(user, 'team-refresh')
        req = self.team.current[user]
        view = self.inbox(user)
        items = {item['id']: item for item in view['items']}
        self.assertIn('已延期', {item['reason'] for item in items.values()})
        self.assertIn(next_action, {item['reason'] for item in items.values()})
        [entry] = view['plan']
        chosen = items[entry['id']]
        self.assertEqual((chosen['key'], chosen['reason']), (req['id'], '待接手'))
        self.assertEqual(entry['due'], req['due'])
        self.assertIn('handoff', entry['flags'])
        self.assertIn('urgent', entry['flags'])
        self.assertRegex(entry['why'], '[一-龥]')

        messages = [item['id'] for item in items.values() if item['unread']]
        self.assertTrue(messages)
        marked = self.call(user, 'inbox-read', token=view['token'], ids=messages)
        self.assertEqual((marked['role'], marked['plan']), (view['role'], view['plan']))
        self.assertEqual(self.call(user, 'get')['requirement']['receipt']['mine'], 'pending')

        accepted = self.call(user, 'receipt', accepted=True, confirm=True)['requirement']
        self.assertEqual((accepted['stage'], accepted['receipt']['mine']), (req['stage'], 'accepted'))
        current = self.inbox(user)
        [step] = current['plan']
        [chosen] = [item for item in current['items'] if item['id'] == step['id']]
        self.assertEqual((chosen['key'], chosen['reason']), (req['id'], next_action))
        self.assertEqual(step['due'], req['due'])
        self.assertNotIn('handoff', step['flags'])

    def test_one_overdue_requirement_follows_four_explicit_handoffs(self):
        self.call('pm', 'save', title='部门筛选', product_id='pm-p', project_id='pm-j', owner='pm',
                  needs_ui=True, due='2020-01-01', doc=dict(features='选择部门', acceptance='只展示选中部门'))
        self.call('pm', 'split', tasks=[
            dict(id='design', kind='ui', owner='artist', title='筛选菜单'),
            dict(id='fe', kind='frontend', owner='web', title='筛选逻辑'),
            dict(id='test', kind='test', owner='tester', title='筛选回归'),
        ])
        for stage in ('review', 'handoff', 'ui'):
            self.call('pm', 'transition', to=stage)
        self.call('pm', 'team-share', confirm=True)
        self.receive('artist', '待设计')
        self.call('artist', 'task', task_id='design', status='done',
                  deliverable='https://design.example.test/filter', version='v1')
        self.call('artist', 'transition', to='dev')
        self.receive('web', '待研发')
        self.call('web', 'task', task_id='fe', status='done', deliverable='筛选已实现')
        self.call('web', 'transition', to='qa', note='核对筛选范围')
        self.receive('tester', '待补用例')
        self.call('tester', 'case', task_id='test', title='选择部门', status='pass', actual='只展示选中部门')
        self.call('tester', 'task', task_id='test', status='done')
        self.call('tester', 'transition', to='acceptance', deliverable='回归通过')
        self.receive('pm', '待验收')

    def test_plan_is_limited_to_current_assignments_and_excludes_context(self):
        ws = self.team.devices['web']
        data = ws.requirements_read()
        scope = flow.ReadOnlyProject.base + '|web'
        state = data['sync_states'][scope]
        state['source_health'] = dict(stories=dict(status='error'))
        team = state['team']['team_id']
        for key, owner, fields in (
                ('mine', 'web', dict(team_id=team)),
                ('other', 'api', dict(team_id=team)),
                ('archived', 'web', dict(team_id=team, archived=True)),
                ('previous-team', 'web', dict(team_id='old')),
                ('previous-account', 'web', dict(sync_scope=flow.ReadOnlyProject.base + '|old'))):
            data['requirements'].append(dict(id=key, title=key, stage='dev', owner='pm', **fields,
                logs=[{'role': 'product', 'actor': 'pm', 'from': 'handoff', 'to': 'dev', 'time': 't1'}]))
            data['tasks'].append(dict(id=key, req_id=key, kind='frontend', title=key, owner=owner, status='doing'))
        atomic(ws.requirements_path, json_text(data))
        day = now().date().isoformat()
        task = dict(id='101', name='个人任务', assignee_account='web', status='doing')
        ws.store.write({day: dict(tasks={'101': task}, days={})})
        chat = dict(id='chat', task_key='zt-101', updated=day, messages=[dict(role='user', text='会话正文')])
        atomic(ws.root / 'chats.json', json_text(dict(sessions=[chat])))
        view = self.inbox('web')
        items = {item['id']: item for item in view['items']}
        self.assertTrue({'chat', 'sync'} <= {item['target'] for item in items.values()})
        self.assertTrue(any(item['kind'] == 'message' for item in items.values()))
        self.assertEqual({i['key'] for i in items.values() if i['target'] == 'requirement'}, {'mine'})
        planned = [items[entry['id']] for entry in view['plan']]
        self.assertCountEqual([(i['key'], i['kind']) for i in planned], [('mine', 'todo'), ('zt-101', 'todo')])
        self.assertNotIn('会话正文', str(view))

        atomic(ws.root / 'local.json', json_text(dict(configuration(ws.root), zentao_account='new')))
        self.assertEqual(self.inbox('web')['plan'], [])

    def test_qa_distinguishes_other_testers_failures_from_personal_regressions(self):
        ws = self.team.devices['tester']
        data = ws.requirements_read()
        state = data['sync_states'][flow.ReadOnlyProject.base + '|tester']
        data['requirements'] = [dict(id='r', title='筛选', stage='qa', team_id=state['team']['team_id'])]
        data['tasks'] = [
            dict(req_id='r', id='a', kind='test', title='权限', owner='tester', status='done'),
            dict(req_id='r', id='b', kind='test', title='他人任务', owner='peer', status='doing'),
        ]
        data['cases'] = [dict(req_id='r', id='one', task_id='a', status='pass'),
                         dict(req_id='r', id='two', task_id='b', status='fail', title='他人用例')]
        data['bugs'] = [dict(req_id='r', id='bug', case_id='two', status='active', title='他人缺陷')]
        for status, reason, flag in [('pass', '等待协作', 'waiting'), ('fail', '回归异常', 'urgent')]:
            with self.subTest(status=status):
                data['cases'][0]['status'] = status
                atomic(ws.requirements_path, json_text(data))
                view = self.inbox('tester')
                [entry] = view['plan']
                [item] = [i for i in view['items'] if i['id'] == entry['id']]
                self.assertEqual((item['reason'], entry['flags']), (reason, [flag]))
                self.assertNotIn('他人', str(view))
