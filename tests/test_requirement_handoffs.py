"""Four roles, five independent workspaces and a read-only ZenTao project fixture."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.domain.requirements import DOC_SECTIONS
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class ReadOnlyProject:
    base = 'https://zentao.example.test'

    def __init__(self, root):
        self.account = root.name

    def assigned(self, *, reuse=False):
        return []

    def iter_project_stories(self, project, product):
        if (project, product) != ('831', '59'):
            raise AssertionError('Expected the bound project and product')
        yield dict(id='55', project_id=project, product_id=product, title='告警筛选', status='active', owner='pm',
                   doc={'features': '按级别筛选', 'acceptance': '只展示匹配的告警'})


class HandoffTests(TestCase):
    roles = {'pm': 'product', 'artist': 'ui', 'web': 'dev', 'api': 'dev', 'tester': 'qa'}

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        share = root / 'share'
        share.mkdir()
        client = patch('ai_work_tasks.core.workspace_connections.ZenTao', ReadOnlyProject)
        client.start()
        self.addCleanup(client.stop)
        self.devices = {}
        self.current = {}
        for user, role in self.roles.items():
            device = self.devices[user] = Workspace(root / user, Mock())
            device.root.mkdir(exist_ok=True)
            atomic(device.root / 'local.json', json_text(dict(
                zentao_account=user, zentao_url=ReadOnlyProject.base, zentao_keyring=True,
                gitlab_account=user, gitlab_url='https://gitlab.example.test', gitlab_keyring=True)))
            profiles = {
                user + '-p': dict(id=user + '-p', product_id='59', project='平台'),
                user + '-j': dict(id=user + '-j', parent_id=user + '-p', zentao_id='831', project='迭代'),
            }
            atomic(device.path, json_text(dict(device.read(), role=role, profiles=profiles)))
            self.call(user, 'team-set', directory=str(share), confirm=True)

    def call(self, user, action, **fields):
        body = dict(role=self.roles[user])
        if user in self.current:
            req = self.current[user]
            body.update(id=req['id'], expected_updated_at=req['updated_at'])
        body.update(fields)
        view = self.devices[user].action('requirements-' + action, body)
        if 'requirement' in view:
            self.current[user] = view['requirement']
        elif view.get('requirements'):
            [self.current[user]] = view['requirements']
        return view

    def prepare(self):
        self.call('pm', 'sync')
        imported = self.current['pm']
        self.assertEqual((imported['story_id'], imported['doc']['features']), ('55', '按级别筛选'))
        doc = dict.fromkeys(DOC_SECTIONS, '筛选说明')
        doc.update(features=imported['doc']['features'], acceptance=imported['doc']['acceptance'],
                   attachments='https://design.example.test/brief')
        self.call('pm', 'save', title=imported['title'], owner='pm', product_id='pm-p', project_id='pm-j',
                  needs_ui=True, doc=doc)
        self.call('pm', 'split', tasks=[
            dict(id='layout', title='筛选布局', kind='ui', owner='artist'),
            dict(id='empty', title='空白状态', kind='ui', owner='artist'),
            dict(id='fe', title='筛选', kind='frontend', owner='web', depends_on=['layout', 'empty']),
            dict(id='be', title='筛选', kind='backend', owner='api'),
            dict(id='test', title='回归', kind='test', owner='tester', depends_on=['fe', 'be']),
        ])
        for stage in ('review', 'handoff', 'ui'):
            self.call('pm', 'transition', to=stage)
        self.call('pm', 'team-share', confirm=True)
        self.call('artist', 'team-refresh')
        self.assertEqual(self.current['artist']['project_id'], 'artist-j')
        for task in ('layout', 'empty'):
            self.call('artist', 'task', task_id=task, status='done',
                      deliverable='https://design.example.test/' + task, version='v1')
        self.call('artist', 'transition', to='dev')

    def submit(self, attempt):
        web = self.call('web', 'team-refresh')
        self.assertEqual([t['id'] for t in web['tasks']], ['fe'])
        self.call('web', 'task', task_id='fe', status='done', deliverable=f'https://git.example.test/mr/{attempt}')
        with self.assertRaises(ValueError):
            self.call('web', 'transition', to='qa', note='后端未交付')
        api = self.call('api', 'team-refresh')
        self.assertEqual([t['id'] for t in api['tasks']], ['be'])
        self.call('api', 'task', task_id='be', status='done', deliverable=f'接口包 v{attempt}')
        self.call('api', 'transition', to='qa', note=f'第 {attempt} 轮，检查筛选与空白状态')
        self.call('tester', 'team-refresh')
        req = self.current['tester']
        self.assertEqual((req['stage'], req['logs'][0]['actor']), ('qa', 'api'))
        handoff = req['handoff']
        self.assertEqual((handoff['test_round'], handoff['submitted_by']), (attempt, 'api'))
        self.assertEqual(handoff['submission'], req['logs'][0]['note'])
        self.assertIn(f'第 {attempt} 轮', handoff['submission'])

    def test_returned_work_requires_acceptance_criteria_before_handing_off_again(self):
        from ai_work_tasks.domain import requirements as rules

        for needs_ui, target in ((True, 'ui'), (False, 'dev')):
            req = dict(stage='handoff', rejected=True, title='筛选', owner='pm', product_id='gridview',
                       needs_ui=needs_ui, doc={'features': '按部门筛选'})
            with self.subTest(target=target), self.assertRaisesRegex(rules.Rejected, '验收条件'):
                rules.apply_transition(req, [], {'to': target}, role='product', actor='pm', time='t')

    def test_return_from_engineering_to_design_then_product_and_resume(self):
        self.prepare()
        self.call('web', 'team-refresh')
        self.call('web', 'task', task_id='fe', status='done', deliverable='已交付初稿')
        with self.assertRaisesRegex(ValueError, '原因'):
            self.call('web', 'transition', to='ui')
        self.call('web', 'transition', to='ui', note='缺少无权限状态')
        ui = self.call('artist', 'team-refresh')
        status = {t['id']: t['status'] for t in ui['tasks']}
        self.assertEqual([status[k] for k in ('layout', 'empty', 'fe')], ['reopened'] * 3)
        self.assertIn('缺少无权限状态', self.call('artist', 'assist-plan')['steps'][0]['draft'])
        self.call('artist', 'transition', to='handoff', note='请补充权限边界')
        self.call('pm', 'team-refresh')
        self.assertEqual(self.current['pm']['stage'], 'handoff')
        self.call('pm', 'transition', to='ui', brief='仅管理员可见', confirm_brief=True)
        self.call('artist', 'team-refresh')
        self.assertIn('仅管理员可见', self.call('artist', 'assist-plan')['steps'][0]['draft'])
        with self.assertRaisesRegex(ValueError, '尚未完成'):
            self.call('artist', 'transition', to='dev')
        for task in ('layout', 'empty'):
            self.call('artist', 'task', task_id=task, status='done',
                      deliverable='https://design.example.test/new/' + task, version='v2')
        self.call('artist', 'transition', to='dev')
        self.submit(1)

    def test_only_reviewed_brief_follows_qa_return_and_resubmission(self):
        self.prepare()
        self.submit(1)
        brief = '筛选为空时应出现空态，第二轮重点检查'
        with self.assertRaisesRegex(ValueError, '确认'):
            self.call('tester', 'transition', to='dev', note='退回修复', brief=brief)
        self.assertEqual(self.call('tester', 'get')['requirement']['stage'], 'qa')
        self.call('tester', 'transition', to='dev', note='退回修复', brief=brief, confirm_brief=True)
        self.call('web', 'team-refresh')
        self.assertEqual(self.current['web']['logs'][0]['brief'], brief)
        plan = self.call('web', 'assist-plan')
        fix = next(s for s in plan['steps'] if s['id'] == 'fix')
        self.assertIn(brief, fix['draft'])
        self.submit(2)
        self.assertNotIn('brief', self.current['tester']['logs'][0])
        self.assertTrue(any(l.get('brief') == brief for l in self.current['tester']['logs']))
        self.assertNotIn(brief, self.call('tester', 'assist-plan')['steps'][0]['draft'])

    def test_delivery_and_ownership(self):
        self.prepare()
        self.call('web', 'sync')
        designs = self.current['web']['handoff']['design']
        self.assertCountEqual([d['url'] for d in designs],
                              ['https://design.example.test/layout', 'https://design.example.test/empty'])
        with self.assertRaises(ValueError):
            self.call('web', 'task', task_id='be', status='done', deliverable='他人任务')
        with self.assertRaises(ValueError):
            self.call('web', 'task', task_id='fe', status='done')
        self.call('api', 'team-refresh')
        own = self.call('web', 'task', task_id='fe', status='done', deliverable='前端提交')
        progress = own['requirement']['handoff']
        self.assertEqual((progress['dev_done'], progress['dev_count']), (1, 2))
        self.assertEqual([task['id'] for task in own['tasks']], ['fe'])
        with self.assertRaises(FileExistsError):
            self.call('api', 'task', task_id='be', status='done', deliverable='过期提交')
        self.call('api', 'team-refresh')
        self.call('api', 'task', task_id='be', status='done', deliverable='后端提交')
        with self.assertRaises(ValueError):
            self.call('api', 'transition', to='qa')
        self.call('api', 'transition', to='qa', note='验收筛选')
        self.call('tester', 'team-refresh')
        with self.assertRaisesRegex(ValueError, '用例'):
            self.call('tester', 'transition', to='acceptance')
        self.assertEqual(self.call('pm', 'team-refresh')['requirements'][0]['stage'], 'qa')

    def test_return_to_design_reopens_development_and_requires_fresh_proof(self):
        self.prepare()
        self.submit(1)
        self.call('tester', 'case', title='筛选结果', task_id='test', status='pass', actual='第一版正确')
        self.call('tester', 'task', task_id='test', status='done')
        self.call('tester', 'transition', to='acceptance', deliverable='初版验证通过')
        self.call('pm', 'team-refresh')
        self.call('pm', 'transition', to='ui', note='补充深色方案')
        self.assertEqual([t['status'] for t in self.call('artist', 'team-refresh')['tasks']], ['reopened'] * 5)
        with self.assertRaises(ValueError):
            self.call('artist', 'transition', to='dev')
        for task in ('layout', 'empty'):
            self.call('artist', 'task', task_id=task, status='done',
                      deliverable='https://design.example.test/dark/' + task, version='v2')
        self.call('artist', 'transition', to='dev')
        self.call('web', 'team-refresh')
        design = self.current['web']['handoff']['design']
        self.assertCountEqual([d['version'] for d in design], ['v1', 'v1', 'v2', 'v2'])
        self.submit(2)
        [case] = self.call('tester', 'get')['cases']
        self.assertEqual((case['status'], case['actual'], case['round']), ('pending', '', 2))
        self.assertEqual(case['results'][0]['actual'], '第一版正确')

    def test_returned_unassigned_defects_are_actionable_without_showing_sibling_tasks(self):
        self.prepare()
        self.submit(1)
        for key in ('', 'layout', 'test', 'be'):
            self.call('tester', 'bug', op='add', task_id=key, title='筛选显示错误' + key)
        self.call('tester', 'transition', to='dev', note='回归失败')
        bugs = self.call('web', 'team-refresh')['bugs']
        self.assertCountEqual([b['task_id'] for b in bugs], ['', 'layout', 'test'])
        for bug in bugs:
            self.call('web', 'bug', op='resolve', bug_id=bug['id'])
        self.assertEqual(self.call('web', 'get')['requirement']['handoff']['active_bugs'], 1)

    def test_failed_retest_records_operator_and_replaces_superseded_pass(self):
        self.prepare()
        self.submit(1)
        [case] = self.call('tester', 'case', title='筛选', task_id='test', status='fail')['cases']
        [bug] = self.call('tester', 'bug', op='add', task_id='fe', case_id=case['id'], title='无匹配')['bugs']
        self.call('tester', 'transition', to='dev', note='筛选失败')
        self.call('web', 'team-refresh')
        self.call('web', 'bug', op='resolve', bug_id=bug['id'])
        self.submit(2)
        self.call('tester', 'case', case_id=case['id'], status='pass', actual='通过')
        [result] = self.call('tester', 'bug', op='fail', bug_id=bug['id'])['cases']
        self.assertEqual((result['round'], result['actor'], result['status']), (2, 'tester', 'fail'))
        self.assertTrue(result['time'])
        self.assertIn('回归失败', result['actual'])

    def test_regression_twice_then_acceptance(self):
        self.prepare()
        self.submit(1)
        self.call('tester', 'case', title='多选筛选', task_id='test', status='pass', actual='通过')
        cases = self.call('tester', 'case', title='空白状态', task_id='test',
                          status='fail', actual='白屏')['cases']
        failed = next(c for c in cases if c['status'] == 'fail')
        [bug] = self.call('tester', 'bug', op='add', task_id='fe', case_id=failed['id'],
                          title='无匹配项时白屏', steps='选择无记录的级别')['bugs']
        for attempt in (2, 3):
            self.call('tester', 'transition', to='dev', note='无匹配项时仍然白屏')
            self.assertFalse(self.call('api', 'team-refresh')['bugs'])
            [returned] = self.call('web', 'team-refresh')['bugs']
            self.assertEqual((returned['status'], returned['task_id'], returned['case_id']),
                             ('active', 'fe', failed['id']))
            with self.assertRaises(ValueError):
                self.call('api', 'bug', op='resolve', bug_id=bug['id'])
            self.call('web', 'bug', op='resolve', bug_id=bug['id'])
            self.submit(attempt)
            snapshot = self.call('tester', 'get')
            self.assertEqual(snapshot['bugs'][0]['status'], 'resolved')
            with self.assertRaisesRegex(ValueError, '用例'):
                self.call('tester', 'bug', op='pass', bug_id=bug['id'])
            for case in snapshot['cases']:
                self.assertEqual((case['round'], case['status'], case['actual']), (attempt, 'pending', ''))
                previous = 'fail' if case['id'] == failed['id'] else 'pass'
                self.assertEqual([(r['round'], r['status'], r['actor']) for r in case['results']],
                                 [(i, previous, 'tester') for i in range(1, attempt)])
                status = 'fail' if attempt == 2 and case['id'] == failed['id'] else 'pass'
                self.call('tester', 'case', case_id=case['id'], status=status,
                          actual='白屏' if status == 'fail' else '正常')
            self.call('tester', 'bug', op='fail' if attempt == 2 else 'pass', bug_id=bug['id'])
        self.call('tester', 'task', task_id='test', status='done')
        self.call('tester', 'transition', to='acceptance', deliverable='回归通过')
        pm = self.call('pm', 'team-refresh')
        self.assertEqual([t['status'] for t in pm['tasks']], ['done'] * 5)
        self.assertEqual({t['id']: len(t['deliverables']) for t in pm['tasks']},
                         {'layout': 1, 'empty': 1, 'fe': 3, 'be': 3, 'test': 0})
        self.assertEqual([c['status'] for c in pm['cases']], ['pass', 'pass'])
        self.assertEqual((pm['bugs'][0]['status'], pm['bugs'][0]['regression']), ('closed', 'pass'))
        self.assertEqual((self.current['pm']['stage'], self.current['pm']['story_id']), ('acceptance', '55'))
        self.call('pm', 'transition', to='release')
        self.call('pm', 'transition', to='done')
        for user in self.roles:
            self.call(user, 'team-refresh')
            self.assertEqual(self.current[user]['stage'], 'done')
            self.assertEqual(self.current[user]['team_revision'], self.current['pm']['team_revision'])
