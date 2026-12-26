"""Handoff packages: allowlist, privacy, legacy format, two-step import, multi-task stories."""
import json

from ai_work_tasks import workflow
from ai_work_tasks.workflow import _handoff
try:
    from .support import ALICE, BOB, CAROL, LOCAL, WorkflowCase, task
except ImportError:  # ``unittest discover -s tests/workflow``
    from support import ALICE, BOB, CAROL, LOCAL, WorkflowCase, task

SECRETS = (
    '密码: hunter2',
    'password=abc123',
    'api_key: sk-live-0000',
    'token: eyJhbGciOi.abc',
    '私钥-----BEGIN RSA PRIVATE KEY-----',
    'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig',
    'Basic dXNlcjpwYXNzd29yZA==',
    'glpat-abcdefghijklmnopqrst',
    'sk-abcdefghijklmnopqrstuvwx',
    'secret：我的秘密值',
    '口令 = 123456',
)
PRIVATE = (
    '见 /Users/alice/Documents/plan.png',
    '文件在 /home/bob/x.md',
    '日志 /var/log/app.log',
    '配置 C:\\Users\\carol\\secrets.json',
    '参考 ~/notes/handoff.md',
    '部署在 192.168.1.20:8080',
    '访问 http://intranet.corp/zentao',
    '内网 http://build.local/job/1',
    'http://10.0.0.5',
    'https://alice:hunter2@git.example.com/x.git',
    '测试域名 http://ci.example.test',
)
ALLOWED = (
    '接口文档见 https://docs.example.com/api/login',
    '改动文件 ai_work_tasks/login.py 与 src/login.py',
    '接口路径 /api/login 与 /static/logo.svg',
    '版本号 1.2.3，时间 12:30',
)


def packet(**overrides):
    base = {'format': 'ai-work/2', 'id': 'ho-abc', 'created': '2026-01-01 09:00:00', 'sender': {'role': 'dev'},
            'task': {'name': '登录页改造', 'project_id': 'team', 'zentao_project_id': '3', 'zentao_story_id': '88', 'zentao_task_id': '503'},
            'artifacts': [{'id': 'r-1', 'kind': 'requirement', 'title': '登录需求', 'version': 1, 'source': 'manual',
                           'content': '支持手机号登录', 'data': {'priority': 'P1'}, 'case': None}],
            'links': [{'label': '需求', 'value': 'https://zt.example/story-view-88.html'}], 'notes': '请评审'}
    base.update(overrides)
    return base


