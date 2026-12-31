"""On-device chat sessions backed by the local coding agents (or a custom model endpoint).

Sessions live in this device's data directory (``chats.json``); each turn starts the chosen
local agent CLI in non-interactive streaming mode, keeps the conversation thread id so the next
turn can resume it, and records the assistant reply. Only the chosen workspace directory is
passed to the tool. No shell output is ever sent to the browser — only the assistant text.

``login_*`` runs the agent's own login command the same way and streams its console output to a
right-hand terminal panel; the product never receives or stores the credentials.
"""
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse

from ai_work_tasks.runtime import atomic, disk_lock, json_text, now
from ai_work_tasks.integrations import workspace_agents as agents, workspace_accounts as accounts, workspace_usage as usage_readings
from ai_work_tasks.integrations.agent_runtime.commands import build_chat_command
from ai_work_tasks.integrations.agent_runtime.protocols import PROVIDER_NAMES, valid_thread as _valid_thread
from ai_work_tasks.integrations.agent_runtime.events import (
    PARSERS, parse_line as _parse_line, codex_event as _codex_event,
    cursor_event as _cursor_event, stream_event as _stream_event, dsh_event as _dsh_event,
)
from ai_work_tasks.integrations.agent_runtime import session as app_server_session
from ai_work_tasks.integrations.agent_runtime.app_server import AppServerError
from ai_work_tasks.integrations.workspace_skills import ARCHIFY_DIR, ARCHIFY_PROMPT

MAX_SESSIONS = 80
MAX_MESSAGES = 400
MAX_TEXT = 20000
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 3 * 1024 * 1024
MAX_IMAGE_TOTAL = 8 * 1024 * 1024
TURN_TIMEOUT = 900
# A terminal Codex event completes the turn; allow the CLI a short, independent teardown.
COMPLETED_PROCESS_GRACE = 2.0
# Agents whose CLI can answer a single prompt non-interactively. WorkBuddy is desktop-only.
CHAT_AGENTS = ('codex', 'cursor', 'claude', 'codebuddy', 'dsh')
EMPTY = ''

_lock = threading.RLock()
_JOBS = {}          # session id -> running/just-finished job (in memory only)
_LOGINS = {}        # agent id -> login job (in memory only)
_CLEANING = set()   # completed turns whose CLI still needs teardown
_MODELS_CACHE = {}  # agent id -> (timestamp, rows)
_PROVIDER_CACHE = {}  # root -> (timestamp, rows) for the expensive detect step
PROVIDER_TTL = 20
_WARMED = {}        # agent id -> timestamp of the last warm-up run (in memory only)
# ``cursor-agent`` is a Node launcher: every cold start spends 25–35 s loading the bundle and
# talking to Cursor's servers before the model is even asked (measured on this machine: init at
# 30.7 s, model answer in 8.4 s; a second run right after was still 32 s, so this is not just OS
# file cache). The Cursor IDE feels instant only because it is a resident process. We cannot keep
# the agent alive between turns (it exits after one answer), so: (1) show the user which phase
# the turn is in instead of a bare "typing" animation, (2) warm the runtime in the background
# after a send as a best-effort measure, (3) explain the cause in the UI.
COLD_START_HINT = {'cursor': 'Cursor 命令行每次都要重新启动（约半分钟），模型本身的回答只需数秒；'
                            'Cursor 编辑器不慢是因为它是常驻进程。'}
WARM_TTL = 600
# Codex turns run on a resident ``codex app-server`` process (thread reuse, streamed deltas)
# when this is on; any failure before the turn is handed over falls back to one-shot
# ``codex exec``. Off → always the CLI path. Tests set this explicitly.
APP_SERVER_ENABLED = True


def _run_app_server(root, job, session, cwd, exe):
    """Run one Codex turn on the resident app-server. Returns (state, error, usage, timing).

    Raises ``TurnNotStarted`` when the turn never reached the server (process failed to
    start, initialize, open a thread or accept turn/start) so the caller can fall back to
    ``codex exec`` without running the prompt twice. Once ``turn/start`` was accepted the
    outcome is final: a dropped connection is reported, never re-run.
    """
    ident = 'codex'
    # Isolation key: the account the CLI is really signed in as (not the row the user bound)
    # plus the bound row id and the working directory. A different identity or workspace
    # gets a different process, so a thread is never resumed under the wrong account.
    try:
        identity = usage_readings.identity(ident) or ''
    except Exception:  # noqa: BLE001 - identity is a hint for isolation, never a hard failure
        identity = ''
    key_identity = f'{identity}|{session.get("account") or ""}'
    timing = dict(startup_ms=0, first_token_ms=0, turn_ms=0)
    began = time.monotonic()
    try:
        client, fresh_process = app_server_session.POOL.acquire(exe, cwd, _env(), key_identity)
    except (AppServerError, OSError, subprocess.SubprocessError) as error:
        raise app_server_session.TurnNotStarted(str(error) or '智能体常驻进程启动失败。') from error
    sess = app_server_session.AppServerSession(
        client, identity=key_identity, cwd=cwd, thread=session.get('thread') or '',
        model=job.get('_model') or '', mode=session.get('mode') or 'agent',
        fresh=not job.get('_first_done'), began=began)
    # Every meaningful frame is mirrored to the job's event stream so the browser can render
    # increments as they arrive (SSE) instead of polling the job text.
    def on_event(kind, payload):
        _job_event(job, kind, payload)
        if kind == 'delta':
            if payload.get('steps') and payload['steps'] != job.get('_steps'):
                job['_steps'] = list(payload['steps'])
            if payload.get('usage'):
                job['_live_usage'] = dict(payload['usage'])
            if payload.get('error') and not job.get('_err'):
                job['_err'] = str(payload['error'])[:2000]

    sess.on_event = on_event
    try:
        sess.open_thread()
        sess.mark_ready()
        job['_phase'] = 'thinking'
        job['_phase_hint'] = ''
        # The prompt stays on the job: only a turn the server accepted consumes it, so a
        # rejection here still lets the caller fall back with the original message.
        sess.start(job['_prompt'])
        job.pop('_prompt', None)
    except (AppServerError, OSError, subprocess.SubprocessError, ValueError) as error:
        # Nothing has been handed to the model yet: safe to fall back.
        app_server_session.POOL.invalidate(key_identity, cwd)
        raise app_server_session.TurnNotStarted(str(error) or '智能体未能开始回合。') from error
    job['_runtime'] = 'app-server'
    job['_session'] = sess
    job['_thread'] = sess.thread_id

    def mirror(text, phase_error):
        if text is not None:
            job['text'] = text
        if phase_error:
            job['_err'] = job.get('_err') or phase_error[:2000]

    try:
        state = sess.pump(mirror, TURN_TIMEOUT, is_cancelled=lambda: bool(job.get('_cancel')))
    except AppServerError as error:
        app_server_session.POOL.invalidate(key_identity, cwd)
        return 'error', str(error) or '智能体连接中断。', _public_usage(sess.usage), dict(sess.timing)
    finally:
        job.pop('_session', None)
    text = sess.text
    if text:
        job['text'] = text
    if sess.thread_id:
        job['_thread'] = sess.thread_id
    if state == 'stopped':
        return 'stopped', '已停止。', _public_usage(sess.usage), dict(sess.timing)
    if state == 'error':
        return 'error', sess.error or job.get('_err') or '智能体回合执行失败。', _public_usage(sess.usage), dict(sess.timing)
    return 'finished', '', _public_usage(sess.usage), dict(sess.timing)


def _public_usage(usage):
    """Codex app-server reports ``tokenUsage.last`` (and a thread total); the UI and the
    CLI path both use ``input_tokens`` / ``output_tokens``. Normalize, keep the raw total."""
    if not isinstance(usage, dict) or not usage:
        return {}
    last = usage.get('last') if isinstance(usage.get('last'), dict) else usage
    total = usage.get('total') if isinstance(usage.get('total'), dict) else {}
    if not isinstance(last, dict) or not last:
        return {}

    def pick(source, camel, snake):
        for key in (camel, snake):
            value = source.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return int(value)
        return 0
    out = dict(input_tokens=pick(last, 'inputTokens', 'input_tokens') or pick(total, 'inputTokens', 'input_tokens'),
               output_tokens=pick(last, 'outputTokens', 'output_tokens') or pick(total, 'outputTokens', 'output_tokens'))
    cached = pick(last, 'cachedInputTokens', 'cached_input_tokens')
    reasoning = pick(last, 'reasoningOutputTokens', 'reasoning_output_tokens')
    if cached:
        out['cached_input_tokens'] = cached
    if reasoning:
        out['reasoning_output_tokens'] = reasoning
    out['total_tokens'] = pick(last, 'totalTokens', 'total_tokens') or (out['input_tokens'] + out['output_tokens'])
    return out


