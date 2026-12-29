"""Serve the standalone daily-task workspace on the local computer."""
import argparse
import json
import secrets
import shutil
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from ai_work_tasks.runtime import app_name, configuration, default_data_dir
from ai_work_tasks.tasks.work_task_materials import MAX_UPLOAD
from ai_work_tasks.tasks import work_tasks
from ai_work_tasks.workbench import workspace
from ai_work_tasks.integrations.workspace_ai import Runs
from ai_work_tasks.integrations import workspace_accounts as accounts
from ai_work_tasks.integrations.agent_runtime import session as agent_session
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError


def reset_role(root):
    """The only way to change a chosen role: an explicit command-line reset.

    A wrong role on an existing directory would mix two roles' tasks, so this refuses when the
    directory already holds tasks or profiles. Use a new data directory in that case.
    """
    local = workspace.read_workspace(root)
    if local.get('tasks') or local.get('profiles'):
        raise SystemExit('该数据目录已有任务或项目，不能重置角色。请换一个新的数据目录。')
    local.pop('role', None)
    # Readers index ``local['role']`` directly, so keep the key with its "not chosen" value.
    local['role'] = ''
    workspace.atomic(root / 'workspace.json', workspace.json_text(local))


class TaskServer(ThreadingHTTPServer):
    def __init__(self, port, root):
        self.root = root
        self.token = secrets.token_urlsafe(32)
        self.workspace = workspace.Workspace(root, Runs(), app=app_name())
        self.update_guard = threading.Lock()
        self.active_posts = 0
        self.updating = False
        self.update_started = False
        self.update_state = lambda: {'enabled': False, 'available': False, 'message': '此运行方式不支持本地软件更新。'}
        self.update_summary = self.update_state
        self.update_preference = None
        self.update_progress = lambda: {}
        self.update_install = None
        self.update_shutdown = None
        super().__init__(('127.0.0.1', port), Handler)
        # The usage of the accounts signed in right now is read in the background so the status
        # bar and the account cards have numbers on first paint, without a visit to Settings.
        accounts.start_prime(root)

    def server_close(self):
        self.workspace.runs.cancel()
        # Resident agent processes are children of this server; they go with it.
        try:
            agent_session.POOL.close()
        except Exception:  # noqa: BLE001 - shutdown must not mask the real exit
            pass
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

    STREAM_IDLE_SECONDS = 90
    STREAM_MAX_SECONDS = 16 * 60

    def stream_chat_events(self, sid, cursor):
        """Long-lived SSE feed of one session's turn: ``event: delta|step|phase|error|done``.

        Each frame carries ``id: <cursor>`` so a reconnecting EventSource resumes after the
        last frame it saw (``Last-Event-ID``). The feed ends after ``done`` or after the
        session's job disappears; a comment heartbeat every 15 s keeps proxies from idling out.
        """
        from ai_work_tasks.integrations import workspace_chat
        sid = str(sid or '')
        if not sid:
            return self.send(400, {'error': '缺少会话编号。'})
        try:
            cursor = int(cursor or 0)
        except (TypeError, ValueError):
            cursor = 0
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Connection', 'close')
        self.end_headers()
        began = time.monotonic()
        beat = began
        try:
            while True:
                rows, cursor, pending = workspace_chat.events_since(self.server.root, sid, cursor)
                for row in rows:
                    kind = str(row.get('kind') or 'delta')
                    body = {k: v for k, v in row.items() if k not in ('kind', 'at')}
                    if kind == 'done' and pending is None:
                        body.setdefault('state', 'finished')
                    self.wfile.write(f'id: {cursor}\nevent: {kind}\ndata: '.encode('utf-8'))
                    self.wfile.write(json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
                    self.wfile.write(b'\n\n')
                self.wfile.flush()
                if any(row.get('kind') == 'done' for row in rows):
                    return
                now = time.monotonic()
                if now - began > self.STREAM_MAX_SECONDS:
                    # Bound the feed; the client reconnects and resumes by cursor.
                    self.wfile.write(b': keep-alive\n\n')
                    self.wfile.flush()
                    return
                if pending is None and now - began > 2:
                    # No running job (never started, or already finished and reaped): the
                    # client falls back to a fresh chat-open snapshot.
                    self.wfile.write(b'event: end\ndata: {}\n\n')
                    self.wfile.flush()
                    return
                if now - beat >= 15:
                    self.wfile.write(b': keep-alive\n\n')
                    self.wfile.flush()
                    beat = now
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def local_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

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
                return self.send(200, workspace.read_asset(asset), mime + charset)
            vendor = workspace.vendor_asset(url.path)
            if vendor:
                return self.send(200, *vendor)
            if url.path == '/api/workspace/app-update-progress':
                return self.send(200, self.server.update_progress())
            if url.path == '/api/workspace':
                summary = parse_qs(url.query).get('summary') == ['1']
                return self.send(200, dict(self.server.workspace.state(summary),
                                           token=self.server.token, app_update=self.server.update_summary()))
            if url.path == '/api/workspace/chat-image':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                path, mime = self.server.workspace.chat_image(query.get('sid', ''), query.get('name', ''))
                return self.send(200, path.read_bytes(), mime)
            if url.path == '/api/workspace/chat-events':
                # Server-sent events for one chat session's running turn. EventSource cannot
                # set headers, so the local token travels in the query string and is checked
                # the same way as X-Notebook-Token; the Host check above already pins loopback.
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                if query.get('token') != self.server.token:
                    return self.send(403, {'error': '事件流未获本地授权，请刷新页面。'})
                return self.stream_chat_events(query.get('id', ''), query.get('cursor', self.headers.get('Last-Event-ID', '0')))
            if url.path == '/api/workspace/attachment':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                path = self.server.workspace.attachment(query.get('key', ''), query.get('id', ''))
                return self.send_attachment(path)
            if (url.path.startswith('/daily/') or url.path.startswith('/api/work-tasks')) \
                    and not self.server.workspace.setup()['ready']:
                # The daily hours page reads ZenTao and Git; keep it behind the first-run setup too.
                if url.path.startswith('/api/'):
                    return self.send(409, {'error': '请先完成首次配置：选择角色，并保存禅道与 GitLab 连接。'})
                self.send_response(302)
                self.send_header('Location', '/workspace')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                return
            if work_tasks.handle_get(self, url, self.server.root, self.server.token, parse_qs(url.query)):
                return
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
        install = url.path == '/api/workspace/app-update-install'
        # Reserve an exclusive update boundary without serializing normal API
        # requests. In-flight changes finish first; new writes are refused until
        # the desktop closes. The same token/origin checks apply to update calls.
        with self.server.update_guard:
            if self.server.updating or (install and self.server.active_posts):
                return self.send(409, {'error': '有操作正在进行，请稍后再更新。'})
            if install:
                self.server.updating = True
            else:
                self.server.active_posts += 1
        try:
            return self._dispatch_post(url)
        finally:
            with self.server.update_guard:
                if install:
                    if not self.server.update_started:
                        self.server.updating = False
                else:
                    self.server.active_posts -= 1

    def _dispatch_post(self, url):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if url.path == '/api/workspace/attachment-upload':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                result = self.server.workspace.upload(query, self.rfile, length, query.get('name', ''))
                return self.send(200, result)
            if url.path == '/api/work-tasks/attachment-upload' and 0 < length <= MAX_UPLOAD:
                return work_tasks.handle_upload(self, self.server.root, parse_qs(url.query), length)
            cap = 12_000_000 if url.path == '/api/workspace/chat-send' else 2_000_000
            if not 0 < length <= cap or url.path == '/api/work-tasks/attachment-upload':
                raise ValueError('内容过长或为空。')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError('请求内容格式错误。')
            if url.path == '/api/workspace/app-update-preference':
                if not self.server.update_preference:
                    raise ValueError('仅 macOS 安装版支持更新设置。')
                return self.send(200, self.server.update_preference(body.get('automatic')))
            if url.path == '/api/workspace/app-update-state':
                return self.send(200, self.server.update_state())
            if url.path == '/api/workspace/app-update-install':
                if not self.server.update_install or not self.server.update_shutdown:
                    raise ValueError('请在 macOS 打包客户端中更新软件。')
                result = self.server.update_install(body.get('build_id'))
                self.server.update_started = True
                try:
                    return self.send(200, result)
                finally:
                    self.server.update_shutdown()
            if url.path.startswith('/api/workspace/'):
                result = self.server.workspace.action(url.path.split('/')[-1], body)
                return self.send(200, result)
            if url.path.startswith('/api/work-tasks') and not self.server.workspace.setup()['ready']:
                return self.send(409, {'error': '请先完成首次配置：选择角色，并保存禅道与 GitLab 连接。'})
            if work_tasks.handle_post(self, url.path, body, self.server.root):
                return
        except ZenTaoError as error:
            return self.send(502, {'error': str(error)})
        except FileExistsError as error:
            return self.send(409, {'error': str(error)})
        except (ValueError, OSError, TypeError) as error:
            return self.send(400, {'error': str(error)})
        self.send(404, {'error': '操作不存在。'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=None)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--app', choices=('tasks', 'manage'), default=None,
                        help='启动哪个产品：tasks（员工工作台，默认）或 manage（管理员）')
    parser.add_argument('--reset-role', action='store_true',
                        help='清除已选择的角色，下次启动重新选择（仅限还没有任务或项目的数据目录）')
    start = parser.add_mutually_exclusive_group()
    start.add_argument('--workspace', action='store_true', help='打开角色工作台（默认）')
    start.add_argument('--daily', action='store_true', help='直接打开每日任务')
    args = parser.parse_args()
    if args.app:
        import os
        os.environ['AI_WORK_APP'] = args.app
    if args.reset_role and args.app is None and app_name() != 'tasks':
        parser.error('--reset-role 需要与 --app 一起指定，以免改错数据目录。')
    root = (args.data_dir or default_data_dir()).expanduser().resolve()
    configuration(root)
    if args.reset_role:
        reset_role(root)
        print('已清除角色，下次启动时会重新选择。', flush=True)
    with TaskServer(args.port, root) as server:
        url = server.address + ('/daily/tasks' if args.daily else '/workspace')
        print(url, flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
