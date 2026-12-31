"""End-to-end local recovery using the company JSON pagers and a temporary team mount."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.core import workspace_connections
from ai_work_tasks.integrations.zentao_tasks import ZenTao
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class Site(ZenTao):
    """Exercise real catalog validation, with no login, HTTP or keychain access."""
    def __init__(self):
        self.account = 'staff'
        self.base = 'https://example.test'
        self.request = Mock(side_effect=AssertionError('Unexpected HTTP request'))
        self.view = Mock(side_effect=AssertionError('Unexpected catalog read'))
        self.assigned = Mock(return_value=[])
        self.bugs = Mock(return_value=[])


def page(number, title):
    return dict(project=dict(id=831), product=dict(id=59),
                stories=[dict(storyID=40 + number, product=59, project=831, storyTitle=title)],
                pager=dict(pageID=number, recPerPage=1, recTotal=2, pageTotal=2))


class InboxRecoveryTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ws = Workspace(self.root, Mock())
        self.api = Site()
        fake = patch.object(workspace_connections, 'ZenTao', return_value=self.api)
        fake.start()
        self.addCleanup(fake.stop)
        self.cfg = dict(zentao_account=self.api.account, zentao_url=self.api.base, zentao_keyring=True,
                        gitlab_account='staff', gitlab_url='https://git.example.test', gitlab_keyring=True)
        atomic(self.root / 'local.json', json_text(self.cfg))
        self.prepare()

    def prepare(self, role='product', project=True):
        self.role = role
        profiles = dict(p=dict(id='p', product_id='59', project='产品'))
        if project:
            profiles['n'] = dict(id='n', parent_id='p', zentao_id='831', project='子项目')
        atomic(self.ws.path, json_text(dict(role=role, profiles=profiles, tasks={})))

    def call(self, action='inbox', **kwargs):
        return self.ws.action('requirements-' + action, dict(role=self.role, **kwargs))

    def test_remote_change_notifies_only_after_an_observed_difference(self):
        self.prepare(role='dev')
        self.api.assigned.return_value = [dict(id='7', name='任务', status='doing', assignee_account='staff',
                                               product_id='59', project_id='831', story_id='41')]
        self.api.story = Mock(side_effect=OSError('detail unavailable'))
        self.api.view.side_effect = [page(n, name) for title in ('原文', '新版', '新版', '再更新')
                                     for n, name in ((1, title), (2, '无关' + title))]
        def changes():
            self.call('sync')
            snapshot = self.call()
            events = [item for item in snapshot['items'] if item['reason'] == '禅道变更']
            return snapshot['token'], events
        self.assertEqual(changes()[1], [])
        token, events = changes()
        self.assertEqual([e['title'] for e in events], ['新版'])
        self.assertIn('标题', events[0]['detail'])
        self.call('inbox-read', token=token, ids=[events[0]['id']])
        self.assertFalse(changes()[1][0]['unread'])
        self.assertTrue(changes()[1][0]['unread'])

    def test_partial_project_keeps_last_page_and_assigned_ids_until_recovered(self):
        self.api.view.side_effect = [page(1, '原一'), page(2, '原二'),
                                     page(1, '新一'), page(1, '重复页'),
                                     page(1, '新一'), page(2, '新二')]
        self.api.assigned.side_effect = [[dict(id='7', assignee_account='staff')], OSError('private'), []]
        before = self.call('sync')
        ids = {r['story_id']: r['id'] for r in before['requirements']}
        health = self.call()['source_health']
        self.assertEqual(health['stories']['count'], 2)
        self.assertEqual(health['assigned']['count'], 1)
        partial = self.call('sync')
        self.assertEqual({r['story_id']: r['title'] for r in partial['requirements']}, {'41': '新一', '42': '原二'})
        scope = self.api.base + '|' + self.api.account
        self.assertEqual(self.ws.requirements_read()['sync_states'][scope]['assigned_ids'], ['7'])
        inbox = self.call()
        self.assertNotIn('private', str(inbox))
        for key, expected in (('stories', 'partial'), ('assigned', 'error')):
            status = inbox['source_health'][key]
            self.assertEqual(status['status'], expected)
            self.assertEqual(status['last_success'], health[key]['at'])
        self.assertTrue(any(i['target'] == 'sync' for i in inbox['items']))
        recovered = self.call('sync')
        self.assertEqual({r['id']: r['title'] for r in recovered['requirements']}, {ids['41']: '新一', ids['42']: '新二'})
        self.assertEqual(self.ws.requirements_read()['sync_states'][scope]['assigned_ids'], [])
        current = self.call()
        self.assertFalse(current['warnings'])
        self.assertFalse(any(i['target'] == 'sync' for i in current['items']))
        for key in ('assigned', 'stories'):
            self.assertEqual(current['source_health'][key]['status'], 'ok')
            self.assertEqual(current['source_health'][key]['last_success'], current['synced_at'])

    def test_product_page_retry_and_status_are_scoped_to_the_current_account(self):
        self.prepare(project=False)
        self.api.view.side_effect = [page(1, '保留'), OSError('failed page'), page(2, '补录')]
        self.call('sync')
        first = self.call()
        self.assertEqual(first['source_health']['stories']['status'], 'partial')
        self.assertFalse(any(i['target'] == 'sync' for i in first['items']))
        failed = self.call('sync')
        self.assertEqual([r['title'] for r in failed['requirements']], ['保留'])
        self.assertEqual(self.call()['source_health']['stories']['status'], 'error')
        atomic(self.root / 'local.json', json_text(dict(self.cfg, zentao_account='other')))
        self.assertFalse(self.call()['source_health'])
        self.assertFalse(self.call('list')['requirements'])
        atomic(self.root / 'local.json', json_text(self.cfg))
        self.assertEqual({r['title'] for r in self.call('sync')['requirements']}, {'保留', '补录'})
        self.assertEqual(self.call()['source_health']['stories']['status'], 'ok')
        first_path, second, retry = [c.args[0] for c in self.api.view.call_args_list]
        self.assertNotEqual(first_path, second)
        self.assertEqual(second, retry)

    def test_newer_team_poll_cannot_discard_ongoing_zentao_read_or_restore_online_flag(self):
        mount = self.root / 'team'
        mount.mkdir()
        self.call('team-set', directory=str(mount), confirm=True)
        previous = self.call()['source_health']['team']
        self.assertEqual(previous['status'], 'ok')
        offline = self.root / 'offline'

        def poll_while_reading(*, reuse):
            mount.rename(offline)
            self.call('team-refresh')
            return [dict(id='11', assignee_account='staff')]

        self.api.assigned.side_effect = poll_while_reading
        self.api.view.side_effect = [page(1, '一'), page(2, '二')]
        self.assertEqual(len(self.call('sync')['requirements']), 2)
        cached = self.call()
        self.assertFalse(cached['online'])
        self.assertTrue(cached['warnings'])
        health = cached['source_health']
        self.assertEqual(health['team']['status'], 'error')
        self.assertEqual(health['team']['last_success'], previous['at'])
        self.assertEqual(health['assigned']['count'], 1)
        self.assertEqual(health['stories']['count'], 2)
        offline.rename(mount)
        self.call('team-refresh')
        recovered = self.call()
        self.assertTrue(recovered['online'])
        self.assertFalse(recovered['warnings'])
        self.assertEqual(recovered['synced_at'], cached['synced_at'])
        self.assertEqual(recovered['source_health']['stories'], health['stories'])
        self.api.assigned.assert_called_once()

    @patch.object(workspace_connections, 'sync', return_value=dict(message='ok', keys=[]))
    def test_account_change_during_client_creation_prevents_cross_account_bug_cache(self, _sync):
        self.prepare(role='qa')
        self.api.bugs.return_value = [dict(id='25', title='原账号回归项', raw_status='resolved')]

        def switch_account(root):
            atomic(root / 'local.json', json_text(dict(self.cfg, zentao_account='other')))
            return self.api

        with patch.object(workspace_connections, 'ZenTao', side_effect=switch_account):
            with self.assertRaises(FileExistsError):
                self.ws.action('sync-all', dict(role='qa'))
        self.assertNotIn('personal_bugs', self.ws.read())
        self.assertNotIn('原账号回归项', str(self.call()))

    def test_bug_refresh_removes_only_unassigned_story_links_from_developer_view(self):
        self.prepare(role='dev')
        previous = dict(account=self.api.account, site=self.api.base,
                        links=[dict(product_id='59', story_id='41'),
                               dict(bug_id='16', product_id='59', story_id='42')],
                        rows=[dict(id='15', title='仍指派'), dict(id='16', title='已转派')])
        atomic(self.ws.path, json_text(dict(self.ws.read(), personal_bugs=previous)))
        self.api.view.side_effect = [page(1, '一'), page(2, '二')]
        self.assertEqual({r['story_id'] for r in self.call('sync')['requirements']}, {'41', '42'})

        # The personal Bug list can omit a product previously confirmed by project sync.
        row = self.api.bug_fields(dict(id=15, title='仍指派', status='active', story=41), {}, {})
        # A different Bug sharing the same story cannot inherit the previous Bug's binding.
        other = self.api.bug_fields(dict(id=17, title='新增', status='active', story=42), {}, {})
        self.api.bugs.return_value = [row, other]
        self.ws.action('bugs-state', dict(role='dev'))
        self.assertEqual([r['story_id'] for r in self.call('list')['requirements']], ['41'])
        self.api.bugs.return_value = []
        self.ws.action('bugs-state', dict(role='dev'))
        self.assertFalse(self.call('list')['requirements'])
        self.assertEqual(len(self.ws.requirements_read()['requirements']), 2)

    @patch.object(workspace_connections, 'sync', return_value=dict(message='ok', keys=[]))
    def test_bug_failure_is_distinct_from_successful_empty_list_and_site_switch(self, _sync):
        self.prepare(role='qa')
        self.api.bugs.return_value = [dict(id='15', title='回归项', raw_status='resolved', deadline='2099-12-30')]
        self.assertTrue(self.ws.action('sync-all', dict(role='qa'))['ok'])
        original = self.call()
        [bug] = [i for i in original['items'] if i['target'] == 'bug']
        self.assertEqual((bug['key'], bug['reason'], bug['due']), ('15', '待回归', '2099-12-30'))
        self.api.bugs.side_effect = OSError('fixture offline')
        self.assertFalse(self.ws.action('sync-all', dict(role='qa'))['steps']['bugs']['ok'])
        failed = self.call()
        self.assertIn(bug, failed['items'])
        self.assertTrue(failed['warnings'])
        self.assertEqual(failed['source_health']['bugs']['status'], 'error')
        self.assertEqual(failed['source_health']['bugs']['last_success'], original['source_health']['bugs']['at'])
        atomic(self.root / 'local.json', json_text(dict(self.cfg, zentao_url='https://other.example.test')))
        self.assertNotIn('bugs', self.call()['source_health'])
        self.assertNotIn('回归项', str(self.call()))
        atomic(self.root / 'local.json', json_text(self.cfg))
        self.api.bugs.side_effect = None
        self.api.bugs.return_value = []
        self.assertTrue(self.ws.action('sync-all', dict(role='qa'))['ok'])
        recovered = self.call()
        self.assertEqual(recovered['source_health']['bugs']['status'], 'ok')
        self.assertEqual(recovered['source_health']['bugs']['count'], 0)
        self.assertFalse(recovered['warnings'])
        self.assertFalse(any(i['target'] in ('bug', 'sync') for i in recovered['items']))
