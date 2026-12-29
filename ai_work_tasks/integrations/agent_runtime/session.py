"""Resident Codex app-server sessions: one long-lived process per (identity, workspace).

The transport in ``app_server.py`` owns a single child process. This module owns *which*
process a turn may use and for how long:

- ``AppServerPool`` keeps at most one initialized client per ``(account identity, cwd)``.
  A turn for another identity or workspace never reuses a process started for a different
  one: the pool keys on both, so switching the signed-in account or the working directory
  starts a fresh process instead of resuming the wrong thread.
- ``AppServerSession`` opens (or resumes) exactly one thread on that client, starts one
  turn, and pumps notifications until ``turn/completed``. Stream deltas are bound to that
  thread/turn through ``AppServerTurnEvents`` so late or foreign events never leak in.
- Server-initiated requests (approvals, questions) are never auto-approved. A headless turn
  cannot wait for a person, so each is answered ``decline`` / cancelled, which the server
  treats as "not allowed" and the turn ends or continues without that action.

Nothing here touches the session store, the browser or model quota by itself.
"""
import queue
import subprocess
import threading
import time
from typing import Optional

from ai_work_tasks.integrations.agent_runtime.app_server import AppServerClient, AppServerError, AppServerTurnEvents
from ai_work_tasks.integrations.agent_runtime.commands import build_app_server_command

INIT_TIMEOUT = 60          # codex app-server cold start can take a few seconds; allow more
THREAD_TIMEOUT = 60        # thread/start, thread/resume
TURN_START_TIMEOUT = 30    # turn/start acknowledgement
IDLE_TTL = 1800            # an unused resident process is stopped after this many seconds
MAX_RESIDENT = 4           # and at most this many stay resident at once
CANCEL_GRACE = 10          # seconds to wait for turn/completed after turn/interrupt


class TurnNotStarted(AppServerError):
    """The turn was never handed to the server: the caller may fall back to ``codex exec``."""


class TurnCancelled(AppServerError):
    """The user interrupted the turn."""


class AppServerPool:
    """Resident, initialized app-server clients keyed by (identity, cwd)."""

    def __init__(self, spawn=None):
        self._spawn = spawn or self._spawn_default
        self._lock = threading.Lock()
        self._clients = {}  # key -> dict(client, touched)

    @staticmethod
    def _spawn_default(exe, cwd, env):
        return AppServerClient(build_app_server_command('codex', exe), cwd=cwd, env=env)

    @staticmethod
    def key(identity, cwd):
        return (str(identity or ''), str(cwd or ''))

    def acquire(self, exe, cwd, env, identity):
        """An initialized client for this identity and workspace, starting one if needed."""
        key = self.key(identity, cwd)
        with self._lock:
            self._reap()
            entry = self._clients.get(key)
            if entry is not None and entry['client'].alive():
                entry['touched'] = time.monotonic()
                return entry['client'], False
            if entry is not None:
                self._drop(entry)
                self._clients.pop(key, None)
            client = self._spawn(exe, cwd, env)
            entry = dict(client=client, touched=time.monotonic())
            self._clients[key] = entry
        try:
            client.initialize(timeout=INIT_TIMEOUT)
        except AppServerError:
            with self._lock:
                self._drop(entry)
                self._clients.pop(key, None)
            raise
        return client, True

    def invalidate(self, identity=None, cwd=None):
        """Forget clients for one key (both given) or for one side of the key."""
        with self._lock:
            for key in [k for k in self._clients
                        if (identity is None or k[0] == str(identity)) and (cwd is None or k[1] == str(cwd))]:
                self._drop(self._clients.pop(key))

    def close(self):
        with self._lock:
            entries = list(self._clients.values())
            self._clients.clear()
        for entry in entries:
            self._drop(entry)

    def _reap(self):
        """Drop dead clients, idle ones past IDLE_TTL, and the oldest beyond MAX_RESIDENT."""
        now = time.monotonic()
        for key, entry in list(self._clients.items()):
            if not entry['client'].alive() or now - entry['touched'] > IDLE_TTL:
                self._drop(entry)
                self._clients.pop(key, None)
        while len(self._clients) >= MAX_RESIDENT:
            oldest = min(self._clients, key=lambda k: self._clients[k]['touched'])
            self._drop(self._clients.pop(oldest))

    @staticmethod
    def _drop(entry):
        try:
            entry['client'].close()
        except Exception:  # noqa: BLE001 - teardown must not break the next turn
            pass

    def resident(self):
        """Snapshot for diagnostics: how many clients, for which keys, idle for how long."""
        with self._lock:
            return [dict(identity=k[0], cwd=k[1], idle_ms=int((time.monotonic() - e['touched']) * 1000))
                    for k, e in self._clients.items()]


POOL = AppServerPool()


