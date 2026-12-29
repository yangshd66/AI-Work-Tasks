"""Resident Codex app-server sessions against a fake ``codex app-server`` process.

The fake speaks the JSON-lines protocol the real server does (initialize, thread/start,
thread/resume, turn/start, item/agentMessage/delta, item/completed, turn/completed,
turn/interrupt) and never calls a model. Every process appends to a shared log so the tests
can prove: one process serves several turns of the same identity + workspace, a different
identity or workspace gets a different process, a thread is resumed rather than restarted,
an interrupt ends the turn as stopped, a dead process is reported (never re-run), and a
failure before turn/start falls back to ``codex exec`` exactly once.
"""
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from ai_work_tasks.integrations.agent_runtime import session as runtime
from ai_work_tasks.integrations.agent_runtime.app_server import AppServerError
from ai_work_tasks.integrations.agent_runtime.session import AppServerPool, AppServerSession, TurnNotStarted


FAKE = r'''import json, os, sys, time, pathlib
log = pathlib.Path(os.environ['FAKE_LOG'])
def note(kind, **kw):
    with log.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(dict(pid=os.getpid(), cwd=os.getcwd(), kind=kind, **kw)) + '\n')
def send(frame):
    sys.stdout.write(json.dumps(frame) + '\n'); sys.stdout.flush()
note('spawn')
thread_seq = 0
pending_turn = None
for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    method = msg.get('method')
    ident = msg.get('id')
    if method == 'initialize':
        send({'id': ident, 'result': {'userAgent': 'fake', 'pid': os.getpid()}})
    elif method == 'initialized':
        pass
    elif method == 'thread/start':
        thread_seq += 1
        tid = 'thr-' + str(os.getpid()) + '-' + str(thread_seq)
        note('thread_start', thread=tid)
        send({'id': ident, 'result': {'thread': {'id': tid}, 'model': msg['params'].get('model')}})
    elif method == 'thread/resume':
        tid = msg['params']['threadId']
        note('thread_resume', thread=tid)
        send({'id': ident, 'result': {'thread': {'id': tid}}})
    elif method == 'turn/start':
        text = ''.join(p.get('text', '') for p in msg['params']['input'] if p.get('type') == 'text')
        mode = os.environ.get('FAKE_MODE', 'stream')
        note('turn_start', prompt=text[:40], mode=mode)
        if mode == 'reject':
            send({'id': ident, 'error': {'code': -32000, 'message': 'thread busy'}})
            continue
        turn = 'turn-' + str(os.getpid()) + '-' + str(tid) + '-' + str(len(text))
        send({'id': ident, 'result': {'turn': {'id': turn}}})
        if mode == 'die':
            time.sleep(0.05)
            os._exit(3)
        tid = msg['params']['threadId']
        if mode == 'hang':
            # Stay responsive: the main loop keeps reading; turn/interrupt ends it below.
            pending_turn = (tid, turn)
            continue
        pieces = ['你好', '，', '这是', '流式', '回复'] if mode in ('stream', 'slow') else ['完整回复']
        for i, piece in enumerate(pieces):
            time.sleep(0.25 if mode == 'slow' else 0.02)
            send({'method': 'item/agentMessage/delta', 'params': {'threadId': tid, 'turnId': turn, 'itemId': 'm1', 'delta': piece}})
        send({'method': 'item/completed', 'params': {'threadId': tid, 'turnId': turn, 'item': {'type': 'agentMessage', 'id': 'm1', 'text': ''.join(pieces)}}})
        send({'method': 'thread/tokenUsage/updated', 'params': {'threadId': tid, 'turnId': turn, 'tokenUsage': {'last': {'totalTokens': 7, 'inputTokens': 5, 'outputTokens': 2}}}})
        send({'method': 'turn/completed', 'params': {'threadId': tid, 'turn': {'id': turn, 'status': 'completed', 'items': []}}})
    elif method == 'turn/interrupt':
        note('interrupt', turn=msg['params'].get('turnId'))
        tid = msg['params']['threadId']
        turn = msg['params'].get('turnId') or 'turn-x'
        send({'method': 'turn/completed', 'params': {'threadId': tid, 'turn': {'id': turn, 'status': 'interrupted', 'items': []}}})
    elif ident is not None:
        # Server-initiated requests are answered by the client; anything else is unknown.
        send({'id': ident, 'error': {'code': -32601, 'message': 'unknown method'}})
'''


