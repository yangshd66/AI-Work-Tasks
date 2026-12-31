"""Offline replay of ZenTao catalog and filtered list shapes, with synthetic IDs."""
import json
import unittest
from unittest.mock import Mock, call

from ai_work_tasks.integrations.zentao_tasks import ZenTao, ZenTaoAccessError, ZenTaoError


class Client(ZenTao):
    def __init__(self):
        self.base = 'https://example.test'
        self.request = Mock(side_effect=AssertionError('Unexpected HTTP request'))
        self.view = Mock()


def pager(page, total, size=1):
    return dict(pageID=str(page), recTotal=str(total), recPerPage=str(size))


class ZenTaoCatalogTest(unittest.TestCase):
    def setUp(self):
        self.client = Client()

    def test_product_selector_names_and_all_status_details_are_joined_by_id(self):
        names = {'0': '全部', '1': '一', '2': '二', '3': '已删除', '4': '<b>四</b>'}
        self.client.view.side_effect = [
            dict(products=names, productStats=[dict(id=1, status='closed'), dict(id=3, deleted=1)],
                 pager=pager(1, 3, 2)),
            dict(products=names, productStats={'2': dict(name='新版', status='normal')}, pager=pager(2, 3, 2))]
        rows = self.client.products()
        self.assertEqual(self.client.view.call_args_list, [
            call('/product-all-0--all.json'), call('/product-all-0-0-all-order_desc-3-2-2.json')])
        self.assertEqual({p['id']: (p['name'], p['status']) for p in rows},
                         {'1': ('一', '已关闭'), '2': ('新版', '正常'), '4': ('四', '')})
        self.assertEqual(rows[-1]['id'], '1')
        self.client.view.side_effect = [dict(products=names)]
        self.assertEqual(len(self.client.products()), 4)

    def test_filtered_project_stats_only_are_scoped_to_product(self):
        self.client.view.side_effect = [
            dict(productID=1, projects={'999': '其他'}, projectStats=[dict(id=2, name='甲', taskCount=5)],
                 pager=pager(1, 2)),
            dict(productID='1', projects={'999': '其他'}, projectStats={'3': dict(name='乙', totalConsumed=4)},
                 pager=pager(2, 2))]
        rows = {p['id']: p for p in self.client.executions('1')}
        self.assertEqual(set(rows), {'2', '3'})
        self.assertEqual(rows['2']['tasks'], 5)
        self.assertEqual(rows['3']['hours'], 4)
        self.assertTrue(rows['3']['project_style'])
        self.assertEqual(self.client.view.call_args_list, [
            call('/project-all-all-0-order_desc-1.json'), call('/project-all-all-0-order_desc-1-2-1-2.json')])

    def test_project_selector_without_verified_stats_and_wrong_product_fail_closed(self):
        for invalid in [dict(productID=1, projects={'3': dict(id=3)}), dict(projectStats=[]),
                        dict(productID=2, projectStats=[dict(id=3)])]:
            with self.subTest(row=invalid), self.assertRaises(ZenTaoError):
                self.client.view.side_effect = [
                    dict(productID=1, projectStats=[dict(id=2)], pager=pager(1, 2)),
                    dict(invalid, pager=pager(2, 2))]
                self.client.executions(1)

    def test_project_tasks_all_keeps_closed_tasks_and_deduplicates_by_id(self):
        self.client.view.side_effect = [
            dict(project=dict(id=2), tasks=[dict(id=1, project=2), dict(id=2, project=2)], pager=pager(1, 3, 2)),
            dict(projectID=2, tasks=[dict(id=2), dict(id=3, status='closed', story=4)], pager=pager(2, 3, 2))]
        rows = self.client.execution_tasks(2)
        self.assertEqual([t['id'] for t in rows], ['1', '2', '3'])
        self.assertEqual((rows[-1]['status'], rows[-1]['story_id']), ('closed', '4'))
        self.assertEqual(self.client.view.call_args_list, [
            call('/project-task-2-all.json'), call('/project-task-2-all-0-status,id_desc-3-2-2.json')])
        self.client.view.side_effect = [dict(tasks=[dict(id=1, project=3)])]
        with self.assertRaises(ZenTaoError):
            self.client.execution_tasks(2)

    def test_explicit_modern_route_keeps_parent_project_separate(self):
        self.client.view.return_value = dict(execution=dict(id=2), project=dict(id=3),
                                             executionTask=[dict(id=1, project=3, execution=2)])
        task, = self.client.execution_tasks(2, project_style=False)
        self.client.view.assert_called_once_with('/execution-task-2-0-100-1.json')
        self.assertEqual((task['execution_id'], task['business_project_id']), ('2', '3'))

    def test_product_stories_can_resume_and_scan_more_than_twenty_pages(self):
        self.client.view.side_effect = [dict(productID=1, stories=[dict(id=i, product=1)], pager=pager(i, 57))
                                        for i in range(1, 58)]
        self.assertEqual(len(self.client.stories(1)), 57)
        self.assertEqual(self.client.view.call_args_list[0], call('/product-browse-1-0-allstory-0-story.json'))
        self.client.view.assert_called_with('/product-browse-1-0-allstory-0-story-id_desc-57-1-57.json')
        self.client.view.side_effect = [dict(productID=1, stories=[dict(id=3)], pager=pager(3, 5))]
        rows, meta = self.client.product_story_page(1, 3, 5, 1)
        self.assertEqual(rows[0]['id'], '3')
        self.assertEqual(meta, dict(recTotal=5, recPerPage=1, pageID=3, pageTotal=5))

    def test_project_stories_verify_rows_even_when_other_product_fills_first_page(self):
        self.client.view.side_effect = [
            dict(projectID=2, stories=[dict(project=2, product=3, story=4)], pager=pager(1, 2)),
            dict(project=dict(id=2), stories=[dict(project=2, product=1, story=6, id=99)], pager=pager(2, 2))]
        story, = self.client.iter_project_stories(2, 1)
        self.assertEqual((story['id'], story['product_id'], story['project_id']), ('6', '1', '2'))
        self.assertEqual(self.client.view.call_args_list, [
            call('/project-story-2.json'), call('/project-story-2-order_desc-all-0-2-1-2.json')])
        for row in [dict(project=99, product=1, story=6), dict(product=1, story=6), dict(project=2, story=6)]:
            with self.subTest(row=row), self.assertRaises(ZenTaoError):
                self.client.view.side_effect = [dict(stories=[row])]
                list(self.client.iter_project_stories(2, 1))

    def test_detail_relations_ignore_global_options_and_keep_all_explicit_projects(self):
        self.client.view.return_value = dict(projects={'99': dict(id=99)},
            story=dict(id=4, product=1, projects=[dict(project=2, id=92), dict(id=3), dict(project=2)]))
        self.assertEqual(self.client.story(4)['project_ids'], ['2', '3'])
        del self.client.view.return_value['story']['projects']
        self.assertNotIn('project_ids', self.client.story(4))
        self.assertEqual(self.client.bug_fields(dict(id=7, story=4), {}, {})['story_id'], '4')

    def test_page_errors_are_visible_after_valid_rows(self):
        for bad in [dict(stories=[dict(id=1)], pager=pager(2, 2)),
                    dict(stories=[dict(id=2)], pager=pager(1, 2)),
                    dict(stories=[dict(id=2)], pager=pager(2, 2, 0)),
                    dict(stories=[dict(id=2, product=3)], pager=pager(2, 2)),
                    dict(stories=[], pager=pager(2, 2)),
                    ZenTaoAccessError('denied')]:
            with self.subTest(page=bad):
                self.client.view.side_effect = [dict(stories=[dict(id=1)], pager=pager(1, 2)), bad]
                stories = self.client.iter_stories(1)
                self.assertEqual(next(stories)['id'], '1')
                with self.assertRaises(ZenTaoError):
                    next(stories)

    def test_legacy_fallback_only_on_unavailable_view(self):
        del self.client.view
        self.client.request.side_effect = [
            json.dumps(dict(status='fail')),
            json.dumps(dict(status='success', data=dict(productStories=[dict(id=3)])))]
        self.assertEqual(self.client.stories(1)[0]['id'], '3')
        self.client.request.assert_called_with('/product-story-1.json')
        for response in [dict(status='success', data=dict(locate='/user-login.html')),
                         dict(status='fail', message='没有权限'), dict(status='fail', locate='/denied')]:
            self.client.request.reset_mock()
            self.client.request.side_effect = [json.dumps(response)]
            with self.assertRaises(ZenTaoAccessError):
                self.client.stories(1)
            self.client.request.assert_called_once_with('/product-browse-1-0-allstory-0-story.json')

    def test_assigned_tasks_and_bugs_filter_after_checking_raw_pages(self):
        self.client.account = 'self'
        for kind, read in [('task', self.client._assigned), ('bug', self.client._bugs)]:
            with self.subTest(kind=kind):
                self.client.view.reset_mock()
                first = {kind + 's': [dict(id=3, assignedTo='other'), dict(id=2, assignedTo='self', deleted=1)],
                         'pager': pager(1, 3, 2)}
                last = {kind + 's': [dict(id=1, assignedTo='self')], 'pager': pager(2, 3, 2)}
                self.client.view.side_effect = [first, last]
                self.assertEqual([item['id'] for item in read()], ['1'])
                self.assertEqual(self.client.view.call_args_list, [
                    call(f'/my-{kind}-assignedTo-id_desc-0-100-1.json'),
                    call(f'/my-{kind}-assignedTo-id_desc-0-100-2.json')])
                self.client.view.side_effect = [first, dict(first, pager=pager(2, 3, 2))]
                with self.assertRaisesRegex(ZenTaoError, '重复'):
                    read()

    def test_short_result_and_excessive_pages_are_never_silent_success(self):
        self.client.view.side_effect = [dict(tasks=[dict(id=1)], pager=pager(1, 2, 100))]
        with self.assertRaisesRegex(ZenTaoError, '记录数不足'):
            self.client.execution_tasks(2)
        self.client.view.reset_mock()
        self.client.view.side_effect = [dict(tasks=[dict(id=i)], pager=pager(i, 101)) for i in range(1, 102)]
        with self.assertRaisesRegex(ZenTaoError, '上限'):
            self.client.execution_tasks(2)
        self.assertEqual(self.client.view.call_count, 100)
