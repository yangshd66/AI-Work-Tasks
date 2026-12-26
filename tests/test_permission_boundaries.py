"""Live authorization boundaries using disposable accounts and loopback GitLab."""
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ai_work_tasks import admin_session, company, runtime, workspace_connections
from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.admin_session import AccessDenied
from ai_work_tasks.work_tasks import TaskStore
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs
from company_fixture import assert_auth_reads, install
from bind_fixture import bind_company
from test_workspace import serving


class PermissionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.site = install(self, self.root)
        bind_company(self, self.root, self.site)
        self.member = self.site.config['members'][0]
        self.site.config['members'].append(dict(gitlab_id=12, gitlab_account='coworker',
                                                zentao_account='coworker-zt', role='qa'))
        self.site.config.update(projects=[dict(id='team', project='Shared')], rules='team rules')
        self.cache = self.root / '.company'

    def workspace(self, admin=False):
        ws = Workspace(self.root, Runs(), admin_password='passphrase' if admin else None)
        self.addCleanup(ws.runs.cancel)
        return ws

    def test_management_projection_and_personal_denials(self):
        personal = self.root / 'workspace.json'
        personal.write_text(json.dumps(dict(role='admin', tasks={'private': dict(name='private')},
            profiles={'team': dict(project='private', local_path='/private')},
            defaults=dict(model='private', skills={'dev': ['private']}))), encoding='utf-8')
        current = json.loads((self.root / 'local.json').read_text(encoding='utf-8'))
        (self.root / 'local.json').write_text(json.dumps(dict(
            current, git_roots=['/private'], git_email='private', git_name='private',
            git_root='/private', tool_order=['cursor'])), encoding='utf-8')
        before = personal.read_bytes()
        admin_session.initialize(self.root, 'passphrase')
        with patch('ai_work_tasks.workspace.read_workspace', side_effect=AssertionError), \
                patch.object(TaskStore, 'read', side_effect=AssertionError), \
                patch.object(Runs, 'state', side_effect=AssertionError), \
                patch('ai_work_tasks.workspace_skills.skills_state', side_effect=AssertionError):
            admin = self.workspace(admin=True)
            for summary in (True, False):
                old = self.site.requests.copy()
                state = admin.state(summary)
                assert_auth_reads(self, self.site, old, count=1)
                self.assertEqual(state['profiles'], self.site.config['projects'])
                self.assertEqual((state['tasks'], state['runs'], state['library'], state['defaults'],
                                  state['directory']), ([], [], None, {}, ''))
                self.assertEqual(state['identity']['gitlab_account'], 'alice')
                self.assertEqual(state['team_rules'], 'team rules')
                for secret in ('private', 'coworker', str(self.root), 'git_root', 'git_email', 'tool_order'):
                    self.assertNotIn(secret, json.dumps(state))
            old = self.site.requests.copy()
            connections = admin.action('admin-overview', {})['connections']
            assert_auth_reads(self, self.site, old, count=1)
            self.assertEqual(connections, state['connections'])
            self.assertEqual(set(connections), {'gitlab_account', 'gitlab_ready', 'gitlab_url',
                                                'zentao_account', 'zentao_ready', 'zentao_url'})
            self.assertEqual(connections['zentao_account'], 'alice-zt')
            self.assertEqual(admin.action('company-config', {})['config'], self.site.config)
            for action in ('detail', 'pipeline-state', 'attachment-add', 'attachment-remove', 'skills',
                           'runs', 'save', 'connections-test', 'sync', 'zentao-create', 'bug-resolve'):
                with self.subTest(action=action), self.assertRaises(AccessDenied):
                    admin.action(action, dict(role='admin'))
            for call in (admin.board_tasks, admin.check_daily, lambda: admin.attachment('k', 'id'),
                         lambda: admin.upload({}, io.BytesIO(b'abc'), 3, 'a.txt'),
                         lambda: admin.store.state(), lambda: admin.read().write(personal),
                         lambda: admin.zentao_write('zentao-close', {})):
                with self.assertRaises(AccessDenied):
                    call()
        self.assertEqual(personal.read_bytes(), before)
        self.assertFalse(list(self.root.glob('workspace.before-*')))

    def test_http_admin_token_does_not_grant_personal_access(self):
        admin_session.initialize(self.root, 'passphrase')
        with serving(TaskServer(0, self.root, admin_password='passphrase')) as server:
            headers = {'X-Admin-Token': server.admin_token, 'X-Notebook-Token': server.token}
            for path in ('/api/workspace/attachment?key=x&id=a', '/daily/tasks', '/api/work-tasks',
                         '/api/work-tasks/attachment', '/api/workspace/detail', '/api/workspace/pipeline-state',
                         '/api/workspace/attachment-upload?name=a', '/api/work-tasks/attachment-upload',
                         '/api/work-tasks/submit', '/api/workspace/runs'):
                for data in (None, b'{}'):
                    req = Request(server.address + path, data=data, headers=headers)
                    with self.subTest(path=path, data=data), self.assertRaises(HTTPError) as err:
                        urlopen(req, timeout=3)
                    self.assertEqual(err.exception.code, 403)
            old = self.site.requests.copy()
            req = Request(server.address + '/api/workspace?summary=1', headers=headers)
            with urlopen(req, timeout=3) as response:
                self.assertEqual(json.load(response)['tasks'], [])
            assert_auth_reads(self, self.site, old, count=1)
            self.site.file_status = 429
            with self.assertRaises(HTTPError) as err:
                urlopen(req, timeout=3)
            self.assertEqual(err.exception.code, 403)

    def test_each_admin_operation_checks_live_identity_and_revocation_is_sticky(self):
        admin_session.initialize(self.root, 'passphrase')
        with patch('ai_work_tasks.workspace_connections.ZenTao') as client, \
                patch('ai_work_tasks.work_progress.ZenTao') as projects:
            for name in ('state', 'company-config', 'admin-config-export', 'admin-overview', 'project-progress',
                         'zentao-scores', 'zentao-competence'):
                admin = self.workspace(admin=True)
                self.member['admin'] = False
                old = self.site.requests.copy()
                with self.subTest(name=name), self.assertRaises(AccessDenied):
                    admin.state() if name == 'state' else admin.action(name, {'role': 'admin'})
                assert_auth_reads(self, self.site, old, count=1)
                self.member['admin'] = True
                self.workspace()
                with self.assertRaises(AccessDenied):
                    admin.state()
            for status in (401, 403, 404, 408, 429, 503):
                admin = self.workspace(admin=True)
                self.site.file_status = status
                with self.subTest(status=status), self.assertRaises(AccessDenied):
                    admin.action('admin-config-export', {})
                self.site.file_status = 200
                with self.assertRaises(AccessDenied):
                    admin.action('company-config', {})
            admin = self.workspace(admin=True)
            self.site.user['id'] = self.member['gitlab_id'] = 21
            with self.assertRaises(AccessDenied):
                admin.project_progress()
            client.assert_not_called()
            projects.assert_not_called()

    def test_employee_revocation_precedes_every_zentao_operation(self):
        ws = self.workspace()
        personal = ws.action('save', dict(role='dev', name='keep'))['task']
        body = dict(role='dev', confirmed=True, task_id='18', key='zt-18', project='42', name='create')
        ws.store.connect = Mock(side_effect=AssertionError)
        with patch.object(workspace_connections, 'ZenTao') as upstream:
            upstream.CREATE_TYPES = {'devel': '开发'}
            for name in ('zentao-create', 'sync', 'zentao-form', 'zentao-assign', 'zentao-close',
                         'bug-bind', 'bug-resolve', 'zentao-scores', 'connections-test'):
                self.site.config['members'] = [self.member]
                ws.action('identity', dict(refresh=True))
                self.site.config['members'] = []
                with self.subTest(name=name), self.assertRaises(AccessDenied):
                    ws.action(name, dict(body, service='zentao'))
                self.assertEqual(ws.state(summary=True)['identity']['status'], 'unmatched')
            upstream.assert_not_called()
        for name in ('import', 'refresh', 'generate', 'submit', 'recheck', 'task-submit', 'finish-preview', 'finish'):
            self.site.file_status = 200
            self.site.config['members'] = [self.member]
            ws.action('identity', dict(refresh=True))
            self.site.file_status = 404
            with self.subTest(name=name), self.assertRaises(AccessDenied):
                ws.store.mutate(name, dict(body, links='18'))
            self.assertEqual(company.current(self.root).status, 'auth_failed')
        ws.store.connect.assert_not_called()
        with self.assertRaises(AccessDenied):
            ws.action('detail', {'key': personal['key']})
        self.assertEqual(json.loads((self.root / 'workspace.json').read_text())['tasks'][personal['key']]['name'], 'keep')
        with self.assertRaises(AccessDenied):
            ws.action('connections-save', dict(git_name='repair'))

    def test_changed_role_no_role_and_forged_role(self):
        with serving(TaskServer(0, self.root)) as server, \
                patch('ai_work_tasks.workspace_connections.ZenTao') as client:
            for path, role, new in (('workspace/sync', 'dev', 'qa'), ('work-tasks/refresh', None, 'ui'),
                                    ('work-tasks/refresh', 'admin', 'ui'), ('workspace/sync', 'qa', 'ui')):
                self.member['role'] = new
                payload = {} if role is None else dict(role=role)
                req = Request(server.address + '/api/' + path, data=json.dumps(payload).encode(),
                              headers={'X-Notebook-Token': server.token})
                with self.subTest(path=path, role=role), self.assertRaises(HTTPError) as err:
                    urlopen(req, timeout=3)
                self.assertEqual(err.exception.code, 403)
            self.assertEqual(server.workspace.state(summary=True)['role'], 'ui')
            client.assert_not_called()

    def test_offline_fallback_preserves_timestamp_but_never_revives_denial(self):
        ws = self.workspace()
        first = ws.state(summary=True)['identity']
        for endpoint in ('user_status', 'file_status'):
            for status in (408, 429, 500, 503):
                setattr(self.site, endpoint, status)
                current = company.require_employee(self.root, 'dev')
                self.assertEqual((current.status, current.updated, current.member['role']),
                                 ('offline', first['updated_at'], 'dev'))
                self.assertTrue(ws.state(summary=True)['identity']['cached'])
                self.assertNotIn('admin', current.member)
                setattr(self.site, endpoint, 200)
            for status in (401, 403, 404):
                ws.action('identity', dict(refresh=True))
                setattr(self.site, endpoint, status)
                with self.assertRaises(AccessDenied):
                    company.require_employee(self.root, 'dev')
                setattr(self.site, endpoint, 503)
                self.assertFalse(company.refresh(self.root).member)
                setattr(self.site, endpoint, 200)
            first = ws.action('identity', dict(refresh=True))['identity']
        self.site.user['id'] = self.member['gitlab_id'] = 42
        self.site.file_status = 503
        with self.assertRaises(AccessDenied):
            company.require_employee(self.root, 'dev')
        self.assertFalse(company.current(self.root).member)

    def test_legacy_full_snapshots_are_minimized_before_offline_use_and_retired_on_denial(self):
        ws = self.workspace()
        current = company.current(self.root)
        folder = self.cache / current.scope
        original = dict(user=self.site.user, version='old', config=self.site.config)
        for version in ('older', 'old'):
            data = dict(original, version=version)
            key = company.digest([current.scope, data])
            (folder / (key + '.json')).write_text(json.dumps(data), encoding='utf-8')
        (folder / 'active.json').write_text(json.dumps(dict(version_key=key, updated='yesterday')), encoding='utf-8')
        protected = [folder / 'manual-backup.json', folder / ('b' * 64 + '.json'),
                     self.root / 'workspace.before-demo.json', self.cache / 'backup.json',
                     self.root / '开发资料' / '1' / '附件' / 'test.txt']
        for path in protected:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('do not modify', encoding='utf-8')
        original_config = (self.root / 'local.json').read_bytes()
        self.site.user_status = 503
        self.assertNotIn('coworker', json.dumps(company.current(self.root).config))
        cached = ws.action('identity', dict(refresh=True))['identity']
        self.assertEqual((cached['role'], cached['version'], cached['updated_at']), ('dev', 'old', 'yesterday'))
        self.assertEqual(company.current(self.root).config['members'], [
            dict(gitlab_id=11, gitlab_account='alice', zentao_account='alice-zt', role='dev')])
        self.site.user_status = 200
        admin_session.initialize(self.root, 'passphrase')
        admin = self.workspace(admin=True)
        self.assertEqual(admin.action('company-config', {})['config'], self.site.config)
        for path in folder.glob('*.json'):
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('coworker', text)
            self.assertNotIn('"admin"', text)
        self.site.config['members'] = []
        with self.assertRaises(AccessDenied):
            admin.state()
        self.assertEqual(set(folder.glob('*.json')), {folder / 'active.json', *protected[:2]})
        self.assertTrue(all(path.read_text(encoding='utf-8') == 'do not modify' for path in protected))
        self.assertEqual((self.root / 'local.json').read_bytes(), original_config)
        self.assertTrue((self.cache / 'admin.json').exists())

    @unittest.skipUnless(os.name == 'posix', 'POSIX file modes')
    def test_private_atomic_files_and_shared_skill_modes(self):
        path = self.root / 'workspace.json'
        path.write_text('{"role":"admin"}', encoding='utf-8')
        replaced = set()
        replace = os.replace

        def observe(src, dst):
            self.assertEqual(stat.S_IMODE(src.stat().st_mode), 0o600)
            replace(src, dst)
            self.assertEqual(stat.S_IMODE(dst.stat().st_mode), 0o600)
            replaced.add(dst)

        with patch.object(runtime.os, 'replace', side_effect=observe):
            ws = self.workspace()
            ws.action('connections-save', dict(role='dev', git_name='test'))
        self.assertIn(path, replaced)
        self.assertIn(self.root / 'local.json', replaced)
        self.assertTrue(any(p.name.startswith('workspace.before-') for p in replaced))
        self.assertTrue(any(p.name == 'active.json' for p in replaced))
        shared = self.root / 'team-skills'
        shared.mkdir()
        skill = ws.action('skills-directory', dict(role='dev', directory=str(shared)))['skills'][0]
        skill = ws.action('skill-save', dict(skill, role='dev', content='first'))['skills'][0]
        doc = shared / 'dev' / skill['id'] / 'SKILL.md'
        doc.chmod(0o664)
        ws.action('skill-save', dict(skill, role='dev', content='second'))
        self.assertEqual(stat.S_IMODE(doc.stat().st_mode), 0o664)