def read_log(path):
    rows = []
    for line in pathlib.Path(path).read_text(encoding='utf-8').splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


class FakeServerMixin:
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = pathlib.Path(self.tmp.name).resolve()
        self.log = self.folder / 'calls.jsonl'
        self.script = self.folder / 'fake-app-server.py'
        self.script.write_text(FAKE, encoding='utf-8')
        self.env = dict(os.environ, FAKE_LOG=str(self.log))
        self.pids = lambda: {row['pid'] for row in read_log(self.log) if row['kind'] == 'spawn'}

    def make_pool(self, script=None, extra_env=None):
        """A pool whose processes are the fake server (optionally a different script / mode).

        ``workspace_chat._env()`` strips ``WORK_TASK_*``/``AI_WORK_TASKS_*`` variables but
        keeps the rest, so the fake's own ``FAKE_LOG``/``FAKE_MODE`` are merged in here rather
        than relying on what the caller passes.
        """
        base = dict(self.env, **(extra_env or {}))

        def spawn(exe, cwd, env):
            merged = dict(env or {}, **base)
            return runtime.AppServerClient([sys.executable, str(script or self.script)], cwd=cwd, env=merged)
        pool = AppServerPool(spawn=spawn)
        self.addCleanup(pool.close)
        return pool


class ResidentSessionTests(FakeServerMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.pool = self.make_pool()

    def client(self, cwd, env=None):
        if env is not None:
            self.pool = self.make_pool(extra_env={k: v for k, v in env.items() if k.startswith('FAKE_')})
        return self.pool.acquire('', cwd, self.env, 'me')[0]

    def test_one_process_serves_two_turns_and_resumes_the_thread(self):
        cwd = self.folder / 'ws-a'
        cwd.mkdir()
        first = AppServerSession(self.client(str(cwd)), identity='me', cwd=str(cwd), thread='', model='gpt-test', mode='agent', fresh=True)
        first.open_thread()
        first.start('第一问')
        seen = []
        state = first.pump(lambda text, _err: seen.append(text), 10)
        self.assertEqual(state, 'finished')
        self.assertEqual(first.text, '你好，这是流式回复')
        self.assertEqual(first.timing['first_token_ms'] > 0, True)
        self.assertEqual(len(self.pids()), 1)
        thread = first.thread_id
        # Second turn: same identity + workspace → the same process, the thread is resumed.
        second = AppServerSession(self.client(str(cwd)), identity='me', cwd=str(cwd), thread=thread, model='', mode='agent', fresh=False)
        second.open_thread()
        second.start('第二问')
        second.pump(lambda text, _err: None, 10)
        self.assertEqual(second.thread_id, thread)
        self.assertEqual(len(self.pids()), 1)
        kinds = [(r['kind'], r.get('thread')) for r in read_log(self.log)]
        self.assertIn(('thread_start', thread), kinds)
        self.assertIn(('thread_resume', thread), kinds)
        self.assertEqual(sum(1 for k, _ in kinds if k == 'turn_start'), 2)

    def test_pool_isolates_identity_and_workspace(self):
        a = self.folder / 'ws-a'
        b = self.folder / 'ws-b'
        a.mkdir()
        b.mkdir()
        pool = self.pool
        one, _ = pool.acquire('', str(a), self.env, 'me@example.com|acc-1')
        two, _ = pool.acquire('', str(a), self.env, 'other@example.com|acc-2')
        three, _ = pool.acquire('', str(b), self.env, 'me@example.com|acc-1')
        self.assertIsNot(one, two)
        self.assertIsNot(one, three)
        self.assertEqual(len(self.pids()), 3)
        self.assertEqual(sorted(pathlib.Path(r['cwd']).resolve() for r in read_log(self.log) if r['kind'] == 'spawn'),
                         sorted([a.resolve(), a.resolve(), b.resolve()]))
        # The same key again is a cache hit: no fourth process.
        again, _ = pool.acquire('', str(a), self.env, 'me@example.com|acc-1')
        self.assertIs(again, one)
        self.assertEqual(len(self.pids()), 3)

    def test_interrupt_ends_the_turn_as_stopped(self):
        cwd = self.folder / 'ws-a'
        cwd.mkdir()
        env = dict(self.env, FAKE_MODE='hang')
        sess = AppServerSession(self.client(str(cwd), env), identity='me', cwd=str(cwd), thread='', model='', mode='agent', fresh=True)
        sess.open_thread()
        sess.start('等很久')
        result = {}

        def run():
            try:
                result['state'] = sess.pump(lambda text, _err: None, 30)
            except AppServerError as error:
                result['error'] = str(error)

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not sess.started:
            time.sleep(0.02)
        self.assertTrue(sess.started, 'the fake never acknowledged turn/start')
        self.assertTrue(sess.cancel())
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result.get('state'), 'stopped')
        self.assertTrue(any(r['kind'] == 'interrupt' for r in read_log(self.log)))

    def test_dead_process_mid_turn_is_reported_not_rerun(self):
        cwd = self.folder / 'ws-a'
        cwd.mkdir()
        env = dict(self.env, FAKE_MODE='die')
        sess = AppServerSession(self.client(str(cwd), env), identity='me', cwd=str(cwd), thread='', model='', mode='agent', fresh=True)
        sess.open_thread()
        sess.start('会崩')
        with self.assertRaisesRegex(AppServerError, '连接中断'):
            sess.pump(lambda text, _err: None, 10)
        self.assertEqual(sum(1 for r in read_log(self.log) if r['kind'] == 'turn_start'), 1)

    def test_turn_start_rejection_is_not_started(self):
        cwd = self.folder / 'ws-a'
        cwd.mkdir()
        env = dict(self.env, FAKE_MODE='reject')
        sess = AppServerSession(self.client(str(cwd), env), identity='me', cwd=str(cwd), thread='', model='', mode='agent', fresh=True)
        sess.open_thread()
        with self.assertRaises(AppServerError):
            sess.start('拒绝')
        self.assertFalse(sess.started)


