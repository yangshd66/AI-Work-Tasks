"""Personal work across weeks, requirement ownership and lazy, read-only ZenTao navigation."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.application import developer_scope
from ai_work_tasks.application.work_index import assigned_work
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class PersonalWork(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = Workspace(self.root, Mock())
        self.config = dict(zentao_account='me', zentao_url='https://zentao.example.test', zentao_keyring=True,
                           gitlab_account='me', gitlab_url='https://gitlab.example.test', gitlab_keyring=True)
        atomic(self.root / 'local.json', json_text(self.config))
        self.profiles = {'p': dict(id='p', product_id='59', project='产品', parent_id=''),
                         'e': dict(id='e', parent_id='p', zentao_id='831', project='项目')}
        atomic(self.ws.path, json_text(dict(self.ws.read(), role='dev', profiles=self.profiles)))
        remote = patch('ai_work_tasks.core.workspace_connections.ZenTao')
        self.client = remote.start().return_value
        self.addCleanup(remote.stop)
        self.client.base = self.config['zentao_url']
        self.client.account = 'me'
        self.client.bugs.return_value = []
        self.client.project_relation.return_value = dict(id='831', products=[dict(id='59', name='产品')])
        self.client.worklog.return_value = []
        self.client.iter_stories.return_value = [
            dict(id=i, title='同名需求', product_id='59', project_id='831', owner='pm') for i in ('55', '56')]
        self.client.story.return_value = self.client.iter_stories.return_value[0]
        self.assigned = [dict(id=str(i), name='任务', product_id='59', project_id='831',
                              assignee_account='me', story_id='55' if i == 1 else '', finished_at='2025-04-15',
                              status='doing' if i < 4 else 'pause' if i == 4 else 'done') for i in range(1, 22)]
        self.client.assigned.return_value = self.assigned
        self.client.details.side_effect = lambda tid: dict(self.assigned[int(tid) - 1])

    def action(self, name, **body):
        return self.ws.action(name, dict(role='dev', **body))

    def refresh(self):
        snapshot = assigned_work(self.client)
        self.ws.merge_project_work('dev', snapshot, expected=self.config)

    def test_periods_and_lazy_history(self):
        self.refresh()
        self.refresh()
        tasks = self.ws.state(summary=True)['tasks']
        self.assertEqual(Counter(t['personal_scope'] for t in tasks), {'active': 3, 'paused': 1, 'history': 17})
        self.assertEqual(len({t['key'] for t in tasks}), 21)
        self.client.details.assert_not_called()
        self.assertEqual(self.ws.store.weeks(self.ws.store.read()), {})
        self.assertEqual(next(t for t in tasks if t['id'] == '1')['remote_story_id'], '55')
        for _ in range(2):
            task = self.action('detail', key='zt-6', load_assigned=True)['task']
            self.assertEqual((task['key'], task['week'], task['personal_scope']), ('zt-6', '2025-04-14', 'history'))
        self.client.details.assert_called_once_with('6')
        self.assertEqual(len(self.ws.state(summary=True)['tasks']), 21)
        self.assertEqual(set(self.ws.store.weeks(self.ws.store.read())), {'2025-04-14'})
        self.client.create_task.assert_not_called()

    def test_stale_assignment_and_local_dismissal(self):
        self.refresh()
        self.assigned[0]['assignee_account'] = 'peer'
        with self.assertRaisesRegex(ValueError, '改派'):
            self.action('detail', key='zt-1', load_assigned=True)
        self.assertEqual(self.ws.store.weeks(self.ws.store.read()), {})
        atomic(self.ws.path, json_text(dict(self.ws.read(), dismissed=['1'])))
        self.client.assigned.side_effect = ZenTaoError('offline')
        self.refresh()
        self.assertEqual(len(self.ws.state(summary=True)['tasks']), 20)
        with self.assertRaises(ValueError):
            self.action('detail', key='zt-1', load_assigned=True)
        atomic(self.root / 'local.json', json_text(dict(self.config, zentao_account='other')))
        self.assertEqual(self.ws.state(summary=True)['tasks'], [])

    def test_personal_links_both_directions_and_reassignment(self):
        result = self.action('requirements-sync')
        self.assertEqual([s['id'] for s in result['sync']['stories']], ['55'])
        [req] = result['requirements']
        self.assertEqual([t['id'] for t in req['remote_tasks']], ['1'])
        with self.assertRaises(ValueError):
            self.action('requirements-open-task', id=req['id'], task_id='2')
        for _ in range(2):
            self.assertEqual(self.action('requirements-open-task', id=req['id'], task_id='1'), dict(key='zt-1'))
            self.assertEqual(self.action('requirements-for-task', task_id='1'), dict(id=req['id']))
        self.client.details.assert_called_once_with('1')
        self.client.assigned.side_effect = ZenTaoError('offline')
        self.assertEqual(len(self.action('requirements-sync')['requirements']), 1)
        self.client.assigned.side_effect = None
        self.client.assigned.return_value = self.assigned[1:]
        self.assertEqual(self.action('requirements-sync')['requirements'], [])
        with self.assertRaises(FileNotFoundError):
            self.action('requirements-get', id=req['id'])
        self.client.create_task.assert_not_called()

    def test_direct_and_ambiguous_links(self):
        snap = dict(requirements=[dict(id='a', story_id='2'), dict(id='b', story_id='2')], tasks=[])
        with self.assertRaises(ValueError):
            developer_scope.requirement_for(snap, dict(id='1', story_id='2'))
        snap['tasks'].append(dict(req_id='b', remote_id='1'))
        self.assertEqual(developer_scope.requirement_for(snap, dict(id='1')), 'b')
        self.assertEqual(developer_scope.requirement_for(snap, dict(id='4')), '')
        self.assertEqual(developer_scope.group({'workspace': {'ownership_pending': True}}, 'w', 'e'), 'pending')
        self.assertFalse(developer_scope.mine({'assignee_account': 'peer'}, 'me', 'w'))
        self.assertTrue(developer_scope.mine({'assignee_account': 'peer', 'status': 'done',
                                             'finished_by': 'me'}, 'me', 'w'))
        self.assertTrue(developer_scope.mine({}, 'me', ''))

    def test_old_week_reassignment_and_return(self):
        self.refresh()
        self.action('detail', key='zt-4', load_assigned=True)
        self.client.assigned.return_value = self.assigned[:3] + self.assigned[4:]
        self.refresh()
        self.assertNotIn('zt-4', {t['key'] for t in self.ws.state(summary=True)['tasks']})
        with self.assertRaisesRegex(ValueError, '改派'):
            self.action('detail', key='zt-4')
        self.client.assigned.return_value = self.assigned
        self.refresh()
        self.assertEqual(self.action('detail', key='zt-4')['task']['personal_scope'], 'paused')
        self.client.details.assert_called_once_with('4')

    def test_unverified_task_never_inherits_a_checkout_on_open(self):
        self.assigned[1]['product_id'] = ''
        self.client.project_relation.return_value['products'].append(dict(id='60', name='另一产品'))
        self.refresh()
        row = next(t for t in self.ws.state(summary=True)['tasks'] if t['key'] == 'zt-2')
        self.assertEqual(row['personal_scope'], 'pending')
        detail = self.action('detail', key='zt-2', load_assigned=True)['task']
        self.assertEqual((detail['personal_scope'], detail['profile_id']), ('pending', ''))

    def test_bug_story_is_scoped_and_a_detached_task_drops_old_requirement(self):
        self.client.bugs.return_value = [dict(id='1', title='任务', product_id='59', project_id='831',
                                              story_id='56', raw_status='active')]
        self.refresh()
        self.assertCountEqual([r['story_id'] for r in self.action('requirements-sync')['requirements']], ['55', '56'])
        self.assigned[0]['story_id'] = ''
        self.assertEqual([r['story_id'] for r in self.action('requirements-sync')['requirements']], ['56'])
        self.client.bugs.return_value = []
        self.refresh()
        self.assertEqual(self.action('requirements-list')['requirements'], [])
