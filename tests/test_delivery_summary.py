"""Only a configured management workspace can request aggregate commentary."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class SummaryTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ws = Workspace(Path(folder.name), Mock(), 'manage')
        self.config = dict(zentao_account='manager', zentao_url='https://zt.example.test', zentao_keyring=True,
                           gitlab_url='https://git.example.test', gitlab_account='reader', gitlab_keyring=True)
        atomic(self.ws.root / 'local.json', json_text(self.config))
        atomic(self.ws.path, json_text(dict(self.ws.read(), role='admin')))
        self.facts = {'需求总数': 4, '待验收需求': 1, '通过用例': 6}

    def summary(self, **body):
        return self.ws.action('delivery-summary', dict({'role': 'admin', 'facts': self.facts}, **body))

    def test_only_numeric_counters_and_no_unrequested_context(self):
        runner = Mock(return_value='  一项需求待验收。  ')
        with patch.object(self.ws, '_summary_runner', return_value=runner) as build:
            self.assertEqual(self.summary(model='hidden', note='hidden')['text'], '一项需求待验收。')
            build.assert_called_once_with({'use_cli_default': True})
            prompt = runner.call_args.args[1]
            self.assertIn('"待验收需求": 1', prompt)
            self.assertNotIn('hidden', prompt)
            self.assertNotIn('example.test', prompt)
            for bad in (None, {}, {'备注': 12}, {'需求总数': True}, {'需求总数': '文本'},
                        {'需求总数': 0}, {'需求总数': -1}, {'需求总数': 999999999}):
                with self.assertRaises(ValueError):
                    self.summary(facts=bad)
            runner.assert_called_once()

    def test_role_checks_and_no_silent_cli_launch(self):
        with self.assertRaises(FileExistsError):
            self.summary(role='dev')
        self.assertIsNone(self.ws._summary_runner({'use_cli_default': True}))
        with self.assertRaisesRegex(ValueError, 'Codex'):
            self.summary()
        self.ws.runs.start.assert_not_called()
        other = Workspace(self.ws.root, Mock(), 'tasks')
        with self.assertRaises(FileExistsError):
            other.action('delivery-summary', {'role': 'admin', 'facts': self.facts})
        atomic(self.ws.path, json_text(dict(self.ws.read(), role='dev')))
        with self.assertRaises(FileExistsError):
            self.summary()

    def test_opted_in_cli_uses_read_only_run_and_drops_stale_response(self):
        atomic(self.ws.root / 'local.json', json_text(dict(self.config, agents={'codex': True})))
        def state():
            task = self.ws.runs.start.call_args.args[0]
            atomic(self.ws.root / 'local.json', json_text(dict(self.config, zentao_account='other')))
            return [dict(id='one', task=task['key'], state='finished', result='已切换账号')]
        self.ws.runs.state.side_effect = state
        with patch('ai_work_tasks.workbench.workspace.agents.checked_command', return_value='codex'):
            self.assertEqual(self.ws._assist_model(), 'Codex 默认模型')
            with self.assertRaises(FileExistsError):
                self.summary()
        job, role, _ = self.ws.runs.start.call_args.args
        self.assertEqual((role, job['model'], job['local_path']), ('product', '', ''))
        self.assertEqual(self.ws.runs.start.call_args.kwargs['kind'], 'summary')

    def test_manager_flow_orders_checks_and_ignores_browser_supplied_instructions(self):
        def plan():
            return self.ws.action('delivery-workflow-plan', dict(role='admin'))
        first = plan()
        cfg = first['workflow']
        progress, risk, follow = cfg['steps']
        self.assertEqual(first['steps'][0]['selected'], ['coordination'])
        self.ws.action('delivery-workflow-save', dict(role='admin', revision=cfg['revision'],
                       steps=[risk, dict(progress, enabled=False), dict(follow, mode='fixed')]))
        second = plan()
        self.assertEqual([s['id'] for s in second['steps']], ['risk', 'follow'])
        self.assertEqual(second['steps'][1]['selected'], [])
        runner = Mock(return_value='需要核对风险')
        with patch.object(self.ws, '_summary_runner', return_value=runner):
            with self.assertRaises(FileExistsError):
                self.summary(workflow_token=first['token'])
            with self.assertRaises(FileExistsError):
                self.ws.action('delivery-workflow-plan', dict(role='product'))
            self.summary(workflow_token=second['token'], steps=['私有内容'], skills=['伪造规则'])
        runner.assert_called_once()
        prompt = runner.call_args.args[1]
        self.assertLess(prompt.index('识别风险'), prompt.index('跟进建议'))
        self.assertNotIn('核对进度', prompt)
        for text in ('私有内容', '伪造规则', self.config['zentao_account'], self.config['zentao_url']):
            self.assertNotIn(text, prompt)