def _job_event(job, kind, payload):
    """Append a streaming event to the running job (consumed by the SSE endpoint)."""
    if not isinstance(job, dict):
        return
    stream = job.get('_events')
    if stream is None:
        stream = job['_events'] = []
    stream.append(dict(kind=kind, at=time.time(), **(payload if isinstance(payload, dict) else {})))
    # Keep the in-memory log bounded; the SSE reader polls it with a cursor and only
    # the tail matters for a reconnect. ``_events_dropped`` keeps cursors absolute.
    if len(stream) > 400:
        dropped = len(stream) - 200
        del stream[:dropped]
        job['_events_dropped'] = int(job.get('_events_dropped') or 0) + dropped


class _StreamMirror:
    """Mirror CLI stdout deltas to the job event stream (SSE) without changing the parser.

    The parser keeps writing ``job['text']``; this compares before/after each line and
    emits a ``delta`` only when the text grew, so a browser sees increments as they arrive.
    Tool-use blocks (Claude / CodeBuddy stream-json) become ``steps``.
    """

    def __init__(self, job):
        self.job = job
        self.last = job.get('text') or ''
        self._seen_tools = set()

    def mirror(self, before):
        job = self.job
        text = job.get('text') or ''
        if text != before or text != self.last:
            self.last = text
            _job_event(job, 'delta', dict(text=text, terminal=job.get('_terminal') or ''))
        for step in job.get('_steps') or []:
            if step.get('id') in self._seen_tools:
                continue
            self._seen_tools.add(step.get('id'))
            _job_event(job, 'step', dict(step=step))
        if job.get('_err') and not job.get('_err_notified'):
            job['_err_notified'] = True
            _job_event(job, 'error', dict(message=job['_err']))


def _store_path(root):
    return Path(root) / 'chats.json'


def _read(root):
    path = _store_path(root)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    sessions = data.get('sessions') if isinstance(data, dict) else None
    return [dict(s) for s in sessions if isinstance(s, dict) and s.get('id')] if isinstance(sessions, list) else []


def _write(root, sessions):
    sessions.sort(key=lambda s: s.get('updated') or s.get('created') or '', reverse=True)
    atomic(_store_path(root), json_text({'version': 1, 'sessions': sessions[:MAX_SESSIONS]}))


def _find(sessions, sid):
    return next((s for s in sessions if s['id'] == sid), None)


def _workspace(cwd):
    if not cwd:
        return '未指定工作区'
    return Path(cwd).name or str(cwd)


def _first_user_text(session):
    """First user line of a session: the fallback caption when its title only repeats the task name."""
    for message in session.get('messages') or []:
        if message.get('role') == 'user' and str(message.get('text') or '').strip():
            return str(message['text']).strip().splitlines()[0][:80]
    return ''


def _summary(session, job=None):
    running = bool(job and job.get('state') == 'running')
    title = session.get('title') or ''
    task_name = session.get('task_name') or ''
    # A task-bound session is created with the task name as its title. The sidebar must not show the
    # same name twice, so expose the first user line as the ``summary`` when the title is that name.
    first = _first_user_text(session)
    summary = '' if not task_name or title.strip() != task_name.strip() else first
    view = dict(id=session['id'], title=title or '新会话', summary=summary, first_message=first,
                agent=session.get('agent') or '',
                agent_name=PROVIDER_NAMES.get(session.get('agent') or '', session.get('agent') or ''),
                model=session.get('model') or '', account=session.get('account') or '',
                cwd=session.get('cwd') or '', workspace=_workspace(session.get('cwd') or ''),
                task_key=session.get('task_key') or '', task_name=session.get('task_name') or '',
                mode=session.get('mode') or 'agent', thread=session.get('thread') or '',
                created=session.get('created') or '', updated=session.get('updated') or '',
                pinned=bool(session.get('pinned')),
                count=len(session.get('messages') or []), status='running' if running else 'idle')
    if job and job.get('state') == 'running':
        view['pending'] = _public_job(job)
    return view


def _public_job(job):
    view = dict(id=job.get('id') or '', state=job.get('state') or '', text=job.get('text') or '', error=job.get('error') or '',
                started=job.get('started') or '', agent=job.get('agent') or '', model=job.get('model') or '',
                usage=_public_usage(job.get('_live_usage')) or dict(job.get('usage') or {}), duration_ms=job.get('duration_ms') or 0,
                phase=job.get('_phase') or '', phase_hint=job.get('_phase_hint') or '',
                runtime=job.get('_runtime') or '', fallback=job.get('_fallback') or '',
                steps=list(job.get('_steps') or [])[:60], thread=job.get('_thread') or '')
    return view


def events_since(root, sid, cursor):
    """Streaming events of a session's job after ``cursor`` (SSE source; polled fallback).

    Returns ``(events, next_cursor, pending)``. ``events`` is a bounded tail so a slow or
    reconnected browser catches up without replaying thousands of deltas.
    """
    sid = str(sid or '')
    with _lock:
        job = _JOBS.get(sid)
        if not job:
            return [], int(cursor or 0), None
        stream = job.get('_events') or []
        # The list is trimmed from the front; keep the cursor absolute via ``_events_dropped``.
        base = int(job.get('_events_dropped') or 0)
        start = max(0, int(cursor or 0) - base)
        rows = stream[start:start + 500]
        pending = _public_job(job) if job.get('state') == 'running' else None
        return rows, base + start + len(rows), pending


def _warm(ident):
    """Best-effort warm-up of a Node-based agent CLI so the *next* turn starts faster.

    Runs ``<exe> --version`` (no model call, no auth) in the background once per ``WARM_TTL``
    seconds. It only primes the OS file cache and Node's compile cache; failures are ignored.
    """
    if ident not in ('cursor', 'claude', 'codebuddy'):
        return
    if time.time() - _WARMED.get(ident, 0) < WARM_TTL:
        return
    _WARMED[ident] = time.time()
    exe = ''
    try:
        exe = _exe(ident)
    except Exception:  # noqa: BLE001 - warm-up must never break a send
        exe = ''
    if not exe:
        return

    def run():
        try:
            subprocess.run([exe, '--version'], capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                           env=_env(), start_new_session=os.name != 'nt')
        except (OSError, subprocess.SubprocessError):
            pass
    threading.Thread(target=run, daemon=True).start()


def brief(root):
    """Cheap summary for the status/sidebar: total count and the most recent sessions."""
    sessions = _read(root)
    with _lock:
        running = sum(1 for item in _JOBS.values() if item.get('state') == 'running')
    recent = []
    for s in sessions[:8]:
        job = _JOBS.get(s['id'])
        item = _summary(s, job if job else None)
        item.pop('pending', None)
        recent.append(item)
    return dict(count=len(sessions), recent=recent, running=running)


def busy_for_update():
    """A desktop restart must wait for active turns, logins and CLI cleanup."""
    with _lock:
        return bool(_CLEANING or any(job.get('state') == 'running'
                    for job in (*_JOBS.values(), *_LOGINS.values())))


def _branch(cwd):
    if not cwd or not Path(cwd).is_dir():
        return ''
    try:
        result = subprocess.run(['git', '-C', cwd, 'branch', '--show-current'], capture_output=True,
                                text=True, timeout=3, stdin=subprocess.DEVNULL)
        return (result.stdout or '').strip()[:80] if result.returncode == 0 else ''
    except (OSError, subprocess.SubprocessError):
        return ''


def _detail(root, sid):
    # Read disk and the in-memory job together: a completed turn is persisted before
    # its state becomes idle, and a later send must not lose that final message.
    with _lock:
        sessions = _read(root)
        session = _find(sessions, sid)
        if not session:
            raise ValueError('会话不存在，可能已被删除。')
        job = _JOBS.get(sid)
        if job and job.get('state') != 'running' and time.time() - float(job.get('_done_at') or 0) > 60:
            # Finished jobs linger briefly so a reconnecting stream can still read the
            # final ``done`` event; after that the persisted message is the truth.
            _JOBS.pop(sid, None)
            job = None
        view = _summary(session, job)
        view['messages'] = [dict(m) for m in session.get('messages') or []]
    view['branch'] = _branch(session.get('cwd') or '')
    return view


