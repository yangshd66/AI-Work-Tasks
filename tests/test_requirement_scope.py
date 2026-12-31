"""Bounded requirement reads and project ownership with offline fixtures."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch

from ai_work_tasks.application import requirement_merge as merge
from ai_work_tasks.application import requirement_zentao as service
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError, ZenTaoMissingView, ZenTaoAccessError


class RequirementScopeTests(TestCase):
    def setUp(self):
        self.client = SimpleNamespace(
            base='https://zentao.example.test', account='me', assigned=Mock(return_value=[]),
            iter_project_stories=Mock(return_value=[]), product_story_page=Mock(), story=Mock(), details=Mock())
        self.profiles = {'p': dict(product_id='59'), 'a': dict(parent_id='p', zentao_id='831')}
        self.data = dict(requirements=[], tasks=[])
        self.state = {}

    def sync(self, background=True):
        active = dict(self.data, pull_cursors=self.state.get('pull_cursors', {}))
        before = deepcopy(active)
        remote = service.pull(self.client, self.profiles, active, reuse=background)
        self.assertEqual(active, before)
        merge.merge_remote(self.data, 'account', {}, self.state, remote, self.profiles, 'now')
        return remote

    def test_project_error_never_widens_to_product_and_assigned_detail_is_unique(self):
        self.client.assigned.return_value = [
            dict(id=n, story_id=55, project_id=831, assignee_account='me') for n in (31, 32)]
        self.client.iter_project_stories.side_effect = ZenTaoError('private')
        self.client.story.return_value = dict(id=55, product_id=59, title='列表', doc=dict(features='详情'))
        remote = self.sync(background=False)
        self.client.product_story_page.assert_not_called()
        self.client.story.assert_called_once_with('55')
        self.assertNotIn('private', str(remote))
        self.assertIn('#831', remote['warnings'][0])
        self.assertEqual(self.data['requirements'][0]['project_id'], 'a')
        self.assertEqual([r['product_id'] for r in remote['tasks']], ['59', '59'])

    def test_project_rows_supplement_only_my_missing_documents_and_avoid_ambiguous_binding(self):
        self.client.assigned.return_value = [dict(id=31, story_id=55, project_id=831, assignee_account='me')]
        self.client.iter_project_stories.return_value = [
            dict(id=sid, title='标题相同', product_id=59, project_id=831) for sid in (55, 56)]
        self.client.story.return_value = dict(id=55, product_id=59, title='列表', project_ids=['831', '832'],
                                              doc=dict(features='正文', acceptance='验收'))
        self.sync()
        self.client.story.assert_called_once_with('55')
        first, second = self.data['requirements']
        self.assertEqual((first['project_id'], first['remote_project_id'], second['project_id']), ('', '', 'a'))
        self.assertEqual(first['doc']['features'], '正文')
        self.client.story.side_effect = ZenTaoError('不可用')
        self.sync()
        self.assertEqual(first['project_id'], '')
        self.assertEqual(first['doc']['features'], '正文')
        self.client.story.side_effect = None
        self.client.story.return_value['project_ids'] = ['831']
        self.sync()
        self.assertEqual(first['project_id'], 'a')

    def test_batch_resume_after_failure_and_deduplicate_across_projects(self):
        self.profiles['b'] = dict(parent_id='p', zentao_id='832')
        self.client.assigned.return_value = [dict(id=n, story_id=n, assignee_account='me') for n in (10, 11)]
        self.data = dict(requirements=[dict(id='r')], tasks=[dict(req_id='r', remote_id=n) for n in (1, 2)])
        self.client.details.side_effect = [ZenTaoError('错误'), dict(id=2, status='done')]
        self.client.story.side_effect = [ZenTaoError('错误'), dict(id=11, product_id=59, title='详情')]
        self.client.iter_project_stories.side_effect = lambda project, product: [
            dict(id=55, project_id=project, product_id=product, title='跨项目需求')]
        with patch.multiple(service, MAX_PRODUCTS=1, MAX_STORY_READS=1, MAX_TASK_READS=1):
            self.sync()
            self.assertEqual(self.data['requirements'][1]['project_id'], 'a')
            self.sync()
        self.assertEqual(self.client.details.call_args_list, [call('1'), call('2')])
        self.assertEqual(self.client.story.call_args_list, [call('10'), call('11')])
        self.assertEqual(self.client.iter_project_stories.call_args_list, [call('831', '59'), call('832', '59')])
        self.assertEqual([r['story_id'] for r in self.data['requirements'][1:]], ['55', '11'])
        self.assertEqual(self.data['requirements'][1]['project_id'], '')
        self.assertEqual(self.data['requirements'][1]['remote_project_id'], '')

    def test_unscoped_product_reads_one_page_per_manual_sync(self):
        del self.profiles['a']
        self.client.product_story_page.side_effect = [
            ([dict(id=n, title='需求', product_id=59)], dict(pageID=n, pageTotal=2, recTotal=2, recPerPage=1))
            for n in (1, 2)]
        self.sync()
        self.client.product_story_page.assert_not_called()
        self.sync(background=False)
        self.assertEqual(len(self.data['requirements']), 1)
        self.sync()
        self.sync(background=False)
        self.assertEqual(self.client.product_story_page.call_args_list, [call('59', 1, 0, 0), call('59', 2, 2, 1)])
        self.assertEqual(self.state['pull_cursors']['pages'], {})
        self.assertEqual([r['story_id'] for r in self.data['requirements']], ['1', '2'])

    def test_preview_checks_explicit_membership_and_never_enumerates_all_projects(self):
        plan = dict(product='59', project='831', row=dict(story='55'))
        self.client.project_relation = Mock(return_value=dict(id='831', products=[dict(id=59), dict(id=62)]))
        self.client.executions = Mock(side_effect=AssertionError('Unexpected full read'))
        self.client.story.return_value = dict(id='55', product_id='59', project_ids=['832'])
        with self.assertRaises(ValueError):
            service.verify_plan(self.client, plan)
        self.client.story.return_value['project_ids'].append('831')
        service.verify_plan(self.client, plan)
        self.client.project_relation.return_value = dict(id='832', products=[dict(id=59)])
        with self.assertRaises(ValueError):
            service.verify_plan(self.client, plan)
        self.client.executions.assert_not_called()

    def test_repeated_page_does_not_advance_or_erase_data(self):
        del self.profiles['a']
        self.client.product_story_page.side_effect = [
            ([dict(id=n, title='需求', product_id=59)], dict(pageID=i, pageTotal=2, recTotal=2, recPerPage=1))
            for i, n in ((1, 50), (2, 50), (2, 49))]
        self.sync(background=False)
        failed = self.sync(background=False)
        self.assertIn('未能完整读取', failed['warnings'][0])
        self.assertEqual(self.state['pull_cursors']['pages']['59']['page'], 2)
        self.assertEqual([r['story_id'] for r in self.data['requirements']], ['50'])
        self.sync(background=False)
        self.assertEqual([r['story_id'] for r in self.data['requirements']], ['50', '49'])

    def test_partial_duplicate_last_page_requires_all_distinct_stories(self):
        del self.profiles['a']
        self.client.product_story_page.side_effect = [
            ([dict(id=n, title='需求', product_id=59) for n in ids],
             dict(pageID=i, pageTotal=2, recTotal=4, recPerPage=2))
            for i, ids in ((1, [4, 3]), (2, [3, 2]), (2, [2, 1]))]
        self.sync(background=False)
        self.assertTrue(self.sync(background=False)['warnings'])
        self.assertEqual(self.state['pull_cursors']['pages']['59']['page'], 2)
        self.assertFalse(self.sync(background=False)['warnings'])
        self.assertEqual([r['story_id'] for r in self.data['requirements']], ['4', '3', '2', '1'])

    def test_archived_and_duplicate_bindings_block_matching_and_product_wide_reads(self):
        self.profiles['a']['status'] = 'archived'
        self.sync(background=False)
        self.assertEqual(merge.local_ids(self.profiles, '59', '831'), ('p', ''))
        self.profiles['b'] = dict(parent_id='p', zentao_id='831')
        self.sync(background=False)
        self.assertEqual(merge.local_ids(self.profiles, '59', '831'), ('p', ''))
        req = dict(id='r', product_id='p', project_id='b', story_id='3')
        with self.assertRaisesRegex(ValueError, '本机绑定'):
            service.task_plan(req, dict(req_id='r'), self.profiles)
        self.profiles['p']['status'] = 'archived'
        self.assertEqual(merge.local_ids(self.profiles, '59', '831'), ('', ''))
        self.sync(background=False)
        self.client.iter_project_stories.assert_not_called()
        self.client.product_story_page.assert_not_called()

    def test_only_missing_project_view_allows_scoped_execution_fallback(self):
        self.client.project_relation = Mock(side_effect=[ZenTaoMissingView(), ZenTaoAccessError()])
        self.client.executions = Mock(return_value=[dict(id='831')])
        self.client.story.return_value = dict(id='55', product_id='59')
        plan = dict(product='59', project='831', row=dict(story='55'))
        service.verify_plan(self.client, plan)
        with self.assertRaises(ZenTaoAccessError):
            service.verify_plan(self.client, plan)
        self.client.executions.assert_called_once_with('59')
