"""Workspace.action from read-only sync through one confirmed ZenTao write, using fixtures only."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import atomic, json_text, now
from ai_work_tasks.workbench.workspace import Workspace


class PublishTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = Workspace(self.root, Mock())
        self.config = dict(zentao_account='pm', zentao_url='https://zentao.example.test', zentao_keyring=True,
                           gitlab_account='pm', gitlab_url='https://gitlab.example.test', gitlab_keyring=True)
        atomic(self.root / 'local.json', json_text(self.config))
        profiles = {'p': dict(id='p', product_id='59', project='产品', parent_id=''),
                    'e': dict(id='e', parent_id='p', zentao_id='831', project='项目')}
        atomic(self.ws.path, json_text(dict(self.ws.read(), role='product', profiles=profiles)))
        remote = patch('ai_work_tasks.core.workspace_connections.ZenTao')
        self.client = remote.start().return_value
        self.addCleanup(remote.stop)
        self.client.base = self.config['zentao_url']
        self.client.account = 'pm'
        self.client.assigned.return_value = [
            dict(id='31', name='评审', product_id='59', project_id='831', story_id='55', assignee_account='pm',
                 status='doing')]
        self.story = dict(id='55', title='筛选列表', status='active', product_id='59', owner='pm', priority=2,
                          doc={'features': '按级别筛选', 'rules': '支持多选'})
        self.client.iter_stories.return_value = [self.story]
        self.client.executions.return_value = [dict(id='831', name='项目')]
        self.client.story.return_value = self.story
        self.client.create_task.return_value = '99'
        self.task = dict(id='99', name='实现列表', assignee_account='engineer', story_id='55',
                         product_id='59', project_id='831', status='doing')
        self.client.details.return_value = self.task

    def action(self, name, **body):
        return self.ws.action('requirements-' + name, dict(role='product', **body))

    def split(self):
        first = self.action('sync')
        self.assertEqual(len(first['requirements']), 1)
        req = first['requirements'][0]
        self.assertEqual((req['product_id'], req['project_id'], req['story_id']), ('p', 'e', '55'))
        self.assertEqual((req['doc']['features'], req['doc']['rules']), ('按级别筛选', '支持多选'))
        self.assertEqual([t['id'] for t in req['remote_tasks']], ['31'])
        self.assertEqual(self.action('sync')['requirements'][0]['updated_at'], req['updated_at'])
        task = dict(id='fe', kind='frontend', title='实现列表', owner='engineer', estimate=8, note='按级别筛选')
        view = self.action('split', id=req['id'], expected_updated_at=req['updated_at'], tasks=[task])
        self.client.create_task.assert_not_called()
        return self.selection(view['requirement'])

    @staticmethod
    def selection(req):
        return dict(id=req['id'], task_id='fe', expected_updated_at=req['updated_at'])

    def test_confirmed_write_reuses_server_preview_then_sync_only_updates_remote_state(self):
        args = self.split()
        preview = self.action('publish-preview', **args)
        self.assertEqual((preview['project'], preview['story'], preview['row']['assignedTo']), ('831', '55', 'engineer'))
        self.assertEqual(preview['row']['name'], self.task['name'])
        with self.assertRaises(ValueError):
            self.action('publish-confirm', **args, ticket=preview['ticket'])
        with self.assertRaises(FileExistsError):
            self.action('publish-confirm', **args, ticket='forged', confirm=True)
        self.client.create_task.assert_not_called()
        view = self.action('publish-confirm', **args, ticket=preview['ticket'], confirm=True,
                           row=dict(name='替换名称', assignedTo='other'), project='888')
        self.client.create_task.assert_called_once_with('831', preview['row'])
        self.assertEqual(view['tasks'][0]['remote_id'], '99')
        with self.assertRaises(FileExistsError):
            self.action('publish-confirm', **args, ticket=preview['ticket'], confirm=True)
        view = self.action('sync', background=True)
        task = view['tasks'][0]
        self.assertEqual((task['status'], task['remote_status']), ('pending', 'doing'))
        self.assertEqual(view['requirements'][0]['stage'], 'draft')
        with self.assertRaises(ValueError):
            self.action('publish-preview', **self.selection(view['requirements'][0]))
        self.assertEqual(self.client.create_task.call_count, 1)

    def test_peer_replaces_untouched_import_with_shared_work_then_sees_confirmed_id(self):
        directory = self.root / 'share'
        directory.mkdir()
        peer_root = self.root / 'peer'
        peer_root.mkdir()
        peer = Workspace(peer_root, Mock())
        atomic(peer_root / 'local.json', json_text(dict(self.config, zentao_account='engineer')))
        bindings = {'other': dict(id='other', product_id='59'),
                    'sprint': dict(id='sprint', parent_id='other', zentao_id='831')}
        atomic(peer.path, json_text(dict(peer.read(), role='dev', profiles=bindings)))
        setup = dict(directory=str(directory), confirm=True)
        self.action('team-set', **setup)
        peer.action('requirements-team-set', dict(setup, role='dev'))
        self.client.account = 'engineer'
        # A colleague's catalog alone should not seed my personal list.
        self.assertEqual(peer.action('requirements-sync', dict(role='dev'))['requirements'], [])
        self.client.assigned.return_value[0]['assignee_account'] = 'engineer'
        cached = peer.action('requirements-sync', dict(role='dev'))
        self.client.assigned.return_value[0]['assignee_account'] = 'pm'
        self.assertTrue(cached['requirements'][0]['remote_seed'])
        self.client.account = 'pm'
        args = self.split()
        shared = self.action('team-share', **args, confirm=True)
        args = self.selection(shared['requirements'][0])
        ticket = self.action('publish-preview', **args)['ticket']
        before = peer.action('requirements-team-refresh', dict(role='dev'))
        self.assertEqual(len(before['requirements']), 1)
        self.assertEqual(before['requirements'][0]['id'], args['id'])
        self.assertNotIn('remote_id', before['tasks'][0])
        self.action('publish-confirm', **args, ticket=ticket, confirm=True)
        self.client.account = 'engineer'
        self.client.assigned.return_value = [self.task]
        received = peer.action('requirements-sync', dict(role='dev'))
        [req], [task] = received['requirements'], received['tasks']
        self.assertEqual((req['product_id'], req['project_id'], req['story_id']), ('other', 'sprint', '55'))
        self.assertEqual((task['remote_id'], task['remote_status'], task['status']), ('99', 'doing', 'pending'))
        self.assertEqual(self.client.create_task.call_count, 1)

    def test_switching_accounts_hides_remote_data_and_refuses_another_identity(self):
        self.action('sync')
        atomic(self.root / 'local.json', json_text(dict(self.config, zentao_account='new')))
        self.assertEqual(self.action('list')['requirements'], [])
        view = self.action('sync')
        self.assertTrue(view['sync']['warnings'])
        self.assertEqual(view['requirements'], [])
        self.client.account = 'new'
        self.client.base = 'https://other.example.test'
        self.assertFalse(self.action('sync')['requirements'])
        self.client.assigned.assert_called_once()

    def test_bind_existing_only_after_identity_check_without_post(self):
        args = self.split()
        with self.assertRaises(ValueError):
            self.action('publish-reconcile', **args, remote_id='99')
        self.client.details.return_value = dict(self.task, assignee_account='other')
        with self.assertRaises(ValueError):
            self.action('publish-reconcile', **args, remote_id='99', confirm=True)
        self.client.details.return_value = self.task
        view = self.action('publish-reconcile', **args, remote_id='99', confirm=True)
        task = view['tasks'][0]
        self.assertEqual((task['remote_id'], task['remote_status']), ('99', 'doing'))
        self.client.create_task.assert_not_called()

    def test_new_adapter_can_enrich_an_import_but_cannot_replace_a_saved_document(self):
        adapter = Mock()
        adapter.connect.return_value = self.client
        self.ws = Workspace(self.root, Mock(), requirement_adapter=adapter)
        story = dict(self.story, project_id='831', doc={'goal': '二期目标', 'extra': '不应保留'})
        adapter.pull.return_value = dict(stories=[story], tasks=[], warnings=[])
        req = self.action('sync')['requirements'][0]
        adapter.connect.assert_called_once_with(self.root)
        self.assertNotIn('extra', req['doc'])
        self.assertEqual(req['doc']['goal'], '二期目标')
        story.update(doc={'rules': '新的业务规则'})
        enriched = self.action('sync')['requirements'][0]
        self.assertEqual((enriched['doc']['goal'], enriched['doc']['rules']), ('二期目标', '新的业务规则'))
        saved = self.action('save', id=req['id'], expected_updated_at=enriched['updated_at'],
                            title='本机标题', product_id='p', project_id='e', doc={'goal': '本机编辑'})
        self.assertEqual(saved['requirement']['story_status'], 'active')
        story.update(title='远端标题', status='closed', doc={'goal': '远端改动'})
        updated = self.action('sync')['requirements'][0]
        self.assertEqual((updated['title'], updated['doc']['goal'], updated['story_status']),
                         ('本机标题', '本机编辑', 'closed'))
        story.update(product_id='88', status='active')
        conflict = self.action('sync')
        self.assertTrue(conflict['sync']['warnings'])
        self.assertEqual(conflict['requirements'][0]['story_status'], 'closed')
        self.client.assigned.assert_not_called()

    def test_clear_requires_explicit_negative_check_and_cooldown_and_does_not_retry(self):
        args = self.split()
        preview = self.action('publish-preview', **args)
        self.client.create_task.side_effect = ZenTaoError('unknown')
        with self.assertRaisesRegex(ValueError, '核对'):
            self.action('publish-confirm', **args, ticket=preview['ticket'], confirm=True)
        current = self.selection(self.action('list')['requirements'][0])
        with self.assertRaisesRegex(ValueError, '5 分钟'):
            self.action('publish-clear', **current, confirm=True, checked_absent=True)
        with patch('ai_work_tasks.application.requirement_publish.now', return_value=now() + timedelta(minutes=6)):
            with self.assertRaises(ValueError):
                self.action('publish-clear', **current, confirm=True)
            result = self.action('publish-clear', **current, confirm=True, checked_absent=True)
        self.assertFalse(result['tasks'][0].get('publish_id'))
        self.assertFalse(result['tasks'][0].get('publish_at'))
        with self.assertRaises(FileExistsError):
            self.action('publish-confirm', **current, ticket=preview['ticket'], confirm=True)
        self.assertEqual(self.client.create_task.call_count, 1)

    def test_uncertain_post_survives_restart_and_is_reconciled_without_another_post(self):
        args = self.split()
        ticket = self.action('publish-preview', **args)['ticket']
        self.client.create_task.side_effect = ZenTaoError('private failure')
        with self.assertRaisesRegex(ValueError, '核对') as failure:
            self.action('publish-confirm', **args, ticket=ticket, confirm=True)
        self.assertNotIn('private failure', str(failure.exception))
        self.ws = Workspace(self.root, Mock())
        pending = self.action('sync')
        self.assertTrue(pending['tasks'][0]['publish_id'])
        current = self.selection(pending['requirements'][0])
        with self.assertRaises(FileExistsError):
            self.action('publish-preview', **current)
        with self.assertRaises(FileExistsError):
            self.action('publish-confirm', **current, ticket=ticket, confirm=True)
        view = self.action('publish-reconcile', **current, remote_id='99', confirm=True)
        self.assertEqual(view['tasks'][0]['remote_id'], '99')
        self.assertNotIn('publish_id', view['tasks'][0])
        self.assertEqual(self.client.create_task.call_count, 1)

    def test_moved_project_or_expired_preview_requires_a_new_check(self):
        args = self.split()
        with patch('ai_work_tasks.application.requirement_publish.monotonic', return_value=1):
            expired = self.action('publish-preview', **args)['ticket']
        with patch('ai_work_tasks.application.requirement_publish.monotonic', return_value=302):
            with self.assertRaises(FileExistsError):
                self.action('publish-confirm', **args, ticket=expired, confirm=True)
        ticket = self.action('publish-preview', **args)['ticket']
        self.client.executions.return_value = [dict(id='101')]
        with self.assertRaises(ValueError):
            self.action('publish-confirm', **args, ticket=ticket, confirm=True)
        self.assertFalse(self.action('list')['tasks'][0].get('publish_id'))
        self.client.executions.return_value = [dict(id='831')]
        with self.assertRaises(FileExistsError):
            self.action('publish-confirm', **args, ticket=ticket, confirm=True)
        # A different role must not be able to reuse this preview request.
        atomic(self.ws.path, json_text(dict(self.ws.read(), role='dev')))
        with self.assertRaises(ValueError):
            self.ws.action('requirements-publish-preview', dict(role='dev', **args))
        self.client.create_task.assert_not_called()
