"""Publisher-only operations. No GitHub credentials are needed inside the app."""
import base64
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from desktop.local_update import (GITHUB_REPO, PRODUCTS, atomic_json, check_info, feed_dir,
                                  read_json, sha256, signed_bytes, verify_manifest)
from desktop.downloads import download_section
from desktop.release_merge import git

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


def gh(*args):
    return subprocess.check_output(['gh', 'release', *args, '--repo', GITHUB_REPO], text=True).strip()


def latest_release():
    releases = json.loads(gh('list', '--exclude-drafts', '--exclude-pre-releases', '--limit', '1',
                             '--json', 'tagName'))
    return json.loads(gh('view', '--json', 'tagName,assets')) if releases else None


def preflight(plan):
    if not shutil.which('gh'):
        raise SystemExit('发布机需要 GitHub CLI，请安装 gh 并执行 gh auth login。')
    # A local merge commit is deliberately unpublished until the build passes.
    subprocess.run(['gh', 'api', f'repos/{GITHUB_REPO}/commits/{plan.source}', '--silent'], check=True)
    sign_manifest({'revision': plan.revision})
    return latest_release()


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


def build_release(plan, output, app, version, publish_only):
    """Use the merged code for tests and packaging. The child never publishes."""
    command = [sys.executable, 'desktop/build.py', '--app', app, '--version', version,
               '--output', str(output), '--smoke']
    if publish_only:
        command.append('--publish-only')
    try:
        subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests'],
                       cwd=plan.root, check=True)
        subprocess.run(command, cwd=plan.root, check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit('测试或打包失败，未推送 master，也未创建发布版本。') from exc


def publish_github(output, products, version, notes, plan, previous):
    revision = plan.revision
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
        intro = download_section(tag, None, arch, [p.title() for p in products],
                                 unsigned=not os.environ.get('AI_WORK_DEVELOPER_ID'))
        body = f'{intro}\n\n## 本版更新\n\n{notes}'
        if (latest_release() or {}).get('tagName') != (previous or {}).get('tagName'):
            raise SystemExit('构建期间已有其他正式版发布，请重新核对版本。')
        if git(plan.original, 'ls-remote', '--refs', 'origin', f'refs/tags/{tag}'):
            raise SystemExit(f'远端已有 {tag} 标签，请先核对已有发布和草稿。')
        plan.push()
        try:
            return gh('create', tag, '--target', revision, '--latest', '--title', title, '--notes', body,
                      *map(str, assets))
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SystemExit(f'master 已同步至 {revision[:12]}，但未确认 {tag} 上传成功。'
                             '请先核对 GitHub 上的同名标签、草稿和附件，勿重复发布。') from exc
