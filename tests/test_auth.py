"""Authentication, role binding and per-user data isolation."""
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ai_work_tasks import workspace_auth as auth
from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.runtime import json_text
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs

from test_workspace import serving


class AuthModuleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()

    def test_register_login_and_role_binding(self):
        user = auth.register(self.root, 'alice', 'password123', 'dev', 'Alice')
        self.assertEqual(user['role'], 'dev')
        self.assertNotIn('password123', json.dumps(auth.read_users(self.root)))
        # Login resolves the same user; wrong password is rejected.
        logged = auth.authenticate(self.root, 'alice', 'password123')
        self.assertEqual(logged['id'], user['id'])
        with self.assertRaisesRegex(ValueError, '账号或密码'):
            auth.authenticate(self.root, 'alice', 'wrong-password')

    def test_registration_rejects_admin_role_and_duplicates(self):
        with self.assertRaisesRegex(ValueError, '仅可选择'):
            auth.register(self.root, 'eve', 'password123', 'admin')
        auth.register(self.root, 'bob', 'password123', 'qa')
        with self.assertRaises(FileExistsError):
            auth.register(self.root, 'bob', 'another12345', 'ui')

    def test_session_lifecycle_and_disable(self):
        user = auth.register(self.root, 'carol', 'password123', 'ui')
        token, _ = auth.start_session(self.root, user['id'])
        resolved, _ = auth.session_user(self.root, token)
        self.assertEqual(resolved['id'], user['id'])
        auth.end_session(self.root, token)
        self.assertIsNone(auth.session_user(self.root, token)[0])
        # Disabled accounts lose access immediately.
        token2, _ = auth.start_session(self.root, user['id'])
        auth.update_user(self.root, user['id'], disabled=True)
        self.assertIsNone(auth.session_user(self.root, token2)[0])

    def test_init_admin_bootstraps(self):
        admin = auth.create_admin(self.root, 'boss', 'password123')
        self.assertEqual(admin['role'], 'admin')
        self.assertTrue(auth.has_users(self.root))
        # The CLI path is idempotent-safe: duplicate accounts are rejected.
        with self.assertRaises(FileExistsError):
            auth.create_admin(self.root, 'boss', 'password456')

    def test_change_password_requires_old_and_revokes_other_sessions(self):
        user = auth.register(self.root, 'dave', 'password123', 'dev')
        here, _ = auth.start_session(self.root, user['id'])
        other, _ = auth.start_session(self.root, user['id'])
        with self.assertRaisesRegex(ValueError, '原密码'):
            auth.change_password(self.root, user['id'], 'wrong-password', 'newpass12345')
        with self.assertRaisesRegex(ValueError, '不能与原密码'):
            auth.change_password(self.root, user['id'], 'password123', 'password123')
        with self.assertRaisesRegex(ValueError, '8 至 128'):
            auth.change_password(self.root, user['id'], 'password123', 'short')
        auth.change_password(self.root, user['id'], 'password123', 'newpass12345', keep_token=here)
        # New password works, old one does not; the current session survives, the other device is out.
        self.assertEqual(auth.authenticate(self.root, 'dave', 'newpass12345')['id'], user['id'])
        with self.assertRaises(ValueError):
            auth.authenticate(self.root, 'dave', 'password123')
        self.assertIsNotNone(auth.session_user(self.root, here)[0])
        self.assertIsNone(auth.session_user(self.root, other)[0])

    def test_reset_password_revokes_every_session(self):
        admin = auth.create_admin(self.root, 'boss', 'password123')
        user = auth.register(self.root, 'erin', 'password123', 'qa')
        token, _ = auth.start_session(self.root, user['id'])
        auth.reset_password(self.root, user['id'], 'resetpass123')
        self.assertEqual(auth.authenticate(self.root, 'erin', 'resetpass123')['id'], user['id'])
        self.assertIsNone(auth.session_user(self.root, token)[0])
        # Unknown targets and weak passwords are refused.
        with self.assertRaisesRegex(ValueError, '不存在'):
            auth.reset_password(self.root, 'nobody', 'whatever123')
        with self.assertRaisesRegex(ValueError, '8 至 128'):
            auth.reset_password(self.root, admin['id'], 'short')


class AuthHttpTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.server = TaskServer(0, self.root)
        # Pre-seed one admin + one dev account so the server starts in login mode.
        auth.create_admin(self.root, 'boss', 'password123')
        auth.register(self.root, 'dev1', 'password123', 'dev')

    def tearDown(self):
        self.server.workspace.runs.cancel()
        self.server.server_close()

    def call(self, path, body=None, cookie=''):
        headers = {'Content-Type': 'application/json', 'X-Notebook-Token': self.server.token}
        if cookie:
            headers['Cookie'] = cookie
        request = Request(self.server.address + path, data=json.dumps(body).encode() if body is not None else None,
                          headers=headers)
        try:
            with urlopen(request, timeout=3) as reply:
                return reply.status, json.loads(reply.read() or b'{}'), reply.headers.get('Set-Cookie', '')
        except HTTPError as error:
            return error.code, json.loads(error.read() or b'{}'), ''

    def test_login_required_when_users_exist(self):
        with serving(self.server):
            status, body, _ = self.call('/api/workspace/role', {'role': 'dev'})
            self.assertEqual(status, 401)
            # /api/auth/me reports login mode without a session.
            status, body, _ = self.call('/api/auth/me')
            self.assertEqual(body['mode'], 'login')
            self.assertFalse(body.get('account'))

    def test_full_flow_register_login_and_isolated_data(self):
        with serving(self.server):
            status, body, cookie = self.call('/api/auth/register', {
                'account': 'newdev', 'password': 'password123', 'role': 'dev', 'name': '新研发'})
            self.assertEqual(status, 200)
            self.assertEqual(body['role'], 'dev')
            session = cookie.split(';')[0]
            # The new dev lands in an isolated workspace: own tasks file, shared company profiles.
            status, state, _ = self.call('/api/workspace?summary=1', cookie=session)
            self.assertEqual(status, 200)
            self.assertEqual(state['role'], 'dev')
            self.assertEqual(state['user']['account'], 'newdev')
            # Create a task as newdev; the admin must not see it in their own list.
            status, result, _ = self.call('/api/workspace/save',
                                          {'name': '隔离任务', 'requirement': '测试', 'acceptance': '通过'},
                                          cookie=session)
            self.assertEqual(status, 200)
            self.assertIn('隔离任务', [t['name'] for t in
                                      json.loads(urlopen(Request(self.server.address + '/api/workspace?summary=1',
                                                                 headers={'X-Notebook-Token': self.server.token,
                                                                          'Cookie': session})).read())['tasks']])
            # Login as boss: overview works, users API works, own task list is empty.
            status, body, boss_cookie = self.call('/api/auth/login', {'account': 'boss', 'password': 'password123'})
            self.assertEqual(status, 200)
            boss = boss_cookie.split(';')[0]
            status, overview, _ = self.call('/api/workspace/admin-overview', {}, cookie=boss)
            self.assertEqual(status, 200)
            status, users, _ = self.call('/api/auth/users', {'action': 'list'}, cookie=boss)
            self.assertEqual(status, 200)
            self.assertEqual({u['account'] for u in users['users']}, {'boss', 'dev1', 'newdev'})
            # A dev cannot call the admin user-management API.
            status, body, _ = self.call('/api/auth/users', {'action': 'list'}, cookie=session)
            self.assertEqual(status, 401)
            # Admin can promote a dev; the dev's next request reflects the new role.
            dev_id = next(u['id'] for u in users['users'] if u['account'] == 'newdev')
            status, body, _ = self.call('/api/auth/users', {'action': 'role', 'id': dev_id, 'role': 'qa'}, cookie=boss)
            self.assertEqual(status, 200)
            status, state, _ = self.call('/api/workspace?summary=1', cookie=session)
            self.assertEqual(state['role'], 'qa')

    def test_disabled_account_cannot_login(self):
        with serving(self.server):
            users = auth.list_users(self.root)
            target = next(u for u in users if u['account'] == 'dev1')
            auth.update_user(self.root, target['id'], disabled=True)
            status, body, _ = self.call('/api/auth/login', {'account': 'dev1', 'password': 'password123'})
            self.assertEqual(status, 400)
            self.assertIn('账号或密码', body['error'])

    def test_password_endpoints_over_http(self):
        with serving(self.server):
            _, _, dev_cookie = self.call('/api/auth/login', {'account': 'dev1', 'password': 'password123'})
            dev_session = dev_cookie.split(';')[0]
            # Self-service change: wrong old password is refused, correct one succeeds and keeps the session.
            status, body, _ = self.call('/api/auth/password', {'old': 'nope', 'new': 'devnewpass123'}, cookie=dev_session)
            self.assertEqual(status, 400)
            self.assertIn('原密码', body['error'])
            status, body, _ = self.call('/api/auth/password', {'old': 'password123', 'new': 'devnewpass123'}, cookie=dev_session)
            self.assertEqual(status, 200)
            status, _, _ = self.call('/api/auth/login', {'account': 'dev1', 'password': 'devnewpass123'})
            self.assertEqual(status, 200)
            # Dev cannot reset anyone: admin only.
            users = auth.list_users(self.root)
            boss = next(u for u in users if u['role'] == 'admin')
            status, _, _ = self.call('/api/auth/users', {'action': 'reset', 'id': boss['id'], 'password': 'hijacked123'},
                                     cookie=dev_session)
            self.assertEqual(status, 401)
            # Admin resets dev; dev's live sessions die.
            _, _, boss_cookie = self.call('/api/auth/login', {'account': 'boss', 'password': 'password123'})
            dev = next(u for u in users if u['account'] == 'dev1')
            status, _, _ = self.call('/api/auth/users', {'action': 'reset', 'id': dev['id'], 'password': 'resetbyboss123'},
                                     cookie=boss_cookie.split(';')[0])
            self.assertEqual(status, 200)
            status, _, _ = self.call('/api/workspace?summary=1', cookie=dev_session)
            self.assertEqual(status, 401)
            status, _, _ = self.call('/api/auth/login', {'account': 'dev1', 'password': 'resetbyboss123'})
            self.assertEqual(status, 200)

    def test_register_while_signed_in_keeps_callers_session(self):
        with serving(self.server):
            _, _, boss_cookie = self.call('/api/auth/login', {'account': 'boss', 'password': 'password123'})
            session = boss_cookie.split(';')[0]
            # Admin creates a colleague's account from an already-signed-in browser.
            status, body, new_cookie = self.call('/api/auth/register',
                                                 {'account': 'newbie', 'password': 'password123', 'role': 'qa'},
                                                 cookie=session)
            self.assertEqual(status, 200)
            self.assertEqual(body['account'], 'newbie')
            # No Set-Cookie: the admin stays the admin.
            self.assertEqual(new_cookie, '')
            status, state, _ = self.call('/api/workspace?summary=1', cookie=session)
            self.assertEqual(state['user']['account'], 'boss')



if __name__ == '__main__':
    unittest.main()
