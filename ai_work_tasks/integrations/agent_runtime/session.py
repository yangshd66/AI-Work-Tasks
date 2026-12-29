"""Resident Codex app-server sessions: one long-lived process per (identity, workspace).

The transport in ``app_server.py`` owns a single child process. This module owns *which*
process a turn may use and for how long:

- ``AppServerPool`` keeps at most one initialized client per ``(account identity, cwd)``.
  A turn for another identity or workspace never reuses a process started for a different
  one: the pool keys on both, so switching the signed-in account or the working directory
  starts a fresh process instead of resuming the wrong thread.
- ``AppServerSession`` opens (or resumes) exactly one thread on that client, starts one
  turn, and pumps only the notifications bound to that thread/turn (``subscribe``), so
  several AI Work sessions can share one resident process without stealing each other's
  deltas. ``AppServerTurnEvents`` keeps the text, the tool steps and the token usage.
- Server-initiated requests (approvals, questions) are never auto-approved. A headless turn
  cannot wait for a person, so each is answered ``decline`` / cancelled, which the server
  treats as "not allowed" and the turn ends or continues without that action.

Timing: ``startup_ms`` covers process acquisition + ``initialize`` + thread open/resume
(measured from the caller's ``began``), ``first_token_ms`` the first streamed text after
``turn/start``, and ``turn_ms`` the whole turn.

Nothing here touches the session store, the browser or model quota by itself.
"""
import queue
import threading
import time
from typing import Optional

from ai_work_tasks.integrations.agent_runtime.app_server import AppServerClient, AppServerError, AppServerTurnEvents, thread_of
from ai_work_tasks.integrations.agent_runtime.commands import build_app_server_command

INIT_TIMEOUT = 60          # codex app-server cold start can take a few seconds; allow more
THREAD_TIMEOUT = 60        # thread/start, thread/resume
TURN_START_TIMEOUT = 30    # turn/start acknowledgement
IDLE_TTL = 1800            # an unused resident process is stopped after this many seconds
MAX_RESIDENT = 4           # and at most this many stay resident at once
CANCEL_GRACE = 10          # seconds to wait for turn/completed after turn/interrupt
ACTIVE_TIMEOUT = 0.2       # pump wait when the turn is running


class TurnNotStarted(AppServerError):
    """The turn was never handed to the server: the caller may fall back to ``codex exec``."""


class TurnCancelled(AppServerError):
    """The user interrupted the turn."""


def is_server_request(message):
    return isinstance(message, dict) and 'id' in message and isinstance(message.get('method'), str)


