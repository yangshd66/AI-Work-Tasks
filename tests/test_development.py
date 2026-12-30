"""Development-work linkage: merge-request ownership, delivery rules, manual links, records."""
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai_work_tasks.domain import development as rules
from ai_work_tasks.application import development as dev
from ai_work_tasks.tasks import work_task_plan as plan


def mr(iid, title, state='merged', merged_at='2026-12-28T13:00:00+08:00', description='', commits=()):
    merged_at = merged_at if state == 'merged' else ''
    return {'iid': str(iid), 'url': f'https://gitlab.example.com/g/r/-/merge_requests/{iid}', 'project': 'g/r',
            'title': title, 'description': description, 'state': state, 'merged_at': merged_at,
            'source_branch': 'v1/dev', 'target_branch': 'v1', 'created_at': '2026-12-28T13:00:00+08:00',
            'updated_at': '2026-12-28T13:00:00+08:00', 'commits': list(commits),
            'delivery': rules.delivery_state(state, merged_at)}


def task(ident, name, **extra):
    return dict(id=ident, name=name, active=True, remaining=8, status='doing', deadline='2026-01-03',
                mapping=dict(repo='r', version='v1/dev'), **extra)


class LinkRuleTests(unittest.TestCase):
    def test_commit_targets_follow_the_team_format(self):
        self.assertEqual(rules.commit_targets('task #1001 登录页改版'), {'tasks': ['1001'], 'bugs': [], 'hashes': []})
        self.assertEqual(rules.commit_targets('fix bug #143963 某节点异常'), {'tasks': [], 'bugs': ['143963'], 'hashes': []})
        self.assertEqual(rules.commit_targets('fix(api)!: 调整 #77'), {'tasks': [], 'bugs': [], 'hashes': ['77']})
        self.assertEqual(rules.commit_targets('fix 优化上一次改动'), {'tasks': [], 'bugs': [], 'hashes': []})
        self.assertTrue(rules.is_continuation('fix 优化上一次改动'))

    def test_delivery_state_only_counts_merged(self):
        self.assertEqual(rules.delivery_state('merged', ''), rules.DELIVERED)
        self.assertEqual(rules.delivery_state('opened', ''), rules.DELIVERED if False else rules.PENDING)
        self.assertEqual(rules.delivery_state('locked', ''), rules.PENDING)
        self.assertEqual(rules.delivery_state('closed', ''), rules.REJECTED)
        self.assertEqual(rules.delivery_state('', ''), rules.UNKNOWN)
        self.assertFalse(rules.eligible_delivery('closed', ''))
        self.assertTrue(rules.eligible_delivery('', '2026-12-28T13:00:00+08:00'))

    def test_merge_request_targets_read_title_description_and_commits(self):
        found = rules.merge_request_targets('整理样式', '关联 task #1001', [{'subject': 'fix bug #5 首页'}])
        self.assertEqual(found['tasks'], ['1001'])
        self.assertEqual(found['bugs'], ['5'])

    def test_manual_link_survives_refresh_and_removal_sticks(self):
        stored = rules.add_link({}, 'mr', '29', repo='g/r')
        self.assertEqual([r['value'] for r in stored['mrs']], ['29'])
        refreshed = rules.merge_links(stored, {'mrs': [{'kind': 'mr', 'value': '31', 'repo': 'g/r', 'targets': {}}]}, repo='g/r')
        self.assertEqual({r['value'] for r in refreshed['mrs']}, {'29', '31'})
        self.assertEqual({r['source'] for r in refreshed['mrs'] if r['value'] == '29'}, {'manual'})
        removed = rules.remove_link(refreshed, 'mr', '29', repo='g/r')
        self.assertNotIn('29', [r['value'] for r in removed['mrs']])
        # The automatic reading still sees !29, but it must not come back.
        again = rules.merge_links(removed, {'mrs': [{'kind': 'mr', 'value': '29', 'repo': 'g/r', 'targets': {}}]}, repo='g/r')
        self.assertNotIn('29', [r['value'] for r in again['mrs']])
        # An explicit new binding undoes an older removal.
        rebound = rules.add_link(removed, 'mr', '29', repo='g/r')
        self.assertIn('29', [r['value'] for r in rebound['mrs']])
        self.assertEqual(rebound['removed'], [])

    def test_build_record_dedupes_and_keeps_manual_and_auto_apart(self):
        commit = {'commit': 'abc123', 'subject': 'task #1001 登录页改版', 'time': '2026-12-28T10:00:00+08:00', 'files': ['a.vue'], 'changes': {'a.vue': 10}}
        record = rules.build_record(task('1001', '登录页改版'), commits=[commit, commit], mrs=[dict(mr(31, 'task #1001 登录页改版'), delivery=rules.DELIVERED)],
                                    hours=[{'id': '1', 'date': '2026-12-28', 'work': '开发', 'hours': 2, 'status': 'written'}],
                                    notes=[{'id': 'n1', 'at': '2026-12-28T12:00:00+08:00', 'text': '人工说明'}])
        self.assertEqual(record['counts']['commit'], 1)
        self.assertTrue(record['delivered'])
        hours = [e for e in record['events'] if e['kind'] == 'hours']
        self.assertEqual(hours[0]['origin'], 'auto')
        self.assertEqual([e['origin'] for e in record['events'] if e['kind'] == 'note'], ['manual'])
        self.assertEqual(record['counts']['session'], 0)
        rejected = rules.build_record(task('1001', 'x'), mrs=[dict(mr(30, 'task #1001', state='closed'), delivery=rules.REJECTED)])
        self.assertFalse(rejected['delivered'])
        self.assertTrue(rejected['pending_delivery'] is False)

    def test_hours_basis_and_content_use_only_the_day(self):
        commit = {'commit': 'abc', 'subject': 'task #1001 登录页改版', 'time': '2026-12-28T10:00:00+08:00', 'files': ['a.vue'], 'changes': {}}
        record = rules.build_record(task('1001', 'x'), commits=[commit], notes=[{'id': 'n', 'at': '2026-12-28T09:00:00+08:00', 'text': '联调'}])
        self.assertTrue(rules.hours_basis(task('1001', 'x'), record, '2026-12-28'))
        self.assertEqual(rules.hours_basis(task('1001', 'x'), record, '2026-12-27'), [])
        self.assertEqual(rules.work_content_from_record(record, '2026-12-28'), '登录页改版；联调')
        self.assertEqual(rules.work_content_from_record(record, '2026-12-27'), '')

    def test_summary_fingerprint_changes_with_the_record(self):
        record = rules.build_record(task('1001', 'x'), commits=[{'commit': 'a', 'subject': 'task #1001 x', 'time': '2026-12-28T10:00:00+08:00'}])
        first = rules.summary_fingerprint(record, scope='zt-1001', day='2026-12-28')
        same = rules.summary_fingerprint(rules.build_record(task('1001', 'x'), commits=[{'commit': 'a', 'subject': 'task #1001 x', 'time': '2026-12-28T10:00:00+08:00'}]),
                                         scope='zt-1001', day='2026-12-28')
        other = rules.summary_fingerprint(rules.build_record(task('1001', 'x')), scope='zt-1001', day='2026-12-28')
        self.assertEqual(first, same)
        self.assertNotEqual(first, other)

    def test_report_sections_and_is_verified(self):
        self.assertEqual(len(rules.report_sections('daily')), 6)
        self.assertEqual(len(rules.report_sections('weekly')), 8)
        self.assertTrue(rules.is_verified({'result': 'passed'}))
        self.assertFalse(rules.is_verified({'result': '未执行'}))
        self.assertFalse(rules.is_verified({'result': ''}))


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.day = date(2026, 1, 3)
        self.t1001, self.t1002 = task('1001', '登录页改版'), task('1002', '列表筛选')
        self.mrs = [mr(31, 'task #1002 列表筛选'), mr(30, 'task #1001 登录页改版', state='closed'), mr(29, '整理样式')]

    def test_merged_request_only_completes_the_task_it_names(self):
        found, pending = plan.owned_deliveries(self.mrs, [self.t1001, self.t1002])
        self.assertEqual(list(found), ['1002'])
        self.assertEqual([p['iid'] for p in pending], ['29'])
        self.assertIn('没有引用任务编号', pending[0]['reason'])

    def test_request_naming_two_tasks_waits_for_the_user(self):
        both = [mr(40, 'task #1001 task #1002 一起改')]
        found, pending = plan.owned_deliveries(both, [self.t1001, self.t1002])
        self.assertEqual(found, {})
        self.assertEqual(sorted(pending[0]['tasks']), ['1001', '1002'])
        self.assertIn('多个任务', pending[0]['reason'])

    def test_manual_binding_wins_and_removal_sticks(self):
        stored = rules.add_link({}, 'mr', '29', repo='g/r')
        found, _ = plan.owned_deliveries(self.mrs, [self.t1001, self.t1002], manual={'1001': stored})
        self.assertEqual(found['1001']['iid'], '29')
        removed = rules.remove_link(stored, 'mr', '29', repo='g/r')
        found, pending = plan.owned_deliveries(self.mrs, [self.t1001, self.t1002], manual={'1001': removed})
        self.assertNotIn('1001', found)
        self.assertIn('29', [p['iid'] for p in pending])

    def test_proposals_never_finish_from_a_closed_request(self):
        def proposals(links=None):
            with patch.object(plan, 'configuration', return_value={'branch_suffixes': ['dev'], 'gitlab_url': 'https://gitlab.example.com',
                                                                    'gitlab_account': 'dev'}), \
                 patch.object(plan, 'repo_catalog', return_value=self.root), patch.object(plan, 'identity', return_value=('a@x', 'a')), \
                 patch.object(plan, 'refs_for', return_value={'r': 'v1/dev'}), \
                 patch.object(plan, 'read_repo', return_value=dict(commits=[], working_tree=[])), \
                 patch.object(plan, 'gitlab_project', return_value='g/r'), patch.object(plan, 'merge_requests', return_value=self.mrs), \
                 patch.object(plan, 'task_links', return_value=links or {}):
                return plan.proposals(self.root, self.day, [self.t1001, self.t1002], [], [], connect=lambda r, f: None)
        rows, note = proposals()
        finishing = {r['task_id'] for r in rows if r.get('mode') == 'finish'}
        self.assertEqual(finishing, {'1002'})
        self.assertIn('!29', note)
        self.assertNotIn('!30', note)  # a closed request is not worth a prompt; it is simply not a delivery
        rows, _ = proposals({'1001': rules.add_link({}, 'mr', '29', repo='g/r')})
        self.assertEqual({r['task_id'] for r in rows if r.get('mode') == 'finish'}, {'1001', '1002'})
        self.assertTrue(all(r['review_url'] for r in rows if r.get('mode') == 'finish'))


class RecordTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.t1001 = task('1001', '登录页改版')
        self.mrs = [mr(31, 'task #1002 列表筛选'), mr(30, 'task #1001 登录页改版', state='closed'), mr(29, '整理样式')]

    def record(self, links):
        with patch.object(dev, 'merge_requests_of', return_value=(self.mrs, 'g/r')), \
             patch.object(dev, 'commits_of', return_value=([], 'g/r')), patch.object(dev, 'sessions_of', return_value=[]):
            return dev.record(self.root, 'zt-1001', self.t1001, {'links': links})

    def test_record_excludes_rejected_and_lists_pending(self):
        record = self.record({})
        self.assertFalse(record['delivered'])
        self.assertEqual([e['id'] for e in record['events'] if e['kind'] == 'merge_request'], [])
        reasons = {p['id']: p['reason'] for p in record['pending']}
        self.assertIn('已关闭未合并', reasons['30'])
        self.assertIn('未引用任务编号', reasons['29'])

    def test_record_keeps_manual_binding(self):
        stored = rules.add_link({}, 'mr', '29', repo='g/r')
        record = self.record({'1001': stored})
        self.assertTrue(record['delivered'])
        self.assertEqual([e['id'] for e in record['events'] if e['kind'] == 'merge_request'], ['29'])
        self.assertNotIn('29', {p['id'] for p in record['pending']})

    def test_context_lists_missing_material_without_secrets(self):
        with patch.object(dev, 'merge_requests_of', return_value=([], 'g/r')), patch.object(dev, 'commits_of', return_value=([], 'g/r')), \
             patch.object(dev, 'sessions_of', return_value=[]):
            light = dev.context(self.root, 'zt-1001', self.t1001, {'links': {}}, full=False)
            full = dev.context(self.root, 'zt-1001', self.t1001, {'links': {}}, full=True)
        self.assertIn('缺少验收条件', light['missing'])
        self.assertNotIn('PRIVATE-TOKEN', light['text'] + full['text'])
        self.assertTrue(full['text'].startswith('# 登录页改版'))
        self.assertLessEqual(len(full['text']), 12100)


if __name__ == '__main__':
    unittest.main()
