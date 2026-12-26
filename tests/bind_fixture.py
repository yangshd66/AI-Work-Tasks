"""Loopback GitLab user and ZenTao login for mandatory dual-account binding."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from ai_work_tasks import binding
from ai_work_tasks.runtime import configuration


class GitLabUser(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _token(self):
        private = self.headers.get('PRIVATE-TOKEN') or ''
        bearer = self.headers.get('Authorization') or ''
        token = bearer.split(' ', 1)[1] if bearer.lower().startswith('bearer ') else ''
        self.server.auth_headers.append((bool(private), bool(token)))
        if private and token:
            return ''
        return private or token

    def do_POST(self):
        site = self.server
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length).decode() if length else ''
        site.posts.append((self.path, body))
        if self.path == '/oauth/token':
            fields = {k: v[0] for k, v in parse_qs(body).items()}
            pending = site.codes.get(fields.get('code'))
            if (not pending or pending.get('used') or fields.get('code_verifier') != pending.get('verifier')
                    or fields.get('redirect_uri') != pending.get('redirect_uri')
                    or fields.get('client_id') != site.client_id):
                return self._json(400, {'error': 'invalid_grant'})
            pending['used'] = True
            return self._json(200, {'access_token': site.oauth_token, 'token_type': 'bearer'})
        self._json(405, {'error': 'method'})

    def do_GET(self):
        site = self.server
        site.requests.append((self.path, self._token()))
        if self.path.startswith('/oauth/authorize'):
            query = parse_qs(self.path.split('?', 1)[-1] if '?' in self.path else '')
            code = 'code-' + str(len(site.codes) + 1)
            site.codes[code] = dict(verifier=site.challenge_to_verifier.get(query.get('code_challenge', [''])[0], ''),
                                    redirect_uri=query.get('redirect_uri', [''])[0], used=False,
                                    state=query.get('state', [''])[0],
                                    challenge=query.get('code_challenge', [''])[0])
            location = query.get('redirect_uri', [''])[0] + '?code=' + code + '&state=' + query.get('state', [''])[0]
            self.send_response(302)
            self.send_header('Location', location)
            self.end_headers()
            return
        if self.path == '/api/v4/user':
            if site.user_status != 200 or self._token() not in site.tokens:
                return self._json(site.user_status if site.user_status != 200 else 401, {'message': 'unauthorized'})
            return self._json(200, site.user)
        self._json(404, {})

    def _json(self, status, payload):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class BindZenTao(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        site = self.server
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode()
        fields = {k: v[0] for k, v in parse_qs(body).items()}
        site.posts.append((self.path, fields.get('account')))
        if self.path == '/user-login.html':
            if site.login_fail or fields.get('account') != site.account:
                return self._reply({'result': 'fail', 'message': '登录失败'})
            return self._reply({'result': 'success'})
        self._reply({'result': 'fail'})

    def do_GET(self):
        if self.path == '/user-login.html':
            return self._reply('<input name="verifyRand" value="abc">', 'text/html')
        self._reply({'status': 'fail'})

    def _reply(self, value, mime='application/json'):
        raw = (value if isinstance(value, str) else json.dumps(value)).encode()
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _serve(test, handler):
    site = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=site.serve_forever, args=(.01,), daemon=True)
    thread.start()
    test.addCleanup(site.server_close)
    test.addCleanup(thread.join, 2)
    test.addCleanup(site.shutdown)
    site.url = f'http://127.0.0.1:{site.server_port}'
    return site


def start_gitlab_user(test, *, username='alice', token='mock-gitlab-token'):
    site = _serve(test, GitLabUser)
    site.requests, site.posts, site.codes, site.auth_headers = [], [], {}, []
    site.challenge_to_verifier = {}
    site.user = dict(id=11, username=username, state='active')
    site.user_status = 200
    site.tokens = {token, 'mock-token', 'oauth-access-token'}
    site.oauth_token = 'oauth-access-token'
    site.client_id = 'public-client'
    site.token = token
    return site


def start_bind_zentao(test, *, account='alice', login_fail=False):
    site = _serve(test, BindZenTao)
    site.posts = []
    site.account = account
    site.login_fail = login_fail
    return site


def _write_local(root, values):
    current = {}
    path = Path(root) / 'local.json'
    if path.exists():
        current = json.loads(path.read_text(encoding='utf-8'))
    current.update(values)
    path.write_text(json.dumps(current), encoding='utf-8')


class FakeVault:
    """In-memory stand-in for the system keyring. Never talks to the real vault."""

    def __init__(self):
        self.data = {}

    def set_password(self, key, account, value):
        self.data[(key, account)] = value

    def get_password(self, key, account):
        return self.data.get((key, account))

    def delete_password(self, key, account):
        self.data.pop((key, account), None)


def bind_open(test, root, *, zentao_url=None, zentao_account='alice', gitlab_account='alice',
              gitlab=None, zentao=None, verify=True):
    env = patch.dict(os.environ, WORK_TASK_GITLAB_TOKEN='mock-gitlab-token',
                     WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1')
    env.start()
    test.addCleanup(env.stop)
    gitlab = gitlab or start_gitlab_user(test, username=gitlab_account)
    if zentao_url is None:
        zentao = zentao or start_bind_zentao(test, account=zentao_account)
        zentao_url = zentao.url
    Path(root).mkdir(parents=True, exist_ok=True)
    _write_local(root, dict(gitlab_url=gitlab.url, gitlab_account=gitlab_account,
                            zentao_url=zentao_url, zentao_account=zentao_account))
    test.addCleanup(binding.invalidate, root)
    if verify:
        binding.ensure(root, live=True)
    return gitlab, zentao


def bind_company(test, root, site, *, zentao=None, zentao_account=None, verify=True):
    account = zentao_account or site.config['members'][0]['zentao_account']
    env = patch.dict(os.environ, WORK_TASK_ZENTAO_PASSWORD='mock', no_proxy='127.0.0.1')
    env.start()
    test.addCleanup(env.stop)
    current = {}
    local_path = Path(root) / 'local.json'
    if local_path.exists():
        current = json.loads(local_path.read_text(encoding='utf-8'))
    existing = current.get('zentao_url') or ''
    if zentao is None and existing.startswith('http://127.0.0.1:'):
        address = existing
    else:
        zentao = zentao or start_bind_zentao(test, account=account)
        address = getattr(zentao, 'url', None) or f'http://127.0.0.1:{zentao.server_port}'
    site.config.setdefault('sites', {})['zentao_url'] = address
    local = dict(site.local)
    local.update(current)
    local.update(zentao_url=address, zentao_account=account)
    _write_local(root, local)
    test.addCleanup(binding.invalidate, root)
    if verify:
        binding.ensure(root, live=True)
    return zentao
