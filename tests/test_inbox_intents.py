"""Read-only inbox decisions over projected, synthetic employee records."""
from copy import deepcopy
from unittest import TestCase

from ai_work_tasks.domain import requirement_handoff, work_inbox


class InboxIntentTests(TestCase):
    def setUp(self):
        self.req = dict(id='r', stage='dev', title='筛选', team_id='group', owner='me')
        self.data = dict(today='2026-02-27', requirements=[self.req], tasks=[], cases=[], bugs=[],
                         sync=dict(enabled=True, online=True))
        self.personal = {}

    def task(self, ident, kind='frontend', owner='me', status='doing', **fields):
        self.data['tasks'].append(dict(id=ident, req_id='r', title=ident, kind=kind,
                                       owner=owner, status=status, **fields))

    def rows(self, role='dev'):
        snapshot = requirement_handoff.project_response(deepcopy(self.data), role, 'me')
        before = deepcopy((snapshot, self.personal))
        rows = work_inbox.build(snapshot, role, 'me', 'scope', self.personal, {})
        self.assertEqual(before, (snapshot, self.personal))
        self.assertEqual(len(rows), len({r['id'] for r in rows}))
        for row in rows:
            if row['kind'] in ('message', 'resume'):
                self.assertEqual(row['intent'], 'normal')
                self.assertNotIn('linked_tasks', row)
            elif row['target'] == 'requirement' and row['intent'] != 'deadline':
                self.assertIsInstance(row['linked_tasks'], list)
        return rows

    def step(self, role):
        [item] = [r for r in self.rows(role) if r['kind'] not in ('resume', 'message')
                  and r['target'] == 'requirement' and r['intent'] != 'deadline']
        return item['reason'], item['intent']

    def test_product_and_design_steps_share_dates_but_keep_distinct_intents(self):
        self.task('design', 'ui', end='2026-03-01')
        self.task('other', 'ui', owner='peer', end='2026-02-20')
        self.req.update(stage='handoff', due='2026-03-04')
        self.assertEqual(self.step('product'), ('待补充', 'normal'))
        [date] = self.rows('ui')
        self.assertEqual((date['intent'], date['due']), ('deadline', '2026-03-01'))
        self.req.update(stage='ui', rejected=True)
        self.assertEqual(self.step('ui'), ('待设计', 'returned'))
        self.data['tasks'][0]['depends_on'] = ['other']
        self.assertEqual(self.step('ui'), ('前置阻塞', 'blocked'))
        self.data['tasks'][0].update(owner='peer')
        self.assertEqual(self.rows('ui'), [])

    def test_only_authorized_unfinished_development_links_suppress_personal_todos(self):
        self.req.update(team_revision=1, updated_at='2026-02-26',
                        logs=[{'role': 'ui', 'actor': 'design', 'from': 'ui', 'to': 'dev', 'time': 't1'}])
        self.task('web', remote_id='12')
        self.task('api', 'backend', remote_id=13)
        self.task('bad', remote_id='-2')
        self.task('done', status='done', remote_id='14', end='2026-02-24')
        self.task('design', 'ui', remote_id='15')
        self.personal['tasks'] = {f'zt-{n}': dict(name='筛选', deadline='', pending=n == 13, updated='')
                                  for n in range(12, 17)}
        self.personal['tasks']['zt-12']['drafts'] = {
            '2026-02-24': dict(sending=True, finish=False), '2026-02-25': dict(sending=False, finish=False)}
        rows = self.rows()
        req = [r for r in rows if r['target'] == 'requirement' and r['kind'] in ('todo', 'confirm')]
        self.assertCountEqual([r['intent'] for r in req], ['receipt', 'normal'])
        for row in req:
            self.assertEqual(row['linked_tasks'], ['zt-12', 'zt-13'])
            self.assertEqual(row['due'], '')
        self.assertCountEqual([(r['key'], r['intent']) for r in rows if r['target'] == 'task'],
                              [('zt-13', 'assign'), ('zt-14', 'normal'), ('zt-15', 'normal'), ('zt-16', 'normal')])
        self.assertCountEqual([(r['time'], r['intent']) for r in rows if r['target'] == 'hours'],
                              [('2026-02-24', 'verify'), ('2026-02-25', 'normal')])

    def test_conflicting_links_preserve_the_independent_task(self):
        self.task('web', remote_id='18')
        self.data['requirements'].append(dict(self.req, id='s'))
        self.data['tasks'].append(dict(self.data['tasks'][0], req_id='s'))
        self.personal['tasks'] = {'zt-18': dict(name='筛选', deadline='2026-03-15', pending=False, updated='')}
        rows = self.rows()
        self.assertCountEqual([r['key'] for r in rows], ['r', 's', 'zt-18'])
        self.assertFalse(any(r['due'] for r in rows if r['target'] == 'requirement'))

    def test_unavailable_split_cannot_supply_a_link_deadline_or_next_step(self):
        self.task('web', remote_id='18')
        self.task('private', 'backend', owner='peer', remote_id='19', end='2026-02-25')
        snapshot = requirement_handoff.project_response(self.data, 'dev', 'me')
        snapshot['tasks'][1]['can_work'] = False
        [row] = work_inbox.build(snapshot, 'dev', 'me', 'scope', {}, {})
        self.assertEqual((row['linked_tasks'], row['due']), (['zt-18'], ''))
        self.assertNotIn('private', str(row))
        self.req['handoff']['can_work'] = False
        self.assertEqual(work_inbox.build(snapshot, 'dev', 'me', 'scope', {}, {}), [])

    def test_only_a_confirmed_unique_task_contributes_its_future_deadline(self):
        self.task('web', remote_id='18')
        self.task('api', 'backend', remote_id='19')
        self.personal['tasks'] = {
            'zt-18': dict(name='筛选', deadline='2026-03-15', pending=False, updated=''),
            'zt-19': dict(name='筛选', deadline='2026-03-02', pending=True, updated='')}
        for req_date, end, expected in [('', '', '2026-03-15'), ('2026-03-20', '2026-03-10', '2026-03-10'),
                                        ('2026-03-08', '2026-03-10', '2026-03-08')]:
            self.req['due'] = req_date
            self.data['tasks'][0]['end'] = end
            [item] = [r for r in self.rows() if r['target'] == 'requirement']
            self.assertEqual(item['due'], expected)

    def test_creation_requires_product_and_offline_team_has_no_available_action(self):
        self.task('web', publish_id='pending')
        self.req.update(team_revision=1,
                        logs=[{'role': 'product', 'actor': 'pm', 'from': 'handoff', 'to': 'dev', 'time': 't1'}])
        self.assertEqual(self.step('product'), ('创建待核对', 'verify'))
        self.assertEqual(self.step('dev'), ('等待协作', 'blocked'))
        self.data['sync']['online'] = False
        self.req['due'] = '2026-02-26'
        for role in ('product', 'dev'):
            rows = self.rows(role)
            self.assertTrue(any(r['target'] == 'sync' for r in rows))
            self.assertFalse(any(r['assistant'] or r['intent'] not in ('normal', 'deadline') for r in rows))

    def test_assignment_is_only_for_the_sender(self):
        self.req.update(team_revision=1, stage='ui',
                        logs=[{'role': 'product', 'actor': 'me', 'from': 'handoff', 'to': 'ui', 'time': 't1'}])
        self.assertEqual(self.step('product'), ('接收人待指定', 'assign'))
        self.req['logs'][0]['actor'] = 'peer'
        self.assertFalse(any(r['intent'] == 'assign' for r in self.rows('product')))

    def test_old_results_need_execution_and_other_testers_bugs_only_block_handoff(self):
        self.req.update(stage='qa', test_round=2)
        self.task('mine', 'test', status='done')
        self.task('peer', 'test', owner='peer', status='done')
        case = dict(req_id='r', id='one', task_id='mine', round=1, status='fail')
        self.data['cases'] = [case, dict(case, id='two', task_id='peer', round=2, status='pass')]
        for previous in ('pass', 'fail'):
            case['status'] = previous
            self.assertEqual(self.step('qa'), ('待执行', 'normal'))
        case['round'] = 2
        self.assertEqual(self.step('qa'), ('回归异常', 'quality'))
        case['status'] = 'pass'
        self.assertEqual(self.step('qa'), ('待提交验收', 'normal'))
        for link in (dict(task_id='peer'), dict(case_id='two')):
            for status in ('active', 'resolved'):
                self.data['bugs'] = [dict(req_id='r', id='b', status=status, **link)]
                self.assertEqual(self.step('qa'), ('等待协作', 'blocked'))
        self.data['bugs'][0]['case_id'] = 'one'
        self.assertEqual(self.step('qa'), ('待回归', 'quality'))

    def test_active_issue_requires_a_personal_fix_and_bug_due_dates_are_separate(self):
        self.task('web', status='done')
        self.data['bugs'] = [dict(req_id='r', status='active', owner='peer')]
        self.assertEqual(self.step('dev'), ('等待协作', 'blocked'))
        self.data['bugs'][0]['owner'] = 'me'
        self.assertEqual(self.step('dev'), ('待修复', 'quality'))
        self.personal['bugs'] = [dict(id='7', status='active', deadline='2026-02-27')]
        self.assertCountEqual([(r['intent'], r['reason']) for r in self.rows() if r['target'] == 'bug'],
                              [('quality', '禅道 Bug'), ('deadline', '今日到期')])
