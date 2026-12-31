"""Bind a task to an external AI agent chat (8.0 UI polish, task 11).

The daily page already owns a Codex-only drawer (``tasks/work_task_development.py``) that stores its
links in ``Codex开发聊天.json`` keyed by task id. This module reuses that file so both pages show the
same binding, and adds an ``agent`` field so a task can be bound to any configured agent (Cursor,
Claude Code, ...) by its chat / thread id. Codex keeps the deep-link launch behaviour; other agents
open the in-app session page, which already knows how to drive them.
"""
import json
from pathlib import Path
from urllib.parse import urlencode

from ai_work_tasks.runtime import atomic, configuration, disk_lock, json_text, now
from ai_work_tasks.integrations import workspace_agents as agents
from ai_work_tasks.integrations.agent_runtime.protocols import valid_thread

FILE = 'Codex开发聊天.json'
LOCK = 'work-tasks-development.lock'


def _path(root):
    return Path(root) / FILE


def read(root):
    try:
        return json.loads(_path(root).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}


def _binding_state(root, task, record, reference='', warning=''):
    link = record.get('thread') or None
    pending = {} if link else (record.get('pending') or {})
    return {
        'agent': (link or {}).get('agent') or ('codex' if link or pending else ''),
        'thread': link,
        'workspace': record.get('workspace') or task.get('local_path') or '',
        'pending': bool(pending),
        'pending_marker': pending.get('marker', ''),
        'warning': warning,
        'reference_path': reference,
        'agents': available(root),
    }


def state(root, task, reference=''):
    """Refresh a pending Codex link only when the generated prompt identifies one chat."""
    key = task['id']
    record = read(root).get(key) or {}
    pending = record.get('pending') or {}
    if record.get('thread') or not pending:
        return _binding_state(root, task, record, reference)
    workspace = record.get('workspace')
    if not workspace or pending.get('workspace') != workspace or not pending.get('marker'):
        return _binding_state(root, task, record, reference, '待绑定的目录或标记无效，请取消等待后新建聊天。')

    # Reading the local app-server can take seconds. Do not block another drawer's bind/cancel.
    from ai_work_tasks.tasks.work_task_development import DevelopmentChats, codex_read
    warning = ''
    try:
        _, link = DevelopmentChats(root, read=codex_read).detect(workspace, pending)
    except (ValueError, OSError):
        link = None
        warning = '暂时无法读取 Codex 聊天。请稍后刷新，或手动绑定。'
    with disk_lock(root, LOCK):
        data = read(root)
        current = data.get(key) or {}
        if current.get('thread') or current.get('pending') != pending or current.get('workspace') != workspace:
            warning = ''
        elif link and link.get('workspace') == workspace:
            current['thread'] = dict(link, agent='codex', bound_at=now().isoformat(timespec='seconds'))
            current.pop('pending')
            atomic(_path(root), json_text(data))
    return _binding_state(root, task, current, reference, warning)


def available(root):
    """Only agents the user switched on in ``local.json`` (cheap: no subprocess, no network).

    Agents that are merely installed but not enabled stay hidden from the picker, matching the
    session page rule from 8.0 ("没有配置账号的不要显示").
    """
    cfg = configuration(root)
    stored = cfg.get('agents') if isinstance(cfg.get('agents'), dict) else {}
    return [dict(id=a['id'], name=a['name'], ready=stored.get(a['id']) is True)
            for a in agents.AGENTS if stored.get(a['id']) is True]


def bind(root, task, agent, thread, workspace=''):
    agent = (agent or 'codex').strip()
    if agent not in agents.BY_ID:
        raise ValueError('不支持的智能体。')
    thread = str(thread or '').strip()
    if not thread:
        raise ValueError('请填写聊天或会话 ID。')
    # Codex ids are UUIDs (or codex://threads/<uuid>); validate on bind so a typo surfaces now,
    # not when the user later presses「继续开发」.
    if agent == 'codex':
        from ai_work_tasks.tasks.work_task_development import thread_id as codex_thread_id
        thread = codex_thread_id(thread)
    else:
        check_session_agent(agent)
        if not valid_thread(thread):
            raise ValueError('请填写有效的智能体会话 ID，不能使用链接或命令。')
    with disk_lock(root, LOCK):
        data = read(root)
        record = data.get(task['id'], {}) or {}
        previous = record.get('thread') or {}
        same = previous.get('id') == thread and (previous.get('agent') or 'codex') == agent
        record.update(workspace=workspace or task.get('local_path') or record.get('workspace') or '',
                      thread={'id': thread, 'title': (previous.get('title') or '') if same else '',
                              'agent': agent, 'bound_at': now().isoformat(timespec='seconds')})
        record.pop('pending', None)
        data[task['id']] = record
        atomic(_path(root), json_text(data))
    return state(root, task)


