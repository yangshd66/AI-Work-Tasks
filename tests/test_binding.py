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
            self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
            locked = binding.public_status(self.root)
            self.assertFalse(locked['ready'])
            self.assertNotEqual(locked['status'], 'verified')
            self.assertNotIn('已验证', locked['message'])
            with self.assertRaises(AccessDenied):
                binding.require(self.root)
            self.assertFalse(binding.ready(self.root))
            self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
            binding.verify(self.root)
            self.assertTrue(binding.ready(self.root))
            self.assertEqual(binding.public_status(self.root)['status'], 'verified')
            self.assertFalse((self.root / '.company' / 'binding-repair.json').exists())
            ws = self.workspace()
            self.assertTrue(ws.state()['binding']['ready'])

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

    def _snapshot_bind(self, vault):
        company = self.root / '.company'
        def read(path):
            return path.read_bytes() if path.exists() else None
        return dict(
            local=read(self.root / 'local.json'),
            owner=read(company / 'workspace-owner.json'),
            marker=read(company / 'binding-verified.json'),
            vault=dict(vault.data),
            workspace=read(self.root / 'workspace.json'),
            zentao=read(self.root / '禅道任务.json'),
        )

    def _bind_alice(self, vault, gitlab, zentao):
        (self.root / 'workspace.json').write_text(json.dumps(dict(
            role='dev', tasks={'keep': dict(name='keep')})), encoding='utf-8')
        (self.root / '禅道任务.json').write_text(json.dumps(dict(keep=True)), encoding='utf-8')
        saved = binding.save(self.root, dict(
            gitlab_url=gitlab.url, gitlab_account='alice', gitlab_token='mock-gitlab-token',
            zentao_url=zentao.url, zentao_account='alice', zentao_password='mock'))
        self.assertTrue(saved['ready'])
        return self._snapshot_bind(vault)

    def _assert_original_kept(self, vault, before):
        self.assertEqual(self._snapshot_bind(vault), before)
        self.assertFalse((self.root / '.company' / 'binding-repair.json').exists())

    def _reenter_alice(self, gitlab, zentao):
        binding.verify(self.root)
        self.assertTrue(binding.ready(self.root))
        binding.invalidate(self.root)
        saved = binding.save(self.root, dict(
            gitlab_url=gitlab.url, gitlab_account='alice', gitlab_token='mock-gitlab-token',
            zentao_url=zentao.url, zentao_account='alice', zentao_password='mock'))
        self.assertTrue(saved['ready'])
        self.assertTrue(binding.ready(self.root))

    def test_foreign_valid_account_cannot_replace_original_bind(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        vault = FakeVault()
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', WORK_TASK_ZENTAO_PASSWORD='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            before = self._bind_alice(vault, gitlab, zentao)
            other = start_gitlab_user(self, username='alice', token='other-token')
            other.user['id'] = 11
            failed = binding.save(self.root, dict(
                gitlab_url=other.url, gitlab_account='alice', gitlab_token='other-token',
                zentao_url=zentao.url, zentao_account='alice', zentao_password='mock',
                _binding_probed=True))
            self.assertFalse(failed['ready'])
            self.assertFalse(binding.ready(self.root))
            self._assert_original_kept(vault, before)
            self.assertNotIn('other-token', json.dumps(list(vault.data.values())))
            self._reenter_alice(gitlab, zentao)

            before = self._snapshot_bind(vault)
            gitlab.user['id'] = 77
            gitlab.user['username'] = 'bob'
            gitlab.tokens.add('bob-token')
            failed = binding.save(self.root, dict(
                gitlab_url=gitlab.url, gitlab_account='bob', gitlab_token='bob-token',
                zentao_url=zentao.url, zentao_account='alice', zentao_password='mock'))
            self.assertFalse(failed['ready'])
            self.assertFalse(binding.ready(self.root))
            self._assert_original_kept(vault, before)
            self.assertNotIn('bob-token', json.dumps(list(vault.data.values())))
            gitlab.user['id'] = 11
            gitlab.user['username'] = 'alice'
            self._reenter_alice(gitlab, zentao)

    def test_connections_and_oauth_reuse_owner_check_before_replacing_secrets(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        vault = FakeVault()
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', WORK_TASK_ZENTAO_PASSWORD='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            before = self._bind_alice(vault, gitlab, zentao)
            other = start_gitlab_user(self, username='alice', token='other-token')
            other.user['id'] = 11
            with self.assertRaises(AccessDenied):
                binding.save_connections(self.root, dict(
                    gitlab_url=other.url, gitlab_account='alice', gitlab_token='other-token',
                    zentao_url=zentao.url, zentao_account='alice', zentao_password='mock',
                    _binding_probed=True))
            self._assert_original_kept(vault, before)
            from ai_work_tasks.workspace_connections import save_settings
            with self.assertRaises(ValueError):
                save_settings(self.root, dict(
                    gitlab_url=other.url, gitlab_account='alice', gitlab_token='other-token',
                    zentao_url=zentao.url, zentao_account='alice', zentao_password='mock',
                    _binding_probed=True))
            self._assert_original_kept(vault, before)

            current = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
            current['gitlab_oauth_client_id'] = 'public-client'
            (self.root / 'local.json').write_text(json.dumps(current), encoding='utf-8')
            before = self._snapshot_bind(vault)
            gitlab.user['id'] = 77
            gitlab.user['username'] = 'bob'
            redirect = 'http://127.0.0.1:9/oauth/gitlab/callback'
            started = binding.oauth_start(self.root, redirect)
            query = parse_qs(urlparse(started['url']).query)
            verifier = binding.OAUTH[started['state']]['verifier']
            gitlab.challenge_to_verifier[query['code_challenge'][0]] = verifier
            gitlab.codes['code-1'] = dict(verifier=verifier, redirect_uri=redirect, used=False,
                                          state=started['state'], challenge=query['code_challenge'][0])
            with self.assertRaises(ValueError):
                binding.oauth_callback(self.root, dict(code=['code-1'], state=[started['state']]), redirect)
            self.assertEqual(vault.data, before['vault'])
            self.assertEqual((self.root / 'local.json').read_bytes(), before['local'])
            self.assertEqual((self.root / '.company' / 'workspace-owner.json').read_bytes(), before['owner'])
            self.assertEqual((self.root / '.company' / 'binding-verified.json').read_bytes(), before['marker'])
            gitlab.user['id'] = 11
            gitlab.user['username'] = 'alice'
            self._reenter_alice(gitlab, zentao)

    def test_first_two_step_login_and_actor_key_are_stable(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        vault = FakeVault()
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', WORK_TASK_ZENTAO_PASSWORD='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            first = binding.save(self.root, dict(
                gitlab_url=gitlab.url, gitlab_account='alice', gitlab_token='mock-gitlab-token'))
            self.assertFalse(first['ready'])
            self.assertEqual(first['binding']['status'], 'zentao_required')
            self.assertFalse((self.root / '.company' / 'workspace-owner.json').exists())
            second = binding.save(self.root, dict(
                zentao_url=zentao.url, zentao_account='alice', zentao_password='mock'))
            self.assertTrue(second['ready'])
            key = binding.actor_key(self.root)
            self.assertEqual(key, binding.actor_key(self.root))
            self.assertEqual(len(key), 64)
            self.assertNotIn('mock-gitlab-token', key)
            self.assertNotIn('alice', key)
            binding.invalidate(self.root)
            with self.assertRaises(AccessDenied):
                binding.actor_key(self.root)

    def test_admin_requires_live_verified_bind_not_offline_ready(self):
        gitlab, zentao = bind_open(self, self.root)
        self.assertTrue(binding.ready(self.root))
        self.assertEqual(binding.require_admin(self.root)['status'], 'verified')
        gitlab.user_status = 503
        binding.verify(self.root)
        self.assertTrue(binding.ready(self.root))
        self.assertTrue(binding.public_status(self.root)['offline'])
        with self.assertRaises(AccessDenied):
            binding.require_admin(self.root)

    def test_commit_session_mismatch_does_not_rewrite_marker(self):
        gitlab, zentao = bind_open(self, self.root)
        marker = self.root / '.company' / 'binding-verified.json'
        before = marker.read_bytes()
        other = start_gitlab_user(self, username='alice')
        other.user['id'] = 11
        (self.root / 'local.json').write_text(json.dumps(dict(
            gitlab_url=other.url, gitlab_account='alice',
            zentao_url=zentao.url, zentao_account='alice')), encoding='utf-8')
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                        WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1'):
            binding.verify(self.root)
        self.assertFalse(binding.ready(self.root))
        self.assertEqual(marker.read_bytes(), before)

    def _fail_rebind(self, vault, gitlab, zentao):
        before_local = (self.root / 'local.json').read_text(encoding='utf-8')
        before_vault = dict(vault.data)
        before_owner = (self.root / '.company' / 'workspace-owner.json').read_text(encoding='utf-8')
        failed = binding.save(self.root, dict(gitlab_token='bad'))
        self.assertFalse(failed['ready'])
        self.assertFalse(binding.ready(self.root))
        self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
        self.assertEqual((self.root / 'local.json').read_text(encoding='utf-8'), before_local)
        self.assertEqual(vault.data, before_vault)
        self.assertEqual((self.root / '.company' / 'workspace-owner.json').read_text(encoding='utf-8'),
                         before_owner)
        status = binding.public_status(self.root)
        self.assertFalse(status['ready'])
        self.assertNotEqual(status['status'], 'verified')
        self.assertNotIn('mock-gitlab-token', json.dumps(status))
        self.assertNotIn('bad', json.dumps(status))
        return before_local, before_vault, before_owner

    def test_failed_rebind_recovers_only_after_live_original_dual_verify(self):
        gitlab = start_gitlab_user(self)
        zentao = start_bind_zentao(self)
        vault = FakeVault()
        (self.root / 'workspace.json').write_text(json.dumps(dict(
            role='dev', tasks={'keep': dict(id='keep', name='keep')})), encoding='utf-8')
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', WORK_TASK_ZENTAO_PASSWORD='',
                        no_proxy='127.0.0.1'), \
                patch('ai_work_tasks.workspace_connections.vault', return_value=vault):
            saved = binding.save(self.root, dict(
                gitlab_url=gitlab.url, gitlab_account='alice', gitlab_token='mock-gitlab-token',
                zentao_url=zentao.url, zentao_account='alice', zentao_password='mock'))
            self.assertTrue(saved['ready'])

            self._fail_rebind(vault, gitlab, zentao)
            gitlab.user_status = 503
            binding.verify(self.root)
            self.assertFalse(binding.ready(self.root))
            self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
            offline = binding.public_status(self.root)
            self.assertFalse(offline['ready'])
            self.assertNotEqual(offline['status'], 'verified')
            self.assertFalse(offline['offline'])
            gitlab.user_status = 200

            secrets = dict(vault.data)
            vault.data.clear()
            binding.verify(self.root)
            self.assertFalse(binding.ready(self.root))
            self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
            vault.data.update(secrets)

            gitlab.user['id'] = 77
            gitlab.user['username'] = 'bob'
            binding.verify(self.root)
            self.assertFalse(binding.ready(self.root))
            self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
            gitlab.user['id'] = 11
            gitlab.user['username'] = 'alice'

            binding.invalidate(self.root)
            binding.verify(self.root)
            verified = binding.public_status(self.root)
            self.assertTrue(verified['ready'])
            self.assertEqual(verified['status'], 'verified')
            self.assertTrue(binding.ready(self.root))
            self.assertFalse((self.root / '.company' / 'binding-repair.json').exists())
            ws = self.workspace()
            self.assertEqual(ws.state(summary=True)['tasks'][0]['name'], 'keep')

            self._fail_rebind(vault, gitlab, zentao)
            binding.SESSION.pop(binding._root(self.root), None)
            binding.ensure(self.root, live=True)
            self.assertTrue(binding.ready(self.root))
            self.assertEqual(binding.public_status(self.root)['status'], 'verified')
            self.assertFalse((self.root / '.company' / 'binding-repair.json').exists())

    def test_company_failed_rebind_needs_live_mapping_before_unlock(self):
        site = install(self, self.root)
        zentao = bind_company(self, self.root, site)
        self.assertTrue(binding.ready(self.root))
        before_owner = (self.root / '.company' / 'workspace-owner.json').read_text(encoding='utf-8')
        failed = binding.save(self.root, dict(gitlab_token='bad'))
        self.assertFalse(failed['ready'])
        self.assertFalse(binding.ready(self.root))
        self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
        self.assertEqual((self.root / '.company' / 'workspace-owner.json').read_text(encoding='utf-8'),
                         before_owner)
        site.config['members'] = []
        binding.verify(self.root)
        self.assertFalse(binding.ready(self.root))
        self.assertTrue((self.root / '.company' / 'binding-repair.json').exists())
        unmatched = binding.public_status(self.root)
        self.assertFalse(unmatched['ready'])
        self.assertNotEqual(unmatched['status'], 'verified')
        site.config['members'] = [dict(gitlab_id=11, gitlab_account='alice', zentao_account='alice-zt',
                                       role='dev', admin=True)]
        binding.verify(self.root)
        self.assertTrue(binding.ready(self.root))
        self.assertEqual(binding.public_status(self.root)['status'], 'verified')
        self.assertFalse((self.root / '.company' / 'binding-repair.json').exists())
        self.assertEqual(zentao.account, 'alice-zt')


if __name__ == '__main__':
    unittest.main()
