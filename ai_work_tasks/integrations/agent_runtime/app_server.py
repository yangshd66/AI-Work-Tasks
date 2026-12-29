"""Persistent Codex app-server transport.

Owns only the child process, JSON line framing, request correlation and inbound
events. No model call is made by construction or initialization. Incoming
server requests (including approvals) are queued, never auto-approved.

Event routing: one resident process may serve several threads at once (several
AI Work sessions on the same identity + workspace share it). Notifications are
therefore fanned out to every subscriber that matches the frame's thread/turn
(``subscribe``), and only frames nobody claimed fall into the legacy ``events``
queue. A late delta from thread A can never land in thread B's turn.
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
        self._subscribers = []  # list of (predicate, queue)
        self.events = queue.Queue(maxsize=MAX_PENDING_EVENTS)
        self.proc = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding='utf-8', errors='strict', bufsize=1,
                                     start_new_session=os.name != 'nt')
        self._reader = threading.Thread(target=self._read, name='app-server-reader', daemon=True)
        self._stderr = threading.Thread(target=self._drain_stderr, name='app-server-stderr', daemon=True)
        self._reader.start()
        self._stderr.start()

    # ------------------------------------------------------------------ events
    def subscribe(self, predicate):
        """Register ``predicate(message) -> bool``; matching notifications are delivered to the
        returned queue instead of the shared ``events`` queue. Returns an unsubscribe callable."""
        inbox = queue.Queue(maxsize=MAX_PENDING_EVENTS)
        entry = (predicate, inbox)
        with self._lock:
            self._subscribers.append(entry)
            error = self._error
        if error is not None:
            inbox.put_nowait(error)
        return inbox, lambda: self._unsubscribe(entry)

    def _unsubscribe(self, entry):
        with self._lock:
            if entry in self._subscribers:
                self._subscribers.remove(entry)

    def _fanout(self, message):
        """Deliver a notification to the first subscriber whose predicate claims it."""
        with self._lock:
            subscribers = list(self._subscribers)
        for predicate, inbox in subscribers:
            try:
                matched = predicate(message)
            except Exception:  # noqa: BLE001 - a broken subscriber must not break the transport
                matched = False
            if matched:
                try:
                    inbox.put_nowait(message)
                except queue.Full:
                    self._fail(AppServerError('智能体事件队列已满，需重新连接。'))
                return True
        return False

    def _fail(self, error):
        with self._lock:
            if self._error is None:
                self._error = error
            pending = list(self._pending.values())
            self._pending.clear()
            subscribers = [inbox for _predicate, inbox in self._subscribers]
        for target in (*pending, *subscribers):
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
                    if not self._fanout(message):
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


def thread_of(message):
    params = message.get('params') if isinstance(message.get('params'), dict) else {}
    return str(params.get('threadId') or ''), params


def _item_id(item):
    return str(item.get('id') or '') if isinstance(item, dict) else ''


class AppServerTurnEvents:
    """Bind stream deltas to exactly one thread/turn before publishing text.

    Besides the assistant text this records the tool calls the turn made (``steps``),
    so the UI can show what ran, in which order and how long each step took.
    """
    def __init__(self, thread_id, turn_id):
        self.thread_id = thread_id
        self.turn_id = turn_id
        self.items = {}
        self.terminal = ''
        self.error = ''
        self.usage = {}
        self.steps = []           # [{id, kind, title, status, started, ended, output}]
        self._step_index = {}     # item id -> step
        self.changed = False      # a delta/step/usage arrived since the last reset

    @property
    def text(self):
        return '\n\n'.join(value for value in self.items.values() if value).strip()

    def matches(self, event):
        """Whether this frame belongs to the bound thread (and turn, when known)."""
        if 'id' in event:
            return False
        thread_id, params = thread_of(event)
        if not thread_id or thread_id != self.thread_id:
            return False
        turn_id = str(params.get('turnId') or '')
        if turn_id:
            return bool(self.turn_id) and turn_id == self.turn_id
        turn = params.get('turn')
        if isinstance(turn, dict) and turn.get('id'):
            return bool(self.turn_id) and str(turn['id']) == self.turn_id
        # Thread-level frames (tokenUsage, name/updatedAt) have no turn id: they are
        # offered to the subscriber, which decides whether they are relevant.
        return True

    def apply(self, event):
        self.changed = False
        if self.terminal:
            return False
        thread_id, params = thread_of(event)
        if thread_id != self.thread_id:
            return False
        method = event.get('method')
        turn_id = str(params.get('turnId') or '')
        if method == 'turn/completed':
            turn = params.get('turn') or {}
            if not isinstance(turn, dict) or str(turn.get('id') or '') != self.turn_id:
                return False
            status = turn.get('status')
            if status not in ('completed', 'interrupted', 'failed'):
                return False
            for item in turn.get('items') or []:
                if not isinstance(item, dict):
                    continue
                if item.get('type') == 'agentMessage' and isinstance(item.get('text'), str):
                    self.items[str(item['id'])] = item['text']
                self._reconcile_step(item)
            for step in self.steps:
                if step['status'] == 'running':
                    step['status'] = 'failed' if status == 'failed' else 'done'
            self.terminal = {'completed': 'finished', 'interrupted': 'stopped', 'failed': 'error'}[status]
            if self.terminal == 'error':
                self.error = '智能体回合执行失败。'
                err = turn.get('error')
                if isinstance(err, dict) and err.get('message'):
                    self.error = str(err['message'])[:2000]
            self.changed = True
            return True
        if turn_id and turn_id != self.turn_id:
            return False
        if method == 'item/agentMessage/delta':
            item = params.get('itemId')
            delta = params.get('delta')
            if isinstance(item, str) and isinstance(delta, str):
                self.items[item] = self.items.get(item, '') + delta
                self.changed = True
                return True
        elif method == 'item/started':
            item = params.get('item') or {}
            if isinstance(item, dict) and item.get('type') != 'agentMessage':
                self._reconcile_step(item, status='running')
                return True
        elif method == 'item/completed':
            item = params.get('item') or {}
            if not isinstance(item, dict):
                return False
            if item.get('type') == 'agentMessage':
                if isinstance(item.get('text'), str):
                    self.items[str(item['id'])] = item['text']
                    self.changed = True
                    return True
                return False
            self._reconcile_step(item, status='done')
            return True
        elif method == 'thread/tokenUsage/updated':
            usage = params.get('tokenUsage')
            if isinstance(usage, dict):
                self.usage = usage
                self.changed = True
                return True
        return False

    def _reconcile_step(self, item, status='done'):
        """Create or update the step for a commandExecution / fileChange / mcpToolCall / reasoning item."""
        if not isinstance(item, dict) or not item.get('type') or item.get('type') == 'agentMessage':
            return
        ident = _item_id(item) or f'{item.get("type")}-{len(self.steps)}'
        step = self._step_index.get(ident)
        if step is None:
            step = dict(id=ident, kind=str(item.get('type')), title='', status=status, output='')
            self.steps.append(step)
            self._step_index[ident] = step
            self.changed = True
        else:
            step['status'] = status
        step['title'] = self._step_title(item)
        for key in ('command', 'aggregatedOutput', 'output', 'text', 'changes'):
            if item.get(key):
                value = item[key]
                if isinstance(value, str):
                    step['output'] = value[-4000:]
                elif isinstance(value, (list, dict)):
                    step['output'] = json.dumps(value, ensure_ascii=False)[:4000]
        exit_code = item.get('exitCode')
        if exit_code is not None:
            step['exit_code'] = exit_code
        if isinstance(item.get('durationMs'), (int, float)):
            step['duration_ms'] = int(item['durationMs'])

    @staticmethod
    def _step_title(item):
        kind = str(item.get('type') or '')
        if kind == 'commandExecution':
            cmd = item.get('command')
            if isinstance(cmd, str) and cmd.strip():
                return cmd.strip().splitlines()[0][:160]
            return '执行命令'
        if kind == 'fileChange':
            changes = item.get('changes')
            if isinstance(changes, dict) and changes:
                return '修改 ' + '、'.join(list(changes.keys())[:3]) + ('…' if len(changes) > 3 else '')
            if isinstance(changes, list) and changes:
                names = [str(c.get('path') or c.get('name') or '') for c in changes if isinstance(c, dict)]
                return '修改 ' + '、'.join(n for n in names[:3] if n)
            return '修改文件'
        if kind == 'mcpToolCall':
            return f"{item.get('server') or 'MCP'} · {item.get('tool') or '工具'}"
        if kind == 'reasoning':
            text = item.get('text') or item.get('summary')
            if isinstance(text, str) and text.strip():
                return text.strip().splitlines()[0][:120]
            if isinstance(text, list):
                return '思考中'
            return '思考'
        if kind == 'webSearch':
            return f"搜索 {item.get('query') or ''}".strip()
        if kind == 'imageView':
            return '查看图片'
        return kind
