"""Manager follow-up rules on synthetic snapshots only."""
from copy import deepcopy
from unittest import TestCase

from ai_work_tasks.domain.delivery_board import requirement
from ai_work_tasks.domain.requirements import ACCEPT_HANDOFF


def task(key, kind, owner, status='doing', **extra):
    return dict(id=key, kind=kind, owner=owner, status=status, **extra)


class DeliveryAttentionTests(TestCase):
    def setUp(self):
        self.req = dict(id='r', stage='dev', owner='pm', remote_product_id='1')
        self.tasks = [task('f', 'frontend', 'front'), task('b', 'backend', 'back'),
                      task('t', 'test', 'tester', 'pending', depends_on=['f', 'b'])]
        self.item = dict(requirement=self.req, tasks=self.tasks, bugs=[], cases=[])

    def report(self):
        original = deepcopy(self.item)
        row = requirement(self.item, '2026-01-10')
        self.assertEqual(self.item, original)
        for signal in row['attention']['signals']:
            self.assertTrue(signal['action'])
            self.assertRegex(signal['detail'], r'\d')
        return row

    def signals(self):
        return [(s['kind'], s['role'], s['owners']) for s in self.report()['attention']['signals']]

    def test_current_owners_and_deadlines_are_separate(self):
        self.tasks.extend([task('more', 'frontend', 'front'), task('old', 'backend', 'old', 'done', end='2026-01-05')])
        self.tasks[1]['end'] = '2026-01-08'
        self.tasks[2]['end'] = '2026-01-10'
        self.assertEqual(self.report()['attention']['owners'], ['front', 'back'])
        self.assertEqual(self.signals(), [('overdue', 'dev', ['back'])])
        self.tasks[1]['status'] = 'done'
        self.req['due'] = '2026-01-09'
        self.assertEqual(self.signals(), [('overdue', 'dev', ['front'])])
        self.req['due'] = '2026-01-12'
        self.assertEqual(self.signals(), [('soon', 'qa', ['tester']), ('soon', 'dev', ['front'])])
        self.req.update(stage='acceptance', due='2026-01-13')
        self.assertEqual(self.signals(), [('soon', 'qa', ['tester']), ('acceptance', 'product', ['pm'])])

    def test_only_dependencies_actually_holding_current_work_count(self):
        self.assertEqual(self.signals(), [])  # QA normally waits on development.
        self.tasks.append(task('design', 'ui', 'designer'))
        self.tasks[0]['depends_on'] = self.tasks[1]['depends_on'] = ['design']
        self.req['rejected'] = True
        self.assertEqual(self.signals(), [('returned', 'dev', ['front', 'back']),
                                          ('dependency', 'ui', ['designer'])])
        self.assertIn('1 项前置', self.report()['attention']['signals'][1]['detail'])
        self.tasks[-1]['status'] = 'done'
        self.req['rejected'] = False
        self.assertEqual(self.signals(), [])

    def test_receipts_only_name_outstanding_recipients(self):
        sent = {'from': 'ui', 'to': 'dev', 'role': 'ui', 'time': '1', 'actor': 'sender'}
        accepted = {'from': 'dev', 'to': 'dev', 'role': 'dev', 'time': '2', 'actor': 'front', 'note': ACCEPT_HANDOFF}
        self.req.update(team_id='r', team_revision='v', logs=[sent])
        self.assertEqual(self.signals(), [('pending', 'dev', ['front', 'back'])])
        self.req['logs'].insert(0, accepted)
        self.assertEqual(self.signals(), [('pending', 'dev', ['back'])])
        self.tasks[1]['owner'] = ' '
        self.assertEqual(self.signals(), [('unassigned', 'dev', [])])
        self.tasks[0]['owner'] = ''
        self.assertEqual(self.report()['attention']['owners'], [])
        self.assertEqual(self.signals(), [('unassigned', 'dev', [])])
        self.req.update(stage='handoff', owner='')
        self.assertEqual(self.signals(), [('unassigned', 'product', [])])

    def test_current_round_only_and_quality_follows_specific_links(self):
        self.req.update(stage='qa', test_round=2, rejected=True, due='2026-01-07')
        self.tasks.append(task('other', 'test', 'second'))
        self.item['cases'] = [dict(id='c', status='fail', task_id='t', round=2, actual='private-data'),
                              dict(id='old', status='fail', round=1, task_id='other'),
                              dict(id='latest', status='pass', task_id='other', results=[dict(status='fail', round=1)])]
        self.item['bugs'] = [dict(status='active', task_id='b', steps='private-data'),
                             dict(status='active', task_id='t'), dict(status='active'),
                             dict(status='resolved', task_id='b', case_id='latest'), dict(status='closed')]
        self.tasks[1].update(note='private-data', deliverables=[dict(url='https://private-data.test')])
        row = self.report()
        self.assertNotIn('private-data', str(row))
        self.assertEqual(row['cases'], dict(total=2, passed=1, failed=1))
        self.assertEqual(self.signals(), [('overdue', 'qa', ['tester', 'second']), ('quality', 'dev', ['back']),
                                          ('quality', 'qa', ['second']), ('quality', 'qa', ['tester']),
                                          ('returned', 'qa', ['tester', 'second']),
                                          ('dependency', 'dev', ['front', 'back'])])
        detail = row['attention']['signals'][1]['detail']
        self.assertIn('3 个缺陷待修复', detail)
        self.assertIn('2 项未明确负责人', detail)
        self.req['stage'] = 'done'
        self.assertEqual(self.signals(), [])

    def test_no_guessing_from_other_tasks_or_legacy_missing_fields(self):
        self.item['bugs'] = [dict(status='active', task_id='t'), dict(status='resolved', task_id='f')]
        self.item['cases'] = [dict(status='fail', actor='author')]
        self.assertEqual(self.signals(), [('quality', 'dev', []), ('quality', 'qa', []), ('quality', 'qa', [])])
        self.assertEqual(self.report()['test_round'], 1)
