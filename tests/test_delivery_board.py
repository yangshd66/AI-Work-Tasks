"""Manage-only delivery board. Every account, share and ZenTao response is synthetic."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.application import requirement_team
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


SITE = 'https://site.example.test'
PAIR = dict(product='59', project='831')
PROFILES = {'p': dict(product_id='59', project='平台'),
            'j': dict(parent_id='p', zentao_id='831', project='迭代')}


class DeliveryBoardTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.share = folder / 'mnt'
        self.share.mkdir()
        self.adapter = Mock()
        self.ws = Workspace(folder / 'test', Mock(), app='manage', requirement_adapter=self.adapter)
        self.cfg = dict(zentao_url=SITE, zentao_account='manager', zentao_keyring=True,
                        gitlab_url='https://example.test', gitlab_account='manager', gitlab_keyring=True)
        self.save()
        self.client = self.adapter.connect.return_value
        self.client.base = SITE
        self.client.account = 'manager'
        self.client.project_relation.return_value = dict(id='831', products=[dict(id='59')])
        clock = patch('ai_work_tasks.application.delivery_board.now', return_value=datetime(2026, 1, 12))
        clock.start()
        self.addCleanup(clock.stop)

    def save(self, role='admin', profiles=None):
        atomic(self.ws.root / 'local.json', json_text(self.cfg))
        atomic(self.ws.path, json_text(dict(self.ws.read(), role=role, profiles=profiles or {})))

    def board(self, **params):
        return self.ws.action('delivery-board', dict(role='admin', **params))

    def connect(self, directory=None, confirm=True):
        return self.ws.action('delivery-connect', dict(role='admin', confirm=confirm,
                                                       directory=str(self.share) if directory is None else directory))

    def publish(self, key='r', **extra):
        team = requirement_team.Team(requirement_team.configure(self.share, SITE), SITE, PROFILES)
        req = dict(id=key, title='新页面', product_id='p', project_id='j', story_id='55', stage='qa',
                   test_round=2, updated_at='t', doc=dict(acceptance='redacted-sample'), owner='pm', due='2026-01-12')
        req.update(extra)
        team.push(dict(
            requirement=req,
            tasks=[dict(req_id=key, id='ui', kind='ui', owner='artist', status='done', end='2026-01-11',
                        deliverables=[dict(url='https://redacted-sample.example.test')]),
                   dict(req_id=key, id='qa', kind='test', owner='qa', status='doing', end='2026-01-09')],
            bugs=[dict(req_id=key, id='b', title='白屏', task_id='qa', status='active', severity=2, steps='redacted-sample')],
            cases=[dict(req_id=key, id='c', status='fail', actual='redacted-sample')]))
        return team

    def test_upcoming_deadlines_include_today_and_next_two_days_only(self):
        from ai_work_tasks.domain.delivery_board import requirement
        item = dict(requirement=dict(id='r1', remote_product_id='59', stage='dev'), bugs=[], cases=[], tasks=[])
        for end, expected in [('2026-01-09', False), ('2026-01-10', True), ('2026-01-12', True),
                              ('2026-01-13', False), ('0000-00-00', False)]:
            item['requirement']['due'] = end
            self.assertEqual(requirement(item, '2026-01-10')['due_soon'], expected)
        item['tasks'] = [dict(id='t', status='doing', end='2026-01-11')]
        self.assertTrue(requirement(item, '2026-01-10')['due_soon'])
        item['requirement']['due'] = '2026-01-09'
        self.assertFalse(requirement(item, '2026-01-10')['due_soon'])
        item['requirement'].update(stage='done', due='2026-01-11')
        self.assertFalse(requirement(item, '2026-01-10')['due_soon'])

    def test_requires_manage_role_and_setup(self):
        with self.assertRaises(FileExistsError):
            self.ws.action('delivery-board', dict(role='dev'))
        with self.assertRaises(FileExistsError):
            Workspace(self.ws.root, Mock()).action('delivery-board', dict(role='admin'))
        self.save(role='product')
        with self.assertRaises(FileExistsError):
            self.connect()
        self.cfg['gitlab_keyring'] = False
        self.save()
        with self.assertRaises(FileExistsError):
            self.board()

    def test_only_explicit_mount_never_initializes_share(self):
        self.assertFalse(self.board()['team']['enabled'])
        with self.assertRaises(ValueError):
            self.connect(confirm=False)
        with self.assertRaises(ValueError):
            self.connect()
        self.assertFalse(list(self.share.iterdir()))
        self.assertFalse(self.ws.requirements_path.exists())
        self.adapter.connect.assert_not_called()

    def test_aggregates_active_snapshots_without_mutating_or_copying_private_data(self):
        team = self.publish()
        self.publish('old', archived=True, story_id='57')
        self.publish('product', project_id='', story_id='58', stage='done', due='2025-01-01')
        raw = {p.name: p.read_bytes() for p in team.folder.iterdir()}
        result = self.connect()
        self.assertTrue(result['team']['online'])
        self.assertFalse(result['warnings'])
        self.assertIsNone(result['remote'])
        self.assertEqual(result['projects'], [dict(PAIR, product_name='平台', name='迭代')])
        rows = {r['id']: r for r in result['requirements']}
        self.assertEqual(set(rows), {'r', 'product'})
        self.assertFalse(rows['product']['overdue'])
        self.assertEqual(rows['product']['attention']['signals'], [])
        self.assertEqual(rows['product']['project'], '')
        row = rows['r']
        self.assertTrue(row['overdue'])
        self.assertEqual([t['overdue'] for t in row['tasks']], [False, True])
        self.assertEqual(row['test_round'], 2)
        self.assertEqual(row['cases'], dict(total=1, passed=0, failed=1))
        self.assertEqual(row['bugs'][0]['severity'], 2)
        focus = row['attention']
        self.assertEqual((focus['role'], focus['owners']), ('qa', ['qa']))
        self.assertEqual(focus['signals'][0]['kind'], 'overdue')
        self.assertEqual(focus['signals'][0]['owners'], ['qa'])
        self.assertIn('quality', {s['kind'] for s in focus['signals']})
        self.assertNotIn('artist', str(focus))
        self.assertNotIn('redacted-sample', str(result))
        self.assertFalse(self.ws.requirements_read()['requirements'])
        self.assertEqual(self.board(), result)
        self.assertFalse(self.connect('')['team']['enabled'])
        self.assertEqual(raw, {p.name: p.read_bytes() for p in team.folder.iterdir()})
        self.adapter.connect.assert_not_called()

    def test_account_isolation_and_unavailable_or_partial_share(self):
        team = self.publish()
        self.connect()
        (team.folder / 'req-corrupt.json').write_text('broken')
        partial = self.board()
        self.assertTrue(partial['warnings'])
        self.assertEqual(len(partial['requirements']), 1)
        self.cfg['zentao_account'] = 'another'
        self.save()
        self.assertFalse(self.board()['team']['enabled'])
        self.cfg['zentao_account'] = 'manager'
        self.save()
        (team.folder / 'team.json').unlink()
        result = self.board()
        self.assertTrue(result['team']['enabled'] and result['warnings'])
        self.assertFalse(result['team']['online'])
        self.assertFalse(result['requirements'])
        self.assertFalse((team.folder / 'team.json').exists())

    def test_failed_switch_keeps_previous_team_and_unrelated_local_settings(self):
        self.publish()
        atomic(self.ws.requirements_path, json_text(dict(other_setting='retained')))
        connected = self.connect()
        with self.assertRaises(ValueError):
            self.connect(str(self.share / 'absent'))
        self.assertEqual(self.board(), connected)
        self.connect('')
        self.assertEqual(self.ws.requirements_read()['other_setting'], 'retained')

    def test_duplicate_profile_keeps_team_data_but_disables_ambiguous_lookups(self):
        self.publish()
        self.save(profiles=dict(PROFILES, copy=dict(PROFILES['j'])))
        result = self.connect()
        self.assertTrue(result['requirements'])
        self.assertTrue(result['warnings'])
        self.assertEqual(result['projects'], [])
        with self.assertRaises(ValueError):
            self.board(**PAIR)
        self.adapter.connect.assert_not_called()

    def test_only_verified_project_can_query_remote_and_failure_is_not_zero(self):
        self.save(profiles=PROFILES)
        with self.assertRaises(ValueError):
            self.board(product='60', project='831')
        self.adapter.connect.assert_not_called()
        self.client.project_relation.return_value = dict(id='831', products=[dict(id=60)])
        result = self.board(**PAIR)
        self.assertTrue(result['warnings'])
        self.assertEqual(result['remote'], dict(PAIR, tasks=None, bugs=None))
        self.client.execution_tasks.assert_not_called()
        self.client.view.assert_not_called()

    def test_project_stats_keep_unlinked_bugs_separate_and_filter_ambiguous_tasks(self):
        self.save(profiles=PROFILES)
        self.client.project_relation.return_value = dict(id='831', products=[dict(id=59), dict(id=60)])
        self.client.execution_tasks.return_value = [
            dict(id=str(i), project_id='831', product_id=p, status=status, deadline='2026-01-11')
            for i, (p, status) in enumerate([('59', 'doing'), ('59', 'done'), ('60', 'doing'),
                                             ('59', 'cancel'), ('', 'doing')], 1)]
        self.client.view.return_value = dict(bugs=[
            dict(id=1, project=831, product=59, status='active'),
            dict(id=2, project=831, product=59, status='closed', story=55),
            dict(id=3, project=831, product=60, status='resolved')])
        result = self.board(**PAIR)
        self.assertTrue(result['warnings'])
        self.assertEqual(result['remote']['tasks'], dict(total=2, done=1, overdue=1))
        self.assertEqual(result['remote']['bugs'], dict(total=2, active=1, resolved=0, closed=1, unlinked=1))
        self.client.view.assert_called_once_with('/project-bug-831.json')
        self.client.view.side_effect = ZenTaoError('redacted-sample')
        partial = self.board(**PAIR)
        self.assertIsNone(partial['remote']['bugs'])
        self.assertEqual(partial['remote']['tasks'], result['remote']['tasks'])
        self.assertNotIn('redacted-sample', str(partial))

    def test_identity_change_during_remote_load_discards_result(self):
        self.save(profiles=PROFILES)

        def changed(*args, **kwargs):
            self.cfg['zentao_account'] = 'another'
            self.save(profiles=PROFILES)
            return []

        self.client.execution_tasks.side_effect = changed
        self.client.view.return_value = dict(bugs=[])
        with self.assertRaises(FileExistsError):
            self.board(**PAIR)
