"""Build on each target operating system, keeping all intermediates out of Git.

Two products come out of this repository: ``AI Work Tasks`` (the personal workbench) and
``AI Work Manage`` (the admin console). Both are the same Python entry point; the product is
selected with ``--app`` at launch time and pinned inside the bundle through an environment file
read by ``launch.py``. Each gets its own name, bundle identifier and data directory.
"""
from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

PRODUCTS = {
    'tasks': dict(app='AI Work Tasks', slug='AI-Work-Tasks', bundle='com.aiwork.tasks',
                  env='AI_WORK_APP=tasks', role='product'),
    'manage': dict(app='AI Work Manage', slug='AI-Work-Manage', bundle='com.aiwork.manage',
                   env='AI_WORK_APP=manage', role='admin'),
}
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def build(output, product='tasks'):
    spec = PRODUCTS[product]
    name = spec['app']
    mac = sys.platform == 'darwin'
    if not mac and sys.platform != 'win32':
        raise SystemExit('在 macOS 或 Windows 上本地构建。')
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ai-work-pack-') as folder:
        temp = Path(folder)
        # The launcher reads this file to learn which product the bundle is. PyInstaller ships it
        # next to the script as a data file so the frozen app reads it from ``sys._MEIPASS``.
        (temp / 'app.env').write_text(spec['env'] + '\n', encoding='utf-8')
        args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
                '--name', name, '--paths', str(ROOT), '--distpath', str(output),
                '--workpath', str(temp / 'build'), '--specpath', str(temp),
                '--add-data', str(temp / 'app.env') + os.pathsep + '.',
                '--exclude-module', 'tkinter', '--exclude-module', 'pytest']
        icon = HERE / ('app.icns' if mac else 'app.ico')
        if icon.exists():
            args.extend(['--icon', str(icon)])
        web = ROOT / 'ai_work_tasks' / 'web'
        for ext in ['*.html', '*.css', '*.js', '*.webmanifest']:
            for asset in sorted(web.glob(ext)):
                args += ['--add-data', str(asset) + os.pathsep + os.path.join('ai_work_tasks', 'web')]
        # PWA icons live in a subfolder; PyInstaller keeps the relative path only if we pass it.
        for icon_asset in sorted((web / 'icons').glob('*.png')):
            args += ['--add-data', str(icon_asset) + os.pathsep + os.path.join('ai_work_tasks', 'web', 'icons')]
        # Third-party libraries (Shoelace / flatpickr) are vendored under web/vendor and import each
        # other by relative path, so the folder structure must survive inside the bundle.
        vendor = web / 'vendor'
        if vendor.is_dir():
            for lib_asset in sorted(p for p in vendor.rglob('*') if p.is_file()):
                relative = lib_asset.relative_to(web).parent
                args += ['--add-data', str(lib_asset) + os.pathsep + os.path.join('ai_work_tasks', 'web', *relative.parts)]
        if mac:
            args += ['--osx-bundle-identifier', spec['bundle'], '--hidden-import', 'webview.platforms.cocoa']
        else:
            args += ['--hidden-import', 'webview.platforms.edgechromium', '--hidden-import', 'webview.platforms.winforms']
        subprocess.run([*args, str(HERE / 'launch.py')], cwd=temp, check=True)
        if mac:
            app = output / (name + '.app')
            # Ad-hoc signatures default to a designated requirement pinned to the binary's cdhash,
            # which changes on every rebuild — macOS Keychain then treats the rebuilt app as a
            # stranger and asks for the keychain password again. Pin the requirement to the bundle
            # identifier instead so an app rebuilt in place keeps its Keychain authorisation.
            subprocess.run(['codesign', '--force', '--sign', '-', '--identifier', spec['bundle'],
                            '--requirements', f'=designated => identifier "{spec["bundle"]}"',
                            str(app)], check=True)
            subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True)
            pack = temp / 'volume'
            pack.mkdir()
            subprocess.run(['ditto', str(app), str(pack / app.name)], check=True)
            (pack / 'Applications').symlink_to('/Applications')
            subprocess.run(['hdiutil', 'create', '-ov', '-volname', name, '-srcfolder', str(pack), '-format',
                            'UDZO', str(output / (spec['slug'] + '-macOS.dmg'))], check=True)
        else:
            shutil.make_archive(str(output / (spec['slug'] + '-Windows')), 'zip', output, name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=HERE / 'dist')
    parser.add_argument('--app', choices=('tasks', 'manage', 'both'), default='both',
                        help='打包哪个产品，默认两个都打')
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    for product in ('tasks', 'manage') if args.app == 'both' else (args.app,):
        print(f'打包 {PRODUCTS[product]["app"]}…', flush=True)
        build(output, product)