class ChatFallbackTests(FakeServerMixin, unittest.TestCase):
    """``workspace_chat._run`` prefers the resident path and falls back to ``codex exec``
    only when the turn never reached the server."""

    def setUp(self):
        super().setUp()
        from ai_work_tasks.runtime import atomic, json_text
        from ai_work_tasks.workbench.workspace import Workspace
        from ai_work_tasks.integrations.workspace_ai import Runs
        self.root = self.folder / 'data'
        self.root.mkdir()
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.ws.action('role', {'role': 'dev'})
        (self.root / 'login.md').write_text('## 登录地址\nhttp://zentao.example.test\n\n## 账号\na\n\n## 密码\nb\n', encoding='utf-8')
        (self.root / 'token.txt').write_text('t\n', encoding='utf-8')
        atomic(self.root / 'local.json', json_text({
            'zentao_url': 'http://zentao.example.test', 'zentao_account': 'a', 'zentao_login_file': 'login.md',
            'gitlab_url': 'http://gitlab.example.test', 'gitlab_account': 'a', 'gitlab_token_file': 'token.txt',
            'agents': {'codex': True}}))
        from ai_work_tasks.integrations import workspace_chat as chat
        self.chat = chat
        self.addCleanup(runtime.POOL.close)

    def wait_done(self, sid, timeout=10):
        deadline = time.monotonic() + timeout
        result = None
        while time.monotonic() < deadline:
            result = self.ws.action('chat-poll', dict(role='dev', id=sid))
            if not result['pending']:
                return result
            time.sleep(0.03)
        self.fail('模拟回合未及时结束')

    def test_resident_turn_streams_and_persists_timing(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        with patch.object(chat, 'APP_SERVER_ENABLED', True), \
             patch.object(chat, '_usable_agent', return_value={}), \
             patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat.usage_readings, 'identity', return_value='me@example.com'), \
             patch.object(runtime, 'POOL', self.make_pool()):
            sent = self.ws.action('chat-send', dict(role='dev', text='你好', agent='codex', model='gpt-test', cwd=str(self.root)))
            sid = sent['session']['id']
            done = self.wait_done(sid)
            message = done['session']['messages'][-1]
            self.assertEqual(message['text'], '你好，这是流式回复')
            self.assertEqual(message['runtime'], 'app-server')
            self.assertIn('startup_ms', message['timing'])
            self.assertGreaterEqual(message['timing']['first_token_ms'], 0)
            self.assertTrue(done['session']['thread'].startswith('thr-'))
            # Second turn on the same session: one process, the thread resumed.
            self.ws.action('chat-send', dict(role='dev', id=sid, text='继续', agent='codex', model='gpt-test'))
            again = self.wait_done(sid)
            self.assertEqual(again['session']['messages'][-1]['text'], '你好，这是流式回复')
            self.assertEqual(len({r['pid'] for r in read_log(self.log) if r['kind'] == 'spawn'}), 1)
            self.assertTrue(any(r['kind'] == 'thread_resume' for r in read_log(self.log)))

    def test_failure_before_turn_falls_back_to_cli_once(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        # The resident path cannot even start: ``codex app-server`` is a script that exits at once.
        broken = self.folder / 'broken.py'
        broken.write_text('import sys\nsys.stderr.write("no app-server here\\n")\nsys.exit(2)\n', encoding='utf-8')
        cli = self.folder / 'fake-cli.py'
        cli.write_text("""import json, sys
sys.stdin.read()
print(json.dumps({'type': 'thread.started', 'thread_id': 'cli-thread'}), flush=True)
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'CLI 回复'}}), flush=True)
print(json.dumps({'type': 'turn.completed'}), flush=True)
""", encoding='utf-8')
        spawn = lambda exe, c, e: runtime.AppServerClient([sys.executable, str(broken)], cwd=c, env=e)
        with patch.object(chat, 'APP_SERVER_ENABLED', True), \
             patch.object(chat, '_usable_agent', return_value={}), \
             patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat.usage_readings, 'identity', return_value='me@example.com'), \
             patch.object(runtime, 'POOL', AppServerPool(spawn=spawn)), \
             patch.object(chat, 'build_chat_command', return_value=[sys.executable, str(cli)]):
            sent = self.ws.action('chat-send', dict(role='dev', text='回退', agent='codex', cwd=str(self.root)))
            done = self.wait_done(sent['session']['id'])
            message = done['session']['messages'][-1]
            self.assertEqual(message['text'], 'CLI 回复')
            self.assertEqual(message['runtime'], 'cli')
            self.assertIn('fallback', message)
            self.assertEqual(done['session']['thread'], 'cli-thread')

    def test_dead_mid_turn_is_an_error_without_cli_rerun(self):
        from ai_work_tasks.integrations import workspace_chat as chat
        cli = self.folder / 'fake-cli.py'
        cli.write_text("""import json, sys
pathlib_log = __import__('pathlib').Path(__import__('os').environ['FAKE_LOG'])
with pathlib_log.open('a', encoding='utf-8') as h: h.write(json.dumps({'pid': 0, 'kind': 'cli_rerun'}) + '\\n')
sys.stdin.read()
""", encoding='utf-8')
        with patch.object(chat, 'APP_SERVER_ENABLED', True), \
             patch.object(chat, '_usable_agent', return_value={}), \
             patch.object(chat, '_exe', return_value=sys.executable), \
             patch.object(chat.usage_readings, 'identity', return_value='me@example.com'), \
             patch.object(runtime, 'POOL', self.make_pool(extra_env={'FAKE_MODE': 'die'})), \
             patch.object(chat, 'build_chat_command', return_value=[sys.executable, str(cli)]), \
             patch.object(chat, 'TURN_TIMEOUT', 10):
            sent = self.ws.action('chat-send', dict(role='dev', text='崩溃', agent='codex', cwd=str(self.root)))
            done = self.wait_done(sent['session']['id'], timeout=15)
            message = done['session']['messages'][-1]
            self.assertTrue(message.get('error'))
            self.assertEqual(message['runtime'], 'app-server')
            self.assertFalse(any(r['kind'] == 'cli_rerun' for r in read_log(self.log)), 'a started turn must never be re-run by the CLI')
            self.assertEqual(sum(1 for r in read_log(self.log) if r['kind'] == 'turn_start'), 1)


