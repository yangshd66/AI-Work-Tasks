"""Exercise the shared task-hour flow with an isolated store and a simulated ZenTao receipt."""
import tempfile
import unittest
from datetime import date, datetime
from unittest.mock import Mock, patch

from ai_work_tasks.tasks import work_tasks
from ai_work_tasks.workbench.workspace import daily_hours, usage_summary


class HoursTests(unittest.TestCase):
    day = date(2026, 12, 30)
    day_id = day.isoformat()
    url = 'https://gitlab.example.org/ui/demo/-/merge_requests/123'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.client = Mock()
        self.store = work_tasks.TaskStore(folder.name, connect=lambda root: self.client)
        self.remote = dict(id='42', name='展示工时', status='doing', active=True,
                           consumed=2, remaining=4, deadline='2027-01-01', local_path=folder.name)
        self.client.details.side_effect = lambda key: dict(self.remote)
        self.client.worklog.return_value = []
        self.store.delivery_for = Mock(return_value=dict(url=self.url, id='123'))
        data = {}
        self.store.week(data, self.day)['tasks'].update({'42': self.remote, '7': dict(self.remote, id='7')})
        self.store.write(data)
        self.body = dict(task_id='42', date=self.day_id, hours=0, ai=80, confirmed=True,
                         expected_consumed=2, finished_at=self.day_id + 'T09:43', review_url=self.url)
        for key, value in [('now', lambda: datetime(2026, 12, 30, 10, 45)),
                           ('configuration', lambda root: {'gitlab_url': 'https://gitlab.example.org'}),
                           ('code_task', lambda local, task: dict(task))]:
            override = patch.object(work_tasks, key, value)
            override.start()
            self.addCleanup(override.stop)

    def test_explicit_weekday_completion_preserves_actual_time_zero_and_receipt(self):
        def write(form, row):
            self.remote.update(status='done', finished_at=row['finished_at'], review_url=row['review_url'],
                               review_id=row['review_id'], ai='80', remaining=0)
        self.client.finish.side_effect = write
        preview = self.store.finish_preview(self.day, self.body)
        self.assertEqual(preview['finished_at'], self.day_id + ' 10:45')
        result = self.store.finish(self.day, self.body)
        self.assertEqual(result['hours'], 0)
        self.assertEqual(self.remote['finished_at'], self.day_id + ' 09:43')
        self.assertEqual(result['draft']['rows'][0]['status'], 'written')
        with self.assertRaisesRegex(ValueError, '已完成'):
            self.store.finish(self.day, self.body)
        self.client.finish.assert_called_once()

    def test_no_write_without_confirmation_or_if_snapshot_stale(self):
        for override in [dict(confirmed=False), dict(finished_at='2026-12-29T09:45'),
                         dict(finished_at=self.day_id + 'T11:00'), dict(hours=1.2), dict(expected_consumed=3)]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.store.finish(self.day, dict(self.body, **override))
        self.client.finish.assert_not_called()

    def test_weekly_drafts_use_hours_across_views_and_preserve_other_tasks(self):
        data = self.store.read()
        week = self.store.week(data, self.day)
        self.store.save_draft(week, self.day, dict(version='', note='核对', rows=[dict(task_id='7', hours=3, work='原有记录')]))
        info = self.store.task_week(self.day, self.body, data)
        version = info['versions'][self.day_id]
        change = dict(task_id='42', day=self.day_id, version=version,
                      rows=[dict(task_id='42', hours=2, remaining=1, work='新记录')])
        self.store.task_save(week, self.day, change, data)
        current = self.store.draft(week, self.day)
        self.assertEqual(current['note'], '核对')
        self.assertEqual(current['rows'][1]['remaining'], 1)
        self.assertEqual(usage_summary(data, self.day_id)['today'], 5)
        self.assertEqual(self.store.state(self.day_id, data)['weeks'][0]['draft_hours'], 5)
        with self.assertRaisesRegex(ValueError, '草稿已变化'):
            self.store.task_submit(data, week, self.day, dict(self.body, versions={self.day_id:version}))
        self.client.record.assert_not_called()
        self.store.write(data)
        with self.assertRaisesRegex(ValueError, '工时草稿'):
            self.store.finish(self.day, self.body)
        self.store.task_save(week, self.day, dict(change, version=current['version'], rows=[]), data)
        self.assertEqual(usage_summary(data, self.day_id)['week'], 3)

    def test_dashboard_counts_each_receipt_once_and_uses_the_actual_date(self):
        data = self.store.read()
        week = self.store.week(data, self.day)
        row = dict(task_id='42', status='written', hours=2, mode='finish',
                   finished_at='2026-12-29 12:31', log_id='finish:42', work='完成')
        week['days'][self.day_id] = dict(rows=[row])
        self.assertEqual(daily_hours(data), {'2026-12-29': 2})
        week['logs']['l1'] = dict(task_id='42', date='2026-12-29', hours=2, work='完成')
        self.assertEqual(daily_hours(data), {'2026-12-29': 2})
        self.assertEqual(usage_summary(data, self.day_id)['today'], 0)
