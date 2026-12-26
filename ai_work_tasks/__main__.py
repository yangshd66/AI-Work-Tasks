"""Serve the standalone daily-task workspace on the local computer."""
import argparse
import getpass
import json
import secrets
import shutil
import threading
import webbrowser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .admin_session import AccessDenied, initialize
from .runtime import configuration, default_data_dir
from .work_task_materials import MAX_UPLOAD
from . import binding, work_tasks, workspace
from .workspace_ai import Runs
from .zentao_tasks import ZenTaoError


class TaskServer(ThreadingHTTPServer):
    def __init__(self, port, root, *, admin_password=None):
        self.root = root
        self.token = secrets.token_urlsafe(32)
        self.workspace = workspace.Workspace(root, Runs(), admin_password=admin_password)
        self.admin_token = secrets.token_urlsafe(32) if self.workspace.admin else None
        self._ticket = secrets.token_urlsafe(32) if self.workspace.admin else None
        self._ticket_lock = threading.Lock()
        super().__init__(('127.0.0.1', port), Handler)
        self.workspace.http_origin = self.address

    @property
    def launch_url(self):
        """Browser/desktop entry. A management ticket can be exchanged exactly once."""
        return self.address + '/workspace' + ('?ticket=' + self._ticket if self._ticket else '')

    def redeem(self, ticket):
        with self._ticket_lock:
            if self._ticket and secrets.compare_digest(self._ticket.encode(), ticket.encode()):
                self._ticket = None
                return True
        return False

    def server_close(self):
        self.workspace.runs.cancel()
        super().server_close()

    @property
    def address(self):
        return f'http://127.0.0.1:{self.server_port}'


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
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def authorize_path(self, url, write=False):
        if url.path.startswith(('/api/work-tasks', '/daily/')):
            remote = url.path in ('/api/work-tasks/gitlab-projects', '/api/work-tasks/repos')
            supplied = parse_qs(url.query).get('role', [None])[0]
            self.server.workspace.check_daily(write or remote, supplied)
        if not self.server.workspace.admin or not url.path.startswith('/api/'):
            return
        # The normal notebook token protects POSTs but never grants admin access.
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get('Cookie', ''))
        except CookieError:
            pass
        item = cookie.get(f'admin_{self.server.server_port}')
        provided = self.headers.get('X-Admin-Token') or (item.value if item else '')
        if not secrets.compare_digest(provided.encode(), self.server.admin_token.encode()):
            raise AccessDenied('仅限独立管理会话。')
        # Workspace authorizes each data operation online, including direct calls.
        if (url.path not in {'/api/workspace/' + name for name in workspace.ADMIN_ACTIONS}
                if write else url.path != '/api/workspace'):
            raise AccessDenied('管理会话仅可读取公司数据。')

    def do_GET(self):
        if not self.local_host():
            return self.send(403, {'error': '请使用本机启动地址。'})
        url = urlsplit(self.path)
        if url.path == '/workspace' and self.server.workspace.admin and url.query:
            ticket = parse_qs(url.query).get('ticket', [''])[0]
            if not self.server.redeem(ticket):
                return self.send(403, {'error': '管理入口已失效。'})
            self.send_response(303)
            self.send_header('Set-Cookie', f'admin_{self.server.server_port}={self.server.admin_token}; '
                             'Path=/api/workspace; HttpOnly; SameSite=Strict')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Location', '/workspace')
            self.end_headers()
            return
        if url.path == '/':
            self.send_response(302)
            self.send_header('Location', '/workspace')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return
        try:
            self.authorize_path(url)
            if url.path == '/favicon.ico':
                return self.send(204, b'')
            if url.path == '/oauth/gitlab/callback':
                if self.server.workspace.admin:
                    raise AccessDenied('管理会话不能完成员工绑定。')
                binding.oauth_callback(self.server.root, parse_qs(url.query),
                                       self.server.address + '/oauth/gitlab/callback')
                self.send_response(303)
                self.send_header('Location', '/workspace')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                return
            if not binding.ready(self.server.root):
                if url.path in ('/daily/tasks',) or url.path.startswith(('/api/work-tasks', '/daily/')):
                    raise AccessDenied('请先完成禅道和 Git 账号绑定。')
                if url.path.startswith('/api/') and url.path != '/api/workspace':
                    raise AccessDenied('请先完成禅道和 Git 账号绑定。')
            if url.path in workspace.ASSETS:
                asset, mime = workspace.ASSETS[url.path]
                charset = '' if mime.startswith('image/') else '; charset=utf-8'
                return self.send(200, (Path(__file__).parent / asset).read_bytes(), mime + charset)
            if url.path == '/api/workspace':
                summary = parse_qs(url.query).get('summary') == ['1']
                return self.send(200, dict(self.server.workspace.state(summary), token=self.server.token))
            if url.path == '/api/workspace/attachment':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                path = self.server.workspace.attachment(query.get('key', ''), query.get('id', ''))
                return self.send_attachment(path)
            if work_tasks.handle_get(self, url, self.server.root, self.server.token, parse_qs(url.query)):
                return
        except AccessDenied as error:
            return self.send(403, {'error': str(error)})
        except ZenTaoError as error:
            return self.send(502, {'error': str(error)})
        except (ValueError, OSError, TypeError) as error:
            return self.send(400, {'error': str(error)})
        except Exception as error:  # noqa: BLE001 - a broken handler must not drop the connection silently.
            return self.send(500, {'error': f'读取失败：{error} ({type(error).__name__})'})
        self.send(404, {'error': '页面不存在。'})

    def do_POST(self):
        origin = self.headers.get('Origin')
        if (not self.local_host() or (origin and origin != self.server.address)
                or self.headers.get('X-Notebook-Token') != self.server.token):
            return self.send(403, {'error': '保存请求未获本地授权，请刷新页面。'})
        url = urlsplit(self.path)
        try:
            self.authorize_path(url, write=True)
            if (not binding.ready(self.server.root)
                    and url.path not in {'/api/workspace/' + name for name in binding.ALLOWED_ACTIONS}):
                raise AccessDenied('请先完成禅道和 Git 账号绑定。')
            length = int(self.headers.get('Content-Length', '0'))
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
                result = self.server.workspace.action(url.path.split('/')[-1], body)
                return self.send(200, result)
            if url.path.startswith('/api/work-tasks/') and 'role' in body:
                self.server.workspace.check_daily(True, body['role'])
            if work_tasks.handle_post(self, url.path, body, self.server.root):
                return
        except AccessDenied as error:
            return self.send(403, {'error': str(error)})
        except ZenTaoError as error:
            return self.send(502, {'error': str(error)})
        except FileExistsError as error:
            return self.send(409, {'error': str(error)})
        except (ValueError, OSError, TypeError) as error:
            return self.send(400, {'error': str(error)})
        self.send(404, {'error': '操作不存在。'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=default_data_dir())
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--open', action='store_true')
    start = parser.add_mutually_exclusive_group()
    start.add_argument('--workspace', action='store_true', help='打开角色工作台（默认）')
    start.add_argument('--daily', action='store_true', help='直接打开每日任务')
    start.add_argument('--init-admin', action='store_true', help='仅在本机初始化管理口令')
    start.add_argument('--admin', action='store_true', help='使用独立管理会话')
    args = parser.parse_args()
    root = args.data_dir.expanduser().resolve()
    configuration(root)
    password = getpass.getpass('本机管理口令：') if args.admin or args.init_admin else None
    try:
        if args.init_admin:
            if password != getpass.getpass('再次输入管理口令：'):
                parser.error('两次输入不一致。')
            initialize(root, password)
            print('本机管理口令已初始化。')
            return
        server = TaskServer(args.port, root, admin_password=password)
    except AccessDenied as error:
        parser.error(str(error))
    except FileExistsError as error:
        parser.error('本机管理口令已存在。' if args.init_admin else str(error))
    del password
    with server:
        url = (server.address + '/daily/tasks' if args.daily and (server.workspace.admin or binding.ready(root))
               else server.launch_url)
        print(url, flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