class EventIsolationTests(FakeServerMixin, unittest.TestCase):
    """Two AI Work sessions on the same identity + workspace share one resident process.
    Their deltas must be routed by thread/turn so neither session sees the other's text."""

    def test_two_threads_on_one_process_keep_their_deltas(self):
        cwd = self.folder / 'ws-shared'
        cwd.mkdir()
        pool = self.make_pool(extra_env={'FAKE_MODE': 'slow'})
        client, _fresh = pool.acquire('', str(cwd), self.env, 'me')
        one = AppServerSession(client, identity='me', cwd=str(cwd), thread='', model='', mode='agent', fresh=True)
        two = AppServerSession(client, identity='me', cwd=str(cwd), thread='', model='', mode='agent', fresh=True)
        one.open_thread()
        two.open_thread()
        self.assertNotEqual(one.thread_id, two.thread_id)
        one.start('第一条')
        two.start('第二条')
        seen = {}
        errors = {}

        def run(sess, key):
            try:
                seen[key] = sess.pump(lambda text, _e: None, 20)
            except AppServerError as error:
                errors[key] = str(error)

        workers = [threading.Thread(target=run, args=(one, 'one'), daemon=True),
                   threading.Thread(target=run, args=(two, 'two'), daemon=True)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(20)
        self.assertFalse(errors, errors)
        self.assertEqual(seen, {'one': 'finished', 'two': 'finished'})
        self.assertEqual(one.text, '你好，这是流式回复')
        self.assertEqual(two.text, '你好，这是流式回复')
        self.assertEqual(len(self.pids()), 1)
        # Each turn only ever bound its own turn id.
        self.assertNotEqual(one.turn_id, two.turn_id)

    def test_usage_and_steps_are_parsed(self):
        cwd = self.folder / 'ws-usage'
        cwd.mkdir()
        client, _fresh = self.make_pool().acquire('', str(cwd), self.env, 'me')
        sess = AppServerSession(client, identity='me', cwd=str(cwd), thread='', model='', mode='agent', fresh=True)
        sess.open_thread()
        sess.mark_ready()
        sess.start('用量')
        sess.pump(lambda text, _e: None, 10)
        self.assertEqual(sess.usage.get('last', {}).get('inputTokens'), 5)
        self.assertEqual(sess.usage.get('last', {}).get('outputTokens'), 2)
        self.assertGreater(sess.timing['startup_ms'], 0)
        self.assertGreater(sess.timing['first_token_ms'], 0)
        self.assertGreaterEqual(sess.timing['turn_ms'], sess.timing['first_token_ms'])


class StreamingEventTests(FakeServerMixin, unittest.TestCase):
    """The job keeps a cursor-addressed event log (SSE source) and the HTTP handler streams it."""

    def setUp(self):
        super().setUp()
        from ai_work_tasks.runtime import atomic, json_text
        from ai_work_tasks.workbench.workspace import Workspace
        from ai_work_tasks.integrations.workspace_ai import Runs
        self.root = self.folder / 'data'
        self.root.mkdir()
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.ws.action('role', {'role': 'dev'})
        (self.root / 'login.md').write_text('## 登录地址\nhttp://zentao.example.test\n\n## 账号\na\n\n## 密码\nb\n', encoding='utf-8')
        (self.root / 'token.txt').write_text('t\n', encoding='utf-8')
        atomic(self.root / 'local.json', json_text({
            'zentao_url': 'http://zentao.example.test', 'zentao_account': 'a', 'zentao_login_file': 'login.md',
            'gitlab_url': 'http://gitlab.example.test', 'gitlab_account': 'a', 'gitlab_token_file': 'token.txt',
            'agents': {'codex': True}}))
        from ai_work_tasks.integrations import workspace_chat as chat
        self.chat = chat
        self.addCleanup(runtime.POOL.close)

    def patched(self, **extra):
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(patch.object(self.chat, 'APP_SERVER_ENABLED', True))
        stack.enter_context(patch.object(self.chat, '_usable_agent', return_value={}))
        stack.enter_context(patch.object(self.chat, '_exe', return_value=sys.executable))
        stack.enter_context(patch.object(self.chat.usage_readings, 'identity', return_value='me@example.com'))
        stack.enter_context(patch.object(runtime, 'POOL', self.make_pool(extra_env=extra.get('env'))))
        return stack

    def test_events_log_and_cursor(self):
        with self.patched():
            sent = self.ws.action('chat-send', dict(role='dev', text='流式', agent='codex', model='gpt-test', cwd=str(self.root)))
            sid = sent['session']['id']
            deadline = time.monotonic() + 10
            cursor, kinds = 0, []
            while time.monotonic() < deadline:
                batch = self.ws.action('chat-events', dict(role='dev', id=sid, cursor=cursor))
                for row in batch['events']:
                    kinds.append(row['kind'])
                cursor = batch['cursor']
                if 'done' in kinds:
                    break
                time.sleep(0.02)
            self.assertIn('queued', kinds)
            self.assertIn('delta', kinds)
            self.assertEqual(kinds[-1], 'done')
            # A cursor past the end yields nothing new.
            tail = self.ws.action('chat-events', dict(role='dev', id=sid, cursor=cursor))
            self.assertEqual(tail['events'], [])
            self.assertEqual(tail['cursor'], cursor)

    def test_regenerate_reruns_last_user_turn(self):
        with self.patched():
            sent = self.ws.action('chat-send', dict(role='dev', text='重新生成', agent='codex', model='gpt-test', cwd=str(self.root)))
            sid = sent['session']['id']
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                view = self.ws.action('chat-open', dict(role='dev', id=sid))['session']
                if view.get('status') != 'running' and len(view['messages']) == 2:
                    break
                time.sleep(0.03)
            reply = view['messages'][-1]
            result = self.chat.regenerate(self.root, sid, reply['id'])
            self.assertEqual(result['session']['messages'][0]['text'], '重新生成')
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                view = self.ws.action('chat-open', dict(role='dev', id=sid))['session']
                if view.get('status') != 'running' and len(view['messages']) == 2:
                    break
                time.sleep(0.03)
            self.assertEqual(len(view['messages']), 2)
            self.assertEqual(view['messages'][0]['text'], '重新生成')
            self.assertEqual(view['messages'][1]['role'], 'assistant')

    def test_pin_keeps_updated_and_survives_reload(self):
        with self.patched():
            sent = self.ws.action('chat-send', dict(role='dev', text='置顶', agent='codex', model='gpt-test', cwd=str(self.root)))
            sid = sent['session']['id']
            before = self.ws.action('chat-open', dict(role='dev', id=sid))['session']
            self.chat.pin(self.root, sid, True)
            after = self.ws.action('chat-open', dict(role='dev', id=sid))['session']
            self.assertTrue(after['pinned'])
            self.assertEqual(after['updated'], before['updated'])
            self.chat.pin(self.root, sid, False)
            self.assertFalse(self.ws.action('chat-open', dict(role='dev', id=sid))['session'].get('pinned'))

    def test_sse_endpoint_requires_token_and_streams(self):
        """The SSE feed is token-gated, resumes by cursor and ends with ``done``."""
        import json as _json
        import urllib.error
        import urllib.request
        from ai_work_tasks import __main__ as main
        with self.patched(env={'FAKE_MODE': 'slow'}):
            server = main.TaskServer(0, self.root)
            self.addCleanup(server.server_close)
            server.workspace = self.ws
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            base = server.address
            sent = self.ws.action('chat-send', dict(role='dev', text='SSE', agent='codex', model='gpt-test', cwd=str(self.root)))
            sid = sent['session']['id']
            try:
                urllib.request.urlopen(f'{base}/api/workspace/chat-events?id={sid}&token=wrong', timeout=5)
                self.fail('a wrong token must be refused')
            except urllib.error.HTTPError as error:
                self.assertEqual(error.code, 403)
            with urllib.request.urlopen(f'{base}/api/workspace/chat-events?id={sid}&token={server.token}', timeout=10) as response:
                self.assertIn('text/event-stream', response.headers.get('Content-Type', ''))
                body = response.read().decode('utf-8')
            events = [line[len('event: '):] for line in body.splitlines() if line.startswith('event: ')]
            self.assertIn('delta', events)
            self.assertEqual(events[-1], 'done')
            data = [_json.loads(line[len('data: '):]) for line in body.splitlines() if line.startswith('data: ')]
            self.assertEqual(data[-1]['state'], 'finished')
            self.assertEqual(data[-1]['text'], '你好，这是流式回复')
            self.assertEqual(data[-1]['usage']['input_tokens'], 5)
            self.assertGreater(data[-1]['timing']['startup_ms'], 0)
