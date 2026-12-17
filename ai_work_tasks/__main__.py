"""Serve the standalone daily-task workspace on the local computer."""
import argparse
import json
import secrets
import shutil
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .runtime import configuration, default_data_dir
from .work_task_materials import MAX_UPLOAD
from . import work_tasks, workspace, workspace_auth as auth
from .workspace_ai import Runs
from .zentao_tasks import ZenTaoError


class TaskServer(ThreadingHTTPServer):
    def __init__(self, port, root, host='127.0.0.1', public_origin=''):
        self.root = root
        self.token = secrets.token_urlsafe(32)
        self.workspace = workspace.Workspace(root, Runs())
        # Behind a reverse proxy the browser talks to the public origin, not to us.
        self.public_origin = public_origin.rstrip('/')
        self.allowed_hosts = set()
        if self.public_origin:
            self.allowed_hosts.add(urlsplit(self.public_origin).netloc)
        super().__init__((host, port), Handler)
        # server_port is only known after bind; 0.0.0.0/:: are wildcards, callers use 127.0.0.1.
        shown = '127.0.0.1' if host in ('0.0.0.0', '', '::') else host
        self.allowed_hosts.add(f'{shown}:{self.server_port}')

    def server_close(self):
        self.workspace.runs.cancel()
        super().server_close()

    @property
    def address(self):
        return f'http://127.0.0.1:{self.server_port}'

    def secure_cookies(self):
        return self.public_origin.startswith('https://')

    def auth_mode(self):
        """Legacy local mode until someone signs up; then login is required."""
        return auth.has_users(self.root)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, payload, mime='application/json; charset=utf-8'):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        elif mime.startswith('text/html'):
            payload = payload.replace(b'  <link rel="icon" href="/favicon.svg">\n', b'')
            payload = payload.replace(b'  <link rel="stylesheet" href="/navigation.css">\n', b'')
        self.headers_for(status, len(payload), mime)
        self.end_headers()
        self.wfile.write(payload)

    def headers_for(self, status, size, mime):
        self.send_response(status)
        self.send_header('Content-Length', str(size))
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")

    def send_attachment(self, path):
        with path.open('rb') as source:
            self.headers_for(200, path.stat().st_size, 'application/octet-stream')
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(path.name))
            self.end_headers()
            shutil.copyfileobj(source, self.wfile)

    def local_host(self):
        """Accept our own address plus the configured public origin (reverse proxy)."""
        return self.headers.get('Host', '') in self.server.allowed_hosts

    def trusted_origin(self):
        origin = self.headers.get('Origin')
        if not origin:
            return True
        if origin == self.server.address:
            return True
        public = self.server.public_origin
        return bool(public) and origin.rstrip('/') == public

    def current_user(self):
        return auth.session_user(self.server.root, auth.cookie_header(self.headers))[0]

    def require_user(self):
        user = self.current_user()
        if self.server.auth_mode() and not user:
            raise PermissionError('请先登录。')
        return user

    def do_GET(self):
        if not self.local_host():
            return self.send(403, {'error': '请使用本机启动地址。'})
        url = urlsplit(self.path)
        if url.path == '/':
            self.send_response(302)
            self.send_header('Location', '/workspace')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return
        try:
            if url.path == '/favicon.ico':
                return self.send(204, b'')
            if url.path in workspace.ASSETS:
                asset, mime = workspace.ASSETS[url.path]
                charset = '' if mime.startswith('image/') else '; charset=utf-8'
                return self.send(200, (Path(__file__).parent / asset).read_bytes(), mime + charset)
            if url.path == '/api/auth/me':
                user = self.current_user()
                return self.send(200, dict(auth.public_user(user) if user else {},
                                          mode=self.server.auth_mode() and 'login' or 'local',
                                          token=self.server.token))
            if url.path == '/api/workspace':
                summary = parse_qs(url.query).get('summary') == ['1']
                user = self.require_user()
                return self.send(200, dict(self.server.workspace.state(summary, user), token=self.server.token))
            if url.path == '/api/workspace/attachment':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                path = self.server.workspace.attachment(query.get('key', ''), query.get('id', ''))
                return self.send_attachment(path)
            if work_tasks.handle_get(self, url, self.server.root, self.server.token, parse_qs(url.query)):
                return
        except ZenTaoError as error:
            return self.send(502, {'error': str(error)})
        except PermissionError as error:
            return self.send(401, {'error': str(error)})
        except (ValueError, OSError, TypeError) as error:
            return self.send(400, {'error': str(error)})
        self.send(404, {'error': '页面不存在。'})

    def do_POST(self):
        if (not self.local_host() or not self.trusted_origin()
                or self.headers.get('X-Notebook-Token') != self.server.token):
            return self.send(403, {'error': '保存请求未获授权，请刷新页面。'})
        url = urlsplit(self.path)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if url.path.startswith('/api/auth/'):
                return self.handle_auth_post(url.path, length)
            if url.path == '/api/workspace/attachment-upload':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                result = self.server.workspace.upload(query, self.rfile, length, query.get('name', ''))
                return self.send(200, result)
            if url.path == '/api/work-tasks/attachment-upload' and 0 < length <= MAX_UPLOAD:
                return work_tasks.handle_upload(self, self.server.root, parse_qs(url.query), length)
            if not 0 < length <= 2_000_000 or url.path == '/api/work-tasks/attachment-upload':
                raise ValueError('内容过长或为空。')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError('请求内容格式错误。')
            if url.path.startswith('/api/workspace/'):
                user = self.require_user()
                result = self.server.workspace.action(url.path.split('/')[-1], body, user=user)
                return self.send(200, result)
            if work_tasks.handle_post(self, url.path, body, self.server.root):
                return
        except ZenTaoError as error:
            return self.send(502, {'error': str(error)})
        except FileExistsError as error:
            return self.send(409, {'error': str(error)})
        except PermissionError as error:
            return self.send(401, {'error': str(error)})
        except (ValueError, OSError, TypeError) as error:
            return self.send(400, {'error': str(error)})
        self.send(404, {'error': '操作不存在。'})

    def handle_auth_post(self, path, length):
        if not 0 <= length <= 100_000:
            raise ValueError('请求内容格式错误。')
        raw = self.rfile.read(length) if length else b'{}'
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError('请求内容格式错误。')
        name = path.rsplit('/', 1)[-1]
        if name in ('register', 'login'):
            if name == 'register':
                user = auth.register(self.server.root, body.get('account', ''), body.get('password', ''),
                                     body.get('role', ''), body.get('name', ''))
                # Registering while already signed in (e.g. an admin creating a colleague's
                # account) must not replace the caller's own session.
                if self.current_user():
                    return self.send(200, auth.public_user(user))
            else:
                user = auth.authenticate(self.server.root, body.get('account', ''), body.get('password', ''))
            token, expires = auth.start_session(self.server.root, user['id'])
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Set-Cookie', auth.set_cookie(token, expires, self.server.secure_cookies()))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return self.wfile.write(json.dumps(auth.public_user(user), ensure_ascii=False).encode('utf-8'))
        if name == 'logout':
            auth.end_session(self.server.root, auth.cookie_header(self.headers))
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Set-Cookie', auth.clear_cookie(self.server.secure_cookies()))
            self.end_headers()
            return self.wfile.write(b'{}')
        if name == 'password':
            # Change my own password: prove the old one, keep this session, drop all others.
            token = auth.cookie_header(self.headers)
            user, token = auth.session_user(self.server.root, token)
            if not user:
                raise PermissionError('请先登录。')
            auth.change_password(self.server.root, user['id'], body.get('old', ''), body.get('new', ''),
                                 keep_token=token)
            return self.send(200, {'ok': True})
        if name == 'users':
            admin = self.current_user()
            if not admin or admin['role'] != 'admin':
                raise PermissionError('仅管理员可管理用户。')
            action = str(body.get('action', ''))
            target = str(body.get('id', ''))
            if action == 'reset':
                auth.reset_password(self.server.root, target, body.get('password', ''))
                return self.send(200, {'ok': True})
            if action in ('role', 'disable', 'enable', 'name'):
                user = auth.update_user(self.server.root, target,
                                        role=body.get('role') if action == 'role' else None,
                                        disabled=True if action == 'disable' else None if action != 'enable' else False,
                                        name=body.get('name') if action == 'name' else None)
                return self.send(200, {'user': auth.public_user(user)})
            if action == 'list':
                return self.send(200, {'users': [auth.public_user(u) for u in auth.list_users(self.server.root)]})
            raise ValueError('用户管理操作不存在。')
        raise ValueError('认证操作不存在。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=default_data_dir())
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--host', default='127.0.0.1',
                        help='监听地址；部署到服务器时用 0.0.0.0（默认仅本机）')
    parser.add_argument('--public-origin', default='',
                        help='用户访问的正式地址，如 https://ai.example.com；部署时必填，用于放行 Host/Origin 并启用安全 Cookie')
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--init-admin', nargs=2, metavar=('ACCOUNT', 'PASSWORD'),
                        help='创建首个管理员账号后退出（不启动服务）')
    start = parser.add_mutually_exclusive_group()
    start.add_argument('--workspace', action='store_true', help='打开角色工作台（默认）')
    start.add_argument('--daily', action='store_true', help='直接打开每日任务')
    args = parser.parse_args()
    root = args.data_dir.expanduser().resolve()
    configuration(root)
    if args.init_admin:
        try:
            user = auth.create_admin(root, args.init_admin[0], args.init_admin[1])
        except (ValueError, FileExistsError) as error:
            raise SystemExit(str(error))
        print(f"管理员 {user['account']} 已创建，数据目录：{root}", flush=True)
        return
    with TaskServer(args.port, root, args.host, args.public_origin) as server:
        url = (server.public_origin or server.address) + ('/daily/tasks' if args.daily else '/workspace')
        print(f'listening on {args.host}:{server.server_port}  ->  {url}', flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
