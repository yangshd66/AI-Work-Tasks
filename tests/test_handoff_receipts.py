"""Exercise receipt actions through independent employee and management workspaces."""
from unittest import TestCase

if __package__:
    from . import test_delivery_board as board, test_requirement_handoffs as flow
else:
    import test_delivery_board as board
    import test_requirement_handoffs as flow


class HandoffReceiptTests(TestCase):
    def setUp(self):
        self.team = flow.HandoffTests()
        self.addCleanup(self.team.doCleanups)
        self.team.setUp()
        self.call = self.team.call
        self.share = self.team.devices['pm'].root.parent / 'share'

    def receipt(self, user, action='team-refresh', **fields):
        self.call(user, action, **fields)
        return self.team.current[user]['receipt']

    def accept(self, user, accepted=True, **fields):
        return self.receipt(user, 'receipt', confirm=True, accepted=accepted, **fields)

    def test_read_is_not_acceptance_and_revoke_restores_personal_inbox(self):
        self.team.prepare()
        original = self.call('web', 'team-refresh')
        inbox = self.call('web', 'inbox')
        messages = [i['id'] for i in inbox['items'] if i['kind'] == 'message' and i['unread']]
        self.assertTrue(messages)
        self.call('web', 'inbox-read', token=inbox['token'], ids=messages)

        def pending():
            return [i for i in self.call('web', 'inbox')['items'] if i['reason'] == '待接手']

        self.assertEqual(self.receipt('web', 'get')['mine'], 'pending')
        self.assertEqual(len(pending()), 1)
        accepted = self.accept('web')
        self.assertEqual(accepted['mine'], 'accepted')
        self.assertTrue(accepted['accepted_at'])
        self.assertFalse(pending())
        current = self.call('web', 'get')
        self.assertEqual(current['requirement']['stage'], 'dev')
        self.assertEqual(current['tasks'], original['tasks'])
        revoked = self.accept('web', False)
        self.assertEqual((revoked['mine'], revoked['accepted'], revoked['accepted_at']), ('pending', 0, ''))
        self.assertEqual(len(pending()), 1)

    def test_concurrent_receipts_require_refresh_and_manager_sees_current_people(self):
        self.team.prepare()
        manager = board.DeliveryBoardTests()
        self.addCleanup(manager.doCleanups)
        manager.setUp()
        manager.cfg['zentao_url'] = manager.client.base = flow.ReadOnlyProject.base
        manager.save()
        manager.connect(directory=str(self.share))

        def roster():
            [row] = manager.board()['requirements']
            return {p['actor']: p['accepted_at'] for p in row['receipt']['people']}

        pending = self.receipt('web')
        self.assertEqual((pending['sender'], pending['role'], pending['total']), ('artist', 'dev', 2))
        self.assertEqual(self.receipt('api')['sent_at'], pending['sent_at'])
        old = self.team.current['web']['updated_at']
        first = self.accept('web', actor='api')
        self.assertEqual((first['status'], first['accepted']), ('partial', 1))
        self.assertNotIn('people', first)
        acknowledged = self.team.current['web']
        self.assertEqual(self.accept('web'), first)
        self.assertEqual(self.team.current['web'], acknowledged)
        with self.assertRaises(FileExistsError):
            self.accept('web', expected_updated_at=old)
        with self.assertRaises(FileExistsError):
            self.accept('api')
        self.assertEqual(roster(), {'web': first['accepted_at'], 'api': ''})
        self.assertEqual(self.receipt('api')['mine'], 'pending')
        second = self.accept('api')
        self.assertEqual((second['status'], second['accepted']), ('accepted', 2))
        self.assertEqual(self.receipt('web')['accepted_at'], first['accepted_at'])
        self.assertEqual(self.accept('web', False)['status'], 'partial')
        self.assertEqual(roster(), {'web': '', 'api': second['accepted_at']})
        self.assertEqual(self.receipt('api')['mine'], 'accepted')

    def test_only_sender_receives_redacted_progress_and_revoke_is_new_message(self):
        self.team.prepare()
        self.receipt('web')
        link = 'https://git.example.test/internal/123'
        self.call('web', 'task', task_id='fe', status='done', deliverable=link)

        def progress(user):
            self.call(user, 'team-refresh')
            view = self.call(user, 'inbox')
            return view['token'], [i for i in view['items'] if i['reason'] == '接手进度']

        for accepted, count in ((True, '1/2'), (False, '0/2')):
            self.accept('web', accepted)
            token, [message] = progress('artist')
            self.assertEqual((message['kind'], message['unread']), ('message', True))
            self.assertIn(count, message['detail'])
            for private in ('web', 'api', link, 'tasks', 'people'):
                self.assertNotIn(private, str(message))
            self.call('artist', 'inbox-read', token=token, ids=[message['id']])
            self.assertFalse(progress('artist')[1][0]['unread'])
            self.assertFalse(progress('api')[1])

    def test_rejections_start_new_round_even_when_stage_is_unchanged(self):
        self.team.prepare()
        self.receipt('web')
        first = self.accept('web')
        self.call('web', 'task', task_id='fe', status='done', deliverable='已交付初稿')
        self.assertEqual(self.receipt('web', 'get')['accepted_at'], first['accepted_at'])
        self.call('pm', 'team-refresh')
        self.call('pm', 'transition', to='dev', note='需补充数据校验')
        returned = self.receipt('web')
        self.assertEqual((returned['sender'], returned['status'], returned['mine']), ('pm', 'pending', 'pending'))
        self.call('web', 'transition', to='ui', note='缺少无权限状态')
        design = self.receipt('artist')
        self.assertEqual((design['sender'], design['role'], design['total']), ('web', 'ui', 1))
        self.assertEqual(self.accept('artist')['status'], 'accepted')
        self.assertIn('缺少无权限状态', self.call('artist', 'assist-plan')['steps'][0]['draft'])
        self.call('artist', 'transition', to='handoff', note='请补充权限边界')
        product = self.receipt('pm')
        self.assertEqual((product['role'], product['total'], product['mine']), ('product', 1, 'pending'))
        self.assertEqual(self.accept('pm')['status'], 'accepted')
        self.call('pm', 'transition', to='ui')
        self.assertEqual(self.receipt('artist')['mine'], 'pending')

    def test_resubmission_keeps_qa_brief_but_requires_new_receipt(self):
        self.team.prepare()
        self.team.submit(1)
        before = self.team.current['tester']['handoff']
        self.assertEqual(self.accept('tester')['status'], 'accepted')
        self.assertEqual(self.team.current['tester']['handoff']['submission'], before['submission'])
        self.call('tester', 'transition', to='dev', note='筛选失败')
        self.assertEqual(self.receipt('web')['sender'], 'tester')
        self.team.submit(2)
        self.assertEqual(self.team.current['tester']['receipt']['mine'], 'pending')

    def test_private_work_has_no_receipt_and_sharing_does_not_assign_any_developer(self):
        self.call('pm', 'save', title='接口需求', product_id='pm-p', project_id='pm-j', owner='pm',
                  needs_ui=False, doc=dict.fromkeys(flow.DOC_SECTIONS, '说明'))
        for stage in ('review', 'handoff', 'dev'):
            self.call('pm', 'transition', to=stage)
        self.assertFalse(self.team.current['pm'].get('receipt'))
        with self.assertRaisesRegex(ValueError, '已共享'):
            self.accept('pm')
        self.call('pm', 'team-share', confirm=True)
        shared = self.receipt('pm')
        self.assertEqual((shared['status'], shared['total'], shared['mine']), ('unassigned', 0, ''))
        self.assertFalse(self.call('web', 'team-refresh')['requirements'])

    def test_only_current_owner_can_confirm_while_online(self):
        self.team.prepare()
        self.assertEqual(self.receipt('artist')['mine'], '')
        with self.assertRaises(FileExistsError):
            self.accept('artist', actor='web', role='dev')
        with self.assertRaisesRegex(ValueError, '接收人'):
            self.accept('artist')
        self.receipt('web')
        with self.assertRaises(ValueError):
            self.call('web', 'receipt', accepted=True)
        with self.assertRaises(ValueError):
            self.call('web', 'receipt', confirm=True, accepted='false')
        offline = self.share.with_name('unmounted')
        self.share.rename(offline)
        self.assertFalse(self.call('web', 'team-refresh')['sync']['online'])
        with self.assertRaisesRegex(ValueError, '团队目录'):
            self.accept('web')
        self.assertFalse(self.share.exists())
        offline.rename(self.share)
        self.assertEqual(self.receipt('web')['status'], 'pending')
        self.assertEqual(self.accept('web')['mine'], 'accepted')
