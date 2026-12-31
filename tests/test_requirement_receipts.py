"""Rules for one optional, explicitly acknowledged round of team collaboration."""
from unittest import TestCase

from ai_work_tasks.application import developer_scope
from ai_work_tasks.domain import requirement_receipts as receipts, requirements as rules


def event(actor, role, origin, target, note='', time='t0'):
    return {'actor': actor, 'role': role, 'from': origin, 'to': target, 'note': note, 'time': time}


class ReceiptRules(TestCase):
    def setUp(self):
        self.sent = event('artist', 'ui', 'ui', 'dev')
        self.req = dict(id='req', team_id='team', team_revision='rev', owner='pm', stage='dev', logs=[self.sent])
        self.tasks = [dict(id='t1', req_id='req', owner='web', kind='frontend'),
                      dict(id='t2', req_id='req', owner='web', kind='backend'),
                      dict(id='t3', req_id='req', owner='tester', kind='test')]

    def mine(self):
        return receipts.personal(self.req, self.tasks, 'dev', 'web')

    def accept(self, accepted=True, at='t1'):
        return receipts.record(dict(requirement=self.req, tasks=self.tasks), 'dev', 'web', accepted, at)

    def test_explicit_current_owner_is_counted_once_and_cannot_be_impersonated_by_notes(self):
        self.req['logs'].insert(0, event('web', 'ui', 'dev', 'dev', rules.ACCEPT_HANDOFF))
        self.sent['note'] = rules.ACCEPT_HANDOFF
        self.assertEqual((self.mine()['total'], self.mine()['mine']), (1, 'pending'))
        self.accept()
        self.assertEqual((self.mine()['status'], self.mine()['accepted_at']), ('accepted', 't1'))
        self.assertEqual(receipts.personal(self.req, self.tasks, 'ui', 'web')['mine'], '')
        with self.assertRaises(rules.Rejected):
            receipts.record(dict(requirement=self.req, tasks=self.tasks), 'dev', 'tester', True, 't2')

    def test_no_receipt_for_non_team_inactive_or_same_role(self):
        for fields in (dict(team_id=''), dict(team_revision=''), dict(archived=True), dict(logs=[]),
                       dict(stage='handoff', logs=[event('pm', 'product', 'ui', 'handoff')]),
                       dict(stage='done', logs=[event('pm', 'product', 'release', 'done')])):
            with self.subTest(fields=fields):
                self.assertIsNone(receipts.describe(dict(self.req, **fields), self.tasks))

    def test_scope_revision_and_split_restart_decisions_without_replacing_rejection(self):
        self.req.update(rejected=True)
        rejection = event('pm', 'product', 'dev', 'dev', '修正空状态', 'returned')
        self.req['logs'].insert(0, rejection)
        self.accept()
        self.req = rules.edit_after_handoff(self.req, {'goal': '补充范围'}, by='pm', time='t2')
        self.assertEqual(self.mine()['mine'], 'pending')
        self.assertIsNone(receipts.latest_response(self.req))
        self.accept(at='t3')
        self.req['logs'].insert(0, event('pm', 'product', 'dev', 'dev', '拆分为 3 个任务', 't4'))
        self.assertEqual(self.mine()['accepted'], 0)
        self.assertEqual(rules.latest_transfer(self.req), rejection)

    def test_large_history_keeps_current_receipt_and_does_not_revive_revoked_or_reset_ones(self):
        self.accept()
        for action, expected in (('work', 'accepted'), ('revoke', 'pending'), ('edit', 'pending')):
            if action == 'revoke':
                self.accept(False, 't2')
            elif action == 'edit':
                self.accept(at='t3')
                self.req = rules.edit_after_handoff(self.req, {'goal': '校验'}, by='pm', time='t4')
            for i in range(rules.MAX_LOGS + 3):
                log = event('web', 'dev', 'dev', 'dev', '记录进度', str(i))
                self.req['logs'] = rules.prepend_event(self.req, log)
            self.assertEqual(len(self.req['logs']), rules.MAX_LOGS)
            self.assertEqual(self.req['logs'][0], log)
            self.assertEqual(self.mine()['mine'], expected)
            self.assertEqual(self.mine()['sent_at'], 't0')

    def test_bug_visibility_does_not_authorize_accepting_reassigned_zen_tao_task(self):
        self.req.update(story_id='55', remote_product_id='59', receipt=self.mine())
        task = dict(self.tasks[0], remote_id='101')
        result = dict(requirement=self.req, tasks=[task], bugs=[], cases=[])
        state = dict(remote_tasks=[dict(id='101', owner='other')])
        shown = developer_scope.personal(result, 'web', state, {('59', '55')})
        self.assertEqual(shown['tasks'], [])
        self.assertEqual(shown['requirement']['receipt']['mine'], '')