# --------------------------------------------------------------------------------------------
# Providers and models
# --------------------------------------------------------------------------------------------
STATIC_MODELS = {
    'codebuddy': [('default-model', '默认模型'), ('deepseek-v4.1-flash', 'DeepSeek V4.1 Flash'),
                  ('gpt-6-astra', 'GPT-6 Astra'), ('gpt-5.6-sol', 'GPT-5.6 Sol'),
                  ('gpt-5.6-terra', 'GPT-5.6 Terra'), ('gpt-5.6-luna', 'GPT-5.6 Luna'),
                  ('gpt-5.5', 'GPT-5.5'), ('gpt-5.4', 'GPT-5.4'), ('gemini-3.5-flash', 'Gemini 3.5 Flash'),
                  ('glm-5.3', 'GLM-5.3'), ('kimi-k3', 'Kimi K3'), ('hy3', 'HY3')],
    'claude': [('', 'Auto'), ('sonnet', 'Claude Sonnet'), ('opus', 'Claude Opus'), ('haiku', 'Claude Haiku')],
    'dsh': [('', 'Auto')],
    # Cursor's ``--list-models`` can be slow or print nothing (offline, older CLI). The list below is
    # the public catalog so the model picker never ends up empty and Grok stays selectable.
    'cursor': [('', 'Auto'), ('grok-4.1-fast', 'Grok 4.1 Fast'), ('grok-4', 'Grok 4'), ('grok-3', 'Grok 3'),
               ('grok-code-fast-1', 'Grok Code Fast 1'), ('claude-sonnet-4.5', 'Claude Sonnet 4.5'),
               ('claude-sonnet-4', 'Claude Sonnet 4'), ('claude-opus-4.1', 'Claude Opus 4.1'),
               ('gpt-5-codex', 'GPT-5 Codex'), ('gpt-5', 'GPT-5'), ('gemini-3-pro', 'Gemini 3 Pro')],
}


def _codex_models(home=None):
    path = Path(home or Path.home()) / '.codex' / 'models_cache.json'
    rows = []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None
    for item in (data or {}).get('models', []) if isinstance(data, dict) else []:
        slug = str(item.get('slug') or '') if isinstance(item, dict) else ''
        if slug and not slug.startswith('-'):
            rows.append(dict(id=slug, name=str(item.get('display_name') or slug), note=''))
    return rows[:60]


def _cursor_models(exe):
    cached = _MODELS_CACHE.get('cursor')
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    rows = []
    try:
        out = subprocess.run([exe, '--list-models'], capture_output=True, text=True, timeout=8,
                             stdin=subprocess.DEVNULL).stdout or ''
    except (OSError, subprocess.SubprocessError):
        out = ''
    for line in out.splitlines():
        match = re.match(r'^\s*([A-Za-z0-9][\w.:/\-]*)\s+-\s+(.+?)\s*$', line)
        if not match:
            continue
        ident, name = match.group(1), match.group(2)
        note = '当前默认' if ('current' in name or 'default' in name) else ''
        clean = re.sub(r'\s*\((?:current|default)[^)]*\)', '', name).strip()
        rows.append(dict(id=ident, name=clean or ident, note=note))
    # Keep ``auto`` first; then sort by name. The cap used to be 80, which silently dropped every
    # Grok variant once Cursor's catalogue grew past 80 Claude entries (Grok sorted after them).
    # Keep the head of the alphabetical list but always reserve room for Cursor's own Grok models.
    rows.sort(key=lambda r: (0 if r['id'] == 'auto' else 1, r['name'].lower()))
    cap = 200
    if len(rows) > cap:
        grok = [r for r in rows if 'grok' in r['id'].lower() or 'grok' in r['name'].lower()]
        keep = [r for r in rows if r not in grok][:max(cap - len(grok), 0)]
        rows = sorted(grok + keep, key=lambda r: (0 if r['id'] == 'auto' else 1, r['name'].lower()))
    _MODELS_CACHE['cursor'] = (time.time(), rows)
    return rows