class ExportTests(WorkflowCase):
    def export(self, **body):
        return self.act('handoff', dict(op='export', **body))

    def test_only_adopted_artifacts_are_exported_with_whitelisted_fields(self):
        adopted = self.save(kind='requirement', title='需求', content='已采纳正文', data={'a': 1})
        self.save(kind='design', title='未采纳设计', content='<p>d</p>')
        self.adopt('requirement', adopted['id'])
        result = self.export()
        item = result['packet']['artifacts'][0]
        self.assertEqual(result['count'], 1)
        self.assertEqual(sorted(item), ['content', 'data', 'id', 'kind', 'source', 'title', 'version'])
        self.assertEqual((item['id'], item['kind'], item['version'], item['content']), (adopted['id'], 'requirement', 1, '已采纳正文'))
        self.assertEqual(result['packet']['format'], 'ai-work/2')
        self.assertEqual(len(result['packet']['digest']), 32)
        self.assertEqual(result['packet']['task'], {'name': '登录页改造', 'project_id': 'team', 'zentao_project_id': '3',
                                                   'zentao_story_id': '88', 'zentao_task_id': '501'})
        self.assertEqual(result['packet']['sender'], {'role': 'dev'})
        self.assertEqual(json.loads(result['text']), result['packet'])
        self.assertEqual(result['revision'], self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['revision'])

    def test_exported_version_is_the_adopted_one_not_the_latest(self):
        created = self.save(kind='requirement', title='需求', content='采纳的正文')
        self.adopt('requirement', created['id'])
        self.save(kind='requirement', id=created['id'], title='需求', content='之后重新生成的草稿')
        item = self.export()['packet']['artifacts'][0]
        self.assertEqual((item['version'], item['content']), (1, '采纳的正文'))

    def test_archived_artifacts_are_not_exported(self):
        created = self.save(kind='requirement', title='需求', content='x')
        self.adopt('requirement', created['id'])
        self.act('artifacts', {'op': 'archive', 'kind': 'requirement', 'id': created['id']})
        self.assertRaises(workflow.WorkflowError, self.export)

    def test_local_state_never_leaves_the_machine(self):
        created = self.save(kind='requirement', title='需求', content='正文', data={'x': 1})
        self.adopt('requirement', created['id'])
        exported = self.export(notes='备注 https://docs.example.com', links=[{'label': '文档', 'value': 'https://docs.example.com/a'}])
        text = json.dumps(exported, ensure_ascii=False)
        for needle in ('actor', 'saved', 'preview', 'archived', 'versions', 'imported_from', ALICE, 'alice', 'gitlab:', '"story_id"',
                       str(self.root), '/Users/', 'executed_at'):
            self.assertNotIn(needle, text, needle)
        self.assertNotIn('"story_id"', text)
        self.assertIn('"zentao_story_id": "88"', text)
        self.assertEqual(sorted(exported['packet']), ['artifacts', 'created', 'digest', 'format', 'id', 'links', 'notes', 'sender', 'task'])

    def test_kinds_filter(self):
        for kind in ('requirement', 'design', 'development', 'test', 'handoff'):
            created = self.save(kind=kind, title=kind, content=kind)
            self.adopt(kind, created['id'])
        self.assertEqual(sorted(i['kind'] for i in self.export()['packet']['artifacts']), ['design', 'development', 'handoff', 'requirement', 'test'])
        self.assertEqual([i['kind'] for i in self.export(kinds=['design', 'test'])['packet']['artifacts']], ['design', 'test'])
        self.assertRaises(workflow.WorkflowError, self.export, kinds=['nope'])
        self.assertRaises(workflow.WorkflowError, self.export, kinds=[])
        self.assertRaises(workflow.WorkflowError, self.export, kinds='design')

    def test_links_and_notes_are_allowlisted(self):
        created = self.save(kind='requirement', title='需求', content='x')
        self.adopt('requirement', created['id'])
        exported = self.export(links=[{'label': '文档', 'value': 'https://docs.example.com/a'},
                                      {'label': '坏', 'value': 'javascript:alert(1)'},
                                      {'label': '坏2', 'value': 'http://10.0.0.1/x'},
                                      {'label': '坏3', 'value': 'http://user:pw@a.example/'},
                                      {'value': 'https://docs.example.com/no-label'},
                                      {'label': '坏4', 'value': '/relative/path'},
                                      'not a link', {'label': '坏5', 'value': 'ftp://x.example/y'}],
                            notes='说明见 https://docs.example.com/handoff')
        self.assertEqual(exported['packet']['links'], [{'label': '文档', 'value': 'https://docs.example.com/a'},
                                                       {'label': '资料', 'value': 'https://docs.example.com/no-label'}])
        self.assertEqual(exported['packet']['notes'], '说明见 https://docs.example.com/handoff')
        self.assertEqual(self.export(links=[{'label': 'l', 'value': 'https://d.example/' + 'x' * 600}])['packet']['links'], [])

    def test_sensitive_content_blocks_export(self):
        for index, sample in enumerate(SECRETS + PRIVATE):
            with self.subTest(sample=sample):
                created = self.save(kind='requirement', title=f'需求{index}', content='正文 ' + sample)
                self.adopt('requirement', created['id'], version=1)
                with self.assertRaises(workflow.WorkflowError) as caught:
                    self.export(kinds=['requirement'])
                self.assertIn('请移除后再交接', str(caught.exception))
                self.act('artifacts', {'op': 'archive', 'kind': 'requirement', 'id': created['id']})

    def test_sensitive_content_in_structured_data_or_notes_blocks_export(self):
        created = self.save(kind='requirement', title='需求', content='正文', data={'env': {'password': 'x'}})
        self.adopt('requirement', created['id'])
        self.assertRaises(workflow.WorkflowError, self.export)
        # JSON-quoted keys are caught too.
        self.act('artifacts', {'op': 'save', 'kind': 'requirement', 'id': created['id'], 'title': '需求', 'content': '正文', 'data': {'api_key': 'abc'}})
        self.adopt('requirement', created['id'], version=2)
        self.assertRaises(workflow.WorkflowError, self.export)
        self.act('artifacts', {'op': 'save', 'kind': 'requirement', 'id': created['id'], 'title': '需求', 'content': '正文', 'data': {'env': 'ok'}})
        self.adopt('requirement', created['id'], version=3)
        self.assertEqual(self.export()['count'], 1)
        self.assertRaises(workflow.WorkflowError, self.export, notes='密码: 123')
        self.assertRaises(workflow.WorkflowError, self.export, notes='见 /Users/alice/x')
        self.assertRaises(workflow.WorkflowError, self.export, notes='服务器 10.1.2.3')

    def test_ordinary_technical_text_is_allowed(self):
        for index, sample in enumerate(ALLOWED):
            with self.subTest(sample=sample):
                created = self.save(kind='requirement', title=f'需求{index}', content=sample)
                self.adopt('requirement', created['id'], version=1)
                self.assertIn(sample, json.dumps(self.export(kinds=['requirement'])['packet'], ensure_ascii=False))
                self.act('artifacts', {'op': 'archive', 'kind': 'requirement', 'id': created['id']})

    def test_test_cases_are_downgraded_and_never_carry_results(self):
        case = self.save(kind='test', title='用例', content='说明', case={'steps': 's', 'expected': 'e'})
        passed = self.save(kind='test', id=case['id'], title='用例', content='说明', executed=True,
                           case={'steps': 's', 'expected': 'e', 'status': 'passed', 'actual': '实际结果', 'evidence': '截图.png', 'defects': ['B-1']})
        self.adopt('test', case['id'], version=passed['version'])
        item = self.export()['packet']['artifacts'][0]
        self.assertEqual(item['case']['status'], 'pending')
        self.assertEqual(item['case']['upstream_status'], 'passed')
        self.assertEqual(item['case']['actual'], '')
        self.assertEqual(item['case']['evidence'], '')
        self.assertEqual(item['case']['executed_at'], '')
        self.assertEqual(item['case']['steps'], 's', 'the case description itself travels')

    def test_export_requires_an_adopted_artifact(self):
        self.save(kind='requirement', title='草稿', content='x')
        self.assertRaises(workflow.WorkflowError, self.export)
        self.assertEqual(sorted(p.name for p in self.root.rglob('handoffs/*')), [])

    def test_packet_is_stored_privately(self):
        created = self.save(kind='requirement', title='需求', content='x')
        self.adopt('requirement', created['id'])
        result = self.export()
        stored = list(self.root.rglob(f'handoffs/{result["packet"]["id"]}.json'))
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(stored[0].read_text(encoding='utf-8')), result['packet'])
        self.assertNotIn(ALICE, str(stored[0]))


