"""Synthetic daily actions and the opt-in, anonymous ranking contract."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.application import inbox_advice
from ai_work_tasks.domain import personal_plan

TODAY = '2026-12-31'


def row(key, intent='normal', *, kind='todo', target='requirement', due='', time='', links=()):
    return dict(id=f'{key}-{intent}-{time}', key=key, intent=intent, kind=kind, target=target,
                title='内部业务标题', detail='内部详情', due=due, time=time,
                linked_tasks=list(links), priority=1)


class PlanTests(TestCase):
    def test_order_and_merged_handoff_with_deadline_across_year_boundary(self):
        receipt = row('r', 'receipt', kind='confirm', time='2026-12-30')
        rows = [
            row('later', due='2027-01-02'), row('blocked', 'blocked', kind='risk'),
            row('other-stage', 'deadline', kind='risk', due='2025-01-01'),
            row('r', 'deadline', kind='risk', due=TODAY), row('r', 'returned'), receipt,
            row('today', due=TODAY), row('old', due='2026-12-29'),
            row('draft', 'verify', target='hours', kind='confirm', time='2026-12-27'),
            row('sync', target='sync', kind='risk'), row('unread', kind='message'),
            row('recent', target='chat', kind='resume')
        ]
        saved = deepcopy(rows)
        plan = personal_plan.build(rows, TODAY)
        self.assertEqual(rows, saved)
        self.assertEqual([r['id'] for r in plan], [rows[i]['id'] for i in (8, 7, 5, 6, 0, 1)])
        self.assertIn('已逾期 2 天', plan[1]['why'])
        self.assertEqual(plan[2]['flags'], ['urgent', 'today', 'handoff'])
        self.assertEqual(plan[2]['due'], TODAY)
        self.assertEqual(plan[4]['why'], '后天到期')
        self.assertEqual(plan[-1]['flags'], ['waiting'])
        self.assertNotIn('内部', str(plan))
        self.assertEqual(personal_plan.build([], TODAY), [])

    def test_duplicate_mapping_keeps_independent_worklogs_and_uncertain_assignments(self):
        req = row('req', links=['zt-1'])
        task = row('zt-1', target='task', due='2026-12-30')
        first = row('zt-1', target='hours', kind='confirm', time='2026-12-27', due='2026-12-30')
        second = row('zt-1', target='hours', kind='confirm', time='2026-12-28')
        plan = personal_plan.build([req, task, first, second], TODAY)
        self.assertEqual(len(plan), 3)
        self.assertEqual((plan[0]['id'], plan[0]['due']), (req['id'], task['due']))
        self.assertEqual([p['id'] for p in plan[1:]], [first['id'], second['id']])
        self.assertTrue(all(not p['due'] and not p['flags'] for p in plan[1:]))
        other = row('other', links=['zt-1'])
        self.assertEqual(len(personal_plan.build([req, other, task], TODAY)), 3)
        task.update(intent='assign', kind='confirm')
        self.assertEqual(len(personal_plan.build([req, task], TODAY)), 2)

    def test_anonymous_ranking_is_limited_to_current_filter_and_rechecked_after_generation(self):
        items = [row(f'private-{n}', 'quality', target='bug') for n in range(14)]
        items.append(row('hidden', 'blocked', kind='risk'))
        view = dict(items=items, plan=personal_plan.build(items, TODAY), today=TODAY, token='private-scope')
        ids = [p['id'] for p in view['plan']][:12]
        service = Mock()
        generate = service.ws._summary_runner.return_value
        generate.return_value = '{"index": 2, "reason": "应先复测"}'
        def ask(**kwargs):
            return inbox_advice.action(service, dict({'plan_filter': 'urgent', 'ids': ids, 'token': view['token']}, **kwargs))
        with patch.object(inbox_advice.work_inbox, 'action', return_value=view) as source:
            with self.assertRaises(ValueError):
                ask(plan_filter='foreign')
            with self.assertRaises(FileExistsError):
                ask(plan_filter='waiting')
            with self.assertRaises(FileExistsError):
                ask(ids=ids[::-1])
            generate.assert_not_called()
            self.assertEqual(ask()['id'], ids[1])
            prompt = generate.call_args.args[1]
            self.assertNotRegex(prompt, 'private|内部|hidden')
            facts = json.loads(prompt.splitlines()[-1])
            self.assertEqual(len(facts), 12)
            self.assertEqual(set(facts[0]), {'index', 'kind', 'target', 'priority', 'days', 'urgent', 'waiting', 'handoff'})
            self.assertTrue(all(f['urgent'] for f in facts))
            stale = deepcopy(view)
            stale['items'][0]['detail'] = '新的操作依据'
            source.side_effect = [view, stale]
            with self.assertRaises(FileExistsError):
                ask()
