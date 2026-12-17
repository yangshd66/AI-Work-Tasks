"""Native shell for macOS and Windows. Client data never lives in the bundle."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
import threading

import webview

from ai_work_tasks.__main__ import TaskServer


def data_dir():
    if os.environ.get('AI_WORK_TASKS_DATA_DIR'):
        return Path(os.environ['AI_WORK_TASKS_DATA_DIR']).expanduser().resolve()
    if sys.platform == 'darwin':
        base = Path.home() / 'Library/Application Support'
    else:
        base = Path(os.environ['LOCALAPPDATA'])
    return (base / 'AI Work Tasks').resolve()


@contextmanager
def instance(root):
    folder = root / '.locks'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'desktop.lock').open('a+b') as stream:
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


def run(root, test=False):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform == 'darwin':
        os.environ['PATH'] = os.environ.get('PATH', '') + ':/usr/local/bin:/opt/homebrew/bin:' + str(Path.home() / '.local/bin')
    with instance(root) as first:
        if not first:
            webview.create_window('AI Work Tasks', html='<p>工作台已在运行，请切换到已有窗口。</p>', width=430, height=170)
            webview.start()
            return 0
        with TaskServer(0, root) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
            webview.settings['ALLOW_DOWNLOADS'] = True
            window = webview.create_window('AI Work Tasks', server.address + '/workspace',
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

            def smoke():
                import time

                def wait_until(expression):
                    # Execute directly. evaluate_js adds an eval wrapper blocked by our CSP.
                    for _ in range(60):
                        if window.run_js(expression) in (True, 'true'):
                            return True
                        time.sleep(.15)
                    return False

                try:
                    if not wait_until("document.querySelectorAll('[data-role]').length >= 4"):
                        return
                    window.run_js("document.querySelector('[data-role=dev]').click()")
                    window.run_js("document.querySelector('[data-action=choose-role]').click()")
                    if not wait_until("document.body.innerText.includes('我的任务')"):
                        return
                    window.run_js("document.querySelector('[data-action=nav][data-id=tasks]').click()")
                    if not wait_until("!!document.querySelector('[data-action=new]')"):
                        return
                    window.run_js("document.querySelector('[data-action=new]').click()")
                    if not wait_until("!!document.querySelector('input[value=vue]')"):
                        return
                    window.run_js("""document.querySelector('[name=name]').value = '工作台自测';
                                    document.querySelector('[name=tool]').value = 'copy';
                                    document.querySelector('input[value=vue]').click();
                                    document.querySelector('[data-action=save]').click()""")
                    if not wait_until("!!document.querySelector('.row.selected')"):
                        return
                    window.run_js("document.querySelector('[data-action=preview]').click()")
                    if wait_until("document.querySelector('#prompt')?.value.includes('Vue 页面开发')"):
                        passed.set()
                finally:
                    window.destroy()

            try:
                webview.start(smoke if test else None, private_mode=True)
            finally:
                server.shutdown()
                thread.join(timeout=2)
            return int(test and not passed.is_set())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--self-test', action='store_true')
    args, _ = parser.parse_known_args()
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix='ai-work-test-') as tmp:
            sys.exit(run(Path(tmp).resolve(), True))
    sys.exit(run(args.data_dir.expanduser().resolve() if args.data_dir else data_dir()))
