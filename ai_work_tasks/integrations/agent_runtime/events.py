"""Normalize local CLI events into the shared pending-turn state.

The session runner owns persistence, process cleanup and cancellation. Adapters
own only provider-specific event shapes and must not access files or networks.
This boundary allows the app-server transport to reuse the same UI contract.
"""
import json
import time
from typing import Any, TypedDict


class PendingTurn(TypedDict, total=False):
    id: str
    state: str
    text: str
    usage: dict
    _thread: str
    _terminal: str
    _err: str
    _parts: list
    _stream: str
    _steps: list
    _first_token_at: float


def _step(job, ident, **fields):
    """Record a tool call as a step (shown collapsed in the UI with its status and duration)."""
    steps = job.setdefault('_steps', [])
    step = next((s for s in steps if s.get('id') == ident), None)
    if step is None:
        step = dict(id=ident, kind='tool', title='', status='running', output='')
        steps.append(step)
    step.update(fields)
    return step


def _touch_text(job):
    """Mark the first streamed text so the runner can report first-token latency."""
    if not job.get('_first_token_at'):
        job['_first_token_at'] = time.monotonic()


def parse_line(job, parser, line):
    line = line.strip()
    if not line or not line.startswith('{'):
        return
    try:
        event = json.loads(line)
    except ValueError:
        return
    if isinstance(event, dict):
        parser(job, event)
        if (job.get('text') or '').strip():
            _touch_text(job)


def codex_event(job, ev):
    # Events written during CLI shutdown belong to the old turn. They cannot
    # alter a result after its authoritative terminal event.
    if job.get('_terminal'):
        return
    kind = ev.get('type')
    if kind == 'thread.started' and ev.get('thread_id'):
        job['_thread'] = str(ev['thread_id'])
    elif kind == 'item.started':
        item = ev.get('item') if isinstance(ev.get('item'), dict) else {}
        if item.get('type') in ('command_execution', 'file_change', 'mcp_tool_call', 'web_search'):
            _step(job, str(item.get('id') or len(job.get('_steps') or [])), title=_item_title(item), status='running')
    elif kind == 'item.completed':
        item = ev.get('item') if isinstance(ev.get('item'), dict) else {}
        if item.get('type') == 'agent_message':
            job.setdefault('_parts', []).append(str(item.get('text') or ''))
            job['text'] = '\n\n'.join(p for p in job['_parts'] if p).strip()
        elif item.get('type') in ('command_execution', 'file_change', 'mcp_tool_call', 'web_search'):
            _step(job, str(item.get('id') or len(job.get('_steps') or [])), title=_item_title(item), status='done',
                  output=str(item.get('aggregated_output') or '')[-4000:],
                  exit_code=item.get('exit_code') if isinstance(item.get('exit_code'), int) else None)
    elif kind == 'turn.completed':
        if isinstance(ev.get('usage'), dict):
            job['usage'] = ev['usage']
        job['_terminal'] = 'finished'
    elif kind in ('turn.failed', 'error'):
        err = ev.get('error', ev.get('message', ''))
        if isinstance(err, dict):
            err = err.get('message') or err.get('error') or ''
        job['_err'] = job.get('_err') or str(err)[:2000]
        if kind == 'turn.failed':
            job['_err'] = job['_err'] or 'Codex 回合执行失败。'
            job['_terminal'] = 'error'


def _item_title(item):
    kind = item.get('type')
    if kind == 'command_execution':
        cmd = str(item.get('command') or '').strip()
        return (cmd.splitlines()[0] if cmd else '执行命令')[:160]
    if kind == 'file_change':
        changes = item.get('changes')
        if isinstance(changes, dict) and changes:
            return '修改 ' + '、'.join(list(changes.keys())[:3]) + ('…' if len(changes) > 3 else '')
        if isinstance(changes, list) and changes:
            return '修改 ' + '、'.join(str(c.get('path') or '') for c in changes[:3] if isinstance(c, dict))
        return '修改文件'
    if kind == 'mcp_tool_call':
        return f"{item.get('server') or 'MCP'} · {item.get('tool') or '工具'}"
    if kind == 'web_search':
        return f"搜索 {item.get('query') or ''}".strip()
    return str(kind or '工具')


