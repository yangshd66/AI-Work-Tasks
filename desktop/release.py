"""Publisher-only operations. No GitHub credentials are needed inside the app."""
import base64
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from desktop.local_update import (GITHUB_REPO, PRODUCTS, atomic_json, check_info, feed_dir,
                                  read_json, sha256, signed_bytes, verify_manifest)

KEY = Path.home() / '.config/ai-work/release-signing.pem'
VERSION = re.compile(r'(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})')


def version_tuple(version):
    if not VERSION.fullmatch(version):
        raise SystemExit('请输入三段式版本号，例如 1.2.1。')
    return tuple(map(int, version.split('.')))


def sign_manifest(manifest):
    if not KEY.is_file() or KEY.stat().st_mode & 0o077:
        raise SystemExit(f'需要本机发布私钥 {KEY}，权限应为 600。')
    signature = subprocess.run(['/usr/bin/openssl', 'dgst', '-sha256', '-sign', str(KEY)],
                               input=signed_bytes(manifest), stdout=subprocess.PIPE, check=True).stdout
    document = dict(manifest, signature=base64.b64encode(signature).decode('ascii'))
    verify_manifest(document)
    return document


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def gh(*args):
    return subprocess.check_output(['gh', 'release', *args, '--repo', GITHUB_REPO], text=True).strip()


def preflight():
    if not shutil.which('gh'):
        raise SystemExit('发布机需要 GitHub CLI，请安装 gh 并执行 gh auth login。')
    if git('status', '--porcelain', '--untracked-files=normal'):
        raise SystemExit('工作区存在未提交文件。请先检查、提交并推送本次发布的代码。')
    revision = git('rev-parse', 'HEAD')
    subprocess.run(['gh', 'api', f'repos/{GITHUB_REPO}/commits/{revision}', '--silent'], check=True)
    sign_manifest({'revision': revision})
    releases = json.loads(gh('list', '--exclude-drafts', '--exclude-pre-releases', '--limit', '1',
                             '--json', 'tagName'))
    previous = json.loads(gh('view', '--json', 'tagName,assets')) if releases else None
    return revision, previous


def choose_version(previous, version, interactive):
    # No release yet: anything above 0.0.0 is accepted (the first public version was 0.1.0). From then
    # on every version must be strictly higher than the previous release.
    current = version_tuple(previous['tagName'].removeprefix('v') if previous else '0.0.0')
    major, minor, patch = current
    default = f'{major}.{minor}.{patch+1}'
    if interactive:
        version = input(f'发布版本（直接回车使用 {default}）　').strip() or default
    version = version or default
    if version_tuple(version) <= current:
        raise SystemExit('版本号必须高于上次发布版本。')
    return version


def publish_github(output, products, version, notes, revision, previous):
    if git('rev-parse', 'HEAD') != revision or git('status', '--porcelain'):
        raise SystemExit('构建期间代码发生变化，已取消发布。')
    tag = 'v' + version
    assets = []
    with tempfile.TemporaryDirectory() as folder:
        for product, (name, slug, _) in PRODUCTS.items():
            filename = f'{slug}-latest.json'
            if product not in products:
                # The latest release is the entry point for BOTH products. Carry the
                # unchanged signed pointer forward, retaining its original ZIP URL.
                if previous and any(a['name'] == filename for a in previous['assets']):
                    gh('download', previous['tagName'], '--pattern', filename, '--dir', folder)
                    pointer = Path(folder) / filename
                    check_info(verify_manifest(read_json(pointer)), product)
                    assets.append(pointer)
                continue
            feed = feed_dir(output, product)
            data = read_json(feed / 'latest.json')
            check_info(data, product)
            archive = feed / f'{slug}-{data["build_id"]}.zip'
            dmg = output / f'{slug}-macOS.dmg'
            if (data['dirty'] or data['version'] != version or not revision.startswith(data['revision'])
                    or data['archive'] != archive.name or sha256(archive) != data['sha256'] or not dmg.is_file()):
                raise SystemExit(f'{name} 更新包与发布信息不匹配。')
            pointer = feed / filename
            atomic_json(pointer, sign_manifest(dict(data, tag=tag, notes=notes)))
            assets.extend([dmg, archive, pointer])
        title = 'AI Work ' + tag
        arch = 'Apple 芯片' if platform.machine() == 'arm64' else 'Intel'
        intro = (f'macOS（{arch}）首次安装请下载下方 DMG，拖入应用程序文件夹。'
                 '员工端选 AI Work Tasks，管理端选 AI Work Manage。安装后可在「设置 → 关于」中检查更新，无需登录 GitHub。')
        if not os.environ.get('AI_WORK_DEVELOPER_ID'):
            intro += ' 本版尚未使用 Apple Developer ID 签名和公证，macOS 可能拦截首次打开。'
        body = f'{intro}\n\n{notes}'
        return gh('create', tag, '--target', revision, '--latest', '--title', title, '--notes', body,
                  *map(str, assets))