class AppServerPool:
    """Resident, initialized app-server clients keyed by (identity, cwd)."""

    def __init__(self, spawn=None):
        self._spawn = spawn or self._spawn_default
        self._lock = threading.Lock()
        self._clients = {}  # key -> dict(client, touched)
        self._spawning = {}  # key -> Event, so concurrent first turns wait for one process
        self._busy = {}  # key -> set of active turn owners (diagnostics only)

    @staticmethod
    def _spawn_default(exe, cwd, env):
        return AppServerClient(build_app_server_command('codex', exe), cwd=cwd, env=env)

    @staticmethod
    def key(identity, cwd):
        return (str(identity or ''), str(cwd or ''))

    def acquire(self, exe, cwd, env, identity):
        """An initialized client for this identity and workspace, starting one if needed.

        Returns ``(client, fresh_process)``. Two sends on the same key that race each other
        both wait for the one process being started instead of each spawning their own.
        """
        key = self.key(identity, cwd)
        began = time.monotonic()
        while True:
            with self._lock:
                self._reap()
                entry = self._clients.get(key)
                if entry is not None and entry['client'].alive():
                    entry['touched'] = time.monotonic()
                    return entry['client'], False
                if entry is not None:
                    self._drop(entry)
                    self._clients.pop(key, None)
                if key in self._spawning:
                    waiter = self._spawning[key]
                else:
                    waiter = threading.Event()
                    self._spawning[key] = waiter
                    break
            # Someone else is starting this process: wait for it and retry.
            waiter.wait(INIT_TIMEOUT + 5)
        try:
            client = self._spawn(exe, cwd, env)
            entry = dict(client=client, touched=time.monotonic())
            with self._lock:
                self._clients[key] = entry
            try:
                client.initialize(timeout=INIT_TIMEOUT)
            except AppServerError:
                with self._lock:
                    self._drop(entry)
                    self._clients.pop(key, None)
                raise
            return client, True
        finally:
            with self._lock:
                self._spawning.pop(key, None)
            waiter.set()
            _ = began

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
    """One turn on a resident client: thread open/resume, turn start, event pump, cancel.

    ``on_event(kind, payload)`` is called (from the pump thread) for every meaningful
    frame so the owner can push increments to a stream instead of being polled.
    """

    def __init__(self, client, *, identity, cwd, thread, model, mode, fresh, began=None):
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
        self._began = began if began is not None else time.monotonic()
        self._started = False
        self._turn_at = 0.0
        self._first_token_at = 0.0
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._inbox = None
        self._unsubscribe = None
        self.on_event = None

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
    def _emit(self, kind, payload=None):
        if self.on_event is not None:
            try:
                self.on_event(kind, payload if payload is not None else {})
            except Exception:  # noqa: BLE001 - a listener failure must not end the turn
                pass

    def start(self, prompt):
        """Hand the prompt to the thread. Once this returns, the turn is running server-side.

        The caller keeps owning ``prompt``: it is only consumed here, and only after the
        turn/start acknowledgement, so a rejection can still fall back with the original text.
        """
        # Subscribe *before* turn/start so a fast server's turn/started or first delta
        # cannot slip past us. Thread-level frames (no turn id) are accepted until the
        # turn id is known; afterwards only this turn's frames.
        self._inbox, self._unsubscribe = self.client.subscribe(self._accepts)
        self._turn_at = time.monotonic()
        params = dict(threadId=self.thread_id, input=[{'type': 'text', 'text': prompt, 'text_elements': []}])
        result = self.client.request('turn/start', params, timeout=TURN_START_TIMEOUT)
        turn = (result or {}).get('turn') if isinstance(result, dict) else None
        self.turn_id = str((turn or {}).get('id') or '') if isinstance(turn, dict) else ''
        self.stream = AppServerTurnEvents(self.thread_id, self.turn_id)
        self._started = True
        self._emit('started', dict(turn_id=self.turn_id))

    def _accepts(self, message):
        """Subscriber predicate: frames of this thread (any turn until the id is known)."""
        if is_server_request(message):
            return True
        if self.stream is not None:
            return self.stream.matches(message)
        thread_id, _params = thread_of(message)
        return bool(thread_id) and thread_id == self.thread_id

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
        """Consume this turn's notifications until it ends. ``job_update(text, phase)``
        mirrors text to the job; ``is_cancelled`` lets the owner request an interrupt.
        Returns the terminal state: finished / stopped / error."""
        deadline = time.monotonic() + timeout
        cancel_deadline = None
        try:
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
                    event = self._inbox.get(timeout=ACTIVE_TIMEOUT) if self._inbox is not None else None
                except queue.Empty:
                    event = None
                if event is None:
                    if self._cancel.is_set() and self.stream is not None and self.stream.terminal:
                        break
                    continue
                if isinstance(event, AppServerError):
                    if self._cancel.is_set():
                        break
                    # The process died mid-turn. The turn may or may not have run; the caller
                    # must not re-run it blindly (see TurnNotStarted for the safe case).
                    raise AppServerError(f'智能体连接中断：{event}') from event
                self._handle(event, job_update)
                if self.stream is not None and self.stream.terminal:
                    break
        finally:
            if self._unsubscribe is not None:
                self._unsubscribe()
                self._unsubscribe = None
        self._mark_turn_end()
        if self.stream is not None:
            self.usage = dict(self.stream.usage)
            self._steps = list(self.stream.steps)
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
        if is_server_request(event):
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
            self._emit('delta', dict(text=self.stream.text, steps=list(self.stream.steps),
                                     usage=dict(self.stream.usage), terminal=self.stream.terminal,
                                     error=self.stream.error))
            job_update(self.stream.text, '')
        elif method == 'error':
            params = event.get('params') or {}
            if params.get('willRetry'):
                return
            err = params.get('error') or {}
            message = str(err.get('message') or '智能体回合执行出错。') if isinstance(err, dict) else '智能体回合执行出错。'
            self._emit('error', dict(message=message))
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

    def mark_ready(self):
        """Call once the thread is open: startup is everything before the turn started.

        A pre-warmed resident process makes this sub-millisecond; clamp to 1ms so
        callers can always tell "measured" (``> 0``) apart from "never measured".
        """
        self.timing['startup_ms'] = max(1, int((time.monotonic() - self._began) * 1000))

    @property
    def text(self):
        return self.stream.text if self.stream else ''

    @property
    def error(self):
        return self.stream.error if self.stream else ''

    @property
    def steps(self):
        return list(self.stream.steps) if self.stream else []