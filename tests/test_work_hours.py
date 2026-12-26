"""Local tests for branch-based drafts and sequential ZenTao receipts."""
from datetime import date
from pathlib import Path, PurePosixPath
import tempfile
import unittest
from unittest.mock import Mock, patch

from ai_work_tasks import work_task_plan as plan
from ai_work_tasks.work_tasks import TaskStore, ZenTaoError


class WorkHoursTests(unittest.TestCase):
    day = date(2026, 12, 15)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        from bind_fixture import bind_open
        bind_open(self, self.root)
        self.task = dict(id='12345', name='页面问题修复', active=True, remaining=32, status='doing',
                         mapping=dict(repo='web', version='v1/dev'))
        self.store = TaskStore(self.root)
        self.data = {}
        self.week = self.store.week(self.data, self.day)
        self.week['tasks'][self.task['id']] = self.task

    def generate(self, count):
        commits = [dict(commit=f'{i:012x}', subject=f'fix bug #{10000+i} 修复第{i}项',
                        files=['page.vue'], changes={'page.vue': 95}) for i in range(count)]
        with patch.object(plan, 'repo_catalog', return_value=self.root), \
                patch.object(plan, 'identity', return_value=('a', 'b')), \
                patch.object(plan, 'refs_for', return_value={'ref1': 'v1/dev', 'ref2': 'v1/other'}), \
                patch.object(plan, 'read_repo', return_value=dict(commits=commits, working_tree=[])) as read:
            rows, note = plan.proposals(self.root, self.day, [self.task], [dict(task_id='789', hours=1)], [])
        self.assertEqual(read.call_args.args[5], ['ref1'])
        self.assertFalse(note)
        self.store.save_draft(self.week, self.day, dict(version='', rows=rows), append=True)
        return self.store.draft(self.week, self.day)

    def test_branch_bugs_and_confirmed_write(self):
        draft = self.generate(6)
        rows = draft['rows']
        self.assertEqual([r['hours'] for r in rows], [2, 2, 3])
        self.assertEqual([r['remaining'] for r in rows], [30, 28, 25])
        self.assertEqual([r['task_id'] for r in rows], ['12345'] * 3)
        self.assertEqual([r['work'].count('处理BUG: ') for r in rows], [2, 2, 2])
        client = Mock()
        self.store.connect = lambda root: client
        logs = []
        client.details.side_effect = lambda key: dict(self.task, remaining=logs[-1]['left'] if logs else 32)
        client.worklog.side_effect = lambda key: logs

        def record(form, key, day, row):
            logs.append(dict(id=str(len(logs)), date=day, consumed=row['hours'], left=row['remaining'], work=row['work']))

        client.record.side_effect = record
        warnings = self.store.submit(self.data, self.week, self.day,
                                     dict(version=draft['version'], confirmed=True), recheck=False)
        self.assertEqual(warnings, [])
        self.assertEqual([r['status'] for r in rows], ['written'] * 3)
        self.assertEqual([log['left'] for log in logs], [30, 28, 25])

    def test_small_batch_and_shared_branch(self):
        self.assertEqual(len(self.generate(2)['rows']), 1)
        other = dict(self.task, id='99999')
        commit = dict(subject='fix bug #99999 修复页面', files=['x'])
        self.assertEqual(plan.assign_commit(commit, [self.task, other], {}), {})
        commit['subject'] += ' task #12345'
        self.assertEqual(list(plan.assign_commit(commit, [self.task, other], {})), ['12345'])

    def test_sibling_tasks_sharing_one_route_are_told_apart_by_business_words(self):
        """三个任务的页面路由相同（都挂在配置管理下）时，按任务名里的业务词和文件目录归属。"""
        base = 'src/pages/configuration-management/'
        tasks = [
            dict(id='10005', name='【DemoShop】【前端】配置任务相关页面布局优化及业务代码调整',
                 routes=['/configuration-management/tasks']),
            dict(id='10004', name='【DemoShop】【前端】配置库相关页面布局优化及业务代码调整',
                 routes=['/configuration-management/tasks']),
            dict(id='10003', name='【DemoShop】【前端】文件仓库相关页面布局优化及业务代码调整',
                 routes=['/configuration-management/tasks']),
        ]
        # The same route resolves to the same component for every task, so routes cannot separate them.
        scopes = {t['id']: {(base + 'tasks/List.vue', base + 'tasks')} for t in tasks}
        self.assertEqual([plan.task_terms(t, tasks) for t in tasks], [['配置任务'], ['配置库'], ['文件仓库']])
        # Business directories map onto the tasks: tasks/ -> 配置任务, file-repository/ -> 文件仓库.
        self.assertEqual(plan.best_by_terms(base + 'tasks/Detail.vue', [t['id'] for t in tasks], tasks), ['10005'])
        self.assertEqual(plan.best_by_terms(base + 'file-repository/index.vue', [t['id'] for t in tasks], tasks), ['10003'])
        self.assertEqual(plan.best_by_terms(base + 'configuration/index.vue', [t['id'] for t in tasks], tasks), ['10004'])
        # Shared folders (styles, components, locales) carry no preference of their own.
        self.assertEqual(plan.best_by_terms(base + 'styles/page.scss', [t['id'] for t in tasks], tasks), [])
        # A commit touching several business folders is split across the matching tasks. A shared
        # file (styles/) whose commit wording names no task stays unassigned rather than being guessed.
        split = plan.assign_commit(dict(commit='a', subject='task 统一配置管理列表和详情布局',
                                        files=[base + 'configuration/index.vue', base + 'file-repository/index.vue',
                                               base + 'tasks/List.vue', base + 'styles/page.scss']), tasks, scopes)
        self.assertEqual({k: sorted(PurePosixPath(f).parts[-2] for f in v['files']) for k, v in split.items()},
                         {'10004': ['configuration'], '10003': ['file-repository'], '10005': ['tasks']})
        # Shared files follow a commit whose wording names one task's business object.
        shared = plan.assign_commit(dict(commit='b', subject='task 统一配置管理筛选重置按钮和任务详情工具栏',
                                         files=[base + 'components/ListToolbar.vue', base + 'tasks/Detail.vue']), tasks, scopes)
        self.assertEqual(list(shared), ['10005'])

    def test_manual_edit_recalculates_following_rows(self):
        draft = self.generate(6)
        rows = [dict(row, remaining='') for row in draft['rows']]
        rows[0].update(hours=1, remaining=26)
        self.store.save_draft(self.week, self.day, dict(version=draft['version'], rows=rows))
        saved = self.store.draft(self.week, self.day)
        self.assertEqual([r['remaining'] for r in saved['rows']], [26, 24, 21])

    def test_supplement_and_failed_write(self):
        self.generate(6)
        # The draft lands on the 8h reference; supplementing may continue up to the 10h ceiling ...
        draft = self.store.draft(self.week, self.day)
        self.assertEqual(sum(r['hours'] for r in draft['rows']), 7)
        self.store.supplement(self.week, self.day, [self.task], [])
        draft = self.store.draft(self.week, self.day)
        self.assertEqual(sum(r['hours'] for r in draft['rows']), 10)
        self.assertEqual([r['remaining'] for r in draft['rows']], [29, 26, 22])
        # ... but not beyond it: a second supplement adds nothing.
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], []), 0)
        draft = self.store.draft(self.week, self.day)
        self.assertEqual(sum(r['hours'] for r in draft['rows']), 10)
        self.assertEqual([r['remaining'] for r in draft['rows']], [29, 26, 22])
        client = Mock()
        self.store.connect = lambda root: client
        client.details.return_value = self.task.copy()
        client.worklog.return_value = []
        client.record.side_effect = ZenTaoError('unknown result')
        self.store.submit(self.data, self.week, self.day, dict(version=draft['version'], confirmed=True), recheck=False)
        self.assertEqual(client.record.call_count, 1)
        self.assertEqual([r['status'] for r in draft['rows']], ['sending', 'draft', 'draft'])

    # ---- the user chooses how many hours to add; 12h is an explicit opt-in ----
    def test_supplement_adds_only_the_requested_hours(self):
        draft = self.store.save_draft(self.week, self.day, dict(version='', rows=[
            dict(task_id='12345', hours=4, work='已完成的部分', mode='log')]))
        self.assertEqual(self.store.supplement_room(self.day, [self.task], self.week),
                         {'total': 4.0, 'ceiling': 10, 'extended': 12, 'capacity': 28})
        # Exactly the requested amount is added, not up to the 8h or 10h mark.
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], [], hours=2), 2)
        self.assertEqual(sum(r['hours'] for r in self.store.draft(self.week, self.day)['rows']), 6)
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], [], hours=3), 3)
        self.assertEqual(sum(r['hours'] for r in self.store.draft(self.week, self.day)['rows']), 9)
        # At the 10h ceiling the default supplement is exhausted, but the extended ceiling still works.
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], [], hours=1), 1)
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], [], hours=2), 0)
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], [], hours=2,
                                               ceiling=plan.DAILY_EXTENDED), 2)
        self.assertEqual(sum(r['hours'] for r in self.store.draft(self.week, self.day)['rows']), 12)
        self.assertEqual(self.store.supplement(self.week, self.day, [self.task], [], hours=1,
                                               ceiling=plan.DAILY_EXTENDED), 0)

    def test_supplement_manually_refuses_hours_beyond_the_ceiling(self):
        # supplement_manually() re-reads the store, so the task and the draft must be on disk first.
        self.store.save_draft(self.week, self.day, dict(version='', rows=[
            dict(task_id='12345', hours=4, work='已完成的部分', mode='log')]))
        self.store.write(self.data)
        version = self.store.draft(self.week, self.day)['version']
        # Without opting in, 7h would pass the 10h ceiling and are refused; nothing is written.
        with self.assertRaisesRegex(ValueError, '当天最多还能补充 6 小时（上限 10 小时）'):
            self.store.supplement_manually(self.day, dict(version=version, hours=7))
        self.assertEqual(sum(r['hours'] for r in self.store.draft(self.week, self.day)['rows']), 4)
        # Hours are whole numbers within 1..12.
        for bad in (0, 1.5, 13, 'abc'):
            with self.assertRaises(ValueError):
                self.store.supplement_manually(self.day, dict(version=version, hours=bad))
        self.assertEqual(self.store.draft(self.week, self.day)['version'], version)
        # The request is honoured, the draft version moves and the state reports the extended ceiling.
        result = self.store.supplement_manually(self.day, dict(version=version, hours=7, extend=True))
        self.assertEqual((result['supplemented'], result['ceiling']), (7, 12))
        self.assertEqual(result['supplement']['total'], 11.0)
        saved = self.store.draft(self.store.week(self.store.read(), self.day), self.day)
        self.assertEqual(sum(r['hours'] for r in saved['rows']), 11)
        # A request beyond even the extended ceiling is refused.
        with self.assertRaisesRegex(ValueError, '当天最多还能补充 1 小时（上限 12 小时）'):
            self.store.supplement_manually(self.day, dict(version=saved['version'], hours=2, extend=True))

    def test_supplement_room_ignores_locked_and_unstarted_tasks(self):
        other = dict(self.task, id='777', name='另一任务', remaining=20)
        later = dict(self.task, id='888', name='更晚开始', remaining=20, start='2026-12-20')
        self.week['tasks'].update({'777': other, '888': later})
        later_week = self.store.week(self.data, date(2026, 12, 16))
        later_week['tasks']['777'] = dict(other)
        later_week['logs']['1'] = {'id': '1', 'task_id': '777', 'date': '2026-12-16', 'hours': 2,
                                   'remaining': 18, 'work': '今天的工时'}
        room = self.store.supplement_room(self.day, [self.task, other, later], self.week, self.data)
        # #777 is locked (written on a later day) and #888 has not started: only #12345's 32h remain.
        self.assertEqual(room, {'total': 0.0, 'ceiling': 10, 'extended': 12, 'capacity': 32})

    # ---- bug-fix commits are described as 处理BUG: <what was wrong>, the number stays in ZenTao ----
    def test_bug_fix_commits_are_worded_as_handling_the_bug(self):
        cases = {
            'fix bug #100001 订单列表按日期筛选并分页时状态异常，兼容旧版 API 接口':
                '处理BUG: 订单列表按日期筛选并分页时状态异常，兼容旧版 API 接口',
            'BUG: 100001 登录页空白': '处理BUG: 登录页空白',
            '修复 bug#123 首页加载缓慢；优化详情页布局': '处理BUG: 首页加载缓慢；优化详情页布局',
            # Not a bug-number lead: left alone.
            'fix 登录页空白问题': '登录页空白问题',
            'fix 问题反馈：按钮错位': '问题反馈：按钮错位',
            'task(工时) 补充工时改为自选小时数': '补充工时改为自选小时数',
        }
        for subject, expected in cases.items():
            with self.subTest(subject=subject):
                self.assertEqual(plan.work_content([subject]), expected)
        # A bare number carries no description, so the original wording is kept rather than inventing prose.
        self.assertEqual(plan.work_content(['fix bug #9527']), 'bug #9527')
        # The grouping of follow-up commits is unaffected: both still mention the same bug number.
        commits = [dict(subject='fix bug #100001 首页白屏', time='2026-12-25T09:00:00'),
                   dict(subject='fix bug #100001 兼容旧浏览器', time='2026-12-25T10:00:00')]
        self.assertEqual(len(plan.change_groups(commits)), 1)

    # ---- hours already written on a later day lock the earlier day for that task ----
    def test_task_written_today_cannot_be_supplemented_for_yesterday(self):
        yesterday, today = self.day, date(2026, 12, 16)
        draft = self.generate(3)
        self.assertTrue(draft['rows'])
        other = dict(self.task, id='777', name='另一任务', remaining=20)
        self.week['tasks']['777'] = other
        # ZenTao already holds today's entry for #12345 (stored under today's week).
        later_week = self.store.week(self.data, today)
        later_week['tasks'][self.task['id']] = dict(self.task)
        later_week['logs']['1'] = {'id': '1', 'task_id': '12345', 'date': today.isoformat(), 'hours': 2,
                                   'remaining': 30, 'work': '今天的工时'}
        history = self.store.history(self.data).values()
        # Supplementing yesterday proposes only the other task; #12345 is locked.
        proposals = plan.supplemental_proposals(yesterday, [self.task, other], [], draft['rows'], history=history)
        self.assertEqual([p['task_id'] for p in proposals], ['777'])
        # A draft for the locked task on yesterday is refused at the gate as well.
        with self.assertRaisesRegex(ValueError, '更晚的日期已写入工时'):
            self.store.save_draft(self.week, yesterday, dict(version=draft['version'], rows=[
                dict(task_id='12345', hours=1, work='补昨天的', mode='log')], note=''), append=True, history=history)
        # The same row is fine for the other task, and fine on today for #12345.
        self.store.save_draft(self.week, yesterday, dict(version=draft['version'], rows=[
            dict(task_id='777', hours=1, work='另一任务', mode='log')], note=''), append=True, history=history)
        self.store.save_draft(later_week, today, dict(version='', rows=[
            dict(task_id='12345', hours=1, work='今天的', mode='log')], note=''), history=history)
        # The task page learns the latest written day so it can hide "记一笔" on earlier days.
        self.assertEqual(self.store.task_week(today, {'task_id': '12345'}, self.data)['latest_written'],
                         today.isoformat())

    # ---- task page (本周工时): per-task week view, per-task save and submit ----
    def test_task_week_and_task_save_keep_other_tasks(self):
        other = dict(self.task, id='777', name='另一任务')
        self.week['tasks']['777'] = other
        # A draft row for another task already exists on the same day; it must survive.
        self.store.save_draft(self.week, self.day, dict(version='', rows=[
            dict(task_id='777', hours=2, work='其他任务的工作', mode='log')]))
        before = self.store.draft(self.week, self.day)
        result = self.store.task_week(self.day, dict(task_id='12345'), self.data)
        self.assertEqual(result['days'], [])            # nothing yet for this task
        self.store.task_save(self.week, self.day, dict(task_id='12345', day=self.day.isoformat(),
                                                       version=before['version'],
                                                       rows=[dict(task_id='12345', hours=3, work='联调', mode='log')]))
        after = self.store.draft(self.week, self.day)
        self.assertEqual(sorted(r['task_id'] for r in after['rows']), ['12345', '777'])
        self.assertEqual(after['rows'][0]['work'], '其他任务的工作')
        # Re-save with the real id replaces only this task's row; the other task's row keeps its id.
        mine = next(r for r in after['rows'] if r['task_id'] == '12345')
        self.store.task_save(self.week, self.day, dict(task_id='12345', day=self.day.isoformat(),
                                                       version=after['version'],
                                                       rows=[dict(id=mine['id'], task_id='12345', hours=4, work='联调+自测', mode='log')]))
        final = self.store.draft(self.week, self.day)
        self.assertEqual([(r['task_id'], r['hours']) for r in final['rows']], [('777', 2), ('12345', 4)])
        view = self.store.task_week(self.day, dict(task_id='12345'), self.data)
        self.assertEqual([d['day'] for d in view['days']], [self.day.isoformat()])
        self.assertEqual(view['days'][0]['rows'][0]['work'], '联调+自测')
        # Stale version is rejected.
        with self.assertRaises(FileExistsError):
            self.store.task_save(self.week, self.day, dict(task_id='12345', day=self.day.isoformat(),
                                                           version='stale', rows=[]))
        # A row claiming another task is rejected.
        with self.assertRaises(ValueError):
            self.store.task_save(self.week, self.day, dict(task_id='12345', day=self.day.isoformat(),
                                                           version=final['version'],
                                                           rows=[dict(task_id='777', hours=1, work='x', mode='log')]))

    def test_task_submit_writes_only_this_task(self):
        other = dict(self.task, id='777', name='另一任务')
        self.week['tasks']['777'] = other
        self.store.save_draft(self.week, self.day, dict(version='', rows=[
            dict(task_id='777', hours=1, work='别人的', mode='log'),
            dict(task_id='12345', hours=2, work='我的', mode='log')]))
        draft = self.store.draft(self.week, self.day)
        client = Mock()
        self.store.connect = lambda root: client
        logs = []
        client.details.side_effect = lambda key: dict(self.week['tasks'][key], remaining=self.week['tasks'][key]['remaining'])
        client.worklog.side_effect = lambda key: [log for log in logs if log['task_id'] == key]
        client.record.side_effect = lambda form, key, day, row: logs.append(
            dict(id=str(len(logs)), task_id=key, date=day, consumed=row['hours'], left=row['remaining'], work=row['work']))
        with self.assertRaises(ValueError):
            self.store.task_submit(self.data, self.week, self.day, dict(task_id='12345'))
        warnings = self.store.task_submit(self.data, self.week, self.day, dict(task_id='12345', confirmed=True))
        self.assertEqual(warnings, [])
        rows = self.store.draft(self.week, self.day)['rows']
        self.assertEqual([(r['task_id'], r['status']) for r in rows], [('777', 'draft'), ('12345', 'written')])
        self.assertEqual(client.record.call_count, 1)


if __name__ == '__main__':
    unittest.main()
