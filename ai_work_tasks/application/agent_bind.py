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

FILE = 'Codex开发聊天.json'
LOCK = 'work-tasks-development.lock'
MAX_ID = 200


def _path(root):
    return Path(root) / FILE


def read(root):
    try:
        return json.loads(_path(root).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}


def clean_id(value):
    """Thread / chat ids are opaque; keep them short and free of control characters."""
    text = ''.join(ch for ch in str(value or '') if ch.isprintable()).strip()
    return text[:MAX_ID]


def state(root, task, reference=''):
    """Current binding for ``task`` plus the list of agents the user has configured."""
    data = read(root)
    record = data.get(task['id'], {}) if task else {}
    link = record.get('thread') or None
    return {
        'agent': (link or {}).get('agent') or ('codex' if link else ''),
        'thread': link,
        'workspace': record.get('workspace') or task.get('local_path') or '',
        'pending': bool(record.get('pending')),
        'reference_path': reference,
        'agents': available(root),
    }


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
    thread = clean_id(thread)
    if not thread:
        raise ValueError('请填写聊天或会话 ID。')
    # Codex ids are UUIDs (or codex://threads/<uuid>); validate on bind so a typo surfaces now,
    # not when the user later presses「继续开发」.
    if agent == 'codex':
        from ai_work_tasks.tasks.work_task_development import thread_id as codex_thread_id
        thread = codex_thread_id(thread)
    with disk_lock(root, LOCK):
        data = read(root)
        record = data.get(task['id'], {}) or {}
        previous = record.get('thread') or {}
        record.update(workspace=workspace or record.get('workspace') or task.get('local_path') or '',
                      thread={'id': thread, 'title': previous.get('title') if previous.get('id') == thread else '',
                              'agent': agent, 'bound_at': now().isoformat(timespec='seconds')})
        record.pop('pending', None)
        data[task['id']] = record
        atomic(_path(root), json_text(data))
    return state(root, task)


def unbind(root, task, expected=''):
    with disk_lock(root, LOCK):
        data = read(root)
        record = data.get(task['id']) or {}
        link = record.get('thread') or {}
        if link and expected and link.get('id') != expected:
            raise FileExistsError('绑定已变化，请刷新后重试。')
        record['thread'] = None
        record.pop('pending', None)
        data[task['id']] = record
        atomic(_path(root), json_text(data))
    return state(root, task)


def launch(root, task, reference=''):
    """Open the bound chat. Codex has a URL scheme; every other agent goes through the session page."""
    st = state(root, task, reference)
    link = st['thread']
    if not link:
        raise ValueError('这个任务还没有绑定聊天。')
    agent = st['agent']
    if agent == 'codex':
        from ai_work_tasks.tasks.work_task_development import open_codex, thread_id
        open_codex('codex://threads/' + thread_id(link['id']))
        return {'mode': 'url'}
    return {'mode': 'session', 'agent': agent, 'thread': link['id'], 'workspace': st['workspace']}


def new_chat(root, task, agent, workspace, reference=''):
    """Start a fresh chat for ``task``. Codex deep-links with a prompt; others open the session page."""
    agent = (agent or 'codex').strip()
    workspace = str(workspace or task.get('local_path') or '').strip()
    if agent == 'codex':
        from ai_work_tasks.tasks.work_task_development import new_prompt, open_codex, default_workspace
        import uuid
        ws = workspace or default_workspace(task, Path(root))
        marker = 'ZT-' + uuid.uuid4().hex[:12]
        prompt = new_prompt(task, marker, reference)
        open_codex('codex://threads/new?' + urlencode({'path': ws, 'prompt': prompt}))
        with disk_lock(root, LOCK):
            data = read(root)
            record = data.get(task['id'], {}) or {}
            record.update(workspace=ws, pending={'workspace': ws, 'marker': marker})
            data[task['id']] = record
            atomic(_path(root), json_text(data))
        return {'mode': 'url', 'pending': True}
    return {'mode': 'session', 'agent': agent, 'workspace': workspace, 'fresh': True}
