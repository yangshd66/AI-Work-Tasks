"""Regression case import against a synthetic site and isolated AI Work directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class CaseImportTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.adapter = Mock()
        self.ws = Workspace(root, Mock(), requirement_adapter=self.adapter)
        site = 'https://zentao.example.test'
        atomic(root / 'local.json', json_text(dict(
            zentao_account='tester', zentao_url=site, zentao_keyring=True,
            gitlab_account='tester', gitlab_url='https://gitlab.example.test', gitlab_keyring=True)))
        self.client = self.adapter.connect.return_value
        self.client.base = site
        self.client.account = 'tester'
        self.client.project_relation.return_value = dict(id='10', products=[dict(id=3)])
        self.client.view.side_effect = self.read_page
        self.req = dict(id='r', stage='qa', story_id='55', product_id='p', project_id='e',
                        updated_at='t1', test_round=2)
        self.test = dict(id='test-1', req_id='r', kind='test', status='doing', owner='tester', title='复测')
        self.data = dict(requirements=[self.req], tasks=[self.test], cases=[], bugs=[])
        self.body = dict(role='qa', id='r', expected_updated_at='t1', product='3', project='10',
                         test_task_id='51', case_id='207', version='2', run_id='7')
        self.pages = {
            '/project-testtask-10.json': dict(tasks=[[dict(id=51, product=3, project=10)]]),
            '/testtask-cases-51.json': dict(runs=[dict(id=7, task=51, case=207, version=2, product=3,
                                                      story=55, lastRunResult='pass')]),
            '/testcase-view-207-2-testtask-51.json': dict(taskID=51, runID=7, version=2,
                case=dict(id=207, product=3, story=55, title='登录', precondition='已有账号',
                          steps=[dict(desc='登录', expect='进入主页'), dict(desc='退出', expect='返回登录页')]))
        }
        self.save()

    def read_page(self, path):
        return self.pages[path]

    def save(self, role='qa'):
        profiles = {'p': dict(product_id='3'), 'e': dict(zentao_id='10', parent_id='p')}
        atomic(self.ws.path, json_text(dict(self.ws.read(), role=role, profiles=profiles)))
        atomic(self.ws.requirements_path, json_text(self.data))

    def add(self, **changes):
        return self.ws.action('requirements-case-import', {**self.body, **changes})

    def test_server_sources_only_and_new_execution_required(self):
        response = self.add(title='伪造标题', status='pass', actual='伪造结果', steps='伪造步骤', task_id='51')
        row, = response['cases']
        self.assertEqual((row['title'], row['status'], row['actual'], row['round']), ('登录', 'pending', '', 2))
        self.assertEqual((row['task_id'], row['precondition']), ('test-1', '已有账号'))
        self.assertEqual(row['steps'], '1. 登录\n2. 退出')
        self.assertEqual(row['expected'], '1. 进入主页\n2. 返回登录页')
        self.assertEqual((row['remote_test_task_id'], row['remote_run_id'], row['remote_case_id'],
                          row['remote_case_version']), ('51', '7', '207', '2'))
        self.assertEqual(self.ws.requirements_read()['cases'], [row])
        self.assertIn('#207', response['requirement']['logs'][0]['note'])
        self.assertEqual(response['requirement']['stage'], 'qa')
        self.assertEqual(response['tasks'][0]['status'], 'doing')
        self.assertEqual(self.client.view.call_count, 3)
        self.client.request.assert_not_called()
        self.client.create_task.assert_not_called()

    def test_retries_and_duplicate_execution_do_not_reinsert_or_reset(self):
        first = self.add()
        self.client.view.reset_mock()
        with self.assertRaises(FileExistsError):
            self.add()
        with self.assertRaisesRegex(FileExistsError, '已加入'):
            self.add(expected_updated_at=first['requirement']['updated_at'], run_id='8')
        self.client.view.assert_not_called()
        self.assertEqual(self.ws.requirements_read()['cases'], first['cases'])

    def test_only_assigned_stage_and_valid_binding_can_import(self):
        self.save('dev')
        with self.assertRaises(FileExistsError):
            self.add()
        with self.assertRaises(ValueError):
            self.add(role='dev')
        self.req['stage'] = 'acceptance'
        self.save()
        with self.assertRaises(ValueError):
            self.add()
        self.req['stage'] = 'qa'
        self.save()
        with self.assertRaises(ValueError):
            self.add(project='100')
        self.adapter.connect.assert_not_called()
        self.pages['/testtask-cases-51.json']['runs'][0]['story'] = 56
        with self.assertRaises(ZenTaoError):
            self.add()
        self.assertFalse(self.ws.requirements_read()['cases'])

    def test_concurrent_edit_during_lookup_is_preserved(self):
        def change(path):
            self.req.update(updated_at='t2', title='另一台设备')
            self.save()
            return self.pages[path]
        self.client.view.side_effect = change
        with self.assertRaises(FileExistsError):
            self.add()
        data = self.ws.requirements_read()
        self.assertFalse(data['cases'])
        self.assertEqual(data['requirements'][0]['title'], '另一台设备')

    def test_multiple_local_splits_do_not_guess_assignment(self):
        self.data['tasks'].append(dict(self.test, id='test-2'))
        self.save()
        row, = self.add()['cases']
        self.assertEqual(row['task_id'], '')

    def test_team_assignment_is_checked_before_fetching_or_modifying_a_case(self):
        self.req['team_id'] = 'demo'
        self.data['sync_states'] = {self.client.base + '|tester': {'team': {'team_id': 'demo'}}}
        self.test['owner'] = 'another'
        self.save()
        with self.assertRaisesRegex(ValueError, '指派'):
            self.add()
        self.adapter.connect.assert_not_called()
        self.assertEqual(self.ws.requirements_read()['cases'], [])

    def test_only_my_own_split_is_selected(self):
        self.data['tasks'].append(dict(self.test, id='test-2', owner='another'))
        self.save()
        row, = self.add()['cases']
        self.assertEqual(row['task_id'], 'test-1')

    def test_shared_case_source_survives_another_device_and_duplicate_attempt(self):
        self.save('product')
        share = self.ws.root / 'team'
        share.mkdir()
        setup = dict(directory=str(share), confirm=True)
        self.ws.action('requirements-team-set', dict(setup, role='product'))
        self.ws.action('requirements-team-share', dict(role='product', id='r', expected_updated_at='t1',
                                                       confirm=True))
        peer_root = self.ws.root / 'peer'
        peer_root.mkdir()
        peer = Workspace(peer_root, Mock(), requirement_adapter=self.adapter)
        atomic(peer_root / 'local.json', (self.ws.root / 'local.json').read_text())
        atomic(peer.path, json_text(dict(peer.read(), role='qa', profiles={})))
        req, = peer.action('requirements-team-set', dict(setup, role='qa'))['requirements']
        saved = peer.action('requirements-case-import', dict(self.body, expected_updated_at=req['updated_at']))
        result = self.ws.action('requirements-team-refresh', dict(role='product'))
        self.assertEqual(result['cases'], saved['cases'])
        self.assertEqual(result['cases'][0]['remote_case_version'], '2')
        with self.assertRaisesRegex(FileExistsError, '已加入'):
            peer.action('requirements-case-import', dict(self.body, expected_updated_at=saved['requirement']['updated_at']))
