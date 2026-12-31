"""Additional evidence must remain scoped, optional and independent from the local decision."""
from unittest import TestCase
from unittest.mock import Mock

from ai_work_tasks.domain.preflight_evidence import source_check
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError

if __package__:
    from . import test_requirement_quality as quality
else:
    import test_requirement_quality as quality


class PreflightEvidenceTests(TestCase):
    def setUp(self):
        self.site = site = quality.RequirementQualityTests()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.ws = site.ws
        self.ws._assist_model = Mock(return_value='测试模型')
        self.runner = Mock(return_value='请核对导出功能的异常路径。')
        self.ws._summary_runner = Mock(return_value=self.runner)
        site.row.update(stage='qa', updated_at='t1', title='不外传的需求名称', test_round=2,
                        doc=dict(features='不外传的需求说明', acceptance='内部验收条件'))
        site.data['tasks'][0].update(kind='frontend', status='done', title='任务明细')
        site.data['cases'] = [dict(id='local', req_id='r', status='pass', round=1, remote_case_id='207',
                                   remote_case_version='1', remote_run_id='7', remote_test_task_id='51')]
        site.save()
        self.fields = dict(id='r', role='qa', expected_updated_at='t1', to='acceptance')

    def call(self, suffix='', **kwargs):
        return self.ws.action('requirements-preflight' + suffix, dict(self.fields, **kwargs))

    def test_remote_scope_version_and_partial_results_are_read_only(self):
        site = self.site
        before = self.ws.requirements_path.read_bytes()
        initial = self.call()
        self.assertTrue(initial['quality_available'])
        site.adapter.connect.assert_not_called()
        self.assertIn('本轮用例 0 条', initial['preview'])
        runs = site.pages['/testtask-cases-51.json']['runs']
        runs[0].update(lastRunResult='fail', title='私有执行标题')
        runs[1].update(lastRunResult='pass')
        site.pages['/project-bug-10.json']['bugs'][0].update(status='active', title='私有缺陷标题')
        original = site.client.view.side_effect

        def partial(path):
            if path == '/testtask-cases-52.json':
                raise ZenTaoError('账号没有对应权限')
            return original(path)

        site.client.view.side_effect = partial
        result = self.call('-quality', token=initial['token'], product='99', project='999')
        findings = {r['key']: r for r in result['checks']}
        self.assertEqual(findings['remote_scope']['level'], 'unknown')
        self.assertEqual(findings['remote_versions']['level'], 'warn')
        self.assertIn('已读 1 条', findings['remote_runs']['detail'])
        self.assertIn('失败 1', findings['remote_runs']['detail'])
        self.assertIn('激活 1', findings['remote_bugs']['detail'])
        self.assertNotIn('私有', str(result))
        self.assertNotIn('999', str(site.client.view.call_args_list))
        self.assertFalse(any(r['level'] == 'block' for r in result['checks']))
        self.assertEqual(self.ws.requirements_path.read_bytes(), before)
        self.runner.assert_not_called()

    def test_missing_remote_result_and_scope_do_not_grant_clearance(self):
        self.site.pages['/testtask-cases-51.json']['runs'] = []
        self.site.pages['/project-bug-10.json']['bugs'] = []
        result = self.call('-quality', token=self.call()['token'])
        self.assertTrue(all(c['level'] == 'unknown' for c in result['checks']))
        self.site.adapter.reset_mock()
        self.site.row.update(stage='ui')
        self.site.save('ui')
        self.fields.update(role='ui', to='dev', deliverable='https://[broken')
        report = self.call()
        self.assertFalse(report['quality_available'])
        self.assertIn('block', [c['level'] for c in report['checks'] if c['key'] == 'design'])
        with self.assertRaises(ValueError):
            self.call('-quality', token=report['token'])
        self.site.adapter.connect.assert_not_called()

    def test_model_receives_reviewed_material_only_and_rejects_invalid_answers(self):
        report = self.call()
        args = dict(token=report['token'], confirm=True)
        self.call('-ai', **args, context='只检查导出异常')
        sent = self.runner.call_args.args[-1]
        self.assertIn('只检查导出异常', sent)
        self.assertIn(report['preview'], sent)
        for key in ('不外传', '内部验收条件', '任务明细', 'remote_run_id', 'https://'):
            self.assertNotIn(key, sent)
        self.runner.reset_mock()
        for invalid in (True, 'x' * 4001, 'x\0'):
            with self.assertRaises(ValueError):
                self.call('-ai', **args, context=invalid)
        self.runner.assert_not_called()
        for invalid in (None, {}, ' ', 'x' * 4001):
            self.runner.return_value = invalid
            with self.assertRaises(ValueError):
                self.call('-ai', **args)
        self.runner.side_effect = ValueError('private-output')
        with self.assertRaises(ValueError) as error:
            self.call('-ai', **args)
        self.assertNotIn('private-output', str(error.exception))
        self.ws._assist_model.return_value = ''
        with self.assertRaises(FileExistsError):
            self.call('-ai', **args)
        fresh = self.call()
        self.assertTrue(fresh['checks'])
        with self.assertRaises(ValueError):
            self.call('-ai', token=fresh['token'], confirm=True)
        self.site.adapter.connect.assert_not_called()

    def test_sync_is_per_source_and_product(self):
        req = dict(story_id='55', remote_product_id='3')
        health = dict(status='ok', last_success='2026-12-01T12:09:10')
        state = dict(stories=[dict(id='55', product_id='10', status='active')], source_health=dict(stories=health))
        self.assertEqual(source_check(req, state, 'qa')['level'], 'unknown')
        state['stories'][0]['product_id'] = '3'
        self.assertEqual(source_check(req, state, 'qa')['level'], 'pass')
        self.assertEqual(source_check(req, state, 'dev')['level'], 'unknown')
        state['stories'][0]['status'] = 'cancel'
        self.assertEqual(source_check(req, state, 'product')['level'], 'warn')
        health['status'] = 'partial'
        self.assertEqual(source_check(req, state, 'product')['level'], 'unknown')