class AppServerSession:
    """One turn on a resident client: thread open/resume, turn start, event pump, cancel."""

    def __init__(self, client, *, identity, cwd, thread, model, mode, fresh):
        self.client = client
        self.identity = identity
        self.cwd = cwd
        self.thread_in = thread
        self.model = model
        self.mode = mode
        self.fresh = fresh
        self.thread_id = ''
        self.turn_id = ''
        self.usage = {}
        self.stream = None
        self.timing = dict(startup_ms=0, first_token_ms=0, turn_ms=0)
        self._started = False
        self._turn_at = 0.0
        self._first_token_at = 0.0
        self._cancel = threading.Event()
        self._lock = threading.Lock()

    # ----------------------------------------------------------------- thread
    def open_thread(self):
        """thread/start for a new conversation, thread/resume for a known thread id."""
        params = dict(cwd=self.cwd, approvalPolicy='on-request',
                      sandboxPolicy={'type': 'workspaceWrite', 'writableRoots': [], 'networkAccess': True})
        if self.model:
            params['model'] = self.model
        if self.thread_in and not self.fresh:
            params['threadId'] = self.thread_in
            method = 'thread/resume'
        else:
            method = 'thread/start'
        result = self.client.request(method, params, timeout=THREAD_TIMEOUT)
        thread = (result or {}).get('thread') if isinstance(result, dict) else None
        thread_id = str((thread or {}).get('id') or '') if isinstance(thread, dict) else ''
        if not thread_id:
            raise AppServerError('智能体没有返回会话线程。')
        self.thread_id = thread_id
        return thread_id

    # ------------------------------------------------------------------- turn
    def start(self, prompt):
        """Hand the prompt to the thread. Once this returns, the turn is running server-side."""
        self._turn_at = time.monotonic()
        params = dict(threadId=self.thread_id, input=[{'type': 'text', 'text': prompt, 'text_elements': []}])
        result = self.client.request('turn/start', params, timeout=TURN_START_TIMEOUT)
        turn = (result or {}).get('turn') if isinstance(result, dict) else None
        self.turn_id = str((turn or {}).get('id') or '') if isinstance(turn, dict) else ''
        self.stream = AppServerTurnEvents(self.thread_id, self.turn_id)
        self._started = True

    def cancel(self):
        """Interrupt the running turn; the pump still waits for the terminal event."""
        self._cancel.set()
        with self._lock:
            if not self._started or not self.turn_id:
                return False
            try:
                self.client.notify('turn/interrupt', {'threadId': self.thread_id, 'turnId': self.turn_id})
            except AppServerError:
                return False
        return True

    @property
    def started(self):
        return self._started

    # ------------------------------------------------------------------- pump
    def pump(self, job_update, timeout, is_cancelled=None):
        """Consume notifications until this turn ends. ``job_update(text, phase)`` mirrors text
        to the job for polling; ``is_cancelled`` lets the owner (the chat job) request an
        interrupt. Returns the terminal state: finished / stopped / error."""
        deadline = time.monotonic() + timeout
        cancel_deadline = None
        while True:
            if time.monotonic() > deadline:
                self.cancel()
                raise AppServerError('超过等待时间仍未结束，已停止。')
            if is_cancelled is not None and is_cancelled() and not self._cancel.is_set():
                self.cancel()
            if self._cancel.is_set() and cancel_deadline is None:
                # The server confirms an interrupt with turn/completed; if it never does,
                # stop waiting after a short grace period and report what was streamed.
                cancel_deadline = time.monotonic() + CANCEL_GRACE
            if cancel_deadline is not None and time.monotonic() > cancel_deadline:
                break
            try:
                event = self.client.next_event(timeout=0.2)
            except AppServerError as error:
                if self._cancel.is_set():
                    break
                # The process died mid-turn. The turn may or may not have run; the caller
                # must not re-run it blindly (see TurnNotStarted for the safe case).
                raise AppServerError(f'智能体连接中断：{error}') from error
            if event is None:
                if self._cancel.is_set() and self.stream is not None and self.stream.terminal:
                    break
                continue
            self._handle(event, job_update)
            if self.stream is not None and self.stream.terminal:
                break
        self._mark_turn_end()
        terminal = self.stream.terminal if self.stream else ''
        if terminal == 'stopped' or (self._cancel.is_set() and terminal != 'finished'):
            return 'stopped'
        if terminal == 'error':
            return 'error'
        if not terminal:
            return 'error'
        return 'finished'

    def _handle(self, event, job_update):
        method = event.get('method')
        # Server-initiated requests carry an id: approvals and questions. A headless turn
        # cannot wait for a person, so decline rather than silently allow.
        if 'id' in event and method:
            self._answer_server_request(event)
            return
        if self.stream is None:
            # turn/started may arrive before turn/start's response; bind the turn id then.
            if method == 'turn/started':
                params = event.get('params') or {}
                turn = params.get('turn') or {}
                if not self.turn_id and isinstance(turn, dict) and turn.get('id'):
                    self.turn_id = str(turn['id'])
                    self.stream = AppServerTurnEvents(self.thread_id, self.turn_id)
                    self._started = True
            return
        if self.stream.apply(event):
            if not self._first_token_at and (self.stream.text or '').strip():
                self._first_token_at = time.monotonic()
            job_update(self.stream.text, '')
        elif method == 'error':
            params = event.get('params') or {}
            if params.get('willRetry'):
                return
            err = params.get('error') or {}
            message = str(err.get('message') or '智能体回合执行出错。') if isinstance(err, dict) else '智能体回合执行出错。'
            job_update(None, message)

    def _answer_server_request(self, event):
        method = str(event.get('method') or '')
        ident = event.get('id')
        if method.endswith('/requestApproval') or 'approval' in method.lower():
            reply = {'decision': 'decline'}
        elif 'question' in method.lower() or 'elicit' in method.lower():
            reply = {'answers': {}}
        else:
            reply = {'decision': 'decline'}
        try:
            self.client.respond(ident, reply)
        except AppServerError:
            pass

    def _mark_turn_end(self):
        now = time.monotonic()
        self.timing['turn_ms'] = int((now - self._turn_at) * 1000) if self._turn_at else 0
        if self._first_token_at and self._turn_at:
            self.timing['first_token_ms'] = int((self._first_token_at - self._turn_at) * 1000)

    @property
    def text(self):
        return self.stream.text if self.stream else ''

    @property
    def error(self):
        return self.stream.error if self.stream else ''