def _claude_models(home=None):
    base = Path(home or Path.home())
    names = []
    try:
        settings = json.loads((base / '.claude' / 'settings.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        settings = None
    if isinstance(settings, dict):
        names = [str(x) for x in (settings.get('availableModels') or []) if isinstance(x, str) and x]
    rows = [dict(id=x, name=x, note='') for x in names[:60] if not x.startswith('-')]
    return rows


def provider_rows(root):
    """Usable chat providers with their model catalogs and bound accounts."""
    cached = _PROVIDER_CACHE.get(str(root))
    if cached and time.time() - cached[0] < PROVIDER_TTL:
        return cached[1]
    try:
        detected = agents._enabled(root, agents.detect())
    except Exception:  # noqa: BLE001 - a broken tool must not break the chat page
        detected = []
    by_id = {row['id']: row for row in detected}
    state = accounts.state(root)
    bound = {}
    for item in state.get('accounts') or []:
        bound.setdefault(item['agent'], []).append(item)
    rows = []
    for ident in (*CHAT_AGENTS, 'custom'):
        if ident == 'custom':
            custom = bound.get('custom') or []
            models = [dict(id=item['model'], name=f"{item['label']} · {item['model']}", account=item['id'], note='自定义接口')
                      for item in custom if item.get('model')]
            rows.append(dict(id='custom', name=PROVIDER_NAMES['custom'], icon='key', usable=bool(custom),
                             state='ready' if custom else 'off',
                             reason='' if custom else '还没有自定义模型，请到「设置 → 账号」添加',
                             models=models, accounts=[]))
            continue
        row = by_id.get(ident) or {}
        installed, login = bool(row.get('installed')), row.get('login') or 'out'
        enabled = bool(row.get('enabled'))
        if not installed:
            pstate, reason = 'missing', '本机未安装，请到「设置 → 外部智能体」查看安装步骤'
        elif not enabled:
            pstate, reason = 'off', '默认停用，请到「设置 → 外部智能体」确认启用'
        elif row.get('blocked'):
            pstate, reason = 'blocked', (row.get('gatekeeper') or {}).get('reason') or '请到「设置 → 外部智能体」查看处理方法'
        elif login == 'out':
            pstate, reason = 'login', '未登录，请到「设置 → 外部智能体」登录'
        else:
            pstate, reason = 'ready', ''
        usable = pstate == 'ready'
        exe = row.get('path') or ''
        if ident == 'codex':
            models = _codex_models()
        elif ident == 'cursor':
            models = _cursor_models(exe) if exe else []
            # ``--list-models`` printed nothing (or no binary path): fall back to the static catalog so
            # Grok and the other Cursor models remain pickable instead of an empty dropdown.
            if not models:
                models = [dict(id=x, name=y, note='') for x, y in STATIC_MODELS['cursor']]
        elif ident == 'claude':
            models = _claude_models() or [dict(id=x, name=y, note='') for x, y in STATIC_MODELS['claude'][1:]]
        else:
            models = [dict(id=x, name=y, note='') for x, y in STATIC_MODELS.get(ident, [('', 'Auto')])]
        bound_rows = [dict(id=item['id'], label=item['label'] or item['agent_name'], email=item.get('email') or '',
                           plan=item.get('plan') or '', model=item.get('model') or '', active=bool(item.get('active')),
                           usage=dict(item.get('usage') or {}))
                      for item in bound.get(ident) or []]
        rows.append(dict(id=ident, name=PROVIDER_NAMES.get(ident, ident), icon='ai', usable=usable,
                         state=pstate, reason=reason, usable_models=models, accounts=bound_rows,
                         models=models))
    # ``usable_models`` is an alias for older clients; keep the payload small.
    for row in rows:
        row.pop('usable_models', None)
    _PROVIDER_CACHE[str(root)] = (time.time(), rows)
    return rows


def _forget_providers(root=None):
    if root is None:
        _PROVIDER_CACHE.clear()
    else:
        _PROVIDER_CACHE.pop(str(root), None)


# --------------------------------------------------------------------------------------------
# Chat turns
# --------------------------------------------------------------------------------------------
def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(('WORK_TASK_', 'AI_WORK_TASKS_'))}
    extra = [str(Path.home() / '.local' / 'bin'), '/usr/local/bin', '/opt/homebrew/bin']
    env['PATH'] = os.pathsep.join([env.get('PATH', ''), *extra])
    env.pop('BROWSER', None)
    return env


def _exe(ident):
    spec = agents.BY_ID.get(ident)
    return agents.checked_command(spec) if spec else ''


def _valid_model(model):
    model = str(model or '').strip()
    if not model:
        return ''
    if model.startswith('-') or not re.fullmatch(r'[A-Za-z0-9][\w.:/\-+]{0,99}', model):
        raise ValueError('模型标识无效。')
    return model




def _image_dir(root, sid):
    folder = (Path(root) / 'chats' / sid).resolve()
    if not folder.is_relative_to(Path(root).resolve()):
        raise ValueError('会话目录无效。')
    return folder


def image_path(root, sid, name):
    if not re.fullmatch(r'[A-Za-z0-9_.\-]{1,80}', str(sid)) or not re.fullmatch(r'[A-Za-z0-9_.\-]{1,80}', str(name)):
        raise ValueError('图片不存在。')
    path = _image_dir(root, sid) / name
    if not path.is_file() or path.is_symlink():
        raise ValueError('图片不存在。')
    return path


def _sniff(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'jpg'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return 'gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return ''


def _store_images(root, sid, raw):
    """Save attached images under the session folder; returns [{'name','file'}] plus absolute paths."""
    if raw in (None, ''):
        return [], []
    if not isinstance(raw, list) or len(raw) > MAX_IMAGES:
        raise ValueError(f'每条消息最多附带 {MAX_IMAGES} 张图片。')
    folder = _image_dir(root, sid)
    saved, files, total = [], [], 0
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError('图片格式无效。')
        data = str(item.get('data') or '')
        if data.startswith('data:') and ',' in data:
            data = data.split(',', 1)[1]
        try:
            blob = base64.b64decode(data, validate=True)
        except (ValueError, TypeError) as error:
            raise ValueError('图片编码无效。') from error
        total += len(blob)
        if not blob or len(blob) > MAX_IMAGE_BYTES or total > MAX_IMAGE_TOTAL:
            raise ValueError('图片过大（单张不超过 3MB，合计不超过 8MB）。')
        ext = _sniff(blob)
        if not ext:
            raise ValueError('仅支持 PNG、JPG、GIF、WEBP 图片。')
        folder.mkdir(parents=True, exist_ok=True)
        name = f'{uuid.uuid4().hex[:10]}-{index}.{ext}'
        target = folder / name
        target.write_bytes(blob)
        label = str(item.get('name') or name)[:80]
        saved.append(dict(name=label, file=name))
        files.append((label, str(target)))
    return saved, files


def _chat_request(root, session, text):
    """Expand the explicit command only for the agent. Keep the original turn in history."""
    if not re.match(r'^/archify(?:\s|$)', text):
        return text
    request = text[len('/archify'):].strip()
    if not request:
        raise ValueError('请在 /archify 后描述要画的图，例如「/archify 画出登录流程」。')
    if session['agent'] == 'custom' or session.get('mode') == 'plan':
        raise ValueError('请使用本地智能体的 Agent 模式生成 Archify 文件。')
    cwd = _resolve_cwd(root, session.get('cwd'))
    if Path(cwd).resolve().is_relative_to(Path(root).resolve()):
        raise ValueError('请先选择项目工作区，避免在个人数据目录中绘图。')
    skill = Path(ARCHIFY_DIR).expanduser()
    if not all((skill / name).is_file() for name in ('SKILL.md', 'bin/archify.mjs')):
        raise ValueError(f'未找到完整的 Archify，请将 tt-a1i/archify 的 archify 目录安装到 {ARCHIFY_DIR}。')
    return f'{ARCHIFY_PROMPT}\n\n绘图要求\n{request}'


def _prompt_text(text, files):
    if files:
        lines = [text.strip()] if text.strip() else []
        lines.append('附图（本机文件路径，请用工具读取）：' + '；'.join(f'{path}（{label}）' for label, path in files))
        return '\n\n'.join(lines)
    return text




def _stop_process(process):
    if process is None or process.poll() is not None:
        return
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, timeout=5)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        try:
            process.kill()
        except OSError:
            pass


# A signal identifies how the process ended, not the cause.
_SIGNALS = {9: 'SIGKILL', 15: 'SIGTERM', 6: 'SIGABRT', 11: 'SIGSEGV'}


def _exit_error(ident, code):
    name = PROVIDER_NAMES.get(ident, ident)
    sig = -code if code < 0 else 0
    if sig == 9 and ident == 'codex':
        return f'{name} 进程被强制结束（SIGKILL）。请到「设置 → 外部智能体」检查实际使用的版本和路径。'
    if sig in _SIGNALS:
        return f'{name} 进程被系统结束（{_SIGNALS[sig]}），未能完成回答。'
    return f'运行失败（退出码 {code}）。'


def _custom_config(root, account_id):
    cfg = accounts.active_account(root, 'custom') if not account_id else None
    # Look up by id among custom accounts (active_account only resolves the active one).
    _cfg, block = accounts._store(root)
    row = next((r for r in block['items'] if r['id'] == account_id and r.get('agent') == 'custom'), None) if account_id else None
    if row is None:
        row = cfg
    if not row:
        raise ValueError('自定义模型账号不存在，请到「设置 → 账号」核对。')
    return dict(row)


def _run_custom(root, job, session, text):
    row = _custom_config(root, session.get('account') or '')
    base = str(row.get('base_url') or '').rstrip('/')
    if not re.match(r'^https?://', base):
        raise ValueError('自定义模型的 API 地址无效，请到「设置 → 账号」修改。')
    model = str(row.get('model') or '')
    history = [m for m in session.get('messages') or [] if m.get('role') in ('user', 'assistant') and (m.get('text') or '').strip()]
    payload = dict(model=model, stream=False,
                   messages=[dict(role=m['role'], content=str(m['text'])) for m in history[-30:]])
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    key = accounts.secret(root, row['id'])
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = urlrequest.Request(base + '/chat/completions', data=json.dumps(payload).encode('utf-8'), headers=headers)
    try:
        with urlrequest.urlopen(request, timeout=240) as response:
            body = json.loads(response.read(4_000_000).decode('utf-8', 'replace'))
    except HTTPError as error:
        detail = ''
        try:
            raw = error.read(4000).decode('utf-8', 'replace')
            parsed = json.loads(raw)
            detail = str((parsed.get('error') or {}).get('message') if isinstance(parsed.get('error'), dict) else parsed.get('error') or raw)
        except Exception:  # noqa: BLE001
            detail = ''
        raise ValueError(f'模型接口返回 {error.code}：{detail[:300] or "请检查 API 地址、模型名与 API Key"}') from error
    except (URLError, OSError, ValueError) as error:
        raise ValueError(f'无法连接模型接口：{error}') from error
    if not isinstance(body, dict):
        raise ValueError('模型接口返回格式无法识别。')
    if isinstance(body.get('error'), dict):
        raise ValueError('模型接口报错：' + str(body['error'].get('message') or '')[:300])
    choices = body.get('choices') if isinstance(body.get('choices'), list) else []
    content = ''
    if choices and isinstance(choices[0], dict):
        message = choices[0].get('message') if isinstance(choices[0].get('message'), dict) else {}
        raw = message.get('content')
        if isinstance(raw, list):
            content = ''.join(str(p.get('text') or '') for p in raw if isinstance(p, dict))
        elif raw is not None:
            content = str(raw)
    if not content.strip():
        raise ValueError('模型没有返回内容。')
    job['text'] = content
    job['usage'] = body.get('usage') if isinstance(body.get('usage'), dict) else {}


def _run(root, sid, job, session):
    state, error, usage = 'finished', '', {}
    timing = {}
    started = time.monotonic()
    proc, threads = None, []
    early_terminal = False
    _job_event(job, 'queued', dict(agent=job.get('agent') or '', model=job.get('_model') or ''))
    try:
        if job['agent'] == 'custom':
            job['_phase'] = 'thinking'
            _job_event(job, 'phase', dict(phase='thinking'))
            _run_custom(root, job, session, job['_prompt'])
            job.pop('_prompt', None)
        else:
            exe = _exe(job['agent'])
            cwd = session.get('cwd') or str(root)
            cwd = cwd if Path(cwd).is_dir() else str(root)
            runtime = 'cli'
            if job['agent'] == 'codex' and APP_SERVER_ENABLED:
                # Resident app-server first. Only a failure *before* the turn was handed over
                # falls back to the one-shot CLI, so the same prompt never runs twice.
                job['_phase'] = 'starting'
                job['_phase_hint'] = ''
                job['_phase_at'] = started
                _job_event(job, 'phase', dict(phase='starting'))
                try:
                    state, error, usage, timing = _run_app_server(root, job, session, cwd, exe)
                    runtime = 'app-server'
                except app_server_session.TurnNotStarted as fallback:
                    job['_fallback'] = str(fallback)[:200]
                    runtime = 'cli'
                    _job_event(job, 'fallback', dict(reason=job['_fallback']))
            if runtime == 'cli':
                args = build_chat_command(job['agent'], session, job.get('_model') or '', cwd,
                                          session.get('mode') or 'agent', not job.get('_first_done'), exe=exe)
                # Phase 1: the CLI itself is still starting (slow for Node launchers like cursor-agent).
                job['_phase'] = 'starting'
                job['_phase_hint'] = COLD_START_HINT.get(job['agent'], '')
                job['_phase_at'] = started
                _job_event(job, 'phase', dict(phase='starting', hint=job['_phase_hint']))
                proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(),
                                        start_new_session=os.name != 'nt', text=True, encoding='utf-8',
                                        errors='replace', bufsize=1)
                job['_process'] = proc
                parser = PARSERS[job['agent']]
                stderr_lines = []
                prompt_text = job['_prompt']
                prompt_written = threading.Event()

                def feed():
                    try:
                        proc.stdin.write(prompt_text)
                        proc.stdin.close()
                        prompt_written.set()
                    except (OSError, ValueError):
                        pass

                def drain_err():
                    for line in proc.stderr:
                        if len(stderr_lines) < 60:
                            stderr_lines.append(line.rstrip())
                        elif stderr_lines:
                            stderr_lines[-1] = line.rstrip()

                terminal_event = threading.Event()
                stream = _StreamMirror(job)

                def read_out():
                    try:
                        for line in proc.stdout:
                            before = (job.get('text') or '')
                            _parse_line(job, parser, line)
                            stream.mirror(before)
                            if job.get('_terminal'):
                                terminal_event.set()
                    except (OSError, ValueError):
                        pass

                threads = [threading.Thread(target=feed, daemon=True),
                           threading.Thread(target=read_out, daemon=True),
                           threading.Thread(target=drain_err, daemon=True)]
                for thread in threads:
                    thread.start()
                deadline = started + TURN_TIMEOUT
                timed_out = False
                prompt_sent = False
                while True:
                    if job.get('_cancel'):
                        _stop_process(proc)
                        break
                    if job.get('_terminal'):
                        # A Codex turn has finished even if its process is still
                        # shutting down MCP servers. Persist now, reap afterwards.
                        early_terminal = True
                        break
                    if proc.poll() is not None:
                        break
                    if time.monotonic() > deadline:
                        timed_out = True
                        _stop_process(proc)
                        break
                    # Phase 2: the CLI is up (init / session / first delta seen) but no text yet.
                    if job.get('_phase') == 'starting' and (job.get('_thread') or job.get('_stream')
                                                            or (job.get('text') or '').strip()):
                        job['_phase'] = 'thinking'
                        job['_phase_hint'] = ''
                        _job_event(job, 'phase', dict(phase='thinking'))
                    if not prompt_sent and prompt_written.is_set():
                        # The prompt reached the CLI's stdin: from here on a failure must be
                        # reported, never retried (the message may already be executing).
                        prompt_sent = True
                        job.pop('_prompt', None)
                        if not timing:
                            timing = dict(startup_ms=int((time.monotonic() - started) * 1000), first_token_ms=0, turn_ms=0)
                    terminal_event.wait(timeout=0.15)
                if not early_terminal:
                    proc.wait()
                    for thread in threads[1:]:
                        thread.join(timeout=2)
                job.pop('_prompt', None)
                code = proc.returncode or 0
                if job.get('_cancel'):
                    state = 'stopped'
                    error = '已停止。'
                elif timed_out:
                    state, error = 'error', '超过 15 分钟仍未结束，已停止。'
                elif job.get('_err'):
                    state, error = 'error', job['_err']
                elif code != 0 and not job.get('_terminal'):
                    tail = ' '.join(x for x in stderr_lines if x.strip())[-400:].strip()
                    state, error = 'error', tail or _exit_error(job['agent'], code)
                elif not (job.get('text') or '').strip():
                    state, error = 'error', '工具没有返回文本内容。'
                usage = job.get('usage') or {}
                if timing and not timing.get('first_token_ms') and job.get('_first_token_at'):
                    timing['first_token_ms'] = int((job['_first_token_at'] - started) * 1000) - timing.get('startup_ms', 0)
            _warm(job['agent'])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        state, error = 'error', str(exc) or '运行失败，请检查工具安装、登录状态与模型设置。'
    except Exception as exc:  # noqa: BLE001 - one broken turn must not leave a silent empty reply
        state, error = 'error', f'运行失败：{exc}' if str(exc) else '运行失败，请检查工具安装、登录状态与模型设置。'
    finally:
        job.pop('_process', None)
        job.pop('_phase', None)
        job.pop('_phase_hint', None)
        duration = int((time.monotonic() - started) * 1000)
        text = (job.get('text') or '').strip()
        with _lock:
            sessions = _read(root)
            session = _find(sessions, sid)
            if session is not None:
                thread_id = _valid_thread(job.get('_thread'))
                if thread_id:
                    session['thread'] = thread_id
                message = dict(id=uuid.uuid4().hex[:12], role='assistant', text=text if state != 'stopped' else (text or '已停止。'),
                               time=now().isoformat(timespec='seconds'), duration_ms=duration, agent=job['agent'],
                               model=job.get('_model') or '')
                if state == 'error':
                    message['error'] = error or '运行失败。'
                if state == 'stopped':
                    message['stopped'] = True
                if usage:
                    message['usage'] = usage
                # How the turn ran: resident app-server (with its phase timings) or the CLI
                # fallback, so the UI can show startup / first-token / turn cost and why.
                message['runtime'] = job.get('_runtime') or ('cli' if proc is not None else '')
                if timing:
                    message['timing'] = dict(timing, total_ms=duration)
                if job.get('_steps'):
                    message['steps'] = list(job['_steps'])[:60]
                if job.get('_fallback'):
                    message['fallback'] = job['_fallback']
                session.setdefault('messages', []).append(message)
                del session['messages'][:-MAX_MESSAGES]
                session['updated'] = now().isoformat(timespec='seconds')
                _write(root, sessions)
            if early_terminal:
                _CLEANING.add(job['id'])
            job.update(state=state, error=error if state in ('error', 'stopped') else '', duration_ms=duration,
                       usage=usage, text=text)
            job.pop('_process', None)
            job['_done_at'] = time.time()
            _job_event(job, 'done', dict(state=state, error=job['error'], text=text, usage=usage,
                                         duration_ms=duration, timing=timing, steps=job.get('_steps') or []))
        # The final reply and session/thread ID are already durable and the next
        # send is unblocked. Keep cleanup local to this old process/job only.
        try:
            if early_terminal and proc is not None:
                try:
                    proc.wait(timeout=COMPLETED_PROCESS_GRACE)
                except subprocess.TimeoutExpired:
                    _stop_process(proc)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                finally:
                    for thread in threads:
                        thread.join(timeout=0.5)
            if proc is not None:
                # Drain threads own the pipe while active; close only completed streams.
                for thread, pipe in zip(threads, (proc.stdin, proc.stdout, proc.stderr)):
                    if not thread.is_alive() and pipe is not None and not pipe.closed:
                        pipe.close()
        finally:
            if early_terminal:
                with _lock:
                    _CLEANING.discard(job['id'])


def _usable_agent(root, ident, account_id=''):
    if ident == 'custom':
        row = _custom_config(root, account_id)
        return dict(id='custom', name=PROVIDER_NAMES['custom'], login='in', model=str(row.get('model') or ''))
    if ident not in CHAT_AGENTS:
        raise ValueError('请选择支持对话的智能体。')
    row = agents.require_ready(root, ident)
    return row


def _resolve_cwd(root, cwd):
    cwd = str(cwd or '').strip()
    if not cwd:
        return str(root)
    path = Path(cwd).expanduser()
    if not path.is_dir():
        raise ValueError('工作目录不存在，请重新选择。')
    return str(path.resolve())


def bound_target(root, task_key, target):
    """Identify a local transcript by its app id or native thread. Never guess across tasks."""
    agent, thread = target['agent'], target['thread']
    cwd = _resolve_cwd(root, target['workspace']) if target.get('workspace') else ''
    with _lock:
        sessions = _read(root)
    direct = _find(sessions, thread)
    matches = [direct] if direct else [
        s for s in sessions if s.get('agent') == agent and s.get('thread') == thread]
    if not matches:
        # An external thread has no local messages yet. Only persist it on the first send.
        return dict(target, workspace=cwd)
    eligible = [s for s in matches if s.get('agent') == agent and s.get('task_key') in ('', None, task_key)
                and (not cwd or not s.get('cwd') or Path(s['cwd']).resolve() == Path(cwd))]
    if len(eligible) != 1:
        raise ValueError('无法唯一匹配会话，请核对智能体、任务和项目目录。')
    session = eligible[0]
    if not _valid_thread(session.get('thread')):
        raise ValueError('该会话还没有可恢复的智能体线程，请检查绑定的 ID。')
    return dict(target, session_id=session['id'], thread=session['thread'],
                workspace=cwd or session.get('cwd') or '')


def _new_session(root, body):
    ident = str(body.get('agent') or '').strip()
    account_id = str(body.get('account') or '').strip()
    ready = _usable_agent(root, ident, account_id)
    cwd = _resolve_cwd(root, body.get('cwd'))
    model = _valid_model(body.get('model'))
    mode = body.get('mode') if body.get('mode') in ('agent', 'plan') else 'agent'
    task_key = str(body.get('task_key') or '').strip()[:60]
    task_name = str(body.get('task_name') or '').strip()[:120]
    stamp = now().isoformat(timespec='seconds')
    return dict(id=uuid.uuid4().hex[:12], title=task_name or '', agent=ident,
                model=model or ((ready.get('model') or '') if ident == 'custom' else ''), account=account_id,
                cwd=cwd, task_key=task_key, task_name=task_name, mode=mode, thread='',
                created=stamp, updated=stamp, messages=[])


def send(root, body, *, resume_thread=''):
    text = str(body.get('text') or '').strip()
    if len(text) > MAX_TEXT:
        raise ValueError(f'消息过长，请控制在 {MAX_TEXT} 字以内。')
    images = body.get('images')
    if not text and not images:
        raise ValueError('请输入消息内容。')
    original_messages = None
    if body.get('id'):
        with _lock:
            sessions = _read(root)
            session = _find(sessions, str(body['id']))
            if not session:
                raise ValueError('会话不存在，可能已被删除。')
            if _JOBS.get(session['id'], {}).get('state') == 'running':
                raise ValueError('当前会话正在回复中，请等待结束或先停止。')
            if resume_thread:
                if (session.get('thread') != resume_thread or session.get('agent') != body.get('agent')
                        or session.get('task_key') not in ('', None, body['task_key'])):
                    raise FileExistsError('会话已更新，请从任务重新进入。')
                session.update(task_key=body['task_key'], task_name=body['task_name'])
            original_messages = list(session.get('messages') or [])
        # A session may switch provider/model/account/workspace between turns.
        if body.get('agent'):
            account_id = str(body.get('account') if body.get('account') is not None else session.get('account') or '')
            ready = _usable_agent(root, str(body['agent']), account_id)
            if (body['agent'] != session.get('agent') or (body.get('model') or '') != (session.get('model') or '')
                    or account_id != (session.get('account') or '')):
                session['thread'] = ''
            session['agent'] = str(body['agent'])
            session['model'] = _valid_model(body.get('model')) or ((ready.get('model') or '') if body['agent'] == 'custom' else '')
            session['account'] = account_id
        if body.get('cwd'):
            session['cwd'] = _resolve_cwd(root, body.get('cwd'))
        if body.get('mode') in ('agent', 'plan'):
            session['mode'] = body['mode']
        if not session.get('agent'):
            raise ValueError('请先选择智能体。')
        _usable_agent(root, session['agent'], session.get('account') or '')
    else:
        session = _new_session(root, body)
        if resume_thread:
            if not _valid_thread(resume_thread):
                raise ValueError('无法恢复该智能体会话，请检查会话 ID。')
            session['thread'] = resume_thread
    request = _chat_request(root, session, text)
    sid = session['id']
    with _lock:
        stored = _read(root)
        existing = _find(stored, sid)
        if resume_thread and not existing and any(s.get('agent') == session['agent']
                                                   and s.get('thread') == resume_thread for s in stored):
            raise FileExistsError('会话已更新，请从任务重新进入。')
        if original_messages is not None:
            if existing is None:
                raise ValueError('会话不存在，可能已被删除。')
            # Provider validation runs outside the lock. Recheck before committing
            # so two sends, or a fast terminal event, cannot overwrite history.
            if (_JOBS.get(sid, {}).get('state') == 'running'
                    or (existing.get('messages') or []) != original_messages):
                raise ValueError('会话已更新，请重新打开后再发送。')
            session['title'] = existing.get('title') or session.get('title')
        saved, files = _store_images(root, sid, images)
        stamp = now().isoformat(timespec='seconds')
        session.setdefault('messages', []).append(dict(id=uuid.uuid4().hex[:12], role='user', text=text,
                                                       time=stamp, images=saved))
        if not session.get('title'):
            first = text.strip().splitlines()[0] if text.strip() else (saved[0]['name'] if saved else '新会话')
            session['title'] = first[:28]
        session['updated'] = stamp
        if existing:
            existing.update(session)
        else:
            stored.append(session)
        _write(root, stored)
        job = dict(id=uuid.uuid4().hex, state='running', text='', error='', started=stamp,
                   agent=session['agent'], model=session.get('model') or '',
                   _cancel=False, _first_done=bool(_valid_thread(session.get('thread'))),
                   _prompt=_prompt_text(request, files), _model=session.get('model') or '')
        _JOBS[sid] = job
        # Finished jobs of other sessions linger for a minute (their ``done`` event may still
        # be unread by a stream); only really old ones are dropped here.
        for old in [key for key in _JOBS if key != sid and _JOBS[key].get('state') != 'running'
                    and time.time() - float(_JOBS[key].get('_done_at') or 0) > 60]:
            _JOBS.pop(old, None)
    threading.Thread(target=_run, args=(root, sid, job, dict(session)), daemon=True).start()
    return dict(session=_detail(root, sid), brief=brief(root))


def stop(root, sid):
    with _lock:
        job = _JOBS.get(str(sid or ''))
        if job and job.get('state') == 'running' and not job.get('_terminal'):
            job['_cancel'] = True
            process = job.get('_process')
            live = job.get('_session')
        else:
            process = live = None
    if job and job.get('state') == 'running':
        if live is not None:
            # A resident app-server turn is interrupted in place; its process stays for the
            # next turn and the pump returns once the server confirms the turn ended.
            live.cancel()
        elif process is not None:
            _stop_process(process)
        # Give the runner a moment to persist the partial reply.
        for _ in range(40):
            if job.get('state') != 'running':
                break
            time.sleep(0.05)
    sessions = _read(root)
    session = _find(sessions, sid)
    if not session:
        raise ValueError('会话不存在，可能已被删除。')
    return dict(session=_detail(root, sid), brief=brief(root))


def poll(root, sid):
    sid = str(sid or '')
    with _lock:
        job = _JOBS.get(sid)
        if job and job.get('state') == 'running':
            return dict(id=sid, pending=_public_job(job))
        # A new send may start concurrently after this snapshot. The frontend
        # also guards against applying a response to a different pending turn.
        view = _detail(root, sid)
        return dict(id=sid, pending=view.get('pending'), session=view, brief=brief(root))


def rename(root, sid, title):
    title = str(title or '').strip()[:60]
    if not title:
        raise ValueError('请填写会话名称。')
    with _lock:
        sessions = _read(root)
        session = _find(sessions, sid)
        if not session:
            raise ValueError('会话不存在，可能已被删除。')
        session['title'] = title
        session['updated'] = now().isoformat(timespec='seconds')
        _write(root, sessions)
    return dict(session=_detail(root, sid), brief=brief(root))


def pin(root, sid, pinned):
    """Pin or unpin a session. Pinning is a display preference only and never touches the
    conversation, the thread or the project binding; ``updated`` is left alone so pinning
    does not reorder the session by recency."""
    with _lock:
        sessions = _read(root)
        session = _find(sessions, sid)
        if not session:
            raise ValueError('会话不存在，可能已被删除。')
        if pinned:
            session['pinned'] = True
        else:
            session.pop('pinned', None)
        _write(root, sessions)
    return dict(session=_summary(session, _JOBS.get(sid)), brief=brief(root))


