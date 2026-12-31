"""Exercise the read-only workspace API with a synthetic multi-role ZenTao site."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


PAIR = dict(product='3', project='10')
CASE = dict(PAIR, test_task_id='51', case_id='207', version='2', run_id='7')


class RequirementQualityTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.adapter = Mock()
        self.ws = Workspace(root, Mock(), requirement_adapter=self.adapter)
        base = 'https://zentao.example.test'
        atomic(root / 'local.json', json_text(dict(
            zentao_account='me', zentao_url=base, zentao_keyring=True,
            gitlab_account='me', gitlab_url='https://gitlab.example.test', gitlab_keyring=True)))
        self.profiles = {'p': dict(product_id='3', project='产品'),
                         'e': dict(parent_id='p', zentao_id='10', project='项目')}
        self.row = dict(id='r', product_id='p', project_id='e', story_id='55', owner='me')
        self.data = dict(requirements=[self.row], tasks=[dict(id='local', remote_id='22', req_id='r', owner='me')],
                         sync_states={base + '|me': dict(remote_tasks=[
                             dict(id='23', owner='me', story_id='55', project_id='10', status='doing'),
                             dict(id='24', owner='other', story_id='55', project_id='10', status='doing'),
                             dict(id='25', owner='me', story_id='55', project_id='11', status='doing')])})
        self.save()
        self.client = self.adapter.connect.return_value
        self.client.base = base
        self.client.account = 'me'
        self.client.project_relation.return_value = dict(id='10', products=[dict(id=3)])
        self.pages = {
            '/project-testtask-10.json': dict(tasks=[[dict(id=i, product=3, project=10) for i in (51, 52)]]),
            '/testtask-cases-51.json': dict(runs=[
                dict(id=7, task=51, case=207, version=2, product=3, story=55),
                dict(id=8, task=51, case=208, version=2, product=3, story=56)]),
            '/testtask-cases-52.json': dict(runs=[]),
            '/testcase-view-207-2-testtask-51.json': dict(taskID=51, runID=7, version=2,
                                                        case=dict(id=207, product=3, story=55, title='用例')),
            '/project-bug-10.json': dict(bugs=[
                dict(id=i, product=3, project=10, **fields) for i, fields in enumerate([
                    dict(story=55), dict(story=55, assignedTo='me'), dict(task=22), dict(task=23),
                    dict(task=24), dict(task=25), dict(case=207), dict(case=207, testtask=51, assignedTo='me'),
                    dict(case=207, testtask=52), dict(testtask=51), dict(assignedTo='me'), dict(story=56, task=22)
                ], 1)])}
        self.client.view.side_effect = self.pages.__getitem__

    def save(self, role='qa'):
        self.role = role
        atomic(self.ws.path, json_text(dict(self.ws.read(), role=role, profiles=self.profiles)))
        atomic(self.ws.requirements_path, json_text(self.data))

    def query(self, suffix='', **body):
        return self.ws.action('requirements-quality' + suffix, dict({'role': self.role}, **body))

    def test_local_and_remote_options_are_scoped_deduplicated_and_read_only(self):
        self.row.update(remote_product_id='3', remote_project_id='10')
        self.data['requirements'].extend([
            dict(id='s', remote_product_id='4', remote_project_id='12', remote_project_name='异地项目'),
            dict(id='u', remote_product_id='4'),
            dict(id='v', remote_product_id='4', remote_project_id='13', archived=True),
            dict(id='w', remote_product_id='4', remote_project_id='14', sync_scope='another-account')])
        self.save()
        before = self.ws.requirements_path.read_bytes()
        self.assertEqual(self.query('-options')['projects'], [
            dict(PAIR, name='项目', product_name='产品'),
            dict(product='4', project='12', name='异地项目', product_name='产品 #4')])
        self.adapter.connect.assert_not_called()
        self.assertEqual(len(self.query(**PAIR)['bugs']), 12)
        self.assertEqual(self.ws.requirements_path.read_bytes(), before)

    def test_reserved_pairs_and_mismatches_do_not_grant_access(self):
        self.row.update(remote_product_id='3', remote_project_id='10')
        for key in ('e', 'p'):
            self.profiles['duplicate'] = self.profiles[key]
            self.save()
            self.assertEqual(self.query('-options')['projects'], [])
            with self.assertRaises(ValueError):
                self.query(id='r')
            del self.profiles['duplicate']
        self.profiles['e'].update(status='archived')
        self.save()
        with self.assertRaises(ValueError):
            self.query(**PAIR)
        self.profiles['e'].pop('status')
        self.row.update(remote_project_id='11')
        self.save()
        for body in (dict(id='r'), dict(project='11', product='3'), dict(project={'id': '10'}, product='3')):
            with self.assertRaises(ValueError):
                self.query(**body)
        self.adapter.connect.assert_not_called()

    def test_unbound_device_needs_an_explicit_and_complete_remote_pair(self):
        self.profiles.pop('e')
        self.row.update(project_id='', remote_project_id='10')
        self.save()
        with self.assertRaises(ValueError):
            self.query(id='r')
        self.adapter.connect.assert_not_called()
        self.row.update(remote_product_id='3')
        self.save()
        self.assertEqual(self.query(id='r')['runs'][0]['id'], '7')

    def test_forged_role_project_access_and_invisible_requirements_fail_before_login(self):
        for role in ('product', 'dev', 'ui'):
            self.save(role)
            for suffix, body in (('-options', {}), ('', PAIR), ('-case', CASE)):
                with self.assertRaises(ValueError):
                    self.query(suffix, **body)
            with self.assertRaises(FileExistsError):
                self.query(role='qa', **PAIR)
        with self.assertRaises(ValueError):
            self.query(id='r')
        self.row.update(archived=True)
        self.save()
        with self.assertRaises(ValueError):
            self.query(id='r')
        self.data['requirements'] = [dict(id='hidden', story_id='55', product_id='p', project_id='e')]
        self.data.pop('sync_states')
        self.save('dev')
        with self.assertRaises(ValueError):
            self.query(id='hidden')
        self.adapter.connect.assert_not_called()

    def test_requirements_filter_runs_and_bugs_with_extra_developer_restrictions(self):
        for role in ('product', 'qa', 'dev'):
            self.save(role)
            data = self.query(id='r')
            self.assertEqual([r['id'] for r in data['runs']], ['7'])
            self.assertEqual([r['id'] for r in data['test_tasks']], ['51'])
            expected = [2, 3, 4, 8] if role == 'dev' else [1, 2, 3, 4, 5, 7, 8]
            self.assertEqual([int(b['id']) for b in data['bugs']], expected)

    def test_case_rechecks_project_run_and_story_without_loading_unrelated_lists(self):
        self.assertEqual(self.query('-case', id='', **CASE)['id'], '207')
        self.save('dev')
        self.assertEqual(self.query('-case', id='r', **CASE)['title'], '用例')
        with self.assertRaises(ValueError):
            self.query('-case', **dict(CASE, id='r', project='11'))
        self.client.view.reset_mock()
        with self.assertRaises(ZenTaoError):
            self.query('-case', **dict(CASE, id='r', run_id='8', case_id='208'))
        self.assertEqual(len(self.client.view.call_args_list), 2)
        self.pages['/testcase-view-207-2-testtask-51.json']['case']['story'] = 56
        with self.assertRaises(ZenTaoError):
            self.query('-case', id='r', **CASE)

    def test_recheck_scope_after_slow_read(self):
        def change(path):
            self.row.update(story_id='56')
            self.save()
            return self.pages[path]

        self.client.view.side_effect = change
        with self.assertRaises(FileExistsError):
            self.query(id='r')

    def test_account_and_profile_changes_cannot_return_an_old_snapshot(self):
        self.client.account = 'another'
        with self.assertRaises(ZenTaoError):
            self.query(**PAIR)
        self.client.view.assert_not_called()
        self.client.account = 'me'

        def archive(path):
            self.profiles['p']['archived'] = True
            self.save()
            return self.pages[path]

        self.client.view.side_effect = archive
        with self.assertRaises(FileExistsError):
            self.query(**PAIR)
