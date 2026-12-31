"""Product-scoped project bindings across the personal index, weekly store and task wizard."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from ai_work_tasks.application import task_wizard
from ai_work_tasks.application.work_index import assigned_work
from ai_work_tasks.core import workspace_connections as connections
from ai_work_tasks.core.project_settings import project_for
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class WorkspaceBindingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ws = Workspace(self.root, Mock())
        self.api = Mock(base='https://zentao.example.test', account='demo')
        self.api.products.return_value = [dict(id=p, name='产品' + p) for p in ('59', '60')]
        self.api.project_relation.return_value = dict(id='831', products=self.api.products.return_value)
        self.api.executions.return_value = [dict(id='831', name='共享项目')]
        self.api.bugs.return_value = [dict(id='7', product_id='59', project_id='831')]
        self.api.assigned.return_value = [
            dict(id='7', project_id='831', story_id='3', name='本人任务'),
            dict(id='8', project_id='831', name='同项目，归属不明'),
            dict(id='9', project_id='831', product_id='59', name='有手动绑定'),
        ]
        self.api.story.return_value = dict(id='3', product_id='60', project_ids=['831'])
        self.profiles = {}
        for product in ('59', '60'):
            pid, nid = 'p' + product, 'n' + product
            self.profiles[pid] = dict(id=pid, product_id=product, project='产品' + product, release='')
            self.profiles[nid] = dict(id=nid, parent_id=pid, zentao_id='831', project='共享项目',
                                      release='', branch='branch/' + product)
        self.save_profiles()
        self.day = date(2026, 12, 28)

    def save_profiles(self):
        atomic(self.ws.path, json_text(dict(role='dev', profiles=self.profiles, tasks={})))

    def test_pair_scoped_task_bug_manual_save_and_archives(self):
        local = self.ws.read()
        task = dict(project='共享项目', project_id='831')
        self.assertFalse(project_for(local, task))
        self.assertEqual(project_for(local, dict(task, product_id='60'))['id'], 'n60')
        self.assertFalse(project_for(local, dict(task, product_id='61')))
        self.assertEqual(self.ws.bug_owner(dict(task, product_id='59'), *self.ws.profile_index(local))['profile_id'], 'n59')
        self.assertIsNone(self.ws.bug_owner(task, *self.ws.profile_index(local)))
        for pid in ('59', '60'):
            binding = self.ws.node_bind(dict(role='dev', product=pid, id='831', name='共享项目'))
            self.assertEqual(binding['profile_id'], 'n' + pid)
            self.assertFalse(binding['created'])
        self.profiles['n60']['status'] = 'archived'
        self.save_profiles()
        with self.assertRaisesRegex(ValueError, '已归档'):
            self.ws.node_bind(dict(role='dev', product='60', id='831'))
        self.assertEqual(len(self.ws.read()['profiles']), 4)

    def test_weekly_copies_follow_verified_changes_only_and_resync_is_idempotent(self):
        data = {'links': [], 'reports': {}}
        for day in (date(2026, 12, 21), self.day):
            tasks = self.ws.store.week(data, day)['tasks']
            tasks.update({key: dict(id=key, project_id='831') for key in ('7', '8', '9')})
            tasks['9']['workspace'] = dict(profile_id='n60', branch='kept')
        self.ws.store.write(data)
        snapshot = assigned_work(self.api)
        first = self.ws.merge_project_work('dev', snapshot)
        self.assertEqual(first['linked'], ['7'])
        self.assertTrue(any('#9' in w for w in snapshot['warnings']))
        self.assertEqual(self.ws.merge_project_work('dev', assigned_work(self.api))['linked'], [])
        for week in self.ws.store.weeks(self.ws.store.read()).values():
            tasks = week['tasks']
            self.assertEqual(tasks['7']['workspace']['auto_profile_id'], 'n60')
            self.assertTrue(tasks['8']['workspace']['ownership_pending'])
            self.assertEqual(tasks['9']['workspace'], dict(profile_id='n60', branch='kept'))
        self.api.story.return_value['product_id'] = '59'
        self.ws.merge_project_work('dev', assigned_work(self.api))
        for week in self.ws.store.weeks(self.ws.store.read()).values():
            self.assertEqual(week['tasks']['7']['workspace']['profile_id'], 'n59')
        self.assertEqual(self.ws.read()['profiles']['n60']['branch'], 'branch/60')

    def test_wizard_fetches_only_selected_product_and_never_picks_first_candidate(self):
        catalogue = task_wizard.tree(self.api, self.profiles, dict(catalog_only=True))
        self.api.executions.assert_not_called()
        self.assertTrue(all(p['lazy'] for p in catalogue['products']))
        nodes = task_wizard.tree(self.api, self.profiles, dict(product='60'))
        self.api.executions.assert_called_once_with('60')
        self.assertEqual(nodes['executions'][0]['profile_id'], 'n60')
        for pid, expected in [('59', ['9']), ('60', ['7'])]:
            rows = task_wizard.my_open(self.api, dict(product=pid, execution='831'))['tasks']
            self.assertEqual([t['id'] for t in rows], expected)
        self.api.story.return_value['product_id'] = '61'
        self.assertFalse(task_wizard.my_open(self.api, dict(product='60', execution='831'))['tasks'])
        with self.assertRaises(ValueError):
            task_wizard.tree(self.api, self.profiles, dict(product='../project'))

    def test_existing_import_rechecks_pair_before_mutation(self):
        self.api.details.side_effect = lambda key: dict(self.api.assigned.return_value[0])
        self.api.worklog.return_value = []
        selection = dict(product='60', product_name='产品60', project='831', execution_name='共享项目')
        with patch.object(connections, 'ZenTao', return_value=self.api):
            with self.assertRaisesRegex(ValueError, '无法确认'):
                connections.sync(self.root, self.day, '7', selection=dict(selection, product='59'))
            self.assertFalse(self.ws.store.read())
            for _ in range(2):
                result = connections.sync(self.root, self.day, '7', selection=selection)
                self.assertFalse(result['binding']['created'])
                self.assertEqual(result['binding']['profile_id'], 'n60')
        self.assertEqual(result['binding']['linked'], [])
        self.assertEqual(self.ws.store.week(self.ws.store.read(), self.day)['tasks']['7']['workspace']['profile_id'], 'n60')
        self.api.create_task.assert_not_called()

    def test_project_lookup_limit_resumes_across_workspace_restarts(self):
        self.api.assigned.return_value = [dict(id=str(n), project_id=str(800 + n)) for n in range(1, 4)]
        self.api.bugs.return_value = []
        self.api.project_relation.side_effect = lambda pid: dict(id=pid, products=[dict(id='59', name='产品59')])
        with patch('ai_work_tasks.application.work_index.MAX_PROJECT_LOOKUPS', 2):
            for expected_count, cursor in [(2, 2), (1, 0), (0, 2)]:
                ws = Workspace(self.root, Mock())
                result = assigned_work(self.api, offset=ws.read().get('project_sync_cursor', 0))
                merged = ws.merge_project_work('dev', result)
                self.assertEqual(len(merged['created_nodes']), expected_count)
                self.assertEqual(ws.read()['project_sync_cursor'], cursor)
        self.assertEqual(len(self.ws.read()['profiles']), 7)
