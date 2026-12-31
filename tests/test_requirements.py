"""8.0 需求管理：阶段规则（domain.requirements）与本地保存 / 流转 / 拆分动作。

规则与前端 features/requirements/domain.ts 同名同序：需求整体阶段与子任务状态分开；
跳过 UI、退回（需备注）、交接后修改版本、发布关闭全部任务。本地保存不写禅道。
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai_work_tasks.domain import requirements as rules
from ai_work_tasks.integrations.workspace_ai import Runs
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class RequirementRulesTests(unittest.TestCase):
    def test_transition_table_matches_roles_and_skip_ui(self):
        self.assertEqual([o['to'] for o in rules.transitions_for('handoff', 'product', needs_ui=False)], ['dev'])
        self.assertEqual(rules.transitions_for('handoff', 'product', needs_ui=True)[0]['kind'], 'forward')
        self.assertEqual(rules.transitions_for('ui', 'dev'), [])
        self.assertNotIn('ui', [o['to'] for o in rules.transitions_for('acceptance', 'product', needs_ui=False)])
        self.assertEqual([o['action'] for o in rules.transitions_for('acceptance', 'product')],
                         ['验收通过', '退回 UI', '退回研发', '退回测试'])
        self.assertTrue(all(o['needs_note'] for o in rules.transitions_for('qa', 'qa') if o['kind'] == 'reject'))

    def test_apply_transition_validates_role_note_and_tasks(self):
        base = {'id': 'r1', 'stage': 'dev', 'needs_ui': True, 'title': 'x', 'owner': 'a', 'product_id': 'p', 'doc': rules.new_document(),
                'logs': [], 'version': 1}
        tasks = [{'id': 't1', 'kind': 'frontend', 'status': 'doing'}, {'id': 't2', 'kind': 'backend', 'status': 'done'}]
        # Dev tasks not finished → cannot submit for test.
        with self.assertRaises(rules.Rejected):
            rules.apply_transition(base, tasks, {'to': 'qa'}, role='dev', actor='d', time='t')
        tasks[0]['status'] = 'done'
        req, ts = rules.apply_transition(base, tasks, {'to': 'qa'}, role='dev', actor='d', time='t', note='', deliverable='MR')
        self.assertEqual(req['stage'], 'qa')
        self.assertEqual(req['logs'][0]['deliverable'], 'MR')
        # QA may not pass with an open Bug.
        with self.assertRaises(rules.Rejected):
            rules.apply_transition(req, ts, {'to': 'acceptance', 'open_bugs': True}, role='qa', actor='q', time='t')
        # Rejection needs a note and reopens the dev tasks.
        with self.assertRaises(rules.Rejected):
            rules.apply_transition(req, ts, {'to': 'dev'}, role='qa', actor='q', time='t', note='')
        back, reopened = rules.apply_transition(req, ts, {'to': 'dev'}, role='qa', actor='q', time='t', note='弱网失败')
        self.assertEqual(back['stage'], 'dev')
        self.assertTrue(back['rejected'])
        self.assertEqual([t['status'] for t in reopened], ['reopened', 'reopened'])
        # Publishing closes every child task.
        done, closed = rules.apply_transition(dict(back, stage='release'), [dict(t, status='reopened') for t in reopened],
                                              {'to': 'done'}, role='product', actor='p', time='t')
        self.assertEqual({t['status'] for t in closed}, {'done'})

    def test_submit_checks_and_version_after_handoff(self):
        empty = {'title': '', 'owner': '', 'product_id': '', 'doc': rules.new_document(), 'stage': 'draft', 'logs': []}
        self.assertIn('需求名称', rules.missing_for_submit(empty, 'review'))
        full = dict(empty, title='告警筛选', owner='林晓', product_id='gridview', needs_ui=True,
                    doc={**rules.new_document(), 'background': 'b', 'goal': 'g', 'scenarios': 's', 'features': 'f', 'pages': 'p',
                         'rules': 'r', 'exceptions': 'e', 'acceptance': 'a'})
        self.assertEqual(rules.missing_for_submit(full, 'handoff'), [])
        minimal = dict(full, doc={'features': '功能', 'acceptance': '验收'})
        self.assertEqual(rules.missing_for_submit(minimal, 'handoff'), [])
        self.assertIn('验收条件', rules.missing_for_submit(dict(minimal, doc={'features': '功能'}), 'handoff'))
        self.assertEqual(rules.missing_for_submit(dict(full, needs_ui=False), 'handoff'), [])
        handed = dict(full, stage='dev', version=1, updated_at='2026-12-30T09:00:00')
        edited = rules.edit_after_handoff(handed, dict(full['doc'], acceptance='新验收'), by='林晓', time='2026-12-31T10:00:00')
        self.assertEqual(edited['version'], 2)
        self.assertEqual(edited['revisions'][0]['doc']['acceptance'], 'a')
        self.assertIn('v2', edited['logs'][0]['note'])
        # Draft edits are not versioned.
        draft_edit = rules.edit_after_handoff(dict(full, stage='draft', version=1), dict(full['doc'], goal='g2'), by='x', time='t')
        self.assertEqual(draft_edit['version'], 1)

    def test_bucket_split_and_code(self):
        self.assertEqual(rules.bucket_of({'stage': 'review'}, '2026-12-30'), 'review')
        self.assertEqual(rules.bucket_of({'stage': 'dev', 'due': '2026-12-01'}, '2026-12-30'), 'due')
        self.assertEqual(rules.bucket_of({'stage': 'done', 'due': '2026-12-01'}, '2026-12-30'), '')
        self.assertEqual(rules.bucket_of({'stage': 'ui', 'rejected': True}, '2026-12-30'), 'rejected')
        rows = rules.validate_split([{'kind': 'ui', 'title': '设计', 'owner': 'u', 'estimate': 16},
                                     {'kind': 'backend', 'title': '接口', 'owner': 'b', 'dependsOn': ['x']}], needs_ui=False)
        self.assertEqual([r['kind'] for r in rows], ['backend'])
        with self.assertRaises(rules.Rejected):
            rules.validate_split([{'kind': 'backend', 'title': '', 'owner': 'b'}], needs_ui=True)
        self.assertEqual(rules.next_code([{'code': 'REQ-003'}, {'code': 'REQ-010'}]), 'REQ-011')


class RequirementActionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        probe = patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('in', ''))
        probe.start(); self.addCleanup(probe.stop)
        gate = patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict', return_value=dict(ok=True, reason='', path='', fix=''))
        gate.start(); self.addCleanup(gate.stop)
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.ws.action('role', {'role': 'product'})
        # First-run gate: both services configured through external credential files (no keyring).
        (self.root / 'login.md').write_text('## 登录地址\nhttp://zentao.example.test\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
        (self.root / 'token.txt').write_text('mock-token\n', encoding='utf-8')
        atomic(self.root / 'local.json', json_text({'zentao_url': 'http://zentao.example.test', 'zentao_account': 'alice', 'zentao_login_file': 'login.md',
                                                   'gitlab_url': 'http://gitlab.example.test:6883', 'gitlab_account': 'alice', 'gitlab_token_file': 'token.txt'}))

    def call(self, action, **params):
        return self.ws.action(action, {'role': 'product', **params})

    def doc(self, **extra):
        return {**rules.new_document(), 'background': 'b', 'goal': 'g', 'scenarios': 's', 'features': 'f', 'pages': 'p',
                'rules': 'r', 'exceptions': 'e', 'acceptance': 'a', 'attachments': 'https://www.figma.com/design/x', **extra}

    def workstation(self, role, **extra):
        # A new operator receives the same fixture. Never change role via a client-side preview.
        atomic(self.root / 'workspace.json', json_text(dict(self.ws.read(), role=role, **extra)))

    def test_locked_roles_work_through_design_bug_return_regression_and_acceptance(self):
        req = self.call('requirements-save', title='地图', owner='张三', product_id='p', doc=self.doc())['requirement']
        rid = req['id']

        def write(role, action, **params):
            nonlocal req
            before = req['updated_at']
            snapshot = self.call('requirements-' + action, role=role, id=rid, actor='伪造姓名',
                                 expected_updated_at=before, **params)
            req = snapshot['requirement']
            self.assertNotEqual(before, req['updated_at'])
            self.assertEqual(req['logs'][0]['actor'], 'alice')
            self.assertEqual(snapshot, self.call('requirements-get', role=role, id=rid))
            return snapshot

        tasks = [dict(id=kind, kind=kind, title=kind, owner='alice' if kind == 'frontend' else '小张') for kind in ('ui', 'frontend', 'test')]
        write('product', 'split', tasks=tasks)
        for stage in ('review', 'handoff', 'ui'):
            write('product', 'transition', to=stage)
        self.workstation('ui')
        with self.assertRaises(ValueError):
            write('ui', 'task', task_id='frontend', status='done')
        for link in ('', 'javascript:alert(1)', 'https://user:secret@demo.test/'):
            with self.assertRaises(ValueError):
                write('ui', 'task', task_id='ui', status='done', deliverable=link)
        write('ui', 'task', task_id='ui', status='doing')
        design = write('ui', 'task', task_id='ui', status='done', deliverable='https://design.test/map', version='v2')
        self.assertEqual(design['tasks'][0]['deliverables'][0]['version'], 'v2')
        write('ui', 'transition', to='dev')
        self.workstation('dev')
        write('dev', 'task', task_id='frontend', status='done', deliverable='开发完成')
        write('dev', 'transition', to='qa', note='验证缩放功能')
        self.workstation('qa')
        case = write('qa', 'case', task_id='test', title='缩放', status='fail', expected='可缩放')['cases'][0]
        write('qa', 'task', task_id='test', status='done')
        with self.assertRaisesRegex(ValueError, '用例'):
            write('qa', 'transition', to='acceptance')
        bug = write('qa', 'bug', op='add', title='缩放失败', task_id='test', severity=2)['bugs'][0]
        with self.assertRaises(ValueError):
            write('qa', 'bug', op='resolve', bug_id=bug['id'])
        for passed in (False, True):
            result = write('qa', 'transition', to='dev', note='缩放仍有异常')
            self.assertEqual(result['tasks'][1]['status'], 'reopened')
            self.workstation('dev')
            write('dev', 'task', task_id='frontend', status='done', deliverable='开发完成')
            with self.assertRaisesRegex(ValueError, '修复'):
                write('dev', 'transition', to='qa', note='验证缩放功能')
            write('dev', 'bug', op='resolve', bug_id=bug['id'])
            write('dev', 'transition', to='qa', note='验证缩放功能')
            self.workstation('qa')
            saved = write('qa', 'case', case_id=case['id'], status='pass' if passed else 'fail', actual='已执行')
            self.assertEqual(saved['cases'][0]['expected'], '可缩放')
            write('qa', 'task', task_id='test', status='done')
            with self.assertRaisesRegex(ValueError, 'Bug'):
                write('qa', 'transition', to='acceptance')
            result = write('qa', 'bug', op='pass' if passed else 'fail', bug_id=bug['id'])
            self.assertEqual(result['bugs'][0]['status'], 'closed' if passed else 'active')
        write('qa', 'transition', to='acceptance')
        self.workstation('product')
        write('product', 'transition', to='release')
        write('product', 'transition', to='done')

    def test_optimistic_conflict_role_gate_and_archived_children(self):
        record = dict(title='缓存', product_id='p', owner='张三', needs_ui=False, doc=self.doc())
        created = self.call('requirements-save', **record)['requirement']
        ident = created['id']
        row = dict(kind='frontend', owner='张三', title='列表', id='fe')
        self.call('requirements-split', id=ident, tasks=[row], expected_updated_at=created['updated_at'])
        with self.assertRaises(FileExistsError):
            self.call('requirements-save', id=ident, expected_updated_at=created['updated_at'], **record)
        self.call('requirements-archive', id=ident, archived=True)
        self.assertFalse(self.call('requirements-list')['tasks'])
        self.assertEqual(self.call('requirements-list', archived=True)['tasks'][0]['id'], 'fe')
        with self.assertRaisesRegex(ValueError, '归档'):
            self.call('requirements-save', id=ident, **record)
        self.call('requirements-archive', id=ident, archived=False)
        original = self.ws.requirements_path.read_bytes()
        for role in ('ui', 'dev', 'qa'):
            self.workstation(role)
            for op in ('save', 'split', 'archive'):
                with self.assertRaisesRegex(ValueError, '产品经理'):
                    self.call('requirements-' + op, role=role, id=ident, tasks=[row], **record)
            with self.assertRaises(FileExistsError):
                self.call('requirements-save', id=ident, **record)
            with self.assertRaises(ValueError):
                self.call('requirements-task', id=ident, role=role, task_id='fe', status='done')
        self.workstation('admin')
        with self.assertRaises(FileExistsError):
            self.call('requirements-list', role='admin')
        self.assertEqual(self.ws.requirements_path.read_bytes(), original)

    def test_profile_hierarchy_legacy_records_and_no_cross_requirement_changes(self):
        self.workstation('product', profiles={'p': {'id': 'p'}, 'x': {'id': 'x'}, 's': {'id': 's', 'parent_id': 'p'}})
        atomic(self.ws.requirements_path, json_text({'requirements': [], 'other': '保留'}))
        with self.assertRaisesRegex(ValueError, '产品下'):
            self.call('requirements-save', title='列表', product_id='x', project_id='s')
        ids = []
        for title in ('列表', '地图'):
            row = self.call('requirements-save', title=title, owner='张三', doc=self.doc(), product_id='p',
                            project_id='s', needs_ui=False)['requirement']
            ident = row['id']
            ids.append(ident)
            self.call('requirements-split', id=ident, tasks=[dict(id='fe', title=title, kind='frontend', owner='alice')])
            for to in ('review', 'handoff', 'dev'):
                self.call('requirements-transition', id=ident, to=to)
        self.workstation('dev')
        self.call('requirements-task', id=ids[0], role='dev', task_id='fe', status='done', deliverable='已实现')
        self.assertEqual(self.call('requirements-get', role='dev', id=ids[1])['tasks'][0]['status'], 'pending')
        self.workstation('product')
        with self.assertRaisesRegex(ValueError, '已有处理记录'):
            self.call('requirements-split', id=ids[0], tasks=[])
        self.assertEqual(self.ws.requirements_read()['other'], '保留')

    def test_split_cycle_or_disabling_existing_design_preserves_previous_work(self):
        req = self.call('requirements-save', title='迭代', needs_ui=True)['requirement']
        design = dict(id='u', kind='ui', title='设计', owner='a')
        frontend = dict(id='f', kind='frontend', title='研发', owner='b', depends_on=['u'])
        self.call('requirements-split', id=req['id'], tasks=[design, frontend])
        before = self.ws.requirements_path.read_bytes()
        with self.assertRaisesRegex(ValueError, '循环依赖'):
            self.call('requirements-split', id=req['id'], tasks=[dict(design, depends_on=['f']), frontend])
        with self.assertRaisesRegex(ValueError, '移除 UI'):
            self.call('requirements-save', id=req['id'], title='迭代', needs_ui=False)
        self.assertEqual(self.ws.requirements_path.read_bytes(), before)

    def test_save_split_and_walk_the_whole_flow(self):
        saved = self.call('requirements-save', id='', title='告警列表支持按级别筛选', owner='林晓', product_id='gridview', project_id='v16',
                          source='客户反馈', due='2027-01-08', priority=2, needs_ui=True, doc=self.doc())['requirement']
        self.assertEqual(saved['code'], 'REQ-001')
        self.assertEqual(saved['stage'], 'draft')
        rid = saved['id']
        listed = self.call('requirements-list', bucket='incomplete')['requirements']
        self.assertEqual([r['id'] for r in listed], [rid])
        # draft → review → handoff (document complete) → ui (needs UI).
        req = self.call('requirements-transition', id=rid, to='review')['requirement']
        self.assertEqual(req['stage'], 'review')
        req = self.call('requirements-transition', id=rid, to='handoff')['requirement']
        self.assertEqual(req['stage'], 'handoff')
        with self.assertRaises(ValueError):
            self.call('requirements-transition', id=rid, to='dev')  # needs UI: only 交接 UI 设计 is allowed
        # Split into 4 tasks, then hand off to UI.
        split = self.call('requirements-split', id=rid, tasks=[
            {'id': 'ui', 'kind': 'ui', 'title': 'UI 设计', 'owner': '陈默', 'estimate': 16},
            {'id': 'fe', 'kind': 'frontend', 'title': '前端', 'owner': '赵一', 'estimate': 16, 'dependsOn': ['ui']},
            {'id': 'be', 'kind': 'backend', 'title': '后端', 'owner': '孙敏', 'estimate': 12},
            {'id': 'qa', 'kind': 'test', 'title': '测试', 'owner': '周琪', 'estimate': 8, 'dependsOn': ['fe', 'be']}])['tasks']
        self.assertEqual([t['id'] for t in split], ['ui', 'fe', 'be', 'qa'])
        req = self.call('requirements-transition', id=rid, to='ui')['requirement']
        self.assertEqual(req['stage'], 'ui')
        # Editing after handoff bumps the version and keeps the previous document.
        req = self.call('requirements-save', id=rid, title=req['title'], owner='林晓', product_id='gridview', project_id='v16', source='客户反馈',
                        due='2027-01-08', priority=2, needs_ui=True, doc=self.doc(acceptance='新验收'))['requirement']
        self.assertEqual(req['version'], 2)
        self.assertEqual(req['revisions'][0]['doc']['acceptance'], 'a')
        # UI task unfinished blocks 提交设计 (the UI role owns that step; the product role cannot do it).
        with self.assertRaises(ValueError):
            self.call('requirements-transition', id=rid, to='dev')
        # The UI designer finishes the design task and hands the requirement over (same rule, UI role).
        data = self.ws.requirements_read()
        for t in data['tasks']:
            if t['kind'] == 'ui':
                t['status'] = 'done'
        current = next(r for r in data['requirements'] if r['id'] == rid)
        updated, tasks = rules.apply_transition(current, [t for t in data['tasks'] if t.get('req_id') == rid],
                                                {'to': 'dev'}, role='ui', actor='陈默', time='2026-12-31T11:00:00',
                                                deliverable='https://www.figma.com/design/x')
        data['requirements'] = [updated if r['id'] == rid else r for r in data['requirements']]
        data['tasks'] = [t for t in data['tasks'] if t.get('req_id') != rid] + tasks
        atomic(self.root / '需求.json', json_text(data))
        req = self.call('requirements-get', id=rid)['requirement']
        self.assertEqual(req['stage'], 'dev')
        self.assertEqual(req['logs'][0]['role'], 'ui')
        self.assertEqual(req['logs'][0]['deliverable'], 'https://www.figma.com/design/x')
        # Rejection needs a note; with one, it reopens dev tasks.
        with self.assertRaises(ValueError):
            self.call('requirements-transition', id=rid, to='dev', note='')
        got = self.call('requirements-get', id=rid)
        self.assertEqual(len(got['tasks']), 4)
        # Archive / restore and listing.
        self.call('requirements-archive', id=rid, archived=True)
        self.assertEqual(self.call('requirements-list')['requirements'], [])
        self.assertEqual(len(self.call('requirements-list', archived=True)['requirements']), 1)

    def test_backend_only_requirement_skips_ui_and_split_drops_ui_task(self):
        saved = self.call('requirements-save', id='', title='节点详情导出诊断包', owner='林晓', product_id='gridview', project_id='v16',
                          needs_ui=False, doc=self.doc(attachments=''))['requirement']
        rid = saved['id']
        for to in ('review', 'handoff', 'dev'):
            saved = self.call('requirements-transition', id=rid, to=to)['requirement']
        self.assertEqual(saved['stage'], 'dev')
        split = self.call('requirements-split', id=rid, tasks=[
            {'kind': 'ui', 'title': 'UI', 'owner': '陈默'}, {'kind': 'backend', 'title': '后端', 'owner': '孙敏'}])['tasks']
        self.assertEqual([t['kind'] for t in split], ['backend'])

    def test_role_gate_and_errors(self):
        with self.assertRaises(FileExistsError):
            self.ws.action('requirements-list', dict(role='dev'))
        with self.assertRaises(ValueError):
            self.call('requirements-save', id='', title='x', owner='林晓', product_id='gridview', project_id='v16', priority=9, doc=self.doc())
        with self.assertRaises(FileNotFoundError):
            self.call('requirements-get', id='nope')


if __name__ == '__main__':
    unittest.main()
