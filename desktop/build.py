"""Build on each target operating system, keeping all intermediates out of Git."""
from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

APP = 'AI Work Tasks'
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def build(output):
    mac = sys.platform == 'darwin'
    if not mac and sys.platform != 'win32':
        raise SystemExit('在 macOS 或 Windows 上本地构建。')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ai-work-pack-') as folder:
        temp = Path(folder)
        args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
                '--name', APP, '--paths', str(ROOT), '--distpath', str(output),
                '--workpath', str(temp / 'build'), '--specpath', str(temp),
                '--exclude-module', 'tkinter', '--exclude-module', 'pytest']
        icon = HERE / ('app.icns' if mac else 'app.ico')
        if icon.exists():
            args.extend(['--icon', str(icon)])
        for ext in ['*.html', '*.css', '*.js', '*.webmanifest']:
            for asset in sorted((ROOT / 'ai_work_tasks').glob(ext)):
                args += ['--add-data', str(asset) + os.pathsep + 'ai_work_tasks']
        # PWA icons live in a subfolder; PyInstaller keeps the relative path only if we pass it.
        for icon_asset in sorted((ROOT / 'ai_work_tasks' / 'icons').glob('*.png')):
            args += ['--add-data', str(icon_asset) + os.pathsep + os.path.join('ai_work_tasks', 'icons')]
        if mac:
            args += ['--osx-bundle-identifier', 'com.aiwork.tasks', '--hidden-import', 'webview.platforms.cocoa']
        else:
            args += ['--hidden-import', 'webview.platforms.edgechromium', '--hidden-import', 'webview.platforms.winforms']
        subprocess.run([*args, str(HERE / 'launch.py')], cwd=temp, check=True)
        if mac:
            app = output / (APP + '.app')
            subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True)
            pack = temp / 'volume'
            pack.mkdir()
            subprocess.run(['ditto', str(app), str(pack / app.name)], check=True)
            (pack / 'Applications').symlink_to('/Applications')
            subprocess.run(['hdiutil', 'create', '-ov', '-volname', APP, '-srcfolder', str(pack), '-format',
                            'UDZO', str(output / 'AI-Work-Tasks-macOS.dmg')], check=True)
        else:
            shutil.make_archive(str(output / 'AI-Work-Tasks-Windows'), 'zip', output, APP)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=HERE / 'dist')
    build(parser.parse_args().output.expanduser().resolve())
