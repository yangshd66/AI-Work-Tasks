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

# Windowed executables have no stderr. Capture early import failures and stalled
# startup on a hosted runner, before entering the WebView2 or server test.
if (__name__ == '__main__' and '--self-test' in sys.argv and getattr(sys, 'frozen', False)
        and os.environ.get('GITHUB_ACTIONS') == 'true' and os.environ.get('RUNNER_TEMP')):
    import faulthandler
    sys.stderr = (Path(os.environ['RUNNER_TEMP']) / 'ai-work-self-test.log').open(
        'w', encoding='utf-8', buffering=1)
    print('Starting packaged self-test', file=sys.stderr)
    faulthandler.dump_traceback_later(45, exit=True, file=sys.stderr)

from ai_work_tasks.__main__ import TaskServer, reset_role
from ai_work_tasks.runtime import APPS, APP_ENV, app_name, now
from ai_work_tasks.core.project_settings import read_workspace
from ai_work_tasks.integrations import workspace_chat
from desktop.local_update import LocalUpdater, TICKET_RE

# A frozen bundle is one product: the build wrote it into app.env next to the bundled script.
# It wins over anything in the environment, so launching AI Work Manage never comes up as Tasks.
# Source runs pass --app explicitly instead.
if getattr(sys, 'frozen', False):
    pinned = Path(getattr(sys, '_MEIPASS', '')) / 'app.env'
    if pinned.exists():
        for line in pinned.read_text(encoding='utf-8').splitlines():
            if '=' in line:
                key, value = line.split('=', 1)
                os.environ[key.strip()] = value.strip()


def data_dir(app=None):
    app = app or app_name()
    if os.environ.get(APP_ENV.get(app, '')):
        return Path(os.environ[APP_ENV[app]]).expanduser().resolve()
    if sys.platform == 'darwin':
        base = Path.home() / 'Library/Application Support'
    else:
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return (base / APPS[app]).resolve()


def has_webview2():
    """Check both Evergreen install scopes before pywebview can fall back to MSHTML."""
    import winreg
    key = r'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    for hive, view in ((winreg.HKEY_CURRENT_USER, 0),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)):
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as entry:
                version, _ = winreg.QueryValueEx(entry, 'pv')
                # The shipped frontend targets Chrome 100 and later.
                if int(str(version).split('.')[0]) >= 100:
                    return True
        except (OSError, ValueError):
            continue
    return False


