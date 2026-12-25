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
from . import work_tasks, workspace
from .workspace_ai import Runs
from .zentao_tasks import ZenTaoError


class TaskServer(ThreadingHTTPServer):
    def __init__(self, port, root):
        self.root = root
        self.token = secrets.token_urlsafe(32)
        self.workspace = workspace.Workspace(root, Runs())
        super().__init__(('127.0.0.1', port), Handler)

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
            if url.path == '/api/workspace':
                summary = parse_qs(url.query).get('summary') == ['1']
                return self.send(200, dict(self.server.workspace.state(summary), token=self.server.token))
            if url.path == '/api/workspace/attachment':
                query = dict((k, v[0]) for k, v in parse_qs(url.query).items())
                path = self.server.workspace.attachment(query.get('key', ''), query.get('id', ''))
                return self.send_attachment(path)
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
        try:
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
    parser.add_argument('--data-dir', type=Path, default=default_data_dir())
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--open', action='store_true')
    start = parser.add_mutually_exclusive_group()
    start.add_argument('--workspace', action='store_true', help='打开角色工作台（默认）')
    start.add_argument('--daily', action='store_true', help='直接打开每日任务')
    args = parser.parse_args()
    root = args.data_dir.expanduser().resolve()
    configuration(root)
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
