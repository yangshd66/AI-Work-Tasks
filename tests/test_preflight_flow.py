"""Read-only delivery checks across independent employee workspaces and a test team share."""
from unittest import TestCase
from unittest.mock import Mock

if __package__:
    from . import test_requirement_handoffs as flow
else:
    import test_requirement_handoffs as flow


class PreflightFlowTests(TestCase):
    def setUp(self):
        self.team = flow.HandoffTests()
        self.addCleanup(self.team.doCleanups)
        self.team.setUp()
        self.call = self.team.call
        self.runner = Mock(return_value='建议再次核实边界用例。')
        for device in self.team.devices.values():
            device._assist_model = Mock(return_value='review-fixture')
            device._summary_runner = Mock(return_value=self.runner)

    def inspect(self, user, target, blocked=False, **draft):
        row = self.team.current[user]
        local = self.team.devices[user].requirements_path
        before = local.read_bytes()
        view = self.call(user, 'preflight', to=target, **draft)
        self.assertEqual(before, local.read_bytes())
        self.assertEqual((view['id'], view['updated_at'], view['stage'], view['to']),
                         (row['id'], row['updated_at'], row['stage'], target))
        checks = view['checks']
        self.assertTrue(checks)
        self.assertEqual(len(checks), len({c['key'] for c in checks}))
        self.assertTrue(all(c['label'] and c['detail'] and c['level'] in ('pass', 'warn', 'block', 'unknown')
                            for c in checks))
        self.assertEqual(any(c['level'] == 'block' for c in checks), blocked, checks)
        self.runner.assert_not_called()
        return view

    def test_product_forward_skip_and_missing_acceptance(self):
        fields = dict(title='只调整接口', product_id='pm-p', project_id='pm-j', needs_ui=False, owner='pm')
        self.call('pm', 'save', **fields, doc=dict(features='过滤'))
        self.inspect('pm', 'review')
        self.call('pm', 'transition', to='review')
        self.inspect('pm', 'handoff', blocked=True)
        self.call('pm', 'save', **fields, doc=dict(features='过滤', acceptance='展示匹配项'))
        self.inspect('pm', 'handoff')
        self.call('pm', 'transition', to='handoff')
        with self.assertRaises(ValueError):
            self.call('pm', 'preflight', to='ui')
        self.inspect('pm', 'dev')

    def test_ui_reopened_tasks_require_new_design_and_simulation_does_not_publish(self):
        self.team.prepare()
        self.call('web', 'team-refresh')
        self.call('web', 'transition', to='ui', note='补充空态')
        self.call('artist', 'team-refresh')
        self.call('artist', 'task', task_id='layout', status='done',
                  deliverable='https://design.example.test/v2/layout', version='v2')
        self.inspect('artist', 'dev', blocked=True)
        rev = self.team.current['artist']['team_revision']
        draft = dict(task_id='empty', deliverable='https://design.example.test/v2/empty', note='v2')
        self.inspect('artist', 'dev', **draft)
        other = self.call('pm', 'team-refresh')
        self.assertEqual(other['requirements'][0]['team_revision'], rev)
        self.assertEqual(next(t['status'] for t in other['tasks'] if t['id'] == 'empty'), 'reopened')
        self.call('artist', 'task', task_id='empty', status='done', deliverable=draft['deliverable'], version='v2')
        self.call('artist', 'transition', to='dev')
        self.assertEqual(self.team.current['artist']['stage'], 'dev')

    def test_development_checks_team_dependencies_without_disclosing_sibling_defects(self):
        self.team.prepare()
        self.team.submit(1)
        self.call('tester', 'bug', op='add', task_id='be', title='后端独有缺陷')
        self.call('tester', 'transition', to='dev', note='请修复')
        self.call('api', 'team-refresh')
        self.call('api', 'task', task_id='be', status='done', deliverable='后端交付材料')
        self.call('web', 'team-refresh')
        web = self.call('web', 'task', task_id='fe', status='done', deliverable='前端交付材料')
        self.assertEqual(web['bugs'], [])
        self.assertEqual(web['requirement']['handoff']['dev_done'], 2)
        result = self.inspect('web', 'qa', blocked=True, note='已自测')
        self.assertNotIn('后端独有缺陷', str(result))
        self.assertNotIn('后端交付材料', str(result))
        with self.assertRaises(ValueError):
            self.call('web', 'transition', to='qa', note='已自测')

    def test_only_current_round_passes_can_go_to_product_then_release(self):
        self.team.prepare()
        self.team.submit(1)
        self.call('tester', 'case', title='空态', task_id='test', status='pass', actual='列表为空')
        self.call('tester', 'transition', to='dev', note='补充提示')
        self.team.submit(2)
        draft = dict(task_id='test', deliverable='用例 1/1 通过')
        self.inspect('tester', 'acceptance', blocked=True, **draft)
        [case] = self.call('tester', 'get')['cases']
        self.call('tester', 'case', case_id=case['id'], status='pass', actual='显示空态提示')
        self.inspect('tester', 'acceptance', **draft)
        self.assertEqual(self.team.current['tester']['stage'], 'qa')
        self.call('tester', 'task', task_id='test', status='done')
        self.call('tester', 'transition', to='acceptance', deliverable=draft['deliverable'])
        self.call('pm', 'team-refresh')
        self.inspect('pm', 'release')
        self.call('pm', 'transition', to='release')
        self.inspect('pm', 'done')

    def test_unassigned_designer_cannot_request_review_by_spoofing_the_owner(self):
        self.call('pm', 'save', title='设计验收', product_id='pm-p', project_id='pm-j', owner='pm',
                  needs_ui=True, doc=dict(features='选择部门', acceptance='只展示选中部门'))
        self.call('pm', 'split', tasks=[dict(id='page', title='页面', kind='ui', owner='other')])
        for stage in ('review', 'handoff', 'ui'):
            self.call('pm', 'transition', to=stage)
        self.call('pm', 'team-share', confirm=True)
        self.call('artist', 'team-refresh')
        with self.assertRaises(ValueError):
            self.call('artist', 'preflight', to='dev', actor='other', task_id='page',
                      deliverable='https://design.example.test/v1')
        self.runner.assert_not_called()

    def test_wrong_role_target_and_unseen_team_revision_are_rejected(self):
        self.team.prepare()
        self.call('web', 'team-refresh')
        self.call('api', 'team-refresh')
        for user, fields in [('web', dict(role='product', to='qa')), ('artist', dict(to='qa', actor='web')),
                             ('web', dict(to='ui')), ('web', dict(to='qa', expected_updated_at='old'))]:
            with self.subTest(user=user, fields=fields), self.assertRaises(
                    (ValueError, FileExistsError, FileNotFoundError)):
                self.call(user, 'preflight', **fields)
        self.call('api', 'task', task_id='be', status='done', deliverable='已交付')
        with self.assertRaises(FileExistsError):
            self.call('web', 'preflight', to='qa')
        self.runner.assert_not_called()

    def test_ai_only_gets_reviewed_checks_and_never_executes_the_transition(self):
        self.team.prepare()
        self.call('web', 'team-refresh')
        self.call('web', 'task', task_id='fe', status='done', deliverable='https://git.example.test/private')
        draft = dict(to='qa', note='不公开的提测材料', brief='私有交接上下文')
        self.inspect('web', 'qa', blocked=True, note=draft['note'])
        self.call('api', 'team-refresh')
        self.call('api', 'task', task_id='be', status='done', deliverable='接口配置文件')
        self.call('web', 'team-refresh')
        self.inspect('web', 'qa', blocked=True)
        view = self.inspect('web', 'qa', note=draft['note'], brief=draft['brief'])
        self.assertTrue(view['token'] and view['preview'])
        request = dict(draft, token=view['token'])
        with self.assertRaises(ValueError):
            self.call('web', 'preflight-ai', **request)
        with self.assertRaises(FileExistsError):
            self.call('web', 'preflight-ai', **dict(request, note='改写后说明'), confirm=True)
        self.runner.assert_not_called()
        before = self.call('web', 'get')
        response = self.call('web', 'preflight-ai', **request, confirm=True)
        self.runner.assert_called_once()
        self.assertEqual(response, dict(token=view['token'], text=self.runner.return_value))
        self.assertEqual(self.call('web', 'get'), before)
        for private in (draft['note'], draft['brief'], '告警筛选', '按级别筛选', '只展示匹配的告警', '接口配置文件',
                        'artist', 'example.test', before['requirement']['id']):
            self.assertNotIn(private, view['preview'])
            self.assertNotIn(private, self.runner.call_args.args[-1])

    def test_ai_discards_a_result_when_a_teammate_updates_during_inference(self):
        self.team.prepare()
        self.call('web', 'team-refresh')
        self.call('api', 'team-refresh')
        view = self.inspect('web', 'qa', blocked=True)

        def change(*_):
            self.call('api', 'task', task_id='be', status='done', deliverable='后端修订')
            return '本次建议已过期'

        self.runner.side_effect = change
        with self.assertRaises(FileExistsError):
            self.call('web', 'preflight-ai', to='qa', token=view['token'], confirm=True)
        self.runner.assert_called_once()
