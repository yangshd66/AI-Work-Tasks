"""Requirement collaboration over a synthetic share. No real user directory or ZenTao."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from ai_work_tasks.application import requirement_team as team


SITE = 'https://zentao.example.test'
PROFILES = {
    'p1': dict(product_id='59', name='监控', zentao_name='监控平台', checkout='/tmp/local-private'),
    'p2': dict(product_id='23', name='监控'),
    'v1': dict(parent_id='p1', zentao_id='831', project='V1'),
    'v2': dict(parent_id='p2', zentao_id='831', project='V1'),
}


def snapshot(rid='r1', story='71'):
    return dict(
        requirement=dict(
            id=rid, code='REQ-001', title='导出', owner='测试账号', stage='ui', product_id='p1', project_id='v1',
            updated_at='2026-01-01T16:00:00.000123', story_id=story, story_status='active',
            doc=dict(goal='导出任务', environment='local-private'), password='local-private',
            logs=[dict(time='t1', role='product', actor='pm', note='请设计', **{'from': 'handoff', 'to': 'ui'})],
            revisions=[dict(version=1, time='t0', doc=dict(goal='旧目标', path='local-private'))]),
        tasks=[dict(id='u1', req_id=rid, kind='ui', status='pending', title='出图', owner='设计',
                    remote_id='120', remote_status='doing', publish_id='request-1', local_path='/tmp/local-private',
                    deliverables=[dict(label='原稿', url='https://example.test/doc', token='local-private')]),
               dict(id='t1', req_id=rid, kind='test', status='pending', title='验证', depends_on=['u1'])],
        bugs=[dict(id='b1', req_id=rid, task_id='t1', title='错位', status='resolved', token='local-private')],
        cases=[dict(id='c1', req_id=rid, task_id='t1', title='下载', status='pass', extra='local-private')],
        credentials='local-private')


class RequirementTeamTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = team.configure(self.root, SITE)
        self.sender = team.Team(self.config, SITE, PROFILES)

    def test_legacy_snapshot_upgrades_on_write_and_old_readers_refuse_new_history(self):
        self.sender.push(snapshot())
        path = next(self.sender.folder.glob('req-*.json'))
        legacy = dict(json.loads(path.read_text()), schema=1)
        path.write_text(json.dumps(legacy))
        [item], warnings = self.sender.pull()
        self.assertFalse(warnings)
        self.assertEqual(json.loads(path.read_text())['schema'], 1)
        item['requirement']['test_round'] = 2
        self.sender.push(item, item['requirement']['team_revision'])
        with self.assertRaises(ValueError):
            team._load(path)
        self.assertEqual(self.sender.pull()[0][0]['requirement']['test_round'], 2)
        self.assertEqual(team._load(self.sender.folder / 'team.json')[0]['schema'], 1)

    def test_round_trip_maps_ids_and_exports_only_business_fields(self):
        other = team.configure(self.root, 'https://ZENTAO.example.test:443/my/')
        self.assertEqual(other, self.config)
        client = team.Team(other, SITE, {
            'my-product': {'product_id': '59'}, 'p1': {'product_id': '23'},
            'my-project': {'parent_id': 'my-product', 'zentao_id': 831}, 'v1': {'parent_id': 'p1', 'zentao_id': 831}})
        data = snapshot()
        original = deepcopy(data)
        version, _ = self.sender.push(data)
        self.assertEqual(data, original)
        stored = next(self.sender.folder.glob('req-*.json')).read_text()
        for private in ['local-private', '"p1"', '"v1"', 'checkout', 'credentials', 'password']:
            self.assertNotIn(private, stored)
        [received], warnings = client.pull()
        self.assertFalse(warnings)
        r = received['requirement']
        self.assertEqual((r['team_revision'], r['team_id']), (version, self.config['team_id']))
        self.assertEqual((r['product_id'], r['project_id']), ('my-product', 'my-project'))
        self.assertEqual((r['remote_product_id'], r['remote_project_id']), ('59', '831'))
        self.assertEqual((r['remote_product_name'], r['remote_project_name']), ('监控平台', 'V1'))
        self.assertEqual((r['story_id'], r['story_status']), ('71', 'active'))
        self.assertEqual(r['revisions'][0]['doc']['goal'], '旧目标')
        self.assertEqual(received['tasks'][0]['publish_id'], 'request-1')
        self.assertEqual(received['tasks'][0]['remote_id'], '120')
        self.assertEqual(received['tasks'][1]['depends_on'], ['u1'])
        self.assertEqual(received['cases'][0]['status'], 'pass')
        self.assertEqual(received['bugs'][0]['status'], 'resolved')
        r['stage'] = 'dev'
        current, _ = client.push(received, version)
        self.assertNotEqual(current, version)
        [saved], _ = self.sender.pull()
        self.assertEqual(saved['requirement']['stage'], 'dev')
        self.assertEqual(saved['requirement']['project_id'], 'v1')
        with self.assertRaises(FileExistsError):
            self.sender.push(data, version)

    def test_missing_and_ambiguous_local_bindings_keep_remote_references(self):
        rev, _ = self.sender.push(snapshot())
        for profiles in ({}, {'a': dict(product_id=59), 'b': dict(product_id=59)}):
            receiver = team.Team(self.config, SITE, profiles)
            [row], _ = receiver.pull()
            req = row['requirement']
            self.assertEqual((req['product_id'], req['project_id']), ('', ''))
            req['title'] += '进度'
            rev, _ = receiver.push(row, rev)
        [row], _ = self.sender.pull()
        self.assertEqual(row['requirement']['project_id'], 'v1')
        self.assertEqual(row['requirement']['title'], '导出进度进度')
        for updates in (dict(product_id=''), dict(project_id='v2'), dict(product_id='unknown')):
            data = snapshot('r2')
            data['requirement'].update(updates)
            with self.assertRaises(ValueError):
                self.sender.push(data)

    def test_concurrent_creation_and_version_checks(self):
        def put(data, revision=''):
            try:
                return self.sender.push(data, revision)
            except FileExistsError:
                return None
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(put, [snapshot('a'), snapshot('b')]))
            self.assertEqual(sum(bool(x) for x in results), 1)
            [original], _ = self.sender.pull()
            first = original['requirement']['team_revision']
            rows = [deepcopy(original), deepcopy(original)]
            for index, item in enumerate(rows):
                item['requirement']['title'] = f'编辑 {index}'
            results = list(workers.map(put, rows, [first, first]))
            self.assertEqual(sum(bool(x) for x in results), 1)
        other = snapshot('other')
        other['requirement'].update(product_id='p2', project_id='v2')
        self.sender.push(other)
        free = snapshot('unbound', '')
        current, _ = self.sender.push(free)
        free['requirement']['story_id'] = '71'
        with self.assertRaisesRegex(FileExistsError, '相同产品'):
            self.sender.push(free, current)
        self.assertEqual(len(self.sender.pull()[0]), 3)

    def test_rebinding_local_profiles_cannot_move_a_shared_story_implicitly(self):
        revision, _ = self.sender.push(snapshot())
        [record], _ = self.sender.pull()
        for key, field in [('p1', 'product_id'), ('v1', 'zentao_id')]:
            profiles = deepcopy(PROFILES)
            profiles[key][field] = '100'
            other = team.Team(self.config, SITE, profiles)
            with self.assertRaisesRegex(ValueError, '重新绑定'):
                other.push(record, revision)
        [saved], _ = self.sender.pull()
        self.assertEqual(saved, record)

    def test_unmounted_replaced_and_wrong_site_are_not_recreated(self):
        with self.assertRaises(ValueError):
            team.configure('relative', SITE)
        missing = self.root / 'missing'
        with self.assertRaises(ValueError):
            team.configure(missing, SITE)
        self.assertFalse(missing.exists())
        version, _ = self.sender.push(snapshot())
        alternate = 'https://another.example.test'
        with self.assertRaises(ValueError):
            team.Team(self.config, alternate, PROFILES)
        other = team.Team(team.configure(self.root, alternate), alternate, PROFILES)
        self.assertEqual(other.pull(), ([], []))
        [shared], _ = self.sender.pull()
        with self.assertRaises(ValueError):
            other.push(shared)
        self.sender.folder.rename(self.root / 'old-share')
        with self.assertRaises(ValueError):
            self.sender.push(shared, version)
        self.assertFalse(self.sender.folder.exists())
        team.configure(self.root, SITE)
        with self.assertRaises(ValueError):
            self.sender.pull()

    def test_bad_snapshot_never_overwrites_valid_data_or_follows_symlinks(self):
        data = snapshot()
        rev, _ = self.sender.push(data)
        record = next(self.sender.folder.glob('req-*.json'))
        previous = record.read_bytes()
        for bad in (dict(req_id='elsewhere'), dict(depends_on=['t1']), dict(status='?'),
                    dict(deliverables=[dict(url='file:///tmp/demo')])):
            candidate = deepcopy(data)
            candidate['tasks'][0].update(bad)
            with self.assertRaises(ValueError):
                self.sender.push(candidate, rev)
        with patch.object(team.os, 'replace', side_effect=OSError('模拟断线')):
            with self.assertRaises(ValueError):
                self.sender.push(data, rev)
        self.assertEqual(record.read_bytes(), previous)
        other = self.root / 'external'
        record.rename(other)
        record.symlink_to(other)
        with self.assertRaises(ValueError):
            self.sender.push(data, rev)
        self.assertEqual(other.read_bytes(), previous)
        record.unlink()
        with self.assertRaises(FileExistsError):
            self.sender.push(data, rev)
        self.sender.push(snapshot('ok', ''))
        for content in ['{broken', json.dumps({'schema': 1, 'team_id': self.config['team_id']})]:
            record.write_text(content)
            [good], warnings = self.sender.pull()
            self.assertTrue(warnings)
            self.assertEqual(good['requirement']['id'], 'ok')
            with self.assertRaises(ValueError):
                self.sender.push(data, rev)
            self.assertEqual(record.read_text(), content)
