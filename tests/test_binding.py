"""Mandatory dual-account binding with loopback GitLab and ZenTao only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from ai_work_tasks import binding
from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.admin_session import AccessDenied
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs
from bind_fixture import FakeVault, bind_company, bind_open, start_bind_zentao, start_gitlab_user
from company_fixture import authorized_workspace, install
from test_workspace import serving


class BindingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.addCleanup(binding.invalidate, self.root)

    def workspace(self):
        ws = Workspace(self.root, Runs())
        self.addCleanup(ws.runs.cancel)
        return ws

    def test_first_visit_without_binding_hides_workspace_and_blocks_direct_routes(self):
        (self.root / 'workspace.json').write_text(json.dumps(dict(
            role='dev', tasks={'local-1': dict(id='local-1', name='旧任务')})), encoding='utf-8')
        with serving(TaskServer(0, self.root)) as server:
            with urlopen(server.address + '/workspace', timeout=3) as response:
                self.assertIn(b'workspace.js', response.read())
            first = json.loads(urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())
            self.assertFalse(first['binding']['ready'])
            self.assertEqual((first['role'], first['tasks'], first['directory']), ('', [], ''))
            self.assertNotIn('旧任务', json.dumps(first))
            self.assertNotIn('mock', json.dumps(first).lower())
            for path in ('/daily/tasks', '/api/work-tasks', '/api/workspace/attachment?key=x&id=a',
                         '/api/workspace/detail'):
                with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                    if path.endswith('detail'):
                        urlopen(Request(server.address + path, data=b'{"key":"local-1"}',
                                        headers={'X-Notebook-Token': first['token']}), timeout=3)
                    else:
                        urlopen(server.address + path, timeout=3)
                self.assertEqual(error.exception.code, 403)
            req = Request(server.address + '/api/workspace/role', data=b'{"role":"dev"}',
                          headers={'X-Notebook-Token': first['token']})
            with self.assertRaises(HTTPError) as error:
                urlopen(req, timeout=3)
            self.assertEqual(error.exception.code, 403)
        saved = json.loads((self.root / 'workspace.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['tasks']['local-1']['name'], '旧任务')

    def test_single_account_wrong_password_and_mismatch_cannot_unlock(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        env = patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                         WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1')
        env.start()
        self.addCleanup(env.stop)
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=gitlab.url, gitlab_account='alice')), encoding='utf-8')
        binding.ensure(self.root, live=True)
        self.assertFalse(binding.ready(self.root))
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=gitlab.url, gitlab_account='alice',
            zentao_url=zentao.url, zentao_account='alice')), encoding='utf-8')
        zentao.login_fail = True
        binding.verify(self.root)
        self.assertFalse(binding.ready(self.root))
        zentao.login_fail = False
        gitlab.user['username'] = 'bob'
        binding.verify(self.root)
        self.assertFalse(binding.ready(self.root))
        gitlab.user['username'] = 'alice'
        binding.verify(self.root)
        self.assertTrue(binding.ready(self.root))
        ws = self.workspace()
        ws.action('role', dict(role='dev'))
        self.assertEqual(ws.state(summary=True)['role'], 'dev')

    def test_restart_reuses_credentials_and_revocation_relocks(self):
        gitlab, zentao = bind_open(self, self.root)
        with serving(TaskServer(0, self.root)) as server:
            state = json.loads(urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())
            self.assertTrue(state['binding']['ready'])
        binding.invalidate(self.root)
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                        WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            with serving(TaskServer(0, self.root)) as server:
                state = json.loads(urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())
                self.assertTrue(state['binding']['ready'])
                gitlab.user_status = 401
                gitlab.tokens.clear()
                req = Request(server.address + '/api/workspace/binding-verify', data=b'{}',
                              headers={'X-Notebook-Token': server.token})
                with urlopen(req, timeout=3) as response:
                    self.assertFalse(json.load(response)['binding']['ready'])
                with self.assertRaises(HTTPError) as error:
                    urlopen(server.address + '/api/work-tasks', timeout=3)
                self.assertEqual(error.exception.code, 403)

    def test_oauth_callback_rejects_bad_state_and_accepts_pkce(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=gitlab.url, gitlab_account='alice', gitlab_oauth_client_id='public-client',
            zentao_url=zentao.url, zentao_account='alice')), encoding='utf-8')
        secrets = {}
        with patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', WORK_TASK_GITLAB_TOKEN='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault') as vault:
            vault.return_value.set_password.side_effect = lambda key, account, value: secrets.update({(key, account): value})
            vault.return_value.get_password.side_effect = lambda key, account: secrets.get((key, account))
            with serving(TaskServer(0, self.root)) as server:
                token = server.token
                started = json.loads(urlopen(Request(
                    server.address + '/api/workspace/binding-oauth-start',
                    data=json.dumps({'redirect_uri': server.address + '/oauth/gitlab/callback'}).encode(),
                    headers={'X-Notebook-Token': token}), timeout=3).read())
                self.assertIn('/oauth/authorize?', started['url'])
                self.assertNotIn('secret', started['url'])
                with self.assertRaises(HTTPError) as error:
                    urlopen(server.address + '/oauth/gitlab/callback?code=x&state=forged', timeout=3)
                self.assertEqual(error.exception.code, 400)
                query = parse_qs(urlparse(started['url']).query)
                gitlab.challenge_to_verifier[query['code_challenge'][0]] = binding.OAUTH[started['state']]['verifier']
                redirected = urlopen(started['url'], timeout=3)
                self.assertEqual(urlparse(redirected.geturl()).path, '/workspace')
                self.assertEqual(urlparse(redirected.geturl()).netloc, urlparse(server.address).netloc)
                # Followed GitLab authorize -> local callback -> workspace.
                self.assertTrue(binding.ready(self.root))
                self.assertTrue(json.loads(
                    urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())['binding']['ready'])
                replay = Request(server.address + '/oauth/gitlab/callback?code=code-1&state=' + started['state'])
                with self.assertRaises(HTTPError):
                    urlopen(replay, timeout=3)
            dumped = json.dumps(list(secrets.values()))
            self.assertNotIn('oauth-access-token', (self.root / 'local.json').read_text(encoding='utf-8'))
            self.assertTrue(secrets)
            self.assertIn('oauth-access-token', dumped)

    def test_company_mode_locks_mapped_zentao_and_admin_cannot_use_employee_bypass(self):
        site = install(self, self.root)
        bind_company(self, self.root, site)
        ws = self.workspace()
        self.assertEqual(ws.state()['identity']['zentao_account'], 'alice-zt')
        self.assertTrue(ws.state()['binding']['ready'])
        with self.assertRaises(AccessDenied):
            ws.action('role', dict(role='admin'))
        with serving(TaskServer(0, self.root)) as server:
            req = Request(server.address + '/api/workspace/admin-overview', data=b'{"role":"admin"}',
                          headers={'X-Notebook-Token': server.token})
            with self.assertRaises(HTTPError) as error:
                urlopen(req, timeout=3)
            self.assertEqual(error.exception.code, 403)

    def test_offline_first_use_cannot_bypass_and_existing_marker_keeps_data(self):
        (self.root / 'workspace.json').write_text(json.dumps(dict(role='dev', tasks={})), encoding='utf-8')
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url='http://127.0.0.1:1', gitlab_account='alice',
            zentao_url=zentao.url, zentao_account='alice')), encoding='utf-8')
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                        WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            binding.verify(self.root)
            self.assertFalse(binding.ready(self.root))
        bind_open(self, self.root, gitlab=gitlab, zentao=zentao, zentao_url=zentao.url)
        self.assertTrue(binding.ready(self.root))
        before = (self.root / 'workspace.json').read_text(encoding='utf-8')
        gitlab.user_status = 503
        binding.verify(self.root)
        self.assertTrue((self.root / 'workspace.json').read_text(encoding='utf-8') == before)
        self.assertTrue(binding.ready(self.root))

    def test_admin_entry_requires_live_dual_account_binding(self):
        site = install(self, self.root)
        from ai_work_tasks import admin_session
        with self.assertRaises(AccessDenied):
            admin_session.initialize(self.root, 'test passphrase')
        with self.assertRaises(AccessDenied):
            Workspace(self.root, Runs(), admin_password='test passphrase')
        with self.assertRaises(AccessDenied):
            TaskServer(0, self.root, admin_password='test passphrase')
        bind_company(self, self.root, site)
        admin = authorized_workspace(self, self.root, site=site)
        self.assertEqual(admin.state()['role'], 'admin')
        self.assertTrue(binding.ready(self.root))
        self.assertEqual(admin.state()['tasks'], [])
        source = Path(__file__).resolve().parents[1] / 'ai_work_tasks' / 'workspace.js'
        script = source.read_text(encoding='utf-8')
        self.assertNotIn('admin-zone', script)
        self.assertNotIn('data-role="admin"', script)

    def test_failed_rebind_keeps_original_credentials_config_and_owner(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        vault = FakeVault()
        (self.root / 'workspace.json').write_text(json.dumps(dict(role='dev', tasks={})), encoding='utf-8')
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', WORK_TASK_ZENTAO_PASSWORD='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            saved = binding.save(self.root, dict(
                gitlab_url=gitlab.url, gitlab_account='alice', gitlab_token='mock-gitlab-token',
                zentao_url=zentao.url, zentao_account='alice', zentao_password='mock'))
            self.assertTrue(saved['ready'])
            before_local = (self.root / 'local.json').read_text(encoding='utf-8')
            before_vault = dict(vault.data)
            before_owner = (self.root / '.company' / 'workspace-owner.json').read_text(encoding='utf-8')
            failed = binding.save(self.root, dict(gitlab_token='bad'))
            self.assertFalse(failed['ready'])
            self.assertFalse(binding.ready(self.root))
            self.assertEqual((self.root / 'local.json').read_text(encoding='utf-8'), before_local)
            self.assertEqual(vault.data, before_vault)
            self.assertEqual((self.root / '.company' / 'workspace-owner.json').read_text(encoding='utf-8'),
                             before_owner)
            self.assertNotIn('bad', json.dumps(list(vault.data.values())))
            self.assertNotIn('mock-gitlab-token', before_local)
            ws = self.workspace()
            self.assertEqual(ws.state(summary=True)['tasks'], [])
            self.assertFalse(ws.state()['binding']['ready'])

    def test_oauth_without_prefilled_username_verifies_user_then_zentao_step(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=gitlab.url, gitlab_oauth_client_id='public-client')), encoding='utf-8')
        vault = FakeVault()
        with patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='', WORK_TASK_GITLAB_TOKEN='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            with serving(TaskServer(0, self.root)) as server:
                started = json.loads(urlopen(Request(
                    server.address + '/api/workspace/binding-oauth-start',
                    data=json.dumps({'redirect_uri': 'http://127.0.0.1:9/oauth/gitlab/callback'}).encode(),
                    headers={'X-Notebook-Token': server.token}), timeout=3).read())
                query = parse_qs(urlparse(started['url']).query)
                self.assertEqual(query['redirect_uri'][0], server.address + '/oauth/gitlab/callback')
                gitlab.challenge_to_verifier[query['code_challenge'][0]] = binding.OAUTH[started['state']]['verifier']
                redirected = urlopen(started['url'], timeout=3)
                self.assertEqual(urlparse(redirected.geturl()).path, '/workspace')
                status = json.loads(urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())
                self.assertFalse(status['binding']['ready'])
                self.assertEqual(status['binding']['gitlab_account'], 'alice')
                self.assertEqual(status['binding']['status'], 'zentao_required')
                self.assertEqual(json.loads((self.root / 'local.json').read_text())['gitlab_account'], 'alice')
                self.assertTrue(any(bearer and not private for private, bearer in gitlab.auth_headers))
                self.assertFalse(any(private and bearer for private, bearer in gitlab.auth_headers))
                saved = json.loads(urlopen(Request(
                    server.address + '/api/workspace/binding-save',
                    data=json.dumps(dict(zentao_url=zentao.url, zentao_account='alice',
                                         zentao_password='mock')).encode(),
                    headers={'X-Notebook-Token': server.token}), timeout=3).read())
                self.assertTrue(saved['ready'])
            self.assertNotIn('oauth-access-token', (self.root / 'local.json').read_text(encoding='utf-8'))
            self.assertIn('oauth-access-token', vault.data.values())

    def test_oauth_rejects_mismatched_prefilled_account(self):
        gitlab = start_gitlab_user(self)
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=gitlab.url, gitlab_account='bob', gitlab_oauth_client_id='public-client')), encoding='utf-8')
        vault = FakeVault()
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            with serving(TaskServer(0, self.root)) as server:
                started = json.loads(urlopen(Request(
                    server.address + '/api/workspace/binding-oauth-start',
                    data=b'{}', headers={'X-Notebook-Token': server.token}), timeout=3).read())
                query = parse_qs(urlparse(started['url']).query)
                gitlab.challenge_to_verifier[query['code_challenge'][0]] = binding.OAUTH[started['state']]['verifier']
                with self.assertRaises(HTTPError) as error:
                    urlopen(started['url'], timeout=3)
                self.assertEqual(error.exception.code, 400)
                self.assertFalse(binding.ready(self.root))
                self.assertFalse(vault.data)

    def test_deleted_zentao_password_cannot_unlock_offline_from_marker(self):
        gitlab, zentao = bind_open(self, self.root, verify=False)
        with serving(TaskServer(0, self.root)) as server:
            self.assertTrue(json.loads(
                urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())['binding']['ready'])
            logins = len([item for item in zentao.posts if item[0] == '/user-login.html'])
            self.assertEqual(logins, 1)
        gitlab.user_status = 503
        with patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='', WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                        no_proxy='127.0.0.1'):
            binding.verify(self.root)
            self.assertFalse(binding.ready(self.root))
            self.assertFalse(binding.public_status(self.root)['ready'])
            with serving(TaskServer(0, self.root)) as server:
                state = json.loads(urlopen(server.address + '/api/workspace?summary=1', timeout=3).read())
                self.assertFalse(state['binding']['ready'])
                self.assertEqual(state['tasks'], [])
                with self.assertRaises(HTTPError) as error:
                    urlopen(server.address + '/api/work-tasks', timeout=3)
                self.assertEqual(error.exception.code, 403)

    def test_owner_mismatch_includes_site_and_incomplete_owner_is_not_a_new_directory(self):
        gitlab, zentao = bind_open(self, self.root)
        owner_path = self.root / '.company' / 'workspace-owner.json'
        owner = json.loads(owner_path.read_text(encoding='utf-8'))
        self.assertEqual(owner['gitlab_url'], gitlab.url)
        self.assertEqual(owner['zentao_url'], zentao.url)
        other = start_gitlab_user(self, username='alice')
        other.user['id'] = 11
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=other.url, gitlab_account='alice',
            zentao_url=zentao.url, zentao_account='alice')), encoding='utf-8')
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                        WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            binding.verify(self.root)
        self.assertFalse(binding.ready(self.root))
        owner_path.write_text(json.dumps(dict(gitlab_id=11)), encoding='utf-8')
        bind_open(self, self.root, gitlab=gitlab, zentao=zentao, zentao_url=zentao.url)
        self.assertFalse(binding.ready(self.root))
        self.assertEqual(json.loads(owner_path.read_text(encoding='utf-8')), dict(gitlab_id=11))

    def test_personal_habit_save_does_not_login_twice(self):
        gitlab, zentao = bind_open(self, self.root)
        ws = self.workspace()
        ws.action('role', dict(role='dev'))
        before = len([item for item in zentao.posts if item[0] == '/user-login.html'])
        ws.action('connections-save', dict(role='dev', git_name='habit'))
        after = len([item for item in zentao.posts if item[0] == '/user-login.html'])
        self.assertEqual(after, before)
        self.assertTrue(binding.ready(self.root))
        self.assertEqual(json.loads((self.root / 'local.json').read_text())['git_name'], 'habit')


if __name__ == '__main__':
    unittest.main()
