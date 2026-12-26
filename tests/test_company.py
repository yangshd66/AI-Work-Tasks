"""Company identity, public configuration, cache boundaries and independent admin sessions."""
import json
import os
import tempfile
import unittest
from http.cookiejar import CookieJar
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, Request, urlopen

from ai_work_tasks import admin_session, company, workspace_connections
from ai_work_tasks.__main__ import TaskServer, main
from ai_work_tasks.admin_session import AccessDenied
from ai_work_tasks.runtime import now
from ai_work_tasks.work_task_plan import gitlab_repositories, GitLabOffline
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs
from ai_work_tasks.zentao_tasks import ZenTao, ZenTaoError
from company_fixture import assert_auth_reads, install
from bind_fixture import bind_company
from test_workspace import serving


class CompanyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.site = install(self, self.root)
        self.zentao = bind_company(self, self.root, self.site)
        self.source = self.root / 'company-bootstrap.json'
        self.personal = self.root / 'workspace.json'

    def workspace(self, **options):
        ws = Workspace(self.root, Runs(), **options)
        self.addCleanup(ws.runs.cancel)
        return ws

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding='utf-8')

    def test_identity_is_bound_to_gitlab_and_single_role(self):
        ws = self.workspace()
        identity = ws.action('identity', {})['identity']
        self.assertEqual(identity, ws.state(summary=True)['identity'])
        self.assertEqual((identity['role'], identity['gitlab_id'], identity['zentao_account']), ('dev', 11, 'alice-zt'))
        self.assertTrue(identity['locked'])
        expected = [
            ('/api/v4/user', 'mock-token'),
            ('/api/v4/projects/team%2Fsettings/repository/files/conf%2Fcompany.json?ref=team%2Fmain', 'mock-token')]
        self.assertEqual(self.site.requests[:2], expected)
        self.assertTrue(self.site.requests)
        self.assertTrue(all(item in expected for item in self.site.requests))
        result = ws.action('company-config', {})
        self.assertNotIn('mock-token', json.dumps(result))
        self.assertEqual(result['config'], {k: v for k, v in self.site.config.items() if k != 'members'})
        self.assertNotIn('members', result['config'])
        self.assertNotIn('admin', result['identity'])
        for name in ('role', 'skills', 'skills-directory', 'skill-save', 'connections-save', 'defaults-save',
                     'zentao-competence', 'admin-overview', 'admin-config-export', 'zentao-create', 'sync'):
            with self.subTest(name=name), self.assertRaises(AccessDenied):
                ws.action(name, {'role': 'admin'})
        with self.assertRaises(AccessDenied):
            ws.action('role', {'role': 'qa'})
        with self.assertRaises(AccessDenied):
            ws.action('skills', {'role': 'qa'})
        self.assertEqual(ws.action('skills', {'role': 'dev'})['role'], 'dev')
        self.assertFalse(self.personal.exists())

    def test_unmatched_and_broken_bootstrap_preserve_personal_reads_and_settings(self):
        self.source.unlink()
        from bind_fixture import bind_open
        bind_open(self, self.root, gitlab=self.site, zentao=self.zentao,
                  zentao_url=self.zentao.url, zentao_account='alice-zt')
        open_ws = self.workspace()
        for role in ('product', 'ui', 'qa', 'dev'):
            open_ws.action('role', dict(role=role))
        with self.assertRaises(AccessDenied):
            open_ws.action('role', dict(role='admin'))
        task = open_ws.action('save', dict(role='dev', name='personal'))['task']
        before = self.personal.read_bytes()
        self.site.config['members'] = []
        self.write('company-bootstrap.json', self.site.source)
        from ai_work_tasks import binding
        binding.invalidate(self.root)
        for status in ('unmatched', 'invalid_bootstrap'):
            if status == 'invalid_bootstrap':
                self.source.write_text('{not JSON', encoding='utf-8')
            ws = self.workspace()
            state = ws.state(summary=True)
            self.assertEqual(state['tasks'], [])
            self.assertFalse(state['binding']['ready'])
            with self.assertRaises(AccessDenied):
                ws.action('detail', dict(key=task['key']))
            for name in ('role', 'defaults-save', 'sync', 'skills', 'admin-overview', 'connections-save'):
                with self.subTest(name=name), self.assertRaises(AccessDenied):
                    ws.action(name, dict(role='dev', git_name='Test'))
            self.assertEqual(self.personal.read_bytes(), before)

    def test_legacy_admin_and_repository_upgrade_keeps_exact_backup(self):
        self.source.unlink()
        old = dict(role='admin', tasks={}, profiles={'p': dict(id='p', project='Legacy', local_path='/old')},
                   personal_field='untouched')
        self.write('workspace.json', old)
        raw = self.personal.read_bytes()
        ws = self.workspace()
        self.assertEqual(ws.state()['role'], '')
        self.assertEqual(next(self.root.glob('workspace.before-*.json')).read_bytes(), raw)
        record = json.loads(self.personal.read_text(encoding='utf-8'))
        self.assertEqual(record['role'], '')
        self.assertEqual(record['personal_field'], 'untouched')
        self.assertEqual(record['profiles']['p']['repositories'][0]['local_path'], '/old')
        with self.assertRaises(AccessDenied):
            ws.action('admin-overview', {'role': 'admin'})

    def test_network_fallback_is_not_authentication_fallback(self):
        ws = self.workspace()
        initial = ws.state()['identity']
        with patch('ai_work_tasks.work_task_plan.gitlab_api', side_effect=GitLabOffline()):
            offline = self.workspace().state()['identity']
        self.assertEqual((offline['status'], offline['cached'], offline['role']), ('offline', True, 'dev'))
        self.assertEqual(offline['updated_at'], initial['updated_at'])
        self.site.file_status = 403
        rejected = ws.action('company-config', dict(refresh=True))
        self.assertEqual(rejected['identity']['status'], 'auth_failed')
        self.assertEqual(rejected['config'], {})
        self.site.user_status = 503
        self.assertEqual(self.workspace().state()['role'], '')
        self.site.user_status = 401
        self.assertEqual(ws.action('identity', dict(refresh=True))['identity']['status'], 'auth_failed')

    def test_cached_config_never_crosses_source_token_or_identity(self):
        ws = self.workspace()
        self.site.user_status = 503
        for key, value in (('branch', 'other'), ('file', 'other.json'), ('project', 'team/other')):
            self.write('company-bootstrap.json', dict(self.site.source, **{key: value}))
            self.assertFalse(self.workspace().state()['role'])
        self.write('company-bootstrap.json', self.site.source)
        (self.root / 'token').write_text('other-token', encoding='utf-8')
        self.assertFalse(self.workspace().state()['role'])
        (self.root / 'token').write_text('mock-token', encoding='utf-8')
        self.assertEqual(self.workspace().state()['role'], 'dev')
        self.site.user_status = 200
        self.site.user['id'] = 12
        self.site.file_status = 503
        self.assertFalse(self.workspace().state()['role'])
        self.site.file_status = 200
        self.assertEqual(self.workspace().state()['identity']['status'], 'unmatched')
        self.site.user['username'] = 'other'
        self.assertEqual(ws.action('company-config', dict(refresh=True))['identity']['status'], 'auth_failed')

    def test_changed_sites_never_receive_existing_secrets(self):
        local = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
        ws = self.workspace()
        self.assertTrue(ws.state()['connections']['zentao_ready'])
        self.site.config['sites']['zentao_url'] = 'https://other.example.test'
        ws.action('company-config', dict(refresh=True))
        with patch('ai_work_tasks.workspace_connections.vault') as vault:
            state = ws.state()
            self.assertFalse(state['binding']['ready'])
            self.assertFalse(state['connections'].get('zentao_ready'))
            with self.assertRaises(ZenTaoError):
                ZenTao(self.root)
            self.assertEqual(json.loads((self.root / 'local.json').read_text())['zentao_url'], local['zentao_url'])
            vault.assert_not_called()
        self.write('company-bootstrap.json', dict(self.site.source, gitlab_url='http://127.0.0.1:1'))
        with patch('ai_work_tasks.work_task_plan.build_opener') as opener:
            self.assertEqual(self.workspace().state()['identity']['status'], 'site_changed')
            self.assertFalse(gitlab_repositories(self.root)['projects'])
            opener.assert_not_called()

    def test_public_project_inheritance_and_local_bindings_never_copy_the_company_document(self):
        self.site.config.update(
            defaults=dict(tool='cursor', model='recommended', stack='company-stack'),
            rules='team-only',
            projects=[dict(id='main', project='Company Main', repositories=[
                dict(path='team/web', side='frontend', note='frontend rule'),
                dict(path='team/api', side='backend', note='backend rule')]),
                dict(id='sub', project='Company Sub', parent_id='main', zentao_id='42', branch='feature',
                     repositories=[dict(path='team/api', side='backend', branch='service')])])
        self.write('workspace.json', dict(role='qa', profiles={}, tasks={}, defaults={'model': 'personal'}))
        ws = self.workspace()
        project = ws.read()['profiles']['main']
        with patch('ai_work_tasks.workspace.local_project', side_effect=lambda folder: (Path(folder), None, '')):
            ws.action('profile-save', dict(role='dev', id='main', revision=project['revision'], repositories=[
                dict(path='team/web', local_path='/test/web'), dict(path='team/api', local_path='/test/api')]))
        data = {}
        week = ws.store.week(data, now().date())
        week['tasks']['22'] = dict(id='22', name='Task', active=True, project_id='42', project='test')
        ws.store.write(data)
        front = ws.action('detail', dict(key='zt-22', role='dev'))['task']
        self.assertEqual((front['profile_id'], front['branch'], front['local_path']), ('sub', 'feature', '/test/web'))
        self.assertEqual((front['model'], front['tool'], front['stack']), ('personal', 'cursor', 'company-stack'))
        self.assertEqual(front['gitlab'], self.site.url + '/team/web')
        self.assertIn('team-only', front['rules'])
        self.assertIn('frontend rule', front['rules'])
        back = ws.action('save', dict(role='dev', name='Private', profile_id='sub', side='backend',
                                      rules='private rule'))['task']
        self.assertEqual((back['local_path'], back['branch']), ('/test/api', 'service'))
        self.assertIn('team-only', back['rules'])
        self.assertIn('private rule', back['rules'])
        self.assertIn('backend rule', back['rules'])
        back = ws.action('save', dict(role='dev', name=back['name'], key=back['key'], revision=back['revision'],
                                      rules=back['rules'], stack=back['stack'], branch=back['branch'],
                                      local_path=back['local_path'], tool=back['tool']))['task']
        self.assertEqual(back['overrides']['rules'], 'private rule')
        self.assertNotIn('local_path', back['overrides'])
        self.assertIn('team-only', ws.store.state()['tasks'][0]['workspace']['rules'])
        self.assertEqual(ws.store.state()['tasks'][0]['workspace']['branch'], 'feature')
        raw = self.personal.read_text(encoding='utf-8')
        weekly = ws.store.path.read_bytes()
        self.assertEqual(json.loads(raw)['role'], 'qa')
        for value in ('Company Main', 'Company Sub', 'team-only', 'company-stack', 'backend rule', 'recommended'):
            self.assertNotIn(value, raw)
            self.assertNotIn(value.encode(), weekly)
        self.site.config['projects'][1]['branch'] = 'release'
        self.site.version = 'v2'
        ws.action('company-config', dict(refresh=True))
        self.assertEqual(ws.store.state()['tasks'][0]['workspace']['branch'], 'release')
        self.assertEqual(ws.store.state()['tasks'][0]['local_path'], '/test/web')
        self.assertEqual(self.personal.read_text(encoding='utf-8'), raw)
        self.assertEqual(ws.store.path.read_bytes(), weekly)

    def test_admin_requires_online_designation_and_local_password(self):
        with self.assertRaises(AccessDenied):
            self.workspace(admin_password='anything')
        admin_session.initialize(self.root, 'test passphrase')
        with self.assertRaises(FileExistsError):
            admin_session.initialize(self.root, 'replacement')
        with self.assertRaises(AccessDenied):
            self.workspace(admin_password='wrong')
        admin = self.workspace(admin_password='test passphrase')
        self.assertEqual(admin.state()['role'], 'admin')
        self.assertEqual(self.workspace().state()['role'], 'dev')
        self.assertFalse(self.personal.exists())
        self.assertNotIn('test passphrase', (self.root / '.company/admin.json').read_text())
        for action in ('role', 'skills', 'connections-save', 'defaults-save', 'sync'):
            with self.subTest(action=action), self.assertRaises(AccessDenied):
                admin.action(action, dict(role='admin'))
        self.site.user_status = 503
        with self.assertRaises(AccessDenied):
            self.workspace(admin_password='test passphrase')
        with self.assertRaises(AccessDenied):
            admin.action('admin-overview', dict(role='admin'))
        self.site.user_status = 200
        self.site.config['members'][0]['admin'] = False
        with self.assertRaises(AccessDenied):
            self.workspace(admin_password='test passphrase')
        with self.assertRaises(AccessDenied):
            admin_session.initialize(self.root, 'anything')

    def test_config_export_validates_and_diffs_without_publishing(self):
        admin_session.initialize(self.root, 'only local')
        admin = self.workspace(admin_password='only local')
        proposed = dict(self.site.config, rules='new recommendation')
        requests = list(self.site.requests)
        output = admin.action('admin-config-export', dict(config=proposed, version='v1'))
        self.assertTrue(output['valid'])
        self.assertIn('new recommendation', output['diff'])
        self.assertEqual(json.loads(output['content']), proposed)
        assert_auth_reads(self, self.site, requests, count=1)
        active = admin.action('company-config', {})['config']
        self.assertNotIn('rules', active)
        self.assertEqual(active, self.site.config)
        with self.assertRaises(FileExistsError):
            admin.action('admin-config-export', dict(config=proposed, version='old'))
        member = self.site.config['members'][0]
        for bad in (dict(members=[member, member]), dict(members=[dict(member, role='admin')]),
                    dict(defaults={'local_path': '/test'}), dict(gitlab_token='forbidden'),
                    dict(projects=[dict(id='a', project='bad', parent_id='a', zentao_id='3')]),
                    dict(projects=[dict(id='a', project='bad', repositories=[
                        dict(side='frontend', path='group/app', local_path='/test')])])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                admin.action('admin-config-export', dict(config=dict(proposed, **bad)))

    def test_admin_http_requires_separate_session_and_rejects_daily_routes(self):
        admin_session.initialize(self.root, 'local password')
        with serving(TaskServer(0, self.root, admin_password='local password')) as server:
            url = server.address + '/api/workspace'
            ticket = server.launch_url
            browser = build_opener(HTTPCookieProcessor(CookieJar()))
            with browser.open(ticket, timeout=3) as response:
                self.assertEqual(response.status, 200)
            with browser.open(url, timeout=3) as response:
                state = json.load(response)
            self.assertEqual(state['identity']['role'], 'admin')
            self.assertNotIn(server.admin_token, json.dumps(state))
            req = Request(url + '/admin-overview', data=b'{"role":"admin"}',
                          headers={'X-Notebook-Token': state['token']})
            for bad in (url, ticket, req, server.address + '/api/work-tasks', server.address + '/daily/tasks'):
                with self.assertRaises(HTTPError) as error:
                    urlopen(bad, timeout=3)
                self.assertEqual(error.exception.code, 403)
            with browser.open(req, timeout=3) as response:
                self.assertIn('projects', json.load(response))
            self.site.config['members'][0]['admin'] = False
            with self.assertRaises(HTTPError) as denied:
                browser.open(req, timeout=3)
            self.assertEqual(denied.exception.code, 403)

    def test_employee_http_and_gitlab_project_refresh_isolation(self):
        with serving(TaskServer(0, self.root)) as server:
            with urlopen(server.address + '/api/workspace', timeout=3) as response:
                token = json.load(response)['token']

            def post(action, data):
                return urlopen(Request(server.address + '/api/workspace/' + action, data=json.dumps(data).encode(),
                                       headers={'X-Notebook-Token': token}), timeout=3)

            for action in ('admin-overview', 'admin-config-export', 'zentao-competence', 'role'):
                with self.assertRaises(HTTPError) as error:
                    post(action, {'role': 'admin'})
                self.assertEqual(error.exception.code, 403)
            with self.assertRaises(HTTPError) as denied:
                urlopen(Request(server.address + '/api/work-tasks/refresh', data=b'{"role":"admin"}',
                                headers={'X-Notebook-Token': token}), timeout=3)
            self.assertEqual(denied.exception.code, 403)
            for action in ('identity', 'company-config'):
                with post(action, {'refresh': True}) as response:
                    payload = json.load(response)
                    if payload.get('binding', {}).get('ready') is False:
                        self.fail('employee session lost dual-account binding')
                    self.assertEqual(payload['identity']['role'], 'dev')
            url = server.address + '/api/work-tasks/gitlab-projects'
            with urlopen(url, timeout=3) as response:
                self.assertEqual(json.load(response)['projects'][0]['path'], 'team/web')
            self.site.rows = []
            with urlopen(url, timeout=3) as response:
                self.assertTrue(json.load(response)['cached'])
            with urlopen(url + '?refresh=1', timeout=3) as response:
                self.assertFalse(json.load(response)['projects'])
            self.site.user_status = 401
            with urlopen(url, timeout=3) as response:
                self.assertTrue(json.load(response)['warnings'])
            self.assertEqual(server.workspace.state()['identity']['status'], 'auth_failed')
            self.site.user_status = 200
            company.refresh(self.root)
            self.site.user['id'] = 19
            self.site.rows = [dict(id=8, path_with_namespace='project/other')]
            self.assertTrue(gitlab_repositories(self.root)['warnings'])
            self.assertEqual(server.workspace.state()['identity']['status'], 'auth_failed')
            self.site.config['members'][0]['gitlab_id'] = 19
            company.refresh(self.root)
            self.assertEqual(gitlab_repositories(self.root)['projects'][0]['path'], 'project/other')

    def test_employee_can_use_own_zentao_without_team_scores(self):
        ws = self.workspace()
        with patch('ai_work_tasks.workspace_connections.ZenTao') as client:
            client.return_value.scores.return_value = dict(account='alice-zt', score=90, roster=[{}], peers=[{}])
            result = ws.action('zentao-scores', dict(role='dev'))
            self.assertEqual(result, dict(account='alice-zt', score=90))
            with self.assertRaises(AccessDenied):
                ws.action('zentao-scores', dict(role='dev', account='other'))
            client.return_value.create_form.return_value = ({}, ['Module'])
            self.assertEqual(ws.action('zentao-form', dict(role='dev', project='3'))['modules'], ['Module'])

    def test_bootstrap_only_pins_the_token_origin_and_never_stores_a_public_copy(self):
        (self.root / 'local.json').unlink()
        from ai_work_tasks import binding
        binding.invalidate(self.root)
        with patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='external-test-token', WORK_TASK_ZENTAO_PASSWORD='mock'):
            binding.ensure(self.root, live=True)
            ws = self.workspace()
            self.assertEqual(ws.state()['identity']['role'], 'dev')
            self.assertTrue(ws.state()['connections']['gitlab_ready'])
            self.assertEqual(company.addresses(self.root)['gitlab_url'], self.site.url)
            self.assertFalse((self.root / 'local.json').exists())
            self.assertNotIn('external-test-token', json.dumps(ws.state()))
            ws.action('connections-save', dict(role='dev', git_name='new preference'))
            local = (self.root / 'local.json').read_text()
            self.assertNotIn(self.site.url, local)
            self.assertNotIn('external-test-token', local)
            self.write('company-bootstrap.json', dict(self.site.source, gitlab_url='http://127.0.0.1:1'))
            with patch('ai_work_tasks.work_task_plan.build_opener') as opener:
                self.assertEqual(self.workspace().state()['identity']['status'], 'site_changed')
                opener.assert_not_called()

    def test_first_use_keyring_bindings_and_employee_zentao_account(self):
        (self.root / 'local.json').unlink()
        from ai_work_tasks import binding
        binding.invalidate(self.root)
        with patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD=''):
            ws = self.workspace()
            self.assertFalse(ws.state()['binding']['ready'])
            self.assertEqual(ws.state()['identity']['status'], 'connection_required')
        secrets = {}
        with patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD=''), \
                patch('ai_work_tasks.workspace_connections.vault') as vault:
            vault.return_value.set_password.side_effect = lambda key, account, value: secrets.update({(key, account): value})
            vault.return_value.get_password.side_effect = lambda key, account: secrets[key, account]
            result = ws.action('binding-save', dict(gitlab_account='alice', gitlab_token='new-git-token'))
            self.assertFalse(result['binding']['ready'])
            result = ws.action('binding-save', dict(zentao_password='new-zt-password'))
            self.assertTrue(result['binding']['ready'])
            self.assertEqual(ws.state()['identity']['status'], 'verified')
            self.assertEqual(ws.state()['connections']['zentao_account'], 'alice-zt')
            self.assertTrue(ws.state()['connections']['zentao_ready'])
            with self.assertRaises(ValueError):
                ws.action('connections-save', dict(role='dev', zentao_account='other', zentao_password='other'))
            with self.assertRaises(ValueError):
                ws.action('connections-save', dict(role='dev', gitlab_url='https://other.example.test'))
            vault.return_value.delete_password.assert_not_called()
            local = (self.root / 'local.json').read_text()
            self.assertNotIn('new-zt-password', local)
            self.assertNotIn('new-git-token', local)
            self.assertIn('new-git-token', [token for _, token in self.site.requests])
            self.assertEqual(len(secrets), 2)

    def test_versions_role_refresh_and_failed_validation_keep_old_drafts(self):
        ws = self.workspace()
        data = {}
        week = ws.store.week(data, now().date())
        week['tasks']['6'] = dict(id='6', name='existing', active=True)
        week['days'][now().date().isoformat()] = dict(version='draft-v1', rows=[], note='important')
        ws.store.write(data)
        original = ws.store.path.read_bytes()
        self.site.config['members'][0]['role'] = 'qa'
        self.site.version = 'v2'
        new = ws.action('company-config', dict(role='dev', refresh=True))
        self.assertEqual((new['identity']['version'], new['identity']['role']), ('v2', 'qa'))
        with self.assertRaises(AccessDenied):
            ws.action('save', dict(role='dev', name='forged'))
        self.assertEqual(ws.state()['role'], 'qa')
        self.assertEqual(ws.store.state()['draft']['note'], 'important')
        snapshots = [p for p in (self.root / '.company').glob('*/*.json') if p.name != 'active.json']
        self.assertEqual(len(snapshots), 2)
        self.site.config['defaults'] = {'gitlab_token_file': 'forbidden'}
        self.assertEqual(self.workspace().state()['identity']['status'], 'invalid_config')
        self.assertFalse(ws.state()['role'])
        self.assertEqual(ws.store.path.read_bytes(), original)
        self.assertTrue(all(not p.exists() for p in snapshots))
        self.assertTrue(all('forbidden' not in p.read_text() for p in (self.root / '.company').glob('*/*.json')))

    def test_gitlab_project_user_failure_returns_warning(self):
        def fail(_path):
            raise ValueError('No GitLab access')
        with patch('ai_work_tasks.work_task_plan.gitlab_api', return_value=fail):
            self.assertEqual(gitlab_repositories(self.root), {'projects': [], 'warnings': ['No GitLab access']})

    def test_private_admin_cli_initialization_and_launch(self):
        args = ['ai_work_tasks', '--data-dir', str(self.root)]
        with patch('sys.argv', args + ['--init-admin']), patch('getpass.getpass', return_value='test-only'), \
                patch('builtins.print'):
            main()
        with patch('sys.argv', args + ['--admin', '--open']), patch('getpass.getpass', return_value='test-only'), \
                patch('webbrowser.open') as browser, patch('builtins.print'), \
                patch.object(TaskServer, 'serve_forever') as serve:
            main()
        serve.assert_called_once()
        self.assertIn('/workspace?ticket=', browser.call_args.args[0])
        self.assertNotIn('test-only', browser.call_args.args[0])
        self.assertFalse(self.personal.exists())