class ImportTests(WorkflowCase):
    def preview(self, body, *, who=BOB, on=None, **extra):
        return workflow.action(self.root, 'handoff', dict(body), task=on if on is not None else self.qa, actor=who)

    def test_preview_then_explicit_confirm(self):
        preview = self.preview({'op': 'preview', 'packet': json.dumps(packet())})
        self.assertEqual(sorted(preview), ['count', 'mismatch', 'packet', 'revision', 'target', 'token'])
        self.assertEqual(len(preview['token']), 32)
        self.assertEqual(preview['count'], 1)
        self.assertEqual(preview['mismatch'], '')
        self.assertEqual(preview['target'], {'key': 'zt-777', 'name': '登录页测试', 'zentao_story_id': '88'})
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement'}, who=BOB, on=self.qa)['items'], [],
                         'preview writes nothing')
        self.assertEqual(sorted(p.name for p in self.root.rglob('handoffs/*')), [f'preview-{preview["token"]}.json'])
        # Import needs the token and an explicit confirmation.
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import'})
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': preview['token']})
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': preview['token'], 'confirmed': 'yes'})
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': 'f' * 32, 'confirmed': True})
        done = self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})
        self.assertEqual(sorted(done), ['count', 'created', 'links', 'notes', 'revision', 'source_packet'])
        self.assertEqual(done['created'], [{'id': done['created'][0]['id'], 'kind': 'requirement', 'title': '登录需求', 'version': 1}])
        self.assertEqual(done['source_packet'], 'ho-abc')
        self.assertEqual(done['links'], [{'label': '需求', 'value': 'https://zt.example/story-view-88.html'}])
        got = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'requirement', 'id': done['created'][0]['id']}, task=self.qa, actor=BOB)
        self.assertEqual(got['status'], 'draft')
        self.assertIsNone(got['adopted'])
        self.assertEqual(got['source'], 'import')
        self.assertEqual(got['record']['content'], '支持手机号登录')
        self.assertEqual(got['record']['data'], {'priority': 'P1'})
        self.assertEqual(got['record']['imported_from'], 'ho-abc')
        self.assertEqual(got['record']['source'], 'import')

    def test_token_is_single_use_and_bound_to_actor_and_task(self):
        exported = self.export_as(ALICE, self.dev)
        preview = self.preview({'op': 'preview', 'packet': exported['text']})
        other_actor = self.preview({'op': 'preview', 'packet': exported['text']}, who=CAROL)
        other_task = self.preview({'op': 'preview', 'packet': exported['text']}, on=self.dev)
        self.assertNotEqual(preview['token'], other_actor['token'])
        self.assertNotEqual(preview['token'], other_task['token'])
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': other_actor['token'], 'confirmed': True})
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': other_task['token'], 'confirmed': True})
        self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': preview['token'], 'confirmed': True})
        self.assertEqual(self.preview({'op': 'import', 'token': other_actor['token'], 'confirmed': True}, who=CAROL)['count'], 1)
        self.assertEqual(len(self.act('artifacts', {'op': 'list', 'kind': 'requirement'}, who=CAROL, on=self.qa)['items']), 1)

    def export_as(self, who, on, **body):
        created = workflow.action(self.root, 'artifacts', dict(op='save', kind='requirement', title='需求', content='正文'), task=on, actor=who)
        workflow.action(self.root, 'artifacts', dict(op='adopt', kind='requirement', id=created['id'], version=1), task=on, actor=who)
        return workflow.action(self.root, 'handoff', dict(op='export', **body), task=on, actor=who)

    def test_token_is_bound_to_the_exact_packet(self):
        exported = self.export_as(ALICE, self.dev)
        preview = self.preview({'op': 'preview', 'packet': exported['text']})
        forged = json.loads(exported['text'])
        forged['notes'] = '被篡改的说明'
        # A tampered packet gets a different token; the original token still imports the original, already-validated packet.
        self.assertNotEqual(self.preview({'op': 'preview', 'packet': json.dumps(forged)})['token'], preview['token'])
        self.assertEqual(self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})['count'], 1)
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': preview['token'], 'confirmed': True})

    def test_import_never_overwrites_adopted_versions_and_creates_new_ids(self):
        created = self.save(kind='requirement', title='本机需求', content='本机正文')
        self.adopt('requirement', created['id'])
        self.save(kind='requirement', title='本机草稿', content='草稿正文')
        # The packet comes from another task, so the receiving store only holds Alice's own two artifacts.
        sender = task('zt-501', project_id='other')
        exported = self.export_as(BOB, sender)
        preview = self.preview({'op': 'preview', 'packet': exported['text']}, who=ALICE, on=self.dev)
        done = self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True}, who=ALICE, on=self.dev)
        self.assertNotIn(done['created'][0]['id'], [created['id']])
        items = self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items']
        self.assertEqual(sorted(i['status'] for i in items), ['adopted', 'draft', 'draft'])
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record']['content'], '本机正文')
        self.assertIsNone(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': done['created'][0]['id']})['adopted'])
        # Importing twice creates two independent drafts.
        preview2 = self.preview({'op': 'preview', 'packet': exported['text']}, who=ALICE, on=self.dev)
        self.preview({'op': 'import', 'token': preview2['token'], 'confirmed': True}, who=ALICE, on=self.dev)
        self.assertEqual(len(self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items']), 4)

    def test_import_checks_revision_seen_at_preview(self):
        exported = self.export_as(ALICE, self.dev)
        preview = self.preview({'op': 'preview', 'packet': exported['text']})
        workflow.action(self.root, 'artifacts', dict(op='save', kind='design', title='新设计', content='<p>x</p>'), task=self.qa, actor=BOB)
        self.assertRaises(workflow.Conflict, self.preview, {'op': 'import', 'token': preview['token'], 'confirmed': True, 'revision': preview['revision']})
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement'}, who=BOB, on=self.qa)['items'], [])
        # Without a revision the import is allowed; the token file is still valid because nothing was written.
        self.assertEqual(self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})['count'], 1)

    def test_imported_design_is_sanitised_and_never_executed(self):
        body = packet(artifacts=[{'id': 'd-1', 'kind': 'design', 'title': '设计', 'version': 2, 'source': 'manual',
                                 'content': '<section><h1>登录</h1><script>steal()</script><img src="https://evil.example/x" onerror="steal()"></section>',
                                 'data': {}, 'case': None}])
        preview = self.preview({'op': 'preview', 'packet': json.dumps(body)})
        done = self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})
        record = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'design', 'id': done['created'][0]['id']}, task=self.qa, actor=BOB)['record']
        self.assertEqual(record['version'], 1, 'imports always start at local version 1')
        self.assertIn('Content-Security-Policy', record['preview'])
        self.assertIn('<h1>登录</h1>', record['preview'])
        self.assertNotIn('<script', record['preview'].lower())
        self.assertNotIn('onerror', record['preview'].lower())
        self.assertNotIn('evil', record['preview'])
        self.assertEqual(record['content'], '<section><h1>登录</h1><script>steal()</script><img src="https://evil.example/x" onerror="steal()"></section>',
                         'the original markup is kept as data; only the preview is sanitised')

    def test_upstream_test_conclusion_is_not_a_local_measurement(self):
        body = packet(artifacts=[{'id': 't-1', 'kind': 'test', 'title': '用例', 'version': 1, 'source': 'manual', 'content': '说明',
                                 'data': {}, 'case': {'steps': 's', 'expected': 'e', 'status': 'pending', 'upstream_status': 'failed',
                                                      'actual': '', 'evidence': '', 'executed_at': '', 'defects': ['B-2']}}])
        preview = self.preview({'op': 'preview', 'packet': json.dumps(body)})
        self.assertEqual(preview['packet']['artifacts'][0]['case']['status'], 'pending')
        done = self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})
        got = workflow.action(self.root, 'artifacts', {'op': 'get', 'kind': 'test', 'id': done['created'][0]['id']}, task=self.qa, actor=BOB)
        self.assertEqual(got['case']['status'], 'pending')
        self.assertEqual(got['case']['upstream_status'], 'failed')
        self.assertEqual(got['case']['defects'], ['B-2'])
        self.assertEqual(got['case']['evidence'], '')
        self.assertEqual(got['status'], 'draft')

    def test_forged_passed_case_is_rejected(self):
        forged = packet(artifacts=[{'id': 't-1', 'kind': 'test', 'title': '用例', 'version': 1, 'source': 'manual', 'content': '说明',
                                    'data': {}, 'case': {'steps': 's', 'expected': 'e', 'status': 'passed', 'actual': '通过', 'evidence': '截图'}}])
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'preview', 'packet': json.dumps(forged)})
        forged['artifacts'][0]['case'] = {'status': 'pending', 'upstream_status': 'passed', 'actual': '通过', 'evidence': '截图'}
        preview = self.preview({'op': 'preview', 'packet': json.dumps(forged)})
        self.assertEqual(preview['packet']['artifacts'][0]['case']['actual'], '')
        self.assertEqual(preview['packet']['artifacts'][0]['case']['evidence'], '')
        self.assertEqual(preview['packet']['artifacts'][0]['case']['upstream_status'], 'passed')

    def test_mismatched_packets_are_refused_on_import(self):
        other_story = packet()
        other_story['task']['zentao_story_id'] = '99'
        preview = self.preview({'op': 'preview', 'packet': json.dumps(other_story)})
        self.assertEqual(preview['mismatch'], '禅道需求不一致')
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': preview['token'], 'confirmed': True})
        other_project = packet()
        other_project['task']['zentao_project_id'] = '4'
        self.assertEqual(self.preview({'op': 'preview', 'packet': json.dumps(other_project)})['mismatch'], '禅道项目不一致')
        both = packet()
        both['task'].update(zentao_story_id='99', zentao_project_id='4')
        self.assertEqual(self.preview({'op': 'preview', 'packet': json.dumps(both)})['mismatch'], '禅道需求不一致、禅道项目不一致')
        # The sender's own task number may differ: several ZenTao tasks share one story.
        same_story = packet()
        same_story['task']['zentao_task_id'] = '503'
        self.assertEqual(self.preview({'op': 'preview', 'packet': json.dumps(same_story)})['mismatch'], '')
        self.assertEqual(self.preview({'op': 'import', 'token': self.preview({'op': 'preview', 'packet': json.dumps(same_story)})['token'],
                                                      'confirmed': True})['count'], 1)

    def test_pure_local_task_can_receive(self):
        exported = self.export_as(ALICE, self.dev)
        preview = self.preview({'op': 'preview', 'packet': exported['text']}, on=task(LOCAL, zentao_story_id='', name='本地任务'))
        self.assertEqual(preview['mismatch'], '')
        done = self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True}, on=task(LOCAL, zentao_story_id='', name='本地任务'))
        self.assertEqual(done['count'], 1)
        # A local task with no story refuses a packet whose ZenTao task is known and differs only if it also carries a story mismatch.
        self.assertEqual(self.preview({'op': 'preview', 'packet': exported['text']}, on=task(LOCAL))['mismatch'], '')

    def test_zentao_task_without_story_refuses_other_task(self):
        exported = self.export_as(ALICE, self.dev)
        bare = task('zt-900', zentao_story_id='', name='无需求任务')
        preview = self.preview({'op': 'preview', 'packet': exported['text']}, on=bare)
        self.assertEqual(preview['mismatch'], '当前任务未关联禅道需求且任务不一致')
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'import', 'token': preview['token'], 'confirmed': True}, on=bare)

    def test_malformed_packets_are_rejected(self):
        bad = ['not json', '[]', 'null', '{}', json.dumps({'format': 'ai-work/3', 'artifacts': []}),
               json.dumps(packet(format='ai-work/1')), json.dumps(packet(task={'name': ''})),
               json.dumps(packet(task={'name': 'x', 'zentao_story_id': 'abc'})), json.dumps(packet(artifacts=[])),
               json.dumps(packet(artifacts=[{'kind': 'nope', 'version': 1, 'content': 'x'}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 0, 'content': 'x'}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': True, 'content': 'x'}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 1, 'content': ''}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 1, 'content': 'x' * 300_000}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 1, 'content': 'x', 'case': {'status': 'pending'}}])),
               json.dumps(packet(artifacts=[{'kind': 'test', 'version': 1, 'content': 'x', 'case': 'text'}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 1, 'content': '密码: 1'}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 1, 'content': 'x', 'data': {'token': 'abc'}}])),
               json.dumps(packet(artifacts=[{'kind': 'design', 'version': 1, 'content': '见 /Users/alice/x'}])),
               json.dumps(packet(links=[{'label': 'l', 'value': 'https://x.example/'}] * 25)),
               json.dumps(packet(notes='密码: 1')),
               7, None]
        for sample in bad:
            with self.subTest(sample=str(sample)[:60]):
                self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'handoff', {'op': 'preview', 'packet': sample}, task=self.qa, actor=BOB)
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'design'}, who=BOB, on=self.qa)['items'], [])
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'handoff', {'op': 'preview', 'packet': 'x' * (_handoff.MAX_PACKET + 1)},
                          task=self.qa, actor=BOB)

    def test_packet_may_be_passed_as_dict(self):
        preview = self.preview({'op': 'preview', 'packet': packet()})
        self.assertEqual(preview['count'], 1)
        self.assertRaises(workflow.WorkflowError, self.preview, {'op': 'preview', 'packet': {'artifacts': object()}})

    def test_links_in_incoming_packets_are_filtered_not_fatal(self):
        body = packet(links=[{'label': 'ok', 'value': 'https://docs.example.com/a'}, {'label': 'bad', 'value': 'javascript:alert(1)'},
                             {'label': 'bad2', 'value': 'http://10.0.0.1/'}, {'label': 'bad3', 'value': '密码: 1'}, 'junk'])
        preview = self.preview({'op': 'preview', 'packet': json.dumps(body)})
        self.assertEqual(preview['packet']['links'], [{'label': 'ok', 'value': 'https://docs.example.com/a'}])
        done = self.preview({'op': 'import', 'token': preview['token'], 'confirmed': True})
        self.assertEqual(done['links'], [{'label': 'ok', 'value': 'https://docs.example.com/a'}])


