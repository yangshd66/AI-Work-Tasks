"""A whole requirement flows across product, UI, dev and QA via handoff packages.

Everything runs on temp dirs with fictional identities. Nothing here touches
ZenTao, GitLab, a model or the network.
"""
try:
    from .support import BOB, WorkflowCase, task
except ImportError:  # ``unittest discover -s tests/workflow``
    from support import BOB, WorkflowCase, task
PRODUCT = 'gitlab:21:product'
UI = 'gitlab:22:ui'
DEV = 'gitlab:23:dev'
QA = 'gitlab:24:qa'


def flow_task(key, role, stage, story='88'):
    return task(key=key, name='登录页改造' if key == 'zt-501' else '登录页改造-' + role, zentao_story_id=story,
                zentao_project_id='3', stage=stage, role=role)


class CrossRoleFlowTests(WorkflowCase):
    def save(self, who, on, kind, title, content, **extra):
        from ai_work_tasks import workflow
        created = workflow.action(self.root, 'artifacts', dict(op='save', kind=kind, title=title, content=content, **extra),
                                  task=on, actor=who)
        return workflow.action(self.root, 'artifacts', dict(op='adopt', kind=kind, id=created['id'], version=1),
                               task=on, actor=who)

    def handoff(self, sender, sender_task, receiver, receiver_task, **body):
        from ai_work_tasks import workflow
        exported = workflow.action(self.root, 'handoff', dict(op='export', **body), task=sender_task, actor=sender)
        preview = workflow.action(self.root, 'handoff', {'op': 'preview', 'packet': exported['text']},
                                  task=receiver_task, actor=receiver)
        self.assertEqual(preview['mismatch'], '')
        return workflow.action(self.root, 'handoff', {'op': 'import', 'token': preview['token'], 'confirmed': True},
                               task=receiver_task, actor=receiver)

    def test_requirement_to_design_to_development_to_test(self):
        from ai_work_tasks import workflow
        story = '88'
        product_task = flow_task('zt-501', 'product', 'requirement', story)
        ui_task = flow_task('zt-502', 'ui', 'design', story)
        dev_task = flow_task('zt-503', 'dev', 'dev', story)
        qa_task = flow_task('zt-504', 'qa', 'test', story)

        # 1. Product: requirement with verifiable acceptance criteria.
        self.save(PRODUCT, product_task, 'requirement', '登录需求说明', '支持手机号登录',
                  data={'acceptance': ['输入正确手机号可登录', '错误手机号提示失败'], 'priority': 'P1'})
        received = self.handoff(PRODUCT, product_task, UI, ui_task, links=[{'label': '需求', 'value': 'https://zt.example/story-view-88.html'}])
        self.assertEqual(received['count'], 1)
        self.assertEqual(received['created'][0]['kind'], 'requirement')
        self.assertEqual(received['links'][0]['label'], '需求')

        # 2. UI: reviews and adopts the received requirement, adds a design, hands both to dev.
        imported_req = next(c for c in received['created'] if c['kind'] == 'requirement')
        workflow.action(self.root, 'artifacts', dict(op='adopt', kind='requirement', id=imported_req['id'], version=1),
                        task=ui_task, actor=UI)
        self.save(UI, ui_task, 'design', '登录页设计稿', '<section class="login"><h1>登录</h1><form><input></form>'
                                                       '<script>steal()</script></section>', data={'frames': 3})
        received = self.handoff(UI, ui_task, DEV, dev_task)
        self.assertEqual(sorted(c['kind'] for c in received['created']), ['design', 'requirement'])
        design_id = next(c['id'] for c in received['created'] if c['kind'] == 'design')
        record = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'design', 'id': design_id},
                                 task=dev_task, actor=DEV)['record']
        self.assertIn('Content-Security-Policy', record['preview'])
        self.assertNotIn('<script', record['preview'].lower())
        self.assertNotIn('<form', record['preview'].lower())
        for item in received['created']:
            workflow.action(self.root, 'artifacts', dict(op='adopt', kind=item['kind'], id=item['id'], version=1),
                            task=dev_task, actor=DEV)

        # 3. Dev: implementation notes and a local check record; handed to QA together with the adopted inputs.
        self.save(DEV, dev_task, 'development', '实现说明', '新增 /api/login；本地 python3 -B -m unittest 通过 12 项',
                  data={'changed_files': ['ai_work_tasks/login.py'], 'checks': ['unittest']})
        received = self.handoff(DEV, dev_task, QA, qa_task)
        self.assertEqual(sorted(c['kind'] for c in received['created']), ['design', 'development', 'requirement'])

        # 4. QA: generates cases from the received material. They start pending.
        qa_imported = workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'}, task=qa_task, actor=QA)['items']
        self.assertEqual(len(qa_imported), 1)
        case = self.save(QA, qa_task, 'test', '登录用例', '用例说明', source='ai', case={
            'version': 'v1.0', 'environment': '测试环境', 'preconditions': '已部署', 'steps': '1. 打开登录页 2. 输入手机号 3. 提交',
            'expected': '提示登录成功', 'status': 'pending'})
        self.assertEqual(case['case']['status'], 'pending')
        # AI cannot fabricate a pass.
        from ai_work_tasks import workflow as wf
        self.assertRaises(wf.WorkflowError, workflow.action, self.root, 'artifacts', dict(
            op='save', kind='test', id=case['id'], title='登录用例', content='用例说明', source='ai', executed=True,
            case={'status': 'passed', 'steps': 'x', 'actual': 'x', 'evidence': 'x'}), task=qa_task, actor=QA)
        # Real measured run by the QA person.
        measured = workflow.action(self.root, 'artifacts', dict(
            op='save', kind='test', id=case['id'], title='登录用例', content='用例说明', executed=True,
            case={'version': 'v1.0', 'environment': '测试环境', 'preconditions': '已部署',
                  'steps': '1. 打开登录页 2. 输入手机号 3. 提交', 'expected': '提示登录成功',
                  'status': 'passed', 'actual': '页面提示登录成功并跳转首页', 'evidence': '截图 login-pass.png；响应 200'}),
            task=qa_task, actor=QA)
        self.assertEqual(measured['case']['status'], 'passed')

        # 5. QA result goes back to the product owner as an acceptance report; it must arrive pending, not passed.
        workflow.action(self.root, 'artifacts', dict(op='adopt', kind='test', id=case['id'], version=measured['version']),
                        task=qa_task, actor=QA)
        received = self.handoff(QA, qa_task, PRODUCT, product_task)
        test_item = next(c for c in received['created'] if c['kind'] == 'test')
        got = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'test', 'id': test_item['id']},
                              task=product_task, actor=PRODUCT)
        self.assertEqual(got['case']['status'], 'pending')
        self.assertEqual(got['case']['upstream_status'], 'passed')
        self.assertEqual(got['case']['evidence'], '')
        self.assertEqual(got['status'], 'draft')

        # 6. Each role only ever sees its own task's artifacts.
        for who, on in ((PRODUCT, product_task), (UI, ui_task), (DEV, dev_task), (QA, qa_task)):
            for other in (product_task, ui_task, dev_task, qa_task):
                if other is on:
                    continue
                self.assertEqual(workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'test'}, task=other, actor=who)['items'], [])

    def test_same_story_parallel_tasks_do_not_see_each_other(self):
        from ai_work_tasks import workflow
        front = flow_task('zt-601', 'dev', 'dev')
        back = flow_task('zt-602', 'dev', 'dev')
        self.save(DEV, front, 'development', '前端实现', '前端内容')
        self.assertEqual(workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'development'}, task=back, actor=DEV)['items'], [])
        # But a handoff under the same story is allowed when the user explicitly targets the other task.
        received = self.handoff(DEV, front, DEV, back)
        self.assertEqual(received['count'], 1)

    def test_failed_qa_run_can_be_recorded_with_defects_and_returned(self):
        from ai_work_tasks import workflow
        dev_task = flow_task('zt-503', 'dev', 'dev')
        qa_task = flow_task('zt-504', 'qa', 'test')
        case = self.save(QA, qa_task, 'test', '登录失败用例', '错误手机号应提示', case={'steps': '输入错误手机号', 'expected': '提示失败'})
        failed = workflow.action(self.root, 'artifacts', dict(
            op='save', kind='test', id=case['id'], title='登录失败用例', content='错误手机号应提示', executed=True,
            case={'steps': '输入错误手机号', 'expected': '提示失败', 'status': 'failed', 'actual': '页面无提示',
                  'evidence': '截图 login-fail.png', 'defects': ['BUG-101']}), task=qa_task, actor=QA)
        self.assertEqual(failed['case']['status'], 'failed')
        self.assertEqual(failed['case']['defects'], ['BUG-101'])
        workflow.action(self.root, 'artifacts', dict(op='adopt', kind='test', id=case['id'], version=failed['version']),
                        task=qa_task, actor=QA)
        received = self.handoff(QA, qa_task, DEV, dev_task)
        test_item = next(c for c in received['created'] if c['kind'] == 'test')
        got = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'test', 'id': test_item['id']},
                              task=dev_task, actor=DEV)['record']['case']
        self.assertEqual(got['status'], 'pending')
        self.assertEqual(got['upstream_status'], 'failed')
        self.assertEqual(got['defects'], ['BUG-101'])
        self.assertEqual(got['evidence'], '')


