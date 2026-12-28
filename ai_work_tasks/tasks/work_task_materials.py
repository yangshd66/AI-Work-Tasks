"""Private attachments and a current Codex reference for each work task."""
import re
import shutil
import tempfile
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path

from ai_work_tasks.runtime import atomic, json_text, now

MAX_UPLOAD = 50 * 1024 * 1024


def attachment_name(name):
    name = unicodedata.normalize('NFC', name).strip()
    if (not name or len(name.encode('utf-8')) > 240 or name in ('.', '..')
            or any(c in name for c in '/\\:*?"<>|') or name.endswith('.')
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ValueError('文件名不可用，请重命名后上传。')
    return name


class Materials:
    def __init__(self, root):
        self.directory = Path(root)

    def task_directory(self, key):
        if not re.fullmatch(r'[1-9]\d{0,9}|local-[a-f0-9]{32}', key):
            raise ValueError('任务 ID 不正确。')
        directory = self.directory / '开发资料' / key
        if not directory.resolve().is_relative_to(self.directory.resolve()):
            raise ValueError('任务资料目录不可用。')
        return directory

    def file(self, key, item):
        ident = item['id']
        if not re.fullmatch(r'[0-9a-f]{32}', ident):
            raise ValueError('文件标识无效。')
        directory = self.task_directory(key)
        path = directory / '附件' / ident / attachment_name(item['name'])
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError('任务附件路径无效。')
        return path

    @contextmanager
    def stage(self, stream, length, name):
        if not 0 < length <= MAX_UPLOAD:
            raise ValueError('每个附件需为非空文件，最大 50 MB。')
        item = {'id': uuid.uuid4().hex, 'name': attachment_name(name), 'size': length,
                'uploaded_at': now().isoformat()}
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix='.upload-', dir=self.directory) as folder:
            pending = Path(folder) / 'file'
            remaining = length
            with pending.open('xb') as target:
                while remaining:
                    block = stream.read(min(remaining, 256 * 1024))
                    if not block:
                        raise ValueError('上传中断，请重新选择文件。')
                    target.write(block)
                    remaining -= len(block)
            yield item, pending

    @contextmanager
    def install(self, key, item, pending):
        path = self.file(key, item)
        path.parent.mkdir(parents=True, exist_ok=False, mode=0o700)
        try:
            pending.replace(path)
            yield
        except BaseException:
            shutil.rmtree(path.parent, ignore_errors=True)
            raise

    def reference(self, task):
        key = task['id']
        directory = self.task_directory(key)
        path = directory / '任务资料.md'
        lines = [
            f"# 禅道任务 #{key} {task.get('name', '')}",
            '',
            f"- 禅道任务：{task.get('url', '')}",
        ]
        if task.get('local_path'):
            lines.append(f"- 本地代码：{task['local_path']}")
        if task.get('mapping'):
            mapping = task['mapping']
            value = ' · '.join(filter(None, (mapping.get('repo'), mapping.get('version'))))
            lines.append(f'- 仓库及分支：{value}')
        if task.get('routes'):
            lines.extend(('', '## 页面路由', '', *('- ' + item for item in task['routes'])))
        if task.get('resources'):
            lines.extend(('', '## 开发资料'))
            for item in task['resources']:
                lines.extend(('', f"### {item['label']}", '', item['value']))
        if task.get('attachments'):
            lines.extend(('', '## 本地附件', ''))
            for item in task['attachments']:
                file = self.file(key, item)
                if file.is_file():
                    lines.append(f"- {item['name']}：{file}")
        content = '\n'.join(lines) + '\n'
        if not path.is_file() or path.read_text(encoding='utf-8') != content:
            atomic(path, content)
        return str(path)

    def update_reference(self, task):
        path = self.task_directory(task['id']) / '任务资料.md'
        if path.is_file():
            return self.reference(task)
        return None

    @contextmanager
    def recycle(self, moves, snapshot):
        """Keep cleanups recoverable, rolling back moves if saving the records fails."""
        folder = self.directory / '清理备份' / (now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
        folder.mkdir(parents=True, exist_ok=False, mode=0o700)
        moved = []
        try:
            for source, relative in moves:
                if not source.exists():
                    continue
                target = folder / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                source.replace(target)
                moved.append((source, target))
            atomic(folder / '清理记录.json', json_text(snapshot))
            yield folder
        except BaseException:
            for source, target in reversed(moved):
                source.parent.mkdir(parents=True, exist_ok=True)
                target.replace(source)
            shutil.rmtree(folder, ignore_errors=True)
            raise