def cursor_event(job, ev):
    if ev.get('session_id'):
        job['_thread'] = str(ev['session_id'])
    kind = ev.get('type')
    if kind == 'assistant':
        msg = ev.get('message') if isinstance(ev.get('message'), dict) else {}
        parts = [str(c.get('text') or '') for c in msg.get('content') or []
                 if isinstance(c, dict) and c.get('type') == 'text']
        if any(parts):
            job['text'] = '\n'.join(p for p in parts if p)
    elif kind == 'result':
        if ev.get('is_error'):
            job['_err'] = job.get('_err') or str(ev.get('result') or ev.get('error') or '运行失败')[:2000]
        elif ev.get('result'):
            job['text'] = str(ev['result'])
        if isinstance(ev.get('usage'), dict):
            job['usage'] = ev['usage']


def stream_event(job, ev):
    """Claude Code / CodeBuddy stream-json event shape (they share the message protocol)."""
    kind = ev.get('type')
    if kind == 'system' and ev.get('subtype') == 'init' and ev.get('session_id'):
        job['_thread'] = str(ev['session_id'])
    elif kind == 'stream_event':
        inner = ev.get('event') if isinstance(ev.get('event'), dict) else {}
        if inner.get('type') == 'content_block_start':
            block = inner.get('content_block') if isinstance(inner.get('content_block'), dict) else {}
            if block.get('type') == 'tool_use':
                _step(job, str(block.get('id') or len(job.get('_steps') or [])), title=str(block.get('name') or '工具'),
                      status='running', kind='tool')
        elif inner.get('type') == 'content_block_delta':
            delta = inner.get('delta') if isinstance(inner.get('delta'), dict) else {}
            if delta.get('type') == 'text_delta' and delta.get('text'):
                job['_stream'] = job.get('_stream', '') + str(delta['text'])
                job['text'] = job['_stream']
        elif inner.get('type') == 'content_block_stop':
            for step in job.get('_steps') or []:
                if step.get('status') == 'running':
                    step['status'] = 'done'
    elif kind == 'assistant':
        msg = ev.get('message') if isinstance(ev.get('message'), dict) else {}
        parts = []
        for c in msg.get('content') or []:
            if not isinstance(c, dict):
                continue
            if c.get('type') == 'text' and c.get('text'):
                parts.append(str(c['text']))
            elif c.get('type') == 'tool_use':
                _step(job, str(c.get('id') or len(job.get('_steps') or [])), title=str(c.get('name') or '工具'), status='done',
                      output=json.dumps(c.get('input') or {}, ensure_ascii=False)[:2000])
        if any(parts):
            job['_stream'] = '\n'.join(p for p in parts if p)
            job['text'] = job['_stream']
    elif kind == 'user':
        # Tool results come back as a user message with tool_result blocks: attach the output.
        msg = ev.get('message') if isinstance(ev.get('message'), dict) else {}
        for c in msg.get('content') or []:
            if isinstance(c, dict) and c.get('type') == 'tool_result':
                for step in job.get('_steps') or []:
                    if step.get('id') == c.get('tool_use_id'):
                        content = c.get('content')
                        if isinstance(content, list):
                            content = ''.join(str(x.get('text') or '') for x in content if isinstance(x, dict))
                        step['output'] = str(content or '')[-4000:]
                        step['status'] = 'error' if c.get('is_error') else 'done'
    elif kind == 'result':
        if ev.get('session_id'):
            job['_thread'] = str(ev['session_id'])
        if ev.get('is_error'):
            job['_err'] = job.get('_err') or str(ev.get('result') or ev.get('error') or '运行失败')[:2000]
        elif ev.get('result') and not (job.get('_stream') or '').strip():
            job['text'] = str(ev['result'])
        if isinstance(ev.get('usage'), dict):
            job['usage'] = ev['usage']


def dsh_event(job, ev):
    if ev.get('sessionId'):
        job['_thread'] = str(ev['sessionId'])
    kind = str(ev.get('type') or '')
    if kind in ('message', 'assistant', 'text', 'answer', 'final', 'result', 'output', 'assistant_message'):
        txt = ev.get('text') or ev.get('content') or ev.get('result') or ev.get('output') or ''
        if isinstance(txt, list):
            txt = ''.join(str(x.get('text') or '') for x in txt if isinstance(x, dict))
        if txt:
            job['text'] = str(txt)
    elif kind == 'error' or ev.get('error'):
        job['_err'] = job.get('_err') or str(ev.get('error') or ev.get('message') or '运行失败')[:2000]


PARSERS = {'codex': codex_event, 'cursor': cursor_event, 'claude': stream_event,
           'codebuddy': stream_event, 'dsh': dsh_event}
