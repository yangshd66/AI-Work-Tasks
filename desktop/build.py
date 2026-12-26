"""Build on each target operating system, keeping all intermediates out of Git."""
from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

APP = 'AI Work Tasks'
TRIAL = 'AI Work 2.0 Trial'
TRIAL_ID = 'com.aiwork.trial'
# Empty marker: only tells the frozen trial shell to use its own data directory. No secrets inside.
TRIAL_MARKER = ('#!/usr/bin/env python3\n# AI Work 2.0 Trial build marker. No personal data.\n'
                'import sys\nsys._ai_work_trial = True\n')
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def data_files():
    """Workbench static assets, PWA icons, plus keyring's macOS and Windows runtime modules."""
    args = []
    for ext in ['*.html', '*.css', '*.js', '*.webmanifest']:
        for asset in sorted((ROOT / 'ai_work_tasks').glob(ext)):
            args += ['--add-data', str(asset) + os.pathsep + 'ai_work_tasks']
    # PWA icons live in a subfolder; PyInstaller keeps the relative path only if we pass it.
    for icon_asset in sorted((ROOT / 'ai_work_tasks' / 'icons').glob('*.png')):
        args += ['--add-data', str(icon_asset) + os.pathsep + os.path.join('ai_work_tasks', 'icons')]
    for module in ('keyring.backends.macOS', 'keyring.backends.Windows'):
        args += ['--hidden-import', module]
    return args


def strip_build_records(root):
    """Drop installer RECORD files. They can list the build machine's bytecode cache paths."""
    root = Path(root)
    if not root.exists():
        return
    seen = set()
    for record in root.rglob('*.dist-info/RECORD'):
        resolved = record.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        resolved.unlink()


def build(output, trial=False):
    mac = sys.platform == 'darwin'
    if not mac and sys.platform != 'win32':
        raise SystemExit('在 macOS 或 Windows 上本地构建。')
    output.mkdir(parents=True, exist_ok=True)
    name = TRIAL if trial else APP
    bundle = TRIAL_ID if trial else 'com.aiwork.tasks'
    # Keep the long-standing normal file names; the trial adds its own.
    dmg = 'AI-Work-2.0-Trial-macOS.dmg' if trial else 'AI-Work-Tasks-macOS.dmg'
    zip_name = 'AI-Work-2.0-Trial-Windows' if trial else 'AI-Work-Tasks-Windows'
    with tempfile.TemporaryDirectory(prefix='ai-work-pack-') as folder:
        temp = Path(folder)
        runtime = temp / 'runtime.py'
        runtime.write_text(TRIAL_MARKER, encoding='utf-8')
        args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
                '--name', name, '--paths', str(ROOT), '--distpath', str(output),
                '--workpath', str(temp / 'build'), '--specpath', str(temp),
                '--exclude-module', 'tkinter', '--exclude-module', 'pytest']
        if trial:
            # The runtime hook runs before the entry script, so a double-click is a trial launch.
            args += ['--runtime-hook', str(runtime)]
        icon = HERE / ('app.icns' if mac else 'app.ico')
        if icon.exists():
            args.extend(['--icon', str(icon)])
        args += data_files()
        if mac:
            args += ['--osx-bundle-identifier', bundle, '--hidden-import', 'webview.platforms.cocoa']
        else:
            args += ['--hidden-import', 'webview.platforms.edgechromium', '--hidden-import', 'webview.platforms.winforms']
        subprocess.run([*args, str(HERE / 'launch.py')], cwd=temp, check=True)
        # Keep METADATA, licenses and runtime package data; RECORD is unused after install.
        strip_build_records(output / name)
        if mac:
            app = output / (name + '.app')
            strip_build_records(app)
            # Bundle contents changed after PyInstaller's signature, so seal again before the DMG.
            subprocess.run(['codesign', '--force', '--deep', '--sign', '-', str(app)], check=True)
            subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True)
            pack = temp / 'volume'
            pack.mkdir()
            subprocess.run(['ditto', str(app), str(pack / app.name)], check=True)
            (pack / 'Applications').symlink_to('/Applications')
            subprocess.run(['hdiutil', 'create', '-ov', '-volname', name, '-srcfolder', str(pack), '-format',
                            'UDZO', str(output / dmg)], check=True)
        else:
            shutil.make_archive(str(output / zip_name), 'zip', output, name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=HERE / 'dist')
    parser.add_argument('--trial', action='store_true', help='生成独立试用版，使用独立名称、bundle id 和数据目录')
    args = parser.parse_args()
    build(args.output.expanduser().resolve(), trial=args.trial)