def prepare_windows(app, test):
    import ctypes
    if getattr(sys, 'frozen', False):
        # Inno Setup's AppMutex must exist for the entire process, including daily windows.
        # Windows closes this handle at exit. File locks still protect each data directory.
        create_mutex = ctypes.WinDLL('kernel32', use_last_error=True).CreateMutexW
        create_mutex.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        create_mutex.restype = ctypes.c_void_p
        if not create_mutex(None, False, 'com.aiwork.' + app):
            raise ctypes.WinError(ctypes.get_last_error())
    if has_webview2():
        return True
    message = '请安装或更新 Microsoft Edge WebView2 运行时（Evergreen），然后重新打开工作台。'
    if test:
        print(message, file=sys.stderr, flush=True)
    elif ctypes.windll.user32.MessageBoxW(None, message + '\n\n现在打开微软下载页吗？',
                                         APPS[app], 0x34) == 6:  # MB_YESNO | MB_ICONWARNING, IDYES
        import webbrowser
        webbrowser.open('https://developer.microsoft.com/microsoft-edge/webview2/#download-section')
    return False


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
        child = subprocess.Popen([*command, '--daily', '--app', 'tasks', '--data-dir', str(root)],
                                 env=dict(os.environ, AI_WORK_APP='tasks', AI_WORK_DAILY_READY=str(ready),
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


def run(root, test=False, daily=False, update_ticket=''):
    app = app_name()
    if sys.platform == 'win32' and not prepare_windows(app, test):
        return 1
    import webview
    gui = 'edgechromium' if sys.platform == 'win32' else None
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    title = 'AI Work Manage' if app == 'manage' else 'AI Work Tasks'
    if sys.platform == 'darwin':
        os.environ['PATH'] = os.environ.get('PATH', '') + ':/usr/local/bin:/opt/homebrew/bin:' + str(Path.home() / '.local/bin')
    lock_name = 'hours-' + now().date().isoformat() if daily else 'desktop'
    with instance(root, lock_name) as first:
        if not first:
            if daily:
                return 0
            webview.create_window(title, html='<p>工作台已在运行，请切换到已有窗口。</p>', width=430, height=170)
            webview.start(gui=gui)
            return 0
        with TaskServer(0, root) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
            webview.settings['ALLOW_DOWNLOADS'] = True
            route = '/workspace'
            if daily and app == 'tasks' and (test or read_workspace(root).get('role') in ('product', 'ui', 'dev', 'qa')):
                route = '/daily/tasks?from=workspace&generate=1'
            window = webview.create_window('AI Work · 工时填报' if daily else title, server.address + route,
                                           width=1320, height=860, min_size=(980, 670),
                                           background_color='#f8f8f8', text_select=True)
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
            updater = LocalUpdater(app, root)

            def update_idle():
                if workspace_chat.busy_for_update() or any(
                        job.get('state') == 'running' for job in server.workspace.runs.state(summary=True)):
                    return False
                # The daily window is a separate instance which can also use this
                # bundle. Never replace a binary used by another live instance.
                exe = str(Path(sys.executable))
                rows = subprocess.run(['/bin/ps', '-axo', 'pid=,comm='], capture_output=True,
                                      text=True, timeout=5, check=True).stdout.splitlines()
                for row in rows:
                    fields = row.strip().split(None, 1)
                    if len(fields) == 2 and fields[1] == exe and int(fields[0]) != os.getpid():
                        return False
                return True

            def install_update(build_id):
                if not updater.bundle or daily or test:
                    raise ValueError('请从正常的 macOS 工作台窗口更新。')
                return updater.prepare_and_start(build_id, update_idle)

            def close_after_response():
                # Let the browser receive the install acknowledgment first.
                threading.Timer(.8, window.destroy).start()

            if not daily and not test:
                server.update_summary = updater.summary
                server.update_preference = updater.set_automatic
                server.update_progress = lambda: updater.progress
            server.update_state = updater.state
            server.update_install = install_update
            server.update_shutdown = close_after_response
            passed = threading.Event()

            def wait_until(expression, attempts=100):
                # evaluate_js adds an eval wrapper blocked by our CSP.
                for _ in range(attempts):
                    if window.run_js(expression) in (True, 'true'):
                        return True
                    time.sleep(.1)
                return False

            def report_ready():
                if update_ticket and TICKET_RE.fullmatch(update_ticket) and not daily:
                    if wait_until("!!document.querySelector('[data-role], .nav, #setup-form')", attempts=250):
                        folder = root / '.updates'
                        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                        (folder / ('ready-' + update_ticket)).touch(exist_ok=True)
                marker = os.environ.pop('AI_WORK_DAILY_READY', '')
                if not marker or not daily:
                    return
                # The daily page removes generate only after loading the selected workday.
                if wait_until("!!document.querySelector('[data-role], .nav') && !new URL(location.href).searchParams.has('generate')"):
                    Path(marker).touch(exist_ok=False)

            def smoke():
                # Each step says what it waited for, so a failed self-test leaves a line in the
                # terminal instead of a silent exit code. ``destroy`` runs no matter where it stops.
                failed = []
                try:
                    if daily:
                        if wait_until("document.querySelector('#draft-feedback')?.innerText.includes('本周还没有任务')"):
                            passed.set()
                        else:
                            failed.append('工时页没有出现空周提示')
                        return
                    # 1. The role picker offers exactly this product's roles.
                    if not wait_until("document.querySelectorAll('[data-role]').length >= 1"):
                        failed.append('角色选择页没有出现')
                        return
                    # 1b. The vendored component library must load from inside the bundle
                    #     (web/vendor); a missing folder would silently downgrade the UI.
                    if not wait_until("typeof window.AIW === 'object' && typeof window.flatpickr === 'function'"):
                        failed.append('组件库没有加载（web/vendor 可能没有打进应用包）')
                        return
                    if getattr(sys, 'frozen', False) and not wait_until("typeof window.AIWFrontend?.fetchWorkIndex === 'function'"):
                        failed.append('Vue 前端模块没有从应用包加载')
                        return
                    # The standalone「禅道工作」menu must not come back; its grouping lives in the project tree now.
                    if window.run_js("!!document.querySelector('[data-action=nav][data-id=workindex]')"):
                        failed.append('侧栏不应再出现「禅道工作」独立入口')
                        return
                    # Shoelace registers on demand: dropping a <sl-dropdown> into the page makes
                    # the autoloader import its module, which only works if vendor/ is complete.
                    window.run_js("const probe = document.createElement('sl-dropdown'); probe.id = 'selftest-probe'; document.body.appendChild(probe)")
                    if not wait_until("typeof customElements.get('sl-dropdown') === 'function'"):
                        failed.append('Shoelace 组件没有从应用包里加载')
                        return
                    window.run_js("document.getElementById('selftest-probe')?.remove()")
                    wanted = 4 if app == 'tasks' else 1
                    if window.run_js(f"document.querySelectorAll('[data-role]').length") != wanted:
                        failed.append(f'角色数量应为 {wanted}')
                        return
                    # 2. Choosing the role opens the first-run setup page (ZenTao + GitLab cards).
                    window.run_js("document.querySelector('[data-role]').click()")
                    window.run_js("document.querySelector('[data-action=choose-role]').click()")
                    if not wait_until("!!document.querySelector('#setup-form [name=zentao_url]') && !!document.querySelector('#setup-form [name=gitlab_url]')"):
                        failed.append('选角后没有进入禅道 / GitLab 配置页')
                        return
                    # 3. Other pages stay locked while the setup is incomplete.
                    if window.run_js("!!document.querySelector('[data-action=nav][data-id=tasks]')"):
                        failed.append('首次配置未完成时不应出现任务导航')
                        return
                    # 4. A wrong GitLab address marks only that field; the ZenTao input keeps its value.
                    window.run_js("""document.querySelector('#setup-form [name=zentao_url]').value = 'http://zentao.example.test';
                                    document.querySelector('#setup-form [name=zentao_account]').value = 'tester';
                                    document.querySelector('#setup-form [name=gitlab_url]').value = 'not-a-url';
                                    document.querySelector('#setup-form [data-action=setup-save]').click()""")
                    if not wait_until("document.querySelector('#setup-form [name=gitlab_url]')?.classList.contains('invalid')"):
                        failed.append('错误的 GitLab 地址没有被标红')
                        return
                    if window.run_js("document.querySelector('#setup-form [name=zentao_url]').value") != 'http://zentao.example.test':
                        failed.append('报错后禅道地址被重置了')
                        return
                    passed.set()
                finally:
                    for line in failed:
                        print('自测失败：' + line, flush=True)
                    window.destroy()

            # A self-test must always terminate: if the window loop does not come back after
            # ``destroy`` (seen on some macOS builds), the watchdog ends the process with the result.
            watchdog = threading.Timer(90, lambda: os._exit(int(test and not passed.is_set()))) if test else None
            if watchdog:
                watchdog.daemon = True
                watchdog.start()
            try:
                webview.start(smoke if test else report_ready, private_mode=True, gui=gui)
            finally:
                if watchdog:
                    watchdog.cancel()
                server.shutdown()
                thread.join(timeout=2)
            return int(test and not passed.is_set())


def test_windows_package(root):
    """Run the packaged server and load the Windows backend without opening a desktop."""
    import json
    from urllib.request import build_opener, ProxyHandler
    from ai_work_tasks.core.workspace_connections import vault

    app = app_name()
    if not prepare_windows(app, test=True):
        raise RuntimeError('WebView2 unavailable')
    from webview.platforms import winforms  # noqa: F401
    vault()  # Instantiate the backend without reading any credentials.
    snapshot = LocalUpdater(app, root).summary()
    if not snapshot.get('enabled') or snapshot['current'].get('product') != app:
        raise RuntimeError('Invalid Windows build metadata')
    with TaskServer(0, root) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = build_opener(ProxyHandler({}))

        def read(route):
            with opener.open(server.address + route, timeout=10) as response:
                return response.read()

        try:
            if json.loads(read('/api/workspace?summary=1'))['app'] != app:
                raise RuntimeError('Wrong product')
            if b'/aiw-frontend.js' not in read('/workspace') or b'AIWFrontend' not in read('/aiw-frontend.js'):
                raise RuntimeError('Missing frontend')
            for path in ('/vendor/shoelace/shoelace-autoloader.js', '/vendor/flatpickr/flatpickr.min.js'):
                if not read(path):
                    raise RuntimeError('Missing ' + path)
        finally:
            server.shutdown()
            thread.join(timeout=2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--headless', action='store_true', help='仅 Windows 打包自测，不打开原生窗口')
    parser.add_argument('--update-ticket', default='', help=argparse.SUPPRESS)
    parser.add_argument('--app', choices=('tasks', 'manage'), default=None,
                        help='启动哪个产品：tasks（员工工作台）或 manage（管理员）。不填则按包内 app.env')
    parser.add_argument('--reset-role', action='store_true',
                        help='清除已选择的角色，下次启动重新选择（仅限还没有任务或项目的数据目录）')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--daily', action='store_true', help='打开工时填报并请求生成今日草稿')
    mode.add_argument('--confirm-daily', action='store_true', help='macOS 确认后进入工时填报')
    args, _ = parser.parse_known_args()
    # A Windows installer owns one product, its data directory and its update channel.
    if args.app and not (sys.platform == 'win32' and getattr(sys, 'frozen', False)):
        os.environ['AI_WORK_APP'] = args.app
    if args.self_test:
        try:
            with tempfile.TemporaryDirectory(prefix='ai-work-test-') as tmp:
                if args.headless and sys.platform == 'win32' and getattr(sys, 'frozen', False):
                    test_windows_package(Path(tmp))
                    code = 0
                else:
                    code = run(Path(tmp).resolve(), test=True, daily=args.daily)
        except Exception:
            # A windowed PyInstaller exception dialog would block an unattended runner.
            import traceback
            if sys.stderr:
                traceback.print_exc()
            os._exit(1)
        # A windowed build can inherit a cp1252 null stream from pywebview.
        # Its parent uses the exit code, so only console users need this message.
        if sys.stdout and not (sys.platform == 'win32' and getattr(sys, 'frozen', False)):
            print('自测通过。' if code == 0 else '自测未通过。', flush=True)
        # Skip interpreter shutdown: the GUI toolkit's helper threads need not be joined for a test.
        os._exit(code)
    root = args.data_dir.expanduser().resolve() if args.data_dir else data_dir()
    if args.reset_role:
        reset_role(root)
        print('已清除角色，下次启动时会重新选择。')
        sys.exit(0)
    if args.confirm_daily:
        sys.exit(confirm_daily(root))
    sys.exit(run(root, daily=args.daily, update_ticket=args.update_ticket))
