"""A private test installation. Every GitLab request terminates on loopback."""
import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from ai_work_tasks import admin_session
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs


class GitLab(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.writes.append((self.command, self.path))
        self.send_error(405)

    do_PUT = do_PATCH = do_DELETE = do_POST

    def do_GET(self):
        site = self.server
        site.requests.append((self.path, self.headers.get('PRIVATE-TOKEN')))
        if self.path == '/api/v4/user':
            status, result = site.user_status, site.user
        elif self.path.startswith('/api/v4/projects?'):
            status, result = 200, site.rows
        elif '/repository/files/' in self.path:
            status = site.file_status
            content = base64.b64encode(json.dumps(site.config).encode()).decode()
            result = dict(encoding='base64', content=content, last_commit_id=site.version)
        else:
            status, result = 404, {}
        payload = json.dumps(result).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def install(test, root, handler=GitLab):
    env = patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='', WORK_TASK_ZENTAO_PASSWORD='',
                     WORK_TASK_GIT_ROOT='', no_proxy='127.0.0.1')
    env.start()
    test.addCleanup(env.stop)
    site = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=site.serve_forever, args=(.01,), daemon=True)
    thread.start()
    test.addCleanup(site.server_close)
    test.addCleanup(thread.join, 2)
    test.addCleanup(site.shutdown)
    site.url = f'http://127.0.0.1:{site.server_port}'
    site.requests = []
    site.writes = []
    site.user = dict(id=11, username='alice')
    site.user_status = site.file_status = 200
    site.version = 'v1'
    site.rows = [dict(id=5, path_with_namespace='team/web')]
    site.config = dict(sites=dict(gitlab_url=site.url, zentao_url='https://tasks.example.test'),
                       members=[dict(gitlab_id=11, gitlab_account='alice', zentao_account='alice-zt',
                                     role='dev', admin=True)])
    site.source = dict(gitlab_url=site.url, project='team/settings', file='conf/company.json', branch='team/main')
    site.local = dict(gitlab_url=site.url, gitlab_account='alice', gitlab_token_file='token')
    (root / 'company-bootstrap.json').write_text(json.dumps(site.source), encoding='utf-8')
    (root / 'token').write_text('mock-token', encoding='utf-8')
    (root / 'local.json').write_text(json.dumps(site.local), encoding='utf-8')
    return site


def authorized_workspace(test, root, *, site=None):
    if site is None:
        site = install(test, root)
    from bind_fixture import bind_company
    owner = root / '.company' / 'workspace-owner.json'
    if owner.exists():
        owner.unlink()
    bind_company(test, root, site)
    admin_session.initialize(root, 'test passphrase')
    workspace = Workspace(root, Runs(), admin_password='test passphrase')
    test.addCleanup(workspace.runs.cancel)
    return workspace


def assert_auth_reads(test, site, previous, *, count=None):
    """Only read-only GitLab identity and configuration checks may be added."""
    extra = site.requests[len(previous):]
    test.assertFalse(site.writes)
    test.assertEqual(site.requests[:len(previous)], previous)
    test.assertEqual(extra, site.requests[:2] * (count if count is not None else len(extra) // 2))
