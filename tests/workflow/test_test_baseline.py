"""Test baselines: AI/import drafts are pending; only a measured manual run passes."""
import json

from ai_work_tasks import workflow
try:
    from .support import ALICE, WorkflowCase
except ImportError:  # ``unittest discover -s tests/workflow``
    from support import ALICE, WorkflowCase

CASE = {'version': 'v1.0', 'environment': '测试环境', 'preconditions': '已部署测试包',
        'steps': ['打开登录页', '输入手机号', '点击登录'], 'expected': '提示登录成功并跳转首页'}


class PendingRuleTests(WorkflowCase):
    def test_ai_generated_case_is_pending_even_if_it_claims_passed(self):
        for source in ('ai', 'import'):
            result = self.save(kind='test', title='登录用例', content='用例说明', source=source,
                               case=dict(CASE, status='passed', actual='应当成功', evidence='想象中的截图'))
            self.assertEqual(result['case']['status'], 'pending', source)
            self.assertEqual(result['case']['actual'], '', source)
            self.assertEqual(result['case']['evidence'], '', source)
            self.assertEqual(result['case']['executed_at'], '', source)
            self.assertEqual(result['case']['executed_by'], '', source)
            self.assertEqual(result['case']['steps'], CASE['steps'], 'the case itself is preserved')
            self.assertEqual(result['case']['expected'], CASE['expected'])

    def test_ai_source_cannot_record_an_execution(self):
        created = self.save(kind='test', title='用例', content='说明', source='ai', case=CASE)
        for source in ('ai', 'import'):
            self.assertRaises(workflow.WorkflowError, self.save, kind='test', id=created['id'], title='用例', content='说明', source=source,
                              executed=True, case=dict(CASE, status='passed', actual='x', evidence='y'))
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', id=created['id'], title='用例', content='说明', source=source,
                          executed=True, case=dict(CASE, status='failed', actual='x'))
        self.assertEqual(self.act('artifacts', {'op': 'history', 'kind': 'test', 'id': created['id']})['versions'], [1])

    def test_manual_case_without_execution_is_pending(self):
        result = self.save(kind='test', title='用例', content='说明', case=dict(CASE, status='passed', actual='x', evidence='y'))
        self.assertEqual(result['case']['status'], 'pending')
        self.assertEqual(result['case']['evidence'], '')

    def test_passed_requires_actual_and_evidence(self):
        created = self.save(kind='test', title='用例', content='说明', case=CASE)
        for missing in ({}, {'actual': '登录成功'}, {'evidence': '截图'}, {'actual': ' ', 'evidence': ' '}):
            with self.assertRaises(workflow.WorkflowError, msg=repr(missing)):
                self.save(kind='test', id=created['id'], title='用例', content='说明', executed=True, case=dict(CASE, status='passed', **missing))
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'test', 'id': created['id']})['case']['status'], 'pending')

    def test_failed_requires_actual_and_keeps_defects(self):
        created = self.save(kind='test', title='用例', content='说明', case=CASE)
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', id=created['id'], title='用例', content='说明', executed=True,
                          case=dict(CASE, status='failed', evidence='截图'))
        failed = self.save(kind='test', id=created['id'], title='用例', content='说明', executed=True,
                           case=dict(CASE, status='failed', actual='页面无提示', evidence='截图 fail.png', defects=['BUG-1', 7]))
        self.assertEqual(failed['case']['status'], 'failed')
        self.assertEqual(failed['case']['defects'], ['BUG-1', '7'])
        self.assertTrue(failed['case']['executed_at'])

    def test_blocked_needs_no_evidence_but_only_via_execution(self):
        created = self.save(kind='test', title='用例', content='说明', case=dict(CASE, status='blocked'))
        self.assertEqual(created['case']['status'], 'pending')
        blocked = self.save(kind='test', id=created['id'], title='用例', content='说明', executed=True, case=dict(CASE, status='blocked'))
        self.assertEqual(blocked['case']['status'], 'blocked')
        self.assertEqual(blocked['case']['executed_at'], '', 'a blocked case is not a measured result')