def regenerate(root, sid, message_id):
    """Re-run the last user turn: drop the assistant reply (and everything after it) and
    send the same user message again. Nothing is re-sent while a turn is running."""
    with _lock:
        sessions = _read(root)
        session = _find(sessions, sid)
        if not session:
            raise ValueError('会话不存在，可能已被删除。')
        if _JOBS.get(sid, {}).get('state') == 'running':
            raise ValueError('当前会话正在回复中，请等待结束或先停止。')
        messages = list(session.get('messages') or [])
        index = next((i for i, m in enumerate(messages) if m.get('id') == message_id), -1)
        if index < 0:
            raise ValueError('要重新生成的回复不存在。')
        target = messages[index]
        if target.get('role') != 'assistant':
            raise ValueError('只能重新生成智能体的回复。')
        # The user turn this reply answered is the latest user message before it.
        user_index = next((i for i in range(index - 1, -1, -1) if messages[i].get('role') == 'user'), -1)
        if user_index < 0:
            raise ValueError('找不到对应的提问。')
        user = messages[user_index]
        text = str(user.get('text') or '')
        if not text.strip() and not user.get('images'):
            raise ValueError('原来的提问为空，无法重新生成。')
        _chat_request(root, session, text)  # Validate before trimming a previous reply.
        body = dict(id=sid, text=text, agent=session.get('agent') or '', model=session.get('model') or '',
                    account=session.get('account') or '', cwd=session.get('cwd') or '',
                    mode=session.get('mode') or 'agent', task_key=session.get('task_key') or '',
                    task_name=session.get('task_name') or '')
        # Trim the history first (under the same lock), then let send() append the user
        # turn again. send() re-reads and re-validates under its own lock.
        session['messages'] = messages[:user_index]
        _write(root, sessions)
    return send(root, body)


def remove(root, sid):
    with _lock:
        job = _JOBS.get(str(sid or ''))
        if job and job.get('state') == 'running':
            job['_cancel'] = True
            if job.get('_session') is not None:
                job['_session'].cancel()
            _stop_process(job.get('_process'))
        sessions = _read(root)
        session = _find(sessions, sid)
        if not session:
            raise ValueError('会话不存在，可能已被删除。')
        sessions = [s for s in sessions if s['id'] != sid]
        _write(root, sessions)
        _JOBS.pop(str(sid), None)
    folder = Path(root) / 'chats' / str(sid)
    if folder.is_dir() and folder.resolve().is_relative_to(Path(root).resolve()):
        shutil.rmtree(folder, ignore_errors=True)
    return dict(brief=brief(root))


def files(root, cwd):
    """Shallow file picker for the composer's ``@`` mention: relative paths in the workspace."""
    base = Path(_resolve_cwd(root, cwd))
    skip = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', 'dist', 'build', '.next', 'target',
            '.idea', '.vscode', 'coverage', '.local', '.local-manage', 'chats', '开发资料'}
    rows = []

    def walk(folder, depth, prefix):
        if len(rows) >= 200 or depth > 2:
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except OSError:
            return
        for entry in entries:
            if len(rows) >= 200:
                return
            if entry.name.startswith('.') or entry.name in skip:
                continue
            relative = prefix + entry.name
            if entry.is_dir() and not entry.is_symlink():
                rows.append(dict(path=relative + '/', dir=True))
                walk(entry, depth + 1, relative + '/')
            elif entry.is_file():
                rows.append(dict(path=relative, dir=False))

    walk(base, 0, '')
    return dict(cwd=str(base), items=rows[:200])


# --------------------------------------------------------------------------------------------
# Login console: run the agent's own login command and stream its output to the right panel
# --------------------------------------------------------------------------------------------
LOGIN_COMMANDS = {
    'codex': ['codex', 'login'],
    'claude': ['claude', 'auth', 'login'],
    'cursor': ['cursor-agent', 'login'],
}
LOGIN_HINTS = {
    'codex': '命令会启动本机回调服务并打开浏览器。完成授权后会自动关闭登录流程。',
    'claude': '命令会在浏览器打开授权页；把浏览器里显示的授权码粘贴到下方输入框提交即可。',
    'cursor': '命令会在浏览器打开 Cursor 登录页；完成登录后下面的输出会显示结果。',
    'codebuddy': 'CodeBuddy 需要在交互式终端里登录：在终端运行 codebuddy，输入 /login 后按提示完成。',
    'dsh': 'DeepSeek Harness 没有独立登录命令：运行 dsh web 后在 Models 页填写 API Key，或设置环境变量 DEEPSEEK_API_KEY。',
    'workbuddy': 'WorkBuddy 通过桌面应用登录，打开应用完成登录即可。',
}
_URL_RE = re.compile(r'https?://[^\s"\'<>）)）]+')


def _openable_url(url):
    """Only external login pages are opened; loopback callback servers are just printed."""
    host = urlparse(url).hostname or ''
    return not (host in ('localhost', '127.0.0.1', '::1', '0.0.0.0') or host.endswith('.localhost'))


def _login_job(agent):
    spec = agents.BY_ID.get(str(agent))
    if not spec:
        raise ValueError('未知的外部智能体。')
    job = _LOGINS.get(spec['id'])

    def public():
        if not job:
            login, account = agents._login(spec)
            return dict(agent=spec['id'], name=spec['name'], state='idle', output=[], url='', command='',
                        needs_input=False, hint=LOGIN_HINTS.get(spec['id'], ''), login=login, login_account=account,
                        supported=spec['id'] in LOGIN_COMMANDS, login_cmd=spec['login_cmd'],
                        login_hint=spec['login_hint'])
        out = dict(agent=spec['id'], name=spec['name'], state=job['state'], output=job['output'][-300:],
                   url=job.get('url') or '', command=job.get('command') or '', needs_input=bool(job.get('needs_input')),
                   hint=LOGIN_HINTS.get(spec['id'], ''), login=job.get('login') or 'unknown',
                   login_account=job.get('login_account') or '', supported=spec['id'] in LOGIN_COMMANDS,
                   login_cmd=spec['login_cmd'], login_hint=spec['login_hint'], error=job.get('error') or '')
        return out
    return job, public


def _auth_file(agent):
    return Path.home() / '.codex' / 'auth.json' if agent == 'codex' else None


def login_start(root, agent):
    global _LOGINS
    spec = agents.BY_ID.get(str(agent))
    if not spec:
        raise ValueError('未知的外部智能体。')
    ident = spec['id']
    if ident not in LOGIN_COMMANDS:
        return _login_job(ident)[1]()
    exe = _exe(ident)
    if not exe:
        raise ValueError(f'本机未安装 {spec["name"]}，请先安装后再登录。')
    with _lock:
        old = _LOGINS.get(ident)
        if old and old.get('state') == 'running':
            old['_cancel'] = True
            _stop_process(old.get('_proc'))
    argv = [exe, *LOGIN_COMMANDS[ident][1:]]
    env = _env()
    # Let this program open the printed URL itself, so headless / packaged runs never get stuck.
    if ident == 'codex':
        env['BROWSER'] = 'true'
    elif ident == 'claude':
        env['BROWSER'] = 'true'
    elif ident == 'cursor':
        env['NO_OPEN_BROWSER'] = '1'
    backup = None
    path = _auth_file(ident)
    if path is not None and path.is_file():
        try:
            backup = path.read_bytes()
            (path.parent / 'auth.json.aiwork-backup').write_bytes(backup)
        except OSError:
            backup = None
    job = dict(agent=ident, name=spec['name'], state='running', output=[f'$ {spec["login_cmd"]}'],
               url='', command=spec['login_cmd'], needs_input=False, started=now().isoformat(timespec='seconds'),
               _cancel=False, _backup=backup, _opened=set(), _proc=None, error='',
               login='unknown', login_account='')
    with _lock:
        _LOGINS[ident] = job

    def pump():
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=env, text=True, encoding='utf-8', errors='replace', bufsize=1,
                                    start_new_session=os.name != 'nt')
            job['_proc'] = proc
            if job.get('_cancel'):
                _stop_process(proc)
            for line in proc.stdout:
                text = line.rstrip('\r\n')
                if not text.strip():
                    continue
                job['output'].append(text[:600])
                # A login command waiting for a pasted authorization code gets an input box.
                if re.search(r'paste code', text, re.I) and not re.search(r'https?://\S+$', text):
                    job['needs_input'] = True
                for match in _URL_RE.findall(text):
                    url = match.rstrip('.,;')
                    if url.startswith('http') and url not in job['_opened']:
                        job['_opened'].add(url)
                        if _openable_url(url):
                            job['url'] = url
                            try:
                                webbrowser.open(url)
                            except Exception:  # noqa: BLE001 - browser opening is best effort
                                pass
            code = proc.wait()
            del code
            login, account = agents._login(spec)
            job['login'], job['login_account'] = login, account
            if job.get('_cancel'):
                job['state'] = 'stopped'
                job['error'] = '已取消登录。'
            elif login == 'in':
                job['state'] = 'done'
                job['error'] = ''
            elif login == 'unknown' and proc.returncode == 0:
                job['state'] = 'done'
                job['error'] = ''
            else:
                job['state'] = 'error'
                job['error'] = '登录流程已结束，但仍未检测到登录状态。' + (f' {LOGIN_HINTS.get(ident, "")}' if ident in ('claude', 'cursor') else '')
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            job['state'], job['error'] = 'error', str(exc) or '无法启动登录命令。'
        finally:
            proc = job.pop('_proc', None)
            if proc is not None:
                for pipe in (proc.stdin, proc.stdout):
                    try:
                        pipe.close()
                    except OSError:
                        pass
            # Starting ``codex login`` removes the old auth record; if the flow did not finish,
            # put the previous one back so an accidental click never signs the user out.
            path = _auth_file(ident)
            backup = job.pop('_backup', None)
            if path is not None and job['state'] != 'done' and login_state_is_out(spec):
                try:
                    if backup is not None:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(backup)
                        job['output'].append('[本机] 已恢复此前的登录记录。')
                except OSError:
                    pass
            _forget_providers(root)

    threading.Thread(target=pump, daemon=True).start()
    return _login_job(ident)[1]()


