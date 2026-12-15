"""Local tests for branch-based drafts and sequential ZenTao receipts."""
from datetime import date
from pathlib import Path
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
        self.assertEqual([r['work'].count('bug #') for r in rows], [2, 2, 2])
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

    def test_manual_edit_recalculates_following_rows(self):
        draft = self.generate(6)
        rows = [dict(row, remaining='') for row in draft['rows']]
        rows[0].update(hours=1, remaining=26)
        self.store.save_draft(self.week, self.day, dict(version=draft['version'], rows=rows))
        saved = self.store.draft(self.week, self.day)
        self.assertEqual([r['remaining'] for r in saved['rows']], [26, 24, 21])

    def test_supplement_and_failed_write(self):
        self.generate(6)
        self.store.supplement(self.week, self.day, [self.task], [])
        draft = self.store.draft(self.week, self.day)
        self.assertEqual([r['remaining'] for r in draft['rows']], [30, 27, 24])
        client = Mock()
        self.store.connect = lambda root: client
        client.details.return_value = self.task.copy()
        client.worklog.return_value = []
        client.record.side_effect = ZenTaoError('unknown result')
        self.store.submit(self.data, self.week, self.day, dict(version=draft['version'], confirmed=True), recheck=False)
        self.assertEqual(client.record.call_count, 1)
        self.assertEqual([r['status'] for r in draft['rows']], ['sending', 'draft', 'draft'])


if __name__ == '__main__':
    unittest.main()