class MeasuredRunTests(WorkflowCase):
    def test_manual_measured_run_passes_and_is_recorded(self):
        created = self.save(kind='test', title='登录用例', content='说明', case=CASE)
        measured = self.save(kind='test', id=created['id'], title='登录用例', content='说明', executed=True,
                             case=dict(CASE, status='passed', actual='页面提示登录成功并跳转首页', evidence='截图 login-pass.png；响应 200'))
        self.assertEqual(measured['case']['status'], 'passed')
        self.assertEqual(measured['case']['evidence'], '截图 login-pass.png；响应 200')
        self.assertTrue(measured['case']['executed_at'])
        self.assertEqual(measured['case']['executed_by'], '', 'raw identity is never stored in the case')
        self.assertEqual(measured['version'], 2)
        # The earlier pending version is still intact.
        first = self.act('artifacts', {'op': 'get', 'kind': 'test', 'id': created['id'], 'version': 1})
        self.assertEqual(first['record']['case']['status'], 'pending')

    def test_benchmark_fields_can_be_backfilled_without_a_new_case(self):
        created = self.save(kind='test', title='用例', content='说明', case={'steps': '打开页面'})
        filled = self.save(kind='test', id=created['id'], title='用例', content='说明',
                           benchmark={'version': 'v2.0', 'environment': 'Chrome', 'preconditions': '已登录', 'expected': '正常'})
        self.assertEqual(filled['case']['steps'], '打开页面')
        self.assertEqual(filled['case']['version'], 'v2.0')
        self.assertEqual(filled['case']['environment'], 'Chrome')
        self.assertEqual(filled['case']['status'], 'pending')
        # A real run may supply the whole case at once.
        passed = self.save(kind='test', id=created['id'], title='用例', content='说明', executed=True,
                           case=dict(CASE, status='passed', actual='通过', evidence='录屏 pass.mov'))
        self.assertEqual(passed['case']['status'], 'passed')

    def test_editing_a_case_resets_it_to_pending(self):
        created = self.save(kind='test', title='用例', content='说明', case=CASE)
        passed = self.save(kind='test', id=created['id'], title='用例', content='说明', executed=True,
                           case=dict(CASE, status='passed', actual='通过', evidence='截图'))
        self.assertEqual(passed['case']['status'], 'passed')
        self.adopt('test', created['id'], version=passed['version'])
        edited = self.save(kind='test', id=created['id'], title='用例', content='说明', case=dict(CASE, steps=['打开登录页']))
        self.assertEqual(edited['case']['status'], 'pending', 'editing the case invalidates the previous run')
        self.assertEqual(edited['case']['executed_at'], '')
        self.assertEqual(edited['case']['steps'], ['打开登录页'])
        # The adopted, measured version still shows the real pass.
        adopted = self.act('artifacts', {'op': 'get', 'kind': 'test', 'id': created['id']})
        self.assertEqual(adopted['record']['case']['status'], 'passed')
        self.assertEqual(adopted['status'], 'adopted')


class CaseStructureTests(WorkflowCase):
    def test_case_structure_is_validated(self):
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', title='t', content='c', case='text')
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', title='t', content='c', case={'status': 'done'})
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', title='t', content='c', case={'defects': 'BUG-1'})
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', title='t', content='c', case={'defects': [True]})
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', title='t', content='c', case={'defects': ['x'] * 201})
        self.assertRaises(workflow.WorkflowError, self.save, kind='test', title='t', content='c', case={'steps': object()})
        ok = self.save(kind='test', title='t', content='c', case={'status': 'pending', 'defects': [], 'steps': {'a': 1}})
        self.assertEqual(ok['case']['steps'], {'a': 1})
        none = self.save(kind='test', title='t', content='c', case=None)
        self.assertEqual(none['case']['status'], 'pending', 'a test artifact without a case block is a pending case')
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'test'})['items'][0]['case']['status'], 'pending')

    def test_case_only_applies_to_test_kind(self):
        created = self.save(kind='requirement', title='需求', content='c', case=dict(CASE, status='passed', actual='x', evidence='y'))
        self.assertNotIn('case', self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record'])
        self.assertIsNone(created['case'])
        # ``executed`` must be exactly True, not a truthy string.
        self.assertEqual(self.save(kind='test', title='t', content='c', executed='yes',
                                   case=dict(CASE, status='passed', actual='x', evidence='y'))['case']['status'], 'pending')

    def test_imported_case_is_pending_and_marks_its_upstream_status(self):
        packet = {'format': 'ai-work/2', 'id': 'ho-x', 'created': '2026-01-01 00:00:00', 'sender': {'role': 'qa'},
                  'task': {'name': '登录页测试', 'project_id': 'team', 'zentao_project_id': '3', 'zentao_story_id': '88', 'zentao_task_id': '777'},
                  'artifacts': [{'id': 't-1', 'kind': 'test', 'title': '登录用例', 'version': 1, 'source': 'manual', 'content': '说明',
                                 'data': {}, 'case': dict(CASE, status='pending', upstream_status='failed', actual='', evidence='', executed_at='')}],
                  'links': [], 'notes': ''}
        preview = workflow.action(self.root, 'handoff', {'op': 'preview', 'packet': json.dumps(packet)}, task=self.qa, actor=ALICE)
        self.assertEqual(preview['mismatch'], '')
        done = workflow.action(self.root, 'handoff', {'op': 'import', 'token': preview['token'], 'confirmed': True}, task=self.qa, actor=ALICE)
        got = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'test', 'id': done['created'][0]['id']}, task=self.qa, actor=ALICE)
        self.assertEqual(got['case']['status'], 'pending')
        self.assertEqual(got['case']['upstream_status'], 'failed')
        self.assertEqual(got['status'], 'draft')
        self.assertEqual(got['source'], 'import')
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'test'}, )['items'], [], 'imported into the QA task, not the dev task')
