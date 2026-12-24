"""Native shell for macOS and Windows. Client data never lives in the bundle."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

import webview

from ai_work_tasks.__main__ import TaskServer
from ai_work_tasks.runtime import now
from ai_work_tasks.project_settings import read_workspace


def data_dir():
    if os.environ.get('AI_WORK_TASKS_DATA_DIR'):
        return Path(os.environ['AI_WORK_TASKS_DATA_DIR']).expanduser().resolve()
    if sys.platform == 'darwin':
        base = Path.home() / 'Library/Application Support'
    else:
        base = Path(os.environ['LOCALAPPDATA'])
    return (base / 'AI Work Tasks').resolve()


@contextmanager
def instance(root, name='desktop'):
    folder = root / '.locks'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / (name + '.lock')).open('a+b') as stream:
        try:
            if os.name == 'nt':
                import msvcrt
                if not stream.tell():
                    stream.write(b'0')
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


def confirm_daily(root):
    """Ask before opening the native client. Return once the detached window loads."""
    if sys.platform != 'darwin':
        raise SystemExit('此提醒入口仅适用于 macOS。')
    day = now().date()
    dialog = subprocess.run(['/usr/bin/osascript', '-'], text=True, capture_output=True, input="""
try
    display dialog "现在打开 AI Work 并生成今天的工时草稿吗？" with title "AI Work · 工时填报" buttons {"暂不进入", "确认进入"} default button "确认进入" cancel button "暂不进入"
    return "confirmed"
on error number -128
    return "cancelled"
end try
""")
    if dialog.returncode:
        raise SystemExit('AI Work 确认弹窗启动失败。' + dialog.stderr.strip())
    if dialog.stdout.strip() != 'confirmed' or now().date() != day:
        print('已取消或提醒已过期。')
        return
    command = [sys.executable]
    if not getattr(sys, 'frozen', False):
        command.extend(['-m', 'desktop.launch'])
    # Keep a separate daily window so the reminder cannot replace an open editor.
    with tempfile.TemporaryDirectory(prefix='ai-work-daily-') as folder:
        ready = Path(folder) / 'ready'
        child = subprocess.Popen([*command, '--daily', '--data-dir', str(root)],
                                 env=dict(os.environ, AI_WORK_DAILY_READY=str(ready),
                                          PYINSTALLER_RESET_ENVIRONMENT='1'),
                                 start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(300):
            if ready.exists():
                print('AI Work 已打开。')
                return
            if child.poll() is not None:
                if child.returncode == 0:
                    print('今日 AI Work 工时窗口已存在或已由用户关闭。')
                    return
                raise SystemExit(f'AI Work 启动失败，退出码 {child.returncode}。')
            time.sleep(.1)
        raise SystemExit('30 秒内未检测到 AI Work 工时页面加载完成，请检查客户端。')


def run(root, test=False, daily=False):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform == 'darwin':
        os.environ['PATH'] = os.environ.get('PATH', '') + ':/usr/local/bin:/opt/homebrew/bin:' + str(Path.home() / '.local/bin')
    lock_name = 'hours-' + now().date().isoformat() if daily else 'desktop'
    with instance(root, lock_name) as first:
        if not first:
            if daily:
                return 0
            webview.create_window('AI Work Tasks', html='<p>工作台已在运行，请切换到已有窗口。</p>', width=430, height=170)
            webview.start()
            return 0
        with TaskServer(0, root) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
            webview.settings['ALLOW_DOWNLOADS'] = True
            route = '/workspace'
            if daily and (test or read_workspace(root).get('role') in ('product', 'ui', 'dev', 'qa')):
                route = '/daily/tasks?from=workspace&generate=1'
            window = webview.create_window('AI Work · 工时填报' if daily else 'AI Work Tasks', server.address + route,
                                           width=1320, height=860, min_size=(980, 670),
                                           background_color='#F8F9F7', text_select=True)
            picker = threading.Lock()

            def choose_directory(start, _root):
                if not picker.acquire(blocking=False):
                    raise ValueError('请先完成上一次选择。')
                try:
                    directory = Path(start).expanduser() if start else Path.home()
                    if not directory.is_absolute() or not directory.is_dir():
                        directory = Path.home()
                    entries = window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(directory))
                    return str(entries[0]) if entries else ''
                finally:
                    picker.release()

            server.choose_directory = choose_directory
            passed = threading.Event()

            def wait_until(expression):
                # evaluate_js adds an eval wrapper blocked by our CSP.
                for _ in range(100):
                    if window.run_js(expression) in (True, 'true'):
                        return True
                    time.sleep(.1)
                return False

            def report_ready():
                marker = os.environ.pop('AI_WORK_DAILY_READY', '')
                if not marker or not daily:
                    return
                # The daily page removes generate only after loading the selected workday.
                if wait_until("!!document.querySelector('[data-role], .nav') && !new URL(location.href).searchParams.has('generate')"):
                    Path(marker).touch(exist_ok=False)

            def smoke():
                try:
                    if daily:
                        if wait_until("document.querySelector('#draft-feedback')?.innerText.includes('本周还没有任务')"):
                            passed.set()
                        return
                    if not wait_until("document.querySelectorAll('[data-role]').length >= 4"):
                        return
                    window.run_js("document.querySelector('[data-role=dev]').click()")
                    window.run_js("document.querySelector('[data-action=choose-role]').click()")
                    if not wait_until("!!document.querySelector('[data-action=nav][data-id=tasks]')"):
                        return
                    window.run_js("document.querySelector('[data-action=nav][data-id=tasks]').click()")
                    if not wait_until("!!document.querySelector('[data-action=new]')"):
                        return
                    window.run_js("document.querySelector('[data-action=new]').click()")
                    if not wait_until("!!document.querySelector('[name=name]')"):
                        return
                    window.run_js("""document.querySelector('[name=name]').value = '工作台自测';
                                    document.querySelector('[data-action=save]').click()""")
                    if not wait_until("document.querySelector('.row.selected')?.innerText.includes('工作台自测')"):
                        return
                    window.run_js("document.querySelector('a.nav[href*=daily]').click()")
                    if wait_until("!!document.querySelector('#generate-draft')"):
                        passed.set()
                finally:
                    window.destroy()

            try:
                webview.start(smoke if test else report_ready, private_mode=True)
            finally:
                server.shutdown()
                thread.join(timeout=2)
            return int(test and not passed.is_set())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--self-test', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--daily', action='store_true', help='打开工时填报并请求生成今日草稿')
    mode.add_argument('--confirm-daily', action='store_true', help='macOS 确认后进入工时填报')
    args, _ = parser.parse_known_args()
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix='ai-work-test-') as tmp:
            sys.exit(run(Path(tmp).resolve(), test=True, daily=args.daily))
    root = args.data_dir.expanduser().resolve() if args.data_dir else data_dir()
    if args.confirm_daily:
        sys.exit(confirm_daily(root))
    sys.exit(run(root, daily=args.daily))
