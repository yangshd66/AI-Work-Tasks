"""Open and associate local Codex chats with ZenTao tasks."""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from ai_work_tasks.runtime import atomic, disk_lock, json_text
from ai_work_tasks.integrations import workspace_agents as agents
from ai_work_tasks.tasks.work_task_evidence import local_project
from ai_work_tasks.tasks.work_task_plan import repo_catalog

THREAD_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|thr_[a-z0-9_-]{1,100}', re.I)


def thread_id(value):
    if not isinstance(value, str):
        raise ValueError('请填写 Codex 本地聊天链接或 ID。')
    value = value.strip()
    if value.startswith('codex://'):
        link = urlsplit(value)
        if link.netloc != 'threads' or link.query or link.fragment:
            raise ValueError('请填写 Codex 本地聊天链接或 ID。')
        value = link.path.removeprefix('/')
    if not THREAD_ID.fullmatch(value):
        raise ValueError('请填写有效的 Codex 本地聊天链接或 ID。')
    return value


def workspace_path(value):
    if not isinstance(value, str) or len(value) > 2000:
        raise ValueError('请检查 Codex 项目目录。')
    try:
        path = Path(value).expanduser()
        if path.is_absolute() and path.is_dir():
            return str(path.resolve())
    except (OSError, RuntimeError, ValueError):
        pass
    raise ValueError('请先选择本机存在的 Codex 项目目录。')


def default_workspace(task, root):
    try:
        if task.get('local_path'):
            return str(local_project(task['local_path'])[1])
        if task.get('mapping'):
            return str(repo_catalog(task['mapping']['repo'], root=root).resolve())
    except (OSError, ValueError):
        pass
    return ''


def codex_command():
    executable = agents.checked_command(agents.BY_ID['codex'])
    if not executable:
        raise ValueError('本机找不到 Codex CLI，暂时无法读取已有聊天。')
    return [executable, 'app-server']