def unbind(root, task, expected='', *, pending_marker='', expected_agent=''):
    with disk_lock(root, LOCK):
        data = read(root)
        record = data.get(task['id']) or {}
        link = record.get('thread') or {}
        if pending_marker and (link or (record.get('pending') or {}).get('marker') != pending_marker):
            raise FileExistsError('待绑定聊天已变化，请刷新后重试。')
        if expected and (link.get('id') != expected or
                         (expected_agent and (link.get('agent') or 'codex') != expected_agent)):
            raise FileExistsError('绑定已变化，请刷新后重试。')
        record['thread'] = None
        record.pop('pending', None)
        data[task['id']] = record
        atomic(_path(root), json_text(data))
    return state(root, task)


def check_session_agent(agent):
    from ai_work_tasks.integrations.workspace_chat import CHAT_AGENTS
    if agent not in CHAT_AGENTS or agent == 'codex':
        raise ValueError('该智能体暂不支持在工作台新建或恢复外部会话，请在原应用中打开。')


def target(root, task, *, expected='', expected_agent=''):
    """Read the current binding without launching a desktop app or polling Codex."""
    st = _binding_state(root, task, read(root).get(task['id']) or {})
    link = st['thread']
    if not link:
        raise ValueError('这个任务还没有绑定聊天。')
    agent = st['agent']
    if (expected and link['id'] != expected) or (expected_agent and agent != expected_agent):
        raise FileExistsError('绑定已变化，请刷新后重试。')
    if agent == 'codex':
        return {'mode': 'url', 'agent': agent, 'thread': link['id']}
    check_session_agent(agent)
    if not valid_thread(link['id']):
        raise ValueError('无法恢复该会话，请解除绑定后填写有效的会话 ID。')
    return {'mode': 'session', 'agent': agent, 'thread': link['id'], 'workspace': st['workspace']}


def launch(root, task, reference='', *, expected='', expected_agent=''):
    """Open the bound Codex chat, or hand the session page a verified thread."""
    route = target(root, task, expected=expected, expected_agent=expected_agent)
    if route['mode'] == 'url':
        from ai_work_tasks.tasks.work_task_development import open_codex, thread_id
        open_codex('codex://threads/' + thread_id(route['thread']))
        return {'mode': 'url'}
    return route


def new_chat(root, task, agent, workspace, reference=''):
    """Start a fresh chat for ``task``. Codex deep-links with a prompt; others open the session page."""
    agent = (agent or 'codex').strip()
    workspace = str(workspace or task.get('local_path') or '').strip()
    if agent == 'codex':
        from ai_work_tasks.tasks.work_task_development import new_prompt, open_codex, default_workspace, workspace_path
        import uuid
        ws = workspace_path(workspace or default_workspace(task, Path(root)))
        marker = 'ZT-' + uuid.uuid4().hex[:12]
        prompt = new_prompt(dict(task, local_path=ws), marker, reference)
        key = task['id']
        with disk_lock(root, LOCK):
            data = read(root)
            previous = data.get(key) or {}
            if previous.get('thread') or previous.get('pending'):
                raise FileExistsError('任务已绑定聊天或正在等待绑定，请刷新后重试。')
            record = dict(previous, workspace=ws, pending={'workspace': ws, 'marker': marker})
            data[key] = record
            atomic(_path(root), json_text(data))
        try:
            open_codex('codex://threads/new?' + urlencode({'path': ws, 'prompt': prompt}))
        except (ValueError, OSError):
            # Restore only our own reservation. The user may already have rebound the task.
            with disk_lock(root, LOCK):
                data = read(root)
                if data.get(key) == record:
                    if previous:
                        data[key] = previous
                    else:
                        data.pop(key)
                    atomic(_path(root), json_text(data))
            raise
        return dict(_binding_state(root, task, read(root).get(key) or {}, reference), mode='url')
    check_session_agent(agent)
    return {'mode': 'session', 'agent': agent, 'workspace': workspace, 'fresh': True}
