"""Build on each target operating system, keeping all intermediates out of Git.

Two products come out of this repository: ``AI Work Tasks`` (the personal workbench) and
``AI Work Manage`` (the admin console). Both are the same Python entry point; the product is
selected with ``--app`` at launch time and pinned inside the bundle through an environment file
read by ``launch.py``. Each gets its own name, bundle identifier and data directory.
"""
from pathlib import Path
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import re
import plistlib
# Support both `python desktop/build.py` and `python -m desktop.build`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desktop.local_update import create_build_info, atomic_json, checked_bundle, publish_bundle, publish_github

PRODUCTS = {
    'tasks': dict(app='AI Work Tasks', slug='AI-Work-Tasks', bundle='com.aiwork.tasks',
                  env='AI_WORK_APP=tasks', role='product'),
    'manage': dict(app='AI Work Manage', slug='AI-Work-Manage', bundle='com.aiwork.manage',
                   env='AI_WORK_APP=manage', role='admin'),
}
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def frontend_environment():
    """Select a compatible installed Node for this build only; never change the user's global Node."""
    def compatible(path):
        if not path:
            return False
        result = subprocess.run([str(path), '--version'], capture_output=True, text=True)
        match = re.match(r'^v(\d+)\.(\d+)\.', result.stdout.strip())
        if not match:
            return False
        major, minor = map(int, match.groups())
        return (major == 20 and minor >= 19) or (major == 22 and minor >= 12) or major > 22

    current = shutil.which('node')
    if compatible(current):
        return dict(os.environ)
    # Common on macOS developers who use nvm but launch the app from a GUI.
    nvm_home = Path(os.environ.get('NVM_DIR') or (Path.home() / '.nvm'))
    candidates = (nvm_home / 'versions/node').glob('*/bin/node')
    for node in sorted(candidates, key=lambda p: p.parent.parent.name, reverse=True):
        if compatible(node) and (node.parent / 'npm').exists():
            return dict(os.environ, PATH=str(node.parent) + os.pathsep + os.environ.get('PATH', ''))
    raise SystemExit('前端构建需要 Node.js 20.19+ 或 22.12+（请在本机安装兼容版本）。')


def build_frontend():
    front = ROOT / 'frontend'
    lock = front / 'package-lock.json'
    if not lock.is_file():
        raise SystemExit('缺少前端锁文件，不能生成可复现应用包。')
    env = frontend_environment()
    npm = shutil.which('npm', path=env.get('PATH'))
    if not npm:
        raise SystemExit('缺少 npm，不能构建前端。')
    stamp = front / 'node_modules/.aiwork-lock'
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    if not stamp.is_file() or stamp.read_text(encoding='utf-8') != digest:
        subprocess.run([npm, 'ci', '--no-audit', '--no-fund'], cwd=front, env=env, check=True)
        stamp.write_text(digest, encoding='utf-8')
    for task in ('typecheck', 'test', 'build'):
        subprocess.run([npm, 'run', task], cwd=front, env=env, check=True)
    if not (ROOT / 'ai_work_tasks/web/aiw-frontend.js').is_file():
        raise SystemExit('没有生成 Vue 前端资源。')


def build(output, product='tasks', publish_only=False):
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
        # On macOS always build into a private staging directory. Existing app
        # bundles are never overwritten by the builder while they may be running.
        destination = temp / 'bundles' if mac else output
        args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
                '--name', name, '--paths', str(ROOT), '--distpath', str(destination),
                '--workpath', str(temp / 'build'), '--specpath', str(temp),
                '--add-data', str(temp / 'app.env') + os.pathsep + '.',
                '--exclude-module', 'tkinter', '--exclude-module', 'pytest']
        icon = HERE / ('app.icns' if mac else 'app.ico')
        if icon.exists():
            args.extend(['--icon', str(icon)])
        web = ROOT / 'ai_work_tasks' / 'web'
        for ext in ['*.html', '*.css', '*.js', '*.webmanifest', 'aiw-frontend-licenses.txt']:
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
            app = destination / (name + '.app')
            def git_value(*args):
                result = subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True)
                return result.stdout.strip() if result.returncode == 0 else ''
            revision = git_value('rev-parse', '--short=12', 'HEAD') or 'local'
            # Untracked presentation files are not bundled and do not mark a tracked build dirty.
            dirty = bool(git_value('status', '--porcelain', '--untracked-files=no'))
            branch = git_value('branch', '--show-current')
            match = re.match(r'^(\d+\.\d+)(?:/|$)', branch)
            version = (match.group(1) + '.0') if match else '1.2.0'
            info = create_build_info(product, revision, dirty, version)
            atomic_json(app / 'Contents/Resources/ai-work-build.json', info)
            plist_path = app / 'Contents/Info.plist'
            with plist_path.open('rb') as stream:
                plist = plistlib.load(stream)
            plist['CFBundleShortVersionString'] = version
            with plist_path.open('wb') as stream:
                plistlib.dump(plist, stream)
            # Ad-hoc signatures default to a designated requirement pinned to the binary's cdhash,
            # which changes on every rebuild — macOS Keychain then treats the rebuilt app as a
            # stranger and asks for the keychain password again. Pin the requirement to the bundle
            # identifier instead so an app rebuilt in place keeps its Keychain authorisation.
            subprocess.run(['codesign', '--force', '--sign', '-', '--identifier', spec['bundle'],
                            '--requirements', f'=designated => identifier "{spec["bundle"]}"',
                            str(app)], check=True)
            checked_bundle(app, product, info)
            # The local feed is versioned, not a directory full of indexable .app copies.
            publish_bundle(output, app, info)
            canonical = output / (name + '.app')
            if not publish_only and not canonical.exists():
                subprocess.run(['ditto', str(app), str(canonical)], check=True)
                print(f'首次安装入口：{canonical}', flush=True)
            else:
                print('现有应用保持不变；请在应用内「设置 → 关于 → 软件更新」安装新构建。', flush=True)
            pack = temp / 'volume'
            pack.mkdir()
            subprocess.run(['ditto', str(app), str(pack / app.name)], check=True)
            (pack / 'Applications').symlink_to('/Applications')
            image = temp / (spec['slug'] + '-macOS.dmg')
            subprocess.run(['hdiutil', 'create', '-ov', '-volname', name, '-srcfolder', str(pack), '-format',
                            'UDZO', str(image)], check=True)
            final_image = output / image.name
            temporary_image = output / ('.' + image.name + '.building')
            shutil.copy2(image, temporary_image)
            os.replace(temporary_image, final_image)
        else:
            shutil.make_archive(str(output / (spec['slug'] + '-Windows')), 'zip', output, name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=HERE / 'dist')
    parser.add_argument('--app', choices=('tasks', 'manage', 'both'), default='both',
                        help='打包哪个产品，默认两个都打')
    parser.add_argument('--publish-only', action='store_true', help='macOS 仅生成更新包和 DMG，不建立额外 .app')
    parser.add_argument('--publish-github', action='store_true',
                        help='macOS 打包后把更新包和清单发布到 GitHub Release（需要已登录 gh）')
    parser.add_argument('--notes', default='', help='GitHub Release 的说明文字')
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    build_frontend()
    for product in ('tasks', 'manage') if args.app == 'both' else (args.app,):
        print(f'打包 {PRODUCTS[product]["app"]}…', flush=True)
        build(output, product, publish_only=args.publish_only)
        if args.publish_github and sys.platform == 'darwin':
            release = publish_github(output, product, args.notes)
            print(f'已发布 GitHub Release：{release["url"]}', flush=True)
