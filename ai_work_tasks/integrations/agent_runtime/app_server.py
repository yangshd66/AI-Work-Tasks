"""Persistent Codex app-server transport (protocol foundation, not yet the default).

Owns only the child process, JSON line framing, request correlation and inbound
events. No model call is made by construction or initialization. Incoming
server requests (including approvals) are queued, never auto-approved. The
future session controller owns authentication isolation, policy and persistence.
"""
import json
import os
import queue
import subprocess
import threading
from typing import Optional

MAX_PENDING_EVENTS = 4096
MAX_FRAME = 8 * 1024 * 1024


class AppServerError(RuntimeError):
    pass


class AppServerClient:
    def __init__(self, command, *, cwd=None, env=None):
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._pending = {}
        self._next_id = 0
        self._error: Optional[AppServerError] = None
        self.events = queue.Queue(maxsize=MAX_PENDING_EVENTS)
        self.proc = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding='utf-8', errors='strict', bufsize=1,
                                     start_new_session=os.name != 'nt')
        self._reader = threading.Thread(target=self._read, name='app-server-reader', daemon=True)
        self._stderr = threading.Thread(target=self._drain_stderr, name='app-server-stderr', daemon=True)
        self._reader.start()
        self._stderr.start()

    def _fail(self, error):
        with self._lock:
            if self._error is None:
                self._error = error
            pending = list(self._pending.values())
            self._pending.clear()
        for target in pending:
            try:
                target.put_nowait(error)
            except queue.Full:
                pass

    def _drain_stderr(self):
        # Local tools can print sensitive command/error context here. Drain it
        # to avoid blocking the transport; don't include it in public replies.
        try:
            for _line in self.proc.stderr:
                pass
        except (OSError, UnicodeError, ValueError):
            pass

    def _read(self):
        try:
            while True:
                line = self.proc.stdout.readline(MAX_FRAME + 1)
                if not line:
                    break
                if len(line) > MAX_FRAME:
                    raise AppServerError('智能体事件超过单帧限制。')
                if not line.strip():
                    continue
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise AppServerError('智能体返回了无效协议帧。')
                if 'id' in message and ('result' in message or 'error' in message) and 'method' not in message:
                    with self._lock:
                        target = self._pending.pop(message['id'], None)
                    if target is not None:
                        target.put_nowait(message)
                elif isinstance(message.get('method'), str):
                    # Server-initiated requests (id + method) are distinct from
                    # notifications but both require explicit handling upstairs.
                    self.events.put_nowait(message)
                else:
                    raise AppServerError('智能体返回了未知协议帧。')
        except queue.Full:
            self._fail(AppServerError('智能体事件队列已满，需重新连接。'))
            return
        except (OSError, UnicodeError, ValueError, AppServerError, TypeError) as error:
            detail = error if isinstance(error, AppServerError) else AppServerError('智能体协议解析失败。')
            self._fail(detail)
            return
        self._fail(AppServerError('智能体服务已断开。'))

    def _send(self, message):
        with self._lock:
            if self._error:
                raise self._error
        encoded = json.dumps(message, ensure_ascii=False, separators=(',', ':'))
        if len(encoded.encode('utf-8')) > MAX_FRAME:
            raise AppServerError('智能体请求超过单帧限制。')
        try:
            with self._write_lock:
                self.proc.stdin.write(encoded + '\n')
                self.proc.stdin.flush()
        except (OSError, UnicodeError, ValueError) as error:
            failure = AppServerError('智能体服务无法写入。')
            self._fail(failure)
            raise failure from error

    def request(self, method, params=None, timeout=20):
        with self._lock:
            if self._error:
                raise self._error
            self._next_id += 1
            ident = self._next_id
            inbox = queue.Queue(maxsize=1)
            self._pending[ident] = inbox
        try:
            message = {'id': ident, 'method': method}
            if params is not None:
                message['params'] = params
            self._send(message)
            try:
                response = inbox.get(timeout=timeout)
            except queue.Empty as error:
                raise AppServerError(f'智能体请求超时：{method}') from error
            if isinstance(response, AppServerError):
                raise response
            if 'error' in response:
                # The protocol error may contain provider-specific content. Keep
                # the user-facing error bounded and don't print raw frames/logs.
                error = response.get('error') or {}
                code = error.get('code') if isinstance(error, dict) else ''
                raise AppServerError(f'智能体请求失败：{method}（{code}）')
            return response.get('result')
        finally:
            with self._lock:
                self._pending.pop(ident, None)

    def notify(self, method, params=None):
        message = {'method': method}
        if params is not None:
            message['params'] = params
        self._send(message)

    def initialize(self, timeout=20):
        result = self.request('initialize', {
            'clientInfo': {'name': 'ai-work', 'title': 'AI Work', 'version': '1.2.0'},
            'capabilities': {'experimentalApi': False}
        }, timeout=timeout)
        self.notify('initialized')
        return result

    def next_event(self, timeout=0):
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            with self._lock:
                if self._error:
                    raise self._error
            return None

    def alive(self):
        """Whether the transport is still usable (process running, no protocol failure)."""
        with self._lock:
            if self._error:
                return False
        return self.proc.poll() is None

    def respond(self, ident, result):
        """Answer a server-initiated request (approval / question) by its raw id."""
        if result is None:
            self.notify('serverRequest/cancelled', {'requestId': ident})
            return
        self._send({'id': ident, 'result': result})

    def close(self):
        self._fail(AppServerError('智能体服务已关闭。'))
        try:
            with self._write_lock:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2)
        finally:
            for thread, stream in ((self._reader, self.proc.stdout), (self._stderr, self.proc.stderr)):
                thread.join(timeout=.5)
                if not thread.is_alive() and stream and not stream.closed:
                    stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


class AppServerTurnEvents:
    """Bind stream deltas to exactly one thread/turn before publishing text."""
    def __init__(self, thread_id, turn_id):
        self.thread_id = thread_id
        self.turn_id = turn_id
        self.items = {}
        self.terminal = ''
        self.error = ''

    @property
    def text(self):
        return '\n\n'.join(value for value in self.items.values() if value).strip()

    def apply(self, event):
        if self.terminal or 'id' in event:
            return False
        method = event.get('method')
        params = event.get('params')
        if not isinstance(params, dict) or params.get('threadId') != self.thread_id:
            return False
        if method == 'turn/completed':
            turn = params.get('turn') or {}
            if not isinstance(turn, dict) or turn.get('id') != self.turn_id:
                return False
            status = turn.get('status')
            if status not in ('completed', 'interrupted', 'failed'):
                return False
            # Reconcile final snapshots without appending duplicate deltas.
            for item in turn.get('items') or []:
                if isinstance(item, dict) and item.get('type') == 'agentMessage' and isinstance(item.get('text'), str):
                    self.items[str(item['id'])] = item['text']
            self.terminal = {'completed': 'finished', 'interrupted': 'stopped', 'failed': 'error'}[status]
            if self.terminal == 'error':
                self.error = '智能体回合执行失败。'
            return True
        if params.get('turnId') != self.turn_id:
            return False
        if method == 'item/agentMessage/delta':
            item = params.get('itemId')
            delta = params.get('delta')
            if isinstance(item, str) and isinstance(delta, str):
                self.items[item] = self.items.get(item, '') + delta
                return True
        elif method == 'item/completed':
            item = params.get('item') or {}
            if isinstance(item, dict) and item.get('type') == 'agentMessage' and isinstance(item.get('text'), str):
                self.items[str(item['id'])] = item['text']
                return True
        return False