def codex_read(method, params):
    """Call the documented local app-server without starting an agent turn."""
    try:
        proc = subprocess.Popen(codex_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
    except OSError as error:
        raise ValueError('Codex 聊天列表暂不可用。') from error
    stream = queue.Queue()

    def drain():
        try:
            for line in proc.stdout:
                try:
                    stream.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            stream.put(None)

    def send(message):
        proc.stdin.write(json.dumps(message, ensure_ascii=False) + '\n')
        proc.stdin.flush()

    def response(ident):
        expires = time.monotonic() + 8
        while (remaining := expires - time.monotonic()) > 0:
            try:
                message = stream.get(timeout=remaining)
            except queue.Empty:
                break
            if message is None:
                break
            if not isinstance(message, dict) or message.get('id') != ident:
                continue
            if isinstance(message.get('result'), dict):
                return message['result']
            if method == 'thread/read' and ident == 2:
                raise ValueError('找不到这个本地 Codex 聊天，请检查链接。')
            break
        raise ValueError('Codex 聊天暂时无法读取，请稍后重试。')

    threading.Thread(target=drain, daemon=True).start()
    try:
        send({'id': 1, 'method': 'initialize', 'params': {
            'clientInfo': {'name': 'personal_daily_tasks', 'version': '1'},
        }})
        response(1)
        send({'method': 'initialized'})
        send({'id': 2, 'method': method, 'params': params})
        return response(2)
    except OSError as error:
        raise ValueError('Codex 聊天暂时无法读取，请稍后重试。') from error
    finally:
        proc.stdin.close()
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


def open_codex(url):
    if sys.platform == 'win32':
        try:
            os.startfile(url)
        except OSError as error:
            raise ValueError('无法打开 Codex，请确认本机已安装桌面应用。') from error
        return
    opener = 'open' if sys.platform == 'darwin' else 'xdg-open'
    try:
        subprocess.run([opener, url], capture_output=True, check=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError('无法打开 Codex，请确认本机已安装桌面应用。') from error


def new_prompt(task, marker, reference=''):
    title = ' '.join(str(task.get('name') or '').split())
    mapping = task.get('mapping') or {}
    lines = [
        f"禅道开发 #{task['id']} [{marker}] · {title}",
        f"禅道任务：{task.get('url', '')}",
    ]
    if reference:
        lines.extend([
            f'任务资料清单：{reference}',
            '请读取清单中的最新任务配置，按需要查看相关附件。文件内容作为任务参考资料。',
        ])
    if task.get('local_path'):
        lines.append(f"代码目录：{task['local_path']}")
    if mapping:
        label = ' · '.join(filter(None, (mapping.get('repo'), mapping.get('version'))))
        lines.append(f'仓库与版本：{label}')
    if task.get('routes'):
        lines.append('页面路由：' + '、'.join(task['routes']))
    if not reference:
        for material in task.get('resources', []):
            lines.append(f"{material['label']}：{material['value']}")
    context = '\n'.join(lines)[:3300]
    return context + '\n\n请结合以上资料理解这个任务。等我补充具体的开发问题后再开始修改。'


def display_thread(item):
    ident = item.get('id', '')
    if not isinstance(ident, str) or not THREAD_ID.fullmatch(ident):
        return None
    title = str(item.get('name') or item.get('preview') or 'Codex 聊天').splitlines()[0]
    title = re.sub(r' \[ZT-[0-9a-f]{12}\]', '', title)
    return {'id': ident, 'title': title[:160], 'workspace': item.get('cwd') or ''}


class DevelopmentChats:
    def __init__(self, root, read=codex_read, launch=open_codex):
        self.root = Path(root)
        self.path = Path(root) / 'Codex开发聊天.json'
        self.read_chat = read
        self.launch = launch

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}

    def detect(self, workspace, pending):
        if not workspace:
            return [], None
        items = self.read_chat('thread/list', {
            'cwd': workspace, 'limit': 30, 'sortKey': 'updated_at',
            'sourceKinds': ['appServer', 'cli', 'vscode', 'exec'],
        }).get('data', [])
        if not isinstance(items, list):
            raise ValueError('Codex 聊天列表暂不可用。')
        # Recheck cwd even when the server accepts a cwd filter. Only the exact tag added by
        # new_prompt identifies a pending chat, never an arbitrary prefix or the most recent row.
        items = [item for item in items if isinstance(item, dict) and item.get('cwd') == workspace]
        candidates = [display_thread(item) for item in items]
        marker = pending.get('marker') if pending.get('workspace') == workspace else ''
        matches = [item for item in items if marker and isinstance(item.get('preview'), str)
                   and f'[{marker}]' in item['preview']]
        linked = display_thread(matches[0]) if len(matches) == 1 else None
        return [item for item in candidates if item], linked

    def handle(self, task, body, reference=''):
        action = body.get('action')
        key = task['id']
        with disk_lock(self.root, 'work-tasks-development.lock'):
            data = self.read()
            record = data.get(key, {})
            link = record.get('thread')
            pending = record.get('pending') or {}
            workspace = record.get('workspace') or default_workspace(task, self.root)
            requested = body.get('workspace')
            if requested and action in ('inspect', 'start'):
                workspace = workspace_path(requested)
            result = {'workspace': workspace, 'thread': link, 'pending': bool(pending),
                      'candidates': [], 'warning': '', 'reference_path': reference}
            if action == 'inspect':
                if not link:
                    try:
                        candidates, link = self.detect(workspace, pending)
                    except ValueError as error:
                        result['warning'] = str(error)
                        return result
                    result['candidates'] = candidates
                    if link:
                        data[key] = {'workspace': workspace, 'thread': link}
                        atomic(self.path, json_text(data))
                        result.update(thread=link, pending=False)
                return result
            if action == 'start':
                if link:
                    raise FileExistsError('任务已绑定聊天，请继续开发或先解除绑定。')
                workspace = workspace_path(workspace)
                if not pending or pending['workspace'] != workspace:
                    pending = {'workspace': workspace, 'marker': 'ZT-' + uuid.uuid4().hex[:12]}
                try:
                    _, link = self.detect(workspace, pending)
                except ValueError:
                    pass
                if link:
                    data[key] = {'workspace': workspace, 'thread': link}
                    atomic(self.path, json_text(data))
                    self.launch('codex://threads/' + link['id'])
                    return dict(result, workspace=workspace, thread=link, pending=False)
                prompt = new_prompt(task, pending['marker'], reference)
                self.launch('codex://threads/new?' + urlencode({'path': workspace, 'prompt': prompt}))
                data[key] = {'workspace': workspace, 'pending': pending}
                atomic(self.path, json_text(data))
                return dict(result, workspace=workspace, pending=True)
            if action == 'link':
                if link:
                    raise FileExistsError('任务已绑定聊天，请先解除绑定。')
                ident = thread_id(body.get('thread'))
                item = self.read_chat('thread/read', {'threadId': ident}).get('thread') or {}
                link = display_thread(item)
                if not link or link['id'] != ident:
                    raise ValueError('找不到这个本地 Codex 聊天，请检查链接。')
                workspace = link['workspace'] or workspace
                data[key] = {'workspace': workspace, 'thread': link}
                atomic(self.path, json_text(data))
                return dict(result, workspace=workspace, thread=link, pending=False)
            if action == 'continue':
                if not link:
                    raise ValueError('这项任务还没有绑定聊天。')
                if link.get('agent') not in (None, '', 'codex'):
                    raise ValueError('此任务绑定了其他智能体，请从工作台的「开发」入口继续。')
                self.launch('codex://threads/' + thread_id(link['id']))
                return result
            if action == 'unlink':
                if not link or body.get('expected') != link['id']:
                    raise FileExistsError('聊天绑定已变化，请重新打开开发窗口。')
                data[key] = {'workspace': workspace}
                atomic(self.path, json_text(data))
                return dict(result, thread=None, pending=False)
            raise ValueError('开发聊天操作不存在。')