class ConcurrencyTests(WorkflowCase):
    def test_two_actors_on_same_task_key_have_independent_stores(self):
        from ai_work_tasks import workflow
        a = self.save(title='A 的成果', content='A')
        b = workflow.action(self.root, 'artifacts', dict(op='save', kind='requirement', title='B 的成果', content='B'),
                            task=self.dev, actor=BOB)
        self.assertNotEqual(a['id'], b['id'])
        self.assertEqual([i['title'] for i in self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items']], ['A 的成果'])
        self.assertEqual([i['title'] for i in workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'},
                                                               task=self.dev, actor=BOB)['items']], ['B 的成果'])
        self.assertEqual(len(list((self.root / 'workflow').iterdir())), 2)

    def test_stale_revision_on_adopt_is_rejected_after_other_window_adopts(self):
        from ai_work_tasks import workflow
        created = self.save(content='v1')
        listing = self.act('artifacts', {'op': 'list', 'kind': 'requirement'})
        self.save(kind='requirement', id=created['id'], title='需求', content='v2')
        # First window tries to adopt v2 with the revision it read before v2 existed.
        self.assertRaises(workflow.Conflict, self.act, 'artifacts',
                          {'op': 'adopt', 'kind': 'requirement', 'id': created['id'], 'version': 2, 'revision': listing['revision']})
        current = self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})
        self.assertIsNone(current['adopted'], 'nothing was adopted by the stale window')
        self.assertEqual(current['record']['version'], 2, 'unadopted get still shows the latest draft')