def login_state_is_out(spec):
    try:
        return agents._login(spec)[0] == 'out'
    except Exception:  # noqa: BLE001
        return False


def login_state(agent):
    _job, public = _login_job(agent)
    return public()


def login_stop(agent):
    job, public = _login_job(agent)
    if job and job.get('state') == 'running':
        job['_cancel'] = True
        proc = job.get('_proc')
        _stop_process(proc)
        if proc is not None:
            try:
                proc.wait(timeout=3)
            except subprocess.SubprocessError:
                pass
    return public()


def login_input(agent, text):
    job, public = _login_job(agent)
    if not job or job.get('state') != 'running' or job.get('_proc') is None:
        raise ValueError('登录流程未在运行。')
    text = str(text or '').strip()
    if not text:
        raise ValueError('请输入授权码。')
    try:
        job['_proc'].stdin.write(text + '\n')
        job['_proc'].stdin.flush()
    except (OSError, ValueError) as error:
        raise ValueError('无法写入登录命令，请重新开始登录。') from error
    job['needs_input'] = False
    job['output'].append('[已提交授权码]')
    return public()


# --------------------------------------------------------------------------------------------
# Local project tree for the session sidebar: the registered code roots, the Git repositories
# and sub-modules inside them (one level for sub-modules, so nested checkouts do not repeat),
# plus the sessions stored under each folder.
# --------------------------------------------------------------------------------------------
PROJECT_CACHE = {}
PROJECT_TTL = 15
PROJECT_SKIP = {'.git', 'node_modules', '.idea', '.vscode', '.DS_Store', 'dist', 'build', '__pycache__'}


def _git_dir(folder):
    """The ``.git`` folder of a checkout (worktrees and sub-modules store a file pointing at it)."""
    entry = Path(folder) / '.git'
    if entry.is_dir():
        return entry
    if entry.is_file():
        try:
            line = entry.read_text(encoding='utf-8', errors='replace').strip()
            if line.startswith('gitdir:'):
                target = (Path(folder) / line.split(':', 1)[1].strip()).resolve()
                if target.is_dir():
                    return target
        except OSError:
            pass
    return None


def _git_branch(folder, marker):
    try:
        head = (marker / 'HEAD').read_text(encoding='utf-8', errors='replace').strip()
    except OSError:
        return ''
    if not head.startswith('ref:'):
        return head[:12]
    ref = head.split(':', 1)[1].strip()
    name = ref.removeprefix('refs/heads/')
    if name.startswith('refs/'):
        name = name.rsplit('/', 1)[-1]
    return name[:80]


def _checkout(folder, root, parent=''):
    marker = _git_dir(folder)
    if not marker:
        return None
    return dict(id=str(folder), name=folder.name or str(folder), path=str(folder), root=str(root),
                parent=parent, branch=_git_branch(folder, marker),
                nested=folder != Path(root))


def _scan_projects(root):
    """Folders the user works in: registered roots and the Git checkouts directly under each root.

    Only the product-level folders are listed — the session tree shows 产品 → 节点 → 任务, and the
    nodes come from the product tree (``profiles`` with a ``parent_id``), not from the file system.
    Checked-out sub-modules used to be listed here as「子项目」, which made the tree a wall of
    ``su-ai / su-shell / …`` folders nobody navigates by.
    """
    from ai_work_tasks.core.workspace_connections import git_roots
    from ai_work_tasks.runtime import configuration
    roots = git_roots(configuration(root))
    rows, seen = [], set()

    def add(folder, base, parent=''):
        folder = Path(folder).expanduser()
        try:
            folder = folder.resolve()
        except OSError:
            return
        if not folder.is_dir() or str(folder) in seen:
            return
        seen.add(str(folder))
        entry = _checkout(folder, base, parent) or dict(id=str(folder), name=folder.name or str(folder),
                                                        path=str(folder), root=str(base), parent=parent,
                                                        branch='', nested=folder != Path(base))
        rows.append(entry)

    for base in roots:
        base = Path(base)
        if not base.is_dir():
            continue
        add(base, base)
        try:
            children = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for child in children:
            if child.name.startswith('.') or child.name in PROJECT_SKIP or not child.is_dir():
                continue
            if _git_dir(child):
                add(child, base, str(base.resolve()))
    return rows


def projects(root, force=False):
    """The local project tree for the session sidebar (cached for a few seconds)."""
    key = str(Path(root).resolve())
    stamp = time.time()
    cached = PROJECT_CACHE.get(key)
    if not force and cached and stamp - cached[0] < PROJECT_TTL:
        return cached[1]
    rows = _scan_projects(root)
    PROJECT_CACHE[key] = (stamp, rows)
    return rows


def image_file(root, sid, name):
    """Serve one stored chat image; returns (path, mime)."""
    path = image_path(root, sid, name)
    mime = {'png': 'image/png', 'jpg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp'}.get(path.suffix.lstrip('.'), 'application/octet-stream')
    return path, mime


def action(root, name, body):
    if name == 'chat-state':
        _forget_providers(root)
        return dict(sessions=[_summary(s, _JOBS.get(s['id'])) for s in _read(root)[:MAX_SESSIONS]],
                    providers=provider_rows(root), brief=brief(root), projects=projects(root))
    if name == 'chat-brief':
        return brief(root)
    if name == 'chat-projects':
        return dict(projects=projects(root, force=bool(body.get('refresh'))))
    if name == 'chat-open':
        return dict(session=_detail(root, str(body.get('id') or '')))
    if name == 'chat-send':
        return send(root, body)
    if name == 'chat-poll':
        return poll(root, body.get('id'))
    if name == 'chat-events':
        # Polled fallback for browsers without EventSource / behind a proxy: same cursor
        # protocol as the SSE feed, one batch at a time.
        rows, cursor, pending = events_since(root, body.get('id'), body.get('cursor') or 0)
        return dict(id=str(body.get('id') or ''), events=rows, cursor=cursor, pending=pending)
    if name == 'chat-stop':
        return stop(root, body.get('id'))
    if name == 'chat-rename':
        return rename(root, str(body.get('id') or ''), body.get('title'))
    if name == 'chat-pin':
        return pin(root, str(body.get('id') or ''), bool(body.get('pinned')))
    if name == 'chat-regenerate':
        return regenerate(root, str(body.get('id') or ''), str(body.get('message') or ''))
    if name == 'chat-delete':
        return remove(root, str(body.get('id') or ''))
    if name == 'chat-files':
        return files(root, body.get('cwd'))
    if name == 'agent-login-start':
        return login_start(root, body.get('id'))
    if name == 'agent-login-state':
        return login_state(body.get('id'))
    if name == 'agent-login-stop':
        return login_stop(body.get('id'))
    if name == 'agent-login-input':
        return login_input(body.get('id'), body.get('text'))
    if name == 'agent-login-open':
        job, public = _login_job(body.get('id'))
        url = (job or {}).get('url') or ''
        if url:
            try:
                webbrowser.open(url)
            except Exception as error:  # noqa: BLE001
                raise ValueError('无法打开浏览器，请复制链接后手动打开。') from error
        return public
    raise ValueError('会话操作不存在。')