class LegacyFormatTests(WorkflowCase):
    LEGACY = {'format': 'ai-work/1', 'name': '登录页改造', 'project': 'team', 'zentao': 'https://zt.example/task-view-777.html',
              'requirement': '支持手机号登录', 'acceptance': '输入正确手机号可登录', 'design': '两栏布局', 'evidence': '本地 12 项测试通过',
              'feedback': '请补充错误提示', 'resources': [{'label': '需求', 'value': 'https://zt.example/story-view-88.html'},
                                                        {'label': '坏', 'value': 'javascript:alert(1)'}]}

    def test_legacy_packet_imports_as_requirement_and_development(self):
        preview = workflow.action(self.root, 'handoff', {'op': 'preview', 'packet': json.dumps(self.LEGACY)}, task=self.qa, actor=BOB)
        self.assertEqual(preview['count'], 2)
        self.assertEqual(preview['mismatch'], '')
        body = preview['packet']
        self.assertEqual(body['format'], 'ai-work/2')
        self.assertEqual(body['task'], {'name': '登录页改造', 'project_id': 'team', 'zentao_project_id': '', 'zentao_story_id': '', 'zentao_task_id': '777'})
        self.assertEqual(body['links'], [{'label': '原禅道任务', 'value': 'https://zt.example/task-view-777.html'},
                                         {'label': '需求', 'value': 'https://zt.example/story-view-88.html'}])
        kinds = {item['kind']: item for item in body['artifacts']}
        self.assertEqual(kinds['requirement']['content'], '支持手机号登录\n\n## 验收条件\n输入正确手机号可登录')
        self.assertEqual(kinds['requirement']['data'], {'legacy': True, 'acceptance': '输入正确手机号可登录'})
        self.assertEqual(kinds['development']['content'], '## 设计\n两栏布局\n\n## 自测证据\n本地 12 项测试通过\n\n## 反馈\n请补充错误提示')
        self.assertTrue(all(item['case'] is None for item in body['artifacts']), 'legacy evidence is never a test case')
        done = workflow.action(self.root, 'handoff', {'op': 'import', 'token': preview['token'], 'confirmed': True}, task=self.qa, actor=BOB)
        self.assertEqual(sorted(c['kind'] for c in done['created']), ['development', 'requirement'])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'test'}, who=BOB, on=self.qa)['items'], [])

    def test_legacy_packet_for_another_story_is_flagged(self):
        # The legacy packet carries no story, so a task with a story has nothing to compare and is not flagged.
        preview = workflow.action(self.root, 'handoff', {'op': 'preview', 'packet': json.dumps(self.LEGACY)}, task=self.qa, actor=BOB)
        self.assertEqual(preview['mismatch'], '')
        # A task without a story can only be matched by its ZenTao task number.
        bare = task('zt-778', zentao_story_id='', stage='test', role='qa')
        preview = workflow.action(self.root, 'handoff', {'op': 'preview', 'packet': json.dumps(self.LEGACY)}, task=bare, actor=BOB)
        self.assertEqual(preview['mismatch'], '当前任务未关联禅道需求且任务不一致')
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'handoff', {'op': 'import', 'token': preview['token'], 'confirmed': True},
                          task=bare, actor=BOB)

    def test_legacy_packet_validation(self):
        bad = [dict(self.LEGACY, name=''), dict(self.LEGACY, requirement=7), dict(self.LEGACY, resources='x'),
               dict(self.LEGACY, resources=[{'label': 'a'}]), dict(self.LEGACY, requirement='密码: 1'), dict(self.LEGACY, design='见 /Users/alice/x')]
        for sample in bad:
            with self.subTest(sample=str(sample)[:60]):
                self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'handoff', {'op': 'preview', 'packet': json.dumps(sample)},
                                  task=self.qa, actor=BOB)
        minimal = {'format': 'ai-work/1', 'name': '只有名字'}
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'handoff', {'op': 'preview', 'packet': json.dumps(minimal)},
                          task=self.qa, actor=BOB)
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement'}, who=BOB, on=self.qa)['items'], [])
