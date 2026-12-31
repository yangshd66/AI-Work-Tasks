"""Synthetic read-only project quality snapshots. No remote service or account is required."""
from unittest import TestCase
from unittest.mock import Mock, call

from ai_work_tasks.integrations.zentao_quality import case_detail, project_bugs, project_quality
from ai_work_tasks.integrations.zentao_tasks import ZenTaoAccessError, ZenTaoError


def page(index, total, size=20):
    return dict(pageID=str(index), recTotal=str(total), recPerPage=str(size))


def task(ident, product=3):
    return dict(id=ident, product=product, project=10, name='集成测试', owner='qa', status='doing',
                begin='2026-01-01', end='2026-01-06', desc='not returned')


def run(ident, **extra):
    return dict(dict(id=ident, task=51, case=ident + 200, version=4, caseVersion='2', product=3,
                     title='同名用例', story=100 + ident % 25, lastRunResult='pass',
                     lastRunDate='2026-01-06 10:00:00', precondition='not returned'), **extra)


def bug(ident, **extra):
    return dict(dict(id=ident, project=10, product=3, title='同名用例', status='active', assignedTo='dev',
                     severity=2, story='0', task=0, case=0, testtask='0', steps='not returned'), **extra)


class QualityTests(TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.project_relation.return_value = dict(id='10', products=[dict(id=3), dict(id=4)])
        self.pages = {
            '/project-testtask-10.json': dict(projectID=10, tasks={'9': [task(51)]}),
            '/testtask-cases-51.json': dict(productID=3, taskID=51, runs=[run(7)]),
            '/project-bug-10.json': dict(productID=0, project=dict(id=10), bugs=[bug(15)]),
            '/testcase-view-207-2-testtask-51.json': dict(
                taskID='51', runID=7, version=2, case=dict(
                    id=207, product='3', version=2, currentVersion=2, precondition='<p>登录</p>',
                    title='用例', steps={'9': dict(desc='<b>提交</b>', expect='保存'),
                                         '17': dict(desc='刷新', expect='一致')},
                    lastRunResult='fail', files=['not returned'])),
        }

        def read(path):
            result = self.pages[path]
            if isinstance(result, Exception):
                raise result
            return result
        self.client.view.side_effect = read

    def quality(self):
        return project_quality(self.client, '3', '10')

    def detail(self):
        return case_detail(self.client, '3', '10', '51', '207', '2', '7')

    def test_project_snapshot_pages_every_run_and_unlinked_bug(self):
        self.pages['/project-testtask-10.json'].update(tasks=[[task(51)], [task(52)]], pager=page(1, 2))
        self.pages['/testtask-cases-52.json'] = dict(taskID=52, runs={}, pager=page(1, 0))
        self.pages['/testtask-cases-51.json'].update(runs=[run(i) for i in range(1, 21)], pager=page(1, 36))
        self.pages['/testtask-cases-51-all-0-id_desc-36-20-2.json'] = dict(
            taskID=51, runs={str(i): run(i) for i in range(21, 37)}, pager=page(2, 36))
        for i in range(1, 7):
            path = '/project-bug-10' + (f'-status,id_desc-0-all-0-102-20-{i}' if i > 1 else '')
            self.pages[path + '.json'] = dict(projectID=10, productID='0', pager=page(i, 102),
                                                bugs=[bug(n) for n in range(20 * i - 19, min(20 * i, 102) + 1)])
        value = self.quality()
        self.assertFalse(value['warnings'])
        self.assertEqual(len(value['test_tasks']), 2)
        self.assertEqual(len(value['runs']), 36)
        self.assertEqual(len({r['story_id'] for r in value['runs']}), 25)
        self.assertEqual(value['runs'][6], dict(id='7', test_task_id='51', case_id='207', version='2',
                                               story_id='107', title='同名用例', result='pass',
                                               last_run='2026-01-06 10:00:00'))
        self.assertEqual(len({b['id'] for b in value['bugs']}), 102)
        self.assertTrue(all(not b[key] for b in value['bugs']
                            for key in ('story_id', 'task_id', 'case_id', 'test_task_id')))
        self.assertNotIn('not returned', str(value))

    def test_shared_project_filters_by_product_before_loading_runs(self):
        self.pages['/project-testtask-10.json'].update(tasks={'a': [task(53, 4), task(51)]})
        self.pages['/testtask-cases-51.json'].update(runs=[run(7, product=4), run(8, deleted='1'), run(9)])
        self.pages['/project-bug-10.json'].update(
            bugs=[bug(1, product='4'), bug(2, deleted='1'), bug(3, story=50, case=209, task='4', testtask=51)])
        value = self.quality()
        self.assertEqual([t['id'] for t in value['test_tasks']], ['51'])
        self.assertEqual([r['id'] for r in value['runs']], ['9'])
        self.assertEqual(value['bugs'], [dict(id='3', story_id='50', task_id='4', case_id='209',
                                              test_task_id='51', owner='dev', status='active', severity='2',
                                              title='同名用例')])

    def test_bug_read_does_not_depend_on_test_permissions(self):
        self.pages['/project-testtask-10.json'] = ZenTaoAccessError('not returned')
        bugs = project_bugs(self.client, 3, 10)
        self.client.view.assert_called_once_with('/project-bug-10.json')
        value = self.quality()
        self.assertEqual(value['bugs'], bugs)
        self.assertEqual(value['runs'], [])
        self.assertEqual(len(value['warnings']), 1)
        self.assertNotIn('not returned', str(value))

    def test_partial_run_failure_preserves_other_test_tasks(self):
        self.pages['/project-testtask-10.json'].update(pager=page(1, 2, 1))
        self.pages['/project-testtask-10-id_desc-2-1-2.json'] = dict(tasks=[[task(52)]], pager=page(2, 2, 1))
        self.pages['/testtask-cases-51.json'].update(runs=[run(7, task=52)])
        self.pages['/testtask-cases-52.json'] = dict(taskID=52, runs=[run(8, task=52)])
        value = self.quality()
        self.assertEqual([r['id'] for r in value['runs']], ['8'])
        self.assertIn('#51', value['warnings'][0])

    def test_repeated_or_short_bug_page_never_appears_complete(self):
        self.pages['/project-bug-10.json'].update(pager=page(1, 2, 1))
        self.pages['/project-bug-10-status,id_desc-0-all-0-2-1-2.json'] = dict(bugs=[bug(15)], pager=page(2, 2, 1))
        value = self.quality()
        self.assertEqual(len(value['bugs']), 1)
        self.assertIn('Bug', value['warnings'][0])
        with self.assertRaises(ZenTaoError):
            project_bugs(self.client, '3', '10')

    def test_project_identity_and_ownership_required(self):
        for relation in [dict(id='10', products=[dict(id=4)]), dict(id='11', products=[dict(id=3)])]:
            self.client.project_relation.return_value = relation
            with self.assertRaises(ZenTaoError):
                self.quality()
        with self.assertRaises(ZenTaoError):
            case_detail(self.client, 3, 10, '51', '../../', '2', '7')
        self.client.view.assert_not_called()

    def test_versioned_steps_follow_run_and_dictionary_order(self):
        self.assertEqual(self.detail(), dict(
            id='207', title='用例', version='2', run_id='7', precondition='登录', result='pass',
            steps=[dict(desc='提交', expect='保存'), dict(desc='刷新', expect='一致')]))
        self.assertEqual(self.client.view.call_args_list, [call('/project-testtask-10.json'),
                         call('/testtask-cases-51.json'), call('/testcase-view-207-2-testtask-51.json')])

    def test_mismatched_run_never_fetches_case_and_stale_detail_is_rejected(self):
        for ids in [(52, 207, 2, 7), (51, 208, 2, 7), (51, 207, 4, 7), (51, 207, 2, 8)]:
            with self.assertRaises(ZenTaoError):
                case_detail(self.client, '3', '10', *ids)
        self.assertFalse(any('testcase-view' in c.args[0] for c in self.client.view.call_args_list))
        path = '/testcase-view-207-2-testtask-51.json'
        detail = self.pages[path]
        for change in [dict(taskID=52), dict(runID=8), dict(version=3), dict(case=dict(id=207, product=4))]:
            self.pages[path] = dict(detail, **change)
            with self.assertRaises(ZenTaoError):
                self.detail()
