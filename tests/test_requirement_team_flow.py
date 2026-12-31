"""Two real, role-locked local workspaces and a temporary, shared team mount."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai_work_tasks.domain.requirements import DOC_SECTIONS
from ai_work_tasks.integrations.workspace_ai import Runs
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class RequirementTeamFlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.share = self.root / 'team'
        self.share.mkdir()
        for probe in (
                patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('in', '')),
                patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict',
                      return_value=dict(ok=True, reason='', path='', fix='')),
                patch('ai_work_tasks.core.workspace_connections.ZenTao',
                      side_effect=AssertionError('Team-only operations must never contact ZenTao'))):
            probe.start()
            self.addCleanup(probe.stop)
        self.product = self.device('product', 'alice')
        self.designer = self.device('ui', 'bob')

    def device(self, role, account):
        root = self.root / account
        root.mkdir()
        ws = Workspace(root, Runs())
        self.addCleanup(ws.runs.cancel)
        ws.action('role', {'role': role})
        site = 'https://zentao.example.test'
        (root / 'login.md').write_text(f'## 登录地址\n{site}\n\n## 账号\n{account}\n\n## 密码\ntest\n', encoding='utf-8')
        (root / 'token.txt').write_text('test', encoding='utf-8')
        atomic(root / 'local.json', json_text(dict(zentao_url=site, zentao_account=account, zentao_login_file='login.md',
                                                   gitlab_url='https://gitlab.example.test', gitlab_account=account,
                                                   gitlab_token_file='token.txt')))
        pid, eid = account + '-product', account + '-node'
        profiles = {pid: dict(id=pid, product_id='59', project='监控平台'),
                    eid: dict(id=eid, parent_id=pid, zentao_id='831', project='迭代 V1')}
        atomic(ws.path, json_text(dict(ws.read(), profiles=profiles)))

        def call(action, req=None, **extra):
            body = {'role': role}
            if req is not None:
                body.update(id=req['id'], expected_updated_at=req['updated_at'])
            return ws.action('requirements-' + action, {**body, **extra})
        return call

    def connect(self, device):
        return device('team-set', directory=str(self.share), confirm=True)

    def prepare(self):
        self.connect(self.product)
        self.connect(self.designer)
        created = self.product('save', title='变更记录', product_id='alice-product', project_id='alice-node',
                               doc={field: '内容' for field in DOC_SECTIONS}, owner='alice')['requirement']
        task = dict(id='ui1', kind='ui', title='交互稿', owner='bob')
        req = self.product('split', created, tasks=[task])['requirement']
        for stage in ('review', 'handoff', 'ui'):
            req = self.product('transition', req, to=stage)['requirement']
        return req

    def test_explicit_share_design_delivery_and_stale_writer(self):
        req = self.prepare()
        self.product('save', title='未共享草稿', product_id='alice-product')
        with self.assertRaises(ValueError):
            self.product('team-share', req)
        self.assertEqual(self.designer('team-refresh')['requirements'], [])
        listed = self.product('team-share', req, confirm=True)
        local = next(r for r in listed['requirements'] if r['id'] == req['id'])
        self.assertEqual((local['remote_product_id'], local['remote_project_id']), ('59', '831'))
        received = self.designer('team-refresh')
        [peer] = received['requirements']
        self.assertEqual((peer['product_id'], peer['project_id']), ('bob-product', 'bob-node'))
        self.assertEqual(peer['team_revision'], local['team_revision'])
        self.assertEqual(received['tasks'][0]['owner'], 'bob')
        with self.assertRaises(ValueError):
            self.designer('team-share', peer, confirm=True)
        with self.assertRaises(FileExistsError):
            self.designer('archive', peer, archived=True, role='product')
        done = self.designer('task', peer, task_id='ui1', status='done', deliverable='https://example.test/draft',
                             version='V1')
        self.assertNotEqual(done['requirement']['team_revision'], local['team_revision'])
        with self.assertRaises(FileExistsError):
            self.product('archive', local, archived=True)
        self.designer('transition', done['requirement'], to='dev')
        self.product('team-refresh')
        snapshot = self.product('get', local)
        self.assertEqual(snapshot['requirement']['stage'], 'dev')
        self.assertEqual(snapshot['requirement']['product_id'], 'alice-product')
        self.assertEqual(snapshot['requirement']['logs'][0]['actor'], 'bob')
        self.assertEqual(snapshot['tasks'][0]['deliverables'][0]['version'], 'V1')
        self.assertFalse(snapshot['requirement'].get('archived'))
        self.product('archive', snapshot['requirement'], archived=True)
        [archived] = self.designer('team-refresh')['requirements']
        self.assertTrue(archived['archived'])
        self.assertEqual(self.designer('list')['requirements'], [])
        self.product('archive', archived, archived=False)
        self.assertFalse(self.designer('team-refresh')['requirements'][0]['archived'])

    def test_offline_retains_cache_disconnect_hides_rows_and_children(self):
        with self.assertRaises(ValueError):
            self.product('team-set', directory=str(self.share))
        req = self.prepare()
        self.product('team-share', req, confirm=True)
        [old] = self.designer('team-refresh')['requirements']
        disconnected = self.root / 'unmounted'
        self.share.rename(disconnected)
        cached = self.designer('team-refresh')
        self.assertFalse(cached['sync']['online'])
        self.assertTrue(cached['sync']['warnings'])
        self.assertEqual(cached['requirements'], [old])
        self.assertEqual(cached['tasks'][0]['status'], 'pending')
        with self.assertRaises(ValueError):
            self.designer('task', old, task_id='ui1', status='doing')
        self.assertFalse(self.share.exists())
        self.assertEqual(self.designer('get', old)['tasks'][0]['status'], 'pending')
        disconnected.rename(self.share)
        self.assertTrue(self.designer('team-refresh')['sync']['online'])
        disabled = self.designer('team-set', directory='', confirm=True)
        self.assertFalse(disabled['sync']['enabled'])
        for field in ('requirements', 'tasks', 'cases', 'bugs'):
            self.assertFalse(disabled[field])
        with self.assertRaises(FileNotFoundError):
            self.designer('get', old)
        with self.assertRaises(FileNotFoundError):
            self.designer('task', old, task_id='ui1', status='doing')
        with self.assertRaises(FileNotFoundError):
            self.designer('task', old, id=' ' + old['id'], task_id='ui1', status='doing')
        other = self.root / 'another-team'
        other.mkdir()
        self.assertFalse(self.designer('team-set', directory=str(other), confirm=True)['requirements'])
        self.assertEqual(self.connect(self.designer)['requirements'], [old])
