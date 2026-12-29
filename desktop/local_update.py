"""macOS build feed and verified one-click application replacement.

Two release channels feed the same verifier:

* the same-machine builder publishes a ZIP + manifest beside the canonical app;
* ``--publish-github`` uploads that ZIP + manifest to a GitHub Release, and the
  app checks GitHub Releases first, then falls back to the local feed.

Only these fixed HTTPS hosts are contacted. Every downloaded package still has
to pass the same product / arch / build-time / SHA-256 / codesign checks as a
local package before it can replace the running app. A production distribution
channel needs a real Developer ID signature and notarisation, not ad-hoc signing.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

PRODUCTS = {'tasks': ('AI Work Tasks', 'AI-Work-Tasks', 'com.aiwork.tasks'),
            'manage': ('AI Work Manage', 'AI-Work-Manage', 'com.aiwork.manage')}
INFO = Path('Contents/Resources/ai-work-build.json')
MAX_ARCHIVE = 512 * 1024 * 1024
MAX_EXPANDED = 2 * 1024 * 1024 * 1024
BUILD_RE = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{1,100}')
TICKET_RE = re.compile(r'[a-f0-9]{32}')
# The GitHub repository that hosts the public update feed. The client only ever
# talks to these hosts over HTTPS; the manifest must agree with the archive.
GITHUB_REPO = 'yangshd66/AI-Work-Tasks'
GITHUB_API = 'https://api.github.com'
GITHUB_HOSTS = frozenset({'api.github.com', 'github.com', 'objects.githubusercontent.com'})
GITHUB_TIMEOUT = 20


def read_json(path):
    if path.stat().st_size > 64 * 1024:
        raise ValueError('更新说明文件过大。')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('更新说明格式无效。')
    return value


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.' + path.name + '-' + uuid.uuid4().hex)
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def feed_dir(output, product):
    return Path(output) / '.updates' / PRODUCTS[product][1]


def create_build_info(product, revision, dirty=False, version='1.2.0'):
    now = datetime.now(timezone.utc)
    return {
        'product': product, 'bundle_id': PRODUCTS[product][2],
        'build_id': now.strftime('%Y%m%dT%H%M%S%fZ') + '-' + re.sub(r'[^a-zA-Z0-9]', '', revision)[:12],
        'built_at': now.isoformat(timespec='microseconds'), 'revision': revision,
        'version': version, 'arch': platform.machine(), 'dirty': bool(dirty),
    }


def check_info(info, product):
    if (info.get('product') != product or info.get('bundle_id') != PRODUCTS[product][2]
            or info.get('arch') != platform.machine()
            or not BUILD_RE.fullmatch(str(info.get('build_id') or ''))):
        raise ValueError('更新包不适用于当前产品或本机架构。')
    try:
        built = datetime.fromisoformat(info['built_at'])
        if built.tzinfo is None:
            raise ValueError('missing timezone')
    except (ValueError, TypeError, KeyError) as error:
        raise ValueError('更新包构建时间无效。') from error
    return built


def checked_bundle(bundle, product, expected=None):
    name, _, identifier = PRODUCTS[product]
    if bundle.name != name + '.app' or bundle.is_symlink():
        raise ValueError('应用包名称不匹配。')
    with (bundle / 'Contents/Info.plist').open('rb') as stream:
        plist = plistlib.load(stream)
    if plist.get('CFBundleIdentifier') != identifier or plist.get('CFBundleExecutable') != name:
        raise ValueError('更新包应用标识不匹配。')
    info = read_json(bundle / INFO)
    check_info(info, product)
    if expected is not None and any(info.get(k) != expected.get(k) for k in (
            'product', 'bundle_id', 'build_id', 'built_at', 'arch', 'revision', 'version', 'dirty')):
        raise ValueError('更新说明与应用包内部版本不一致。')
    result = subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', '-R',
                             f'=identifier "{identifier}"', str(bundle)], capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError('更新包签名或完整性校验失败。')
    return info


def validate_archive(archive, app_name):
    """Validate member paths before ditto extraction, including packaged symlinks."""
    root = app_name + '.app'
    entries = {}
    links = {}
    total = 0
    with zipfile.ZipFile(archive) as z:
        if len(z.infolist()) > 100_000:
            raise ValueError('更新包文件数量异常。')
        for entry in z.infolist():
            name = entry.filename.rstrip('/')
            parts = PurePosixPath(name).parts
            if (not parts or name.startswith('/') or '\\' in name or '..' in parts
                    or parts[0] not in (root, '__MACOSX') or name in entries):
                raise ValueError('更新包内含异常路径。')
            if parts[0] == '__MACOSX' and len(parts) > 1 and parts[1] != root:
                raise ValueError('更新包内含异常元数据路径。')
            total += entry.file_size
            if total > MAX_EXPANDED:
                raise ValueError('更新包解压体积超限。')
            entries[name] = entry
            if stat.S_ISLNK(entry.external_attr >> 16):
                if parts[0] != root or entry.file_size > 4096:
                    raise ValueError('更新包内含无效符号链接。')
                target = z.read(entry).decode('utf-8')
                if not target or target.startswith('/') or '\\' in target:
                    raise ValueError('更新包符号链接越界。')
                links[name] = PurePosixPath(target).parts
        for name in entries:
            parent = PurePosixPath(name).parent
            if any(str(p) in links for p in (parent, *parent.parents)):
                raise ValueError('更新包包含穿过符号链接的文件。')
        # Resolve relative links lexically, following chains before processing '..'.
        for name, target in links.items():
            resolved = list(PurePosixPath(name).parent.parts)
            queue = list(target)
            hops = 0
            while queue:
                part = queue.pop(0)
                if part in ('', '.'):
                    continue
                if part == '..':
                    if len(resolved) <= 1:
                        raise ValueError('更新包符号链接越界。')
                    resolved.pop()
                    continue
                resolved.append(part)
                link = links.get('/'.join(resolved))
                if link is not None:
                    hops += 1
                    if hops > 60:
                        raise ValueError('更新包符号链接循环。')
                    resolved.pop()
                    queue = list(link) + queue
        if root + '/Contents/Info.plist' not in entries:
            raise ValueError('更新包不包含完整应用。')


def publish_bundle(output, bundle, info):
    product = info['product']
    feed = feed_dir(output, product)
    feed.mkdir(parents=True, exist_ok=True)
    archive = feed / f'{PRODUCTS[product][1]}-{info["build_id"]}.zip'
    temp = feed / ('.' + archive.name + '.tmp')
    try:
        subprocess.run(['/usr/bin/ditto', '-c', '-k', '--sequesterRsrc', '--keepParent',
                        str(bundle), str(temp)], check=True, timeout=120)
        validate_archive(temp, PRODUCTS[product][0])
        os.replace(temp, archive)
        manifest = dict(info, archive=archive.name, size=archive.stat().st_size, sha256=sha256(archive))
        atomic_json(feed / 'latest.json', manifest)
        return manifest
    finally:
        temp.unlink(missing_ok=True)


def github_url(url):
    """Only allow HTTPS URLs pointing at the fixed GitHub release hosts."""
    parts = urllib.parse.urlsplit(str(url or ''))
    if (parts.scheme != 'https' or parts.hostname not in GITHUB_HOSTS or parts.port not in (None, 443)
            or parts.username or parts.password):
        raise ValueError('更新地址不是受信任的 GitHub 地址。')
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ''))


def _github_headers(accept):
    headers = {'Accept': accept, 'User-Agent': 'AI-Work-Updater',
               'X-GitHub-Api-Version': '2022-11-28'}
    # A logged-in GitHub CLI raises the rate limit and unlocks private repositories. Without it
    # the request stays anonymous, which is fine for public releases but shares a 60/hour budget.
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or _gh_token()
    if token:
        headers['Authorization'] = 'Bearer ' + token
    return headers


def github_json(url, accept='application/vnd.github+json'):
    request = urllib.request.Request(github_url(url), headers=_github_headers(accept))
    with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as response:
        raw = response.read(1024 * 1024)
    value = json.loads(raw.decode('utf-8'))
    if not isinstance(value, dict):
        raise ValueError('GitHub 返回的发布信息格式无效。')
    return value


def github_download(url, target, limit=MAX_ARCHIVE):
    """Stream a GitHub asset to ``target``; the caller verifies SHA-256 afterwards."""
    request = urllib.request.Request(github_url(url), headers=_github_headers('application/octet-stream'))
    partial = target.with_name('.' + target.name + '.part')
    partial.unlink(missing_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as response, partial.open('wb') as out:
            declared = response.headers.get('Content-Length')
            if declared and int(declared) > limit:
                raise ValueError('更新包体积超过限制。')
            received = 0
            for block in iter(lambda: response.read(1024 * 1024), b''):
                received += len(block)
                if received > limit:
                    raise ValueError('更新包体积超过限制。')
                out.write(block)
        if received == 0:
            raise ValueError('下载内容为空。')
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def release_prefix(product):
    """Releases of one product share a tag prefix so the two products never shadow each other."""
    return PRODUCTS[product][1] + '-'


def fetch_release(product, repo=GITHUB_REPO):
    """Return the newest published Release of ``product``, or None when there is not any.

    The plain ``releases/latest`` endpoint returns one Release for the whole repository, which
    would make the two products overwrite each other. Listing by tag prefix keeps them apart.
    """
    url = f'https://api.github.com/repos/{repo}/releases?per_page=30'
    try:
        request = urllib.request.Request(github_url(url), headers=_github_headers('application/vnd.github+json'))
        with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as response:
            value = json.loads(response.read(4 * 1024 * 1024).decode('utf-8'))
    except urllib.error.HTTPError as error:
        if error.code in (403, 404):
            # 404: no releases yet. 403: anonymous rate limit or a private repo without a token —
            # both mean "cannot tell right now", not "the release is broken".
            return None
        raise
    if not isinstance(value, list):
        raise ValueError('GitHub 返回的发布列表格式无效。')
    prefix = release_prefix(product)
    for release in value:
        if not isinstance(release, dict) or release.get('draft') or release.get('prerelease'):
            continue
        if str(release.get('tag_name') or '').startswith(prefix):
            return release
    return None


def release_asset(release, name):
    for asset in release.get('assets') or []:
        if asset.get('name') == name:
            return asset
    return None


def remote_candidate(release, product):
    """Read the release's product manifest and return (manifest, archive asset)."""
    if not release:
        return None
    slug = PRODUCTS[product][1]
    manifest_asset = release_asset(release, f'{slug}-latest.json')
    if manifest_asset is None:
        return None
    manifest = github_json(manifest_asset['browser_download_url'], accept='application/json')
    if manifest.get('product') != product:
        raise ValueError('GitHub 更新清单与产品不匹配。')
    expected_name = f'{slug}-{manifest.get("build_id")}.zip'
    if manifest.get('archive') != expected_name:
        raise ValueError('GitHub 更新清单与更新包不一致。')
    archive_asset = release_asset(release, expected_name)
    if archive_asset is None:
        raise ValueError('GitHub Release 缺少更新包资产。')
    return manifest, archive_asset


_TOKEN_CACHE = []


def _gh_token():
    """The builder publishes through the locally logged-in GitHub CLI; the token never enters the repo."""
    if _TOKEN_CACHE:
        return _TOKEN_CACHE[0]
    result = subprocess.run(['gh', 'auth', 'token'], capture_output=True, text=True, timeout=20)
    _TOKEN_CACHE.append(result.stdout.strip() if result.returncode == 0 else '')
    return _TOKEN_CACHE[0]


def publish_github(output, product, notes=''):
    """Upload the newest local feed ZIP + manifest as a GitHub Release (builder side)."""
    feed = feed_dir(output, product)
    manifest_file = feed / 'latest.json'
    if not manifest_file.is_file():
        raise SystemExit(f'没有可发布的更新包，请先运行 desktop/build.py --app {product}。')
    manifest = read_json(manifest_file)
    check_info(manifest, product)
    archive = feed / str(manifest.get('archive') or '')
    if not archive.is_file() or sha256(archive) != manifest.get('sha256'):
        raise SystemExit('更新包与清单不一致，请先重新打包。')
    slug = PRODUCTS[product][1]
    tag = f'{slug}-v{manifest["version"]}-{manifest["build_id"]}'
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}', tag):
        raise SystemExit(f'生成的 Release 标签无效：{tag}')
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or _gh_token()
    if not token:
        raise SystemExit('未登录 GitHub CLI（gh），无法发布到 GitHub Release。请先运行 gh auth login。')
    env = dict(os.environ, GH_TOKEN=token)
    manifest_asset = feed / f'{slug}-latest.json'
    shutil.copyfile(manifest_file, manifest_asset)
    assets = [archive, manifest_asset]
    body = notes or f'{PRODUCTS[product][0]} {manifest["version"]}（{manifest["build_id"]}）'
    if subprocess.run(['gh', 'release', 'view', tag, '--repo', GITHUB_REPO], env=env,
                      capture_output=True, timeout=60).returncode == 0:
        raise SystemExit(f'GitHub Release {tag} 已存在，不会覆盖；如需重新发布请先删除该 Release。')
    subprocess.run(['gh', 'release', 'create', tag, '--repo', GITHUB_REPO, '--title', tag,
                    '--notes', body, *map(str, assets)], env=env, check=True, timeout=600)
    return {'tag': tag, 'url': f'https://github.com/{GITHUB_REPO}/releases/tag/{tag}',
            'build_id': manifest['build_id'], 'assets': [a.name for a in assets]}


def active_bundle(executable=None):
    path = Path(executable or sys.executable)
    if executable is None and (sys.platform != 'darwin' or not getattr(sys, 'frozen', False)):
        return None
    if path.parent.name != 'MacOS' or path.parent.parent.name != 'Contents':
        return None
    bundle = path.parent.parent.parent
    return bundle if bundle.suffix == '.app' else None


def owned_local(path):
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o022:
        raise ValueError('本地更新源不属于当前用户或权限过宽。')


class LocalUpdater:
    def __init__(self, product, root, bundle=None):
        self.product = product
        self.root = Path(root)
        self.bundle = Path(bundle) if bundle is not None else active_bundle()

    @property
    def status_dir(self):
        return self.root / '.updates'

    @property
    def feed(self):
        return feed_dir(self.bundle.parent, self.product)

    @property
    def remote_dir(self):
        return self.status_dir / 'github' / PRODUCTS[self.product][1]

    def _local_candidate(self):
        owned_local(self.feed.parent)
        owned_local(self.feed)
        manifest_file = self.feed / 'latest.json'
        owned_local(manifest_file)
        info = read_json(manifest_file)
        checked_time = check_info(info, self.product)
        expected_name = f'{PRODUCTS[self.product][1]}-{info["build_id"]}.zip'
        if info.get('archive') != expected_name or not re.fullmatch('[a-f0-9]{64}', str(info.get('sha256') or '')):
            raise ValueError('更新包描述不完整。')
        package = self.feed / expected_name
        owned_local(package)
        size = package.stat().st_size
        if size <= 0 or size > MAX_ARCHIVE or size != info.get('size'):
            raise ValueError('更新包大小不一致。')
        return info, package, checked_time

    def _remote_candidate(self):
        """Fetch the newest GitHub Release manifest; download its archive into the data directory.

        The download is verified exactly like a local package (size + SHA-256) before it is
        handed to the installer, so a tampered or truncated file never reaches the app bundle.
        """
        release = fetch_release(self.product)
        found = remote_candidate(release, self.product)
        if found is None:
            return None
        manifest, asset = found
        checked_time = check_info(manifest, self.product)
        if not re.fullmatch('[a-f0-9]{64}', str(manifest.get('sha256') or '')):
            raise ValueError('GitHub 更新清单不完整。')
        name = str(manifest['archive'])
        if not re.fullmatch(re.escape(PRODUCTS[self.product][1]) + r'-[a-zA-Z0-9][a-zA-Z0-9_.-]{1,100}\.zip', name):
            raise ValueError('GitHub 更新包名称无效。')
        self.remote_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        package = self.remote_dir / name
        if not package.is_file() or package.stat().st_size != manifest.get('size') or sha256(package) != manifest['sha256']:
            github_download(asset['browser_download_url'], package)
        size = package.stat().st_size
        if size <= 0 or size > MAX_ARCHIVE or size != manifest.get('size') or sha256(package) != manifest['sha256']:
            package.unlink(missing_ok=True)
            raise ValueError('下载的更新包校验失败。')
        manifest = dict(manifest, source='github')
        return manifest, package, checked_time

    def candidate(self):
        """Prefer the GitHub Release channel; fall back to the same-machine feed when offline."""
        if self.bundle is None:
            raise ValueError('仅 macOS 安装版支持此更新入口。')
        errors = []
        try:
            remote = self._remote_candidate()
        except urllib.error.HTTPError as error:
            errors.append(f'GitHub 发布读取失败（HTTP {error.code}）。')
            remote = None
        except (urllib.error.URLError, OSError) as error:
            # Includes timeouts and connection resets: an unreachable GitHub must not hide a
            # perfectly valid same-machine build.
            errors.append(f'GitHub 不可达：{error}')
            remote = None
        if remote is not None:
            return remote
        # A remote manifest that fails verification is reported, never silently replaced by a
        # local build; only an unreachable GitHub falls back to the same-machine feed.
        try:
            return self._local_candidate()
        except FileNotFoundError as error:
            raise FileNotFoundError('；'.join(errors) or str(error)) from error

    def state(self):
        state = {'enabled': self.bundle is not None, 'available': False, 'current': {}, 'latest': {}}
        try:
            state['last_result'] = read_json(self.status_dir / 'last-result.json')
        except (OSError, ValueError):
            pass
        if not self.bundle:
            state['message'] = '源码网页或非 macOS 安装版不支持自动安装。'
            return state
        try:
            current = read_json(self.bundle / INFO)
            current_time = check_info(current, self.product)
            state['current'] = current
        except (OSError, ValueError):
            state['message'] = '当前是旧版，请先安装包含更新功能的版本。'
            return state
        try:
            latest, _, latest_time = self.candidate()
        except FileNotFoundError:
            state['message'] = 'GitHub 与本机均暂无更新包。发布或打包后可在此更新。'
            return state
        except (OSError, ValueError) as error:
            state['message'] = f'更新源不可用：{error}'
            return state
        state['latest'] = {k: latest[k] for k in ('build_id', 'built_at', 'revision', 'version', 'dirty') if k in latest}
        state['source'] = latest.get('source', 'local')
        state['available'] = latest_time > current_time and latest.get('build_id') != current.get('build_id')
        if state['available']:
            state['message'] = '发现 GitHub 发布的新版本，可以一键更新。' if state['source'] == 'github' else '发现新的本地构建，可以一键更新。'
        else:
            state['message'] = '当前已是最新版本。' if state['source'] == 'github' else '当前已是最新本地构建。'
        return state

    def prepare_and_start(self, expected_build, idle):
        """Verify, stage, archive and schedule a detached installer. No arbitrary UI paths."""
        view = self.state()
        if not view['available'] or view['latest'].get('build_id') != expected_build:
            raise ValueError('更新信息已变化，请重新检查更新。')
        if not idle():
            raise ValueError('仍有任务、会话或登录窗口正在运行，请等待结束后再更新。')
        manifest, package, _ = self.candidate()
        if manifest['build_id'] != expected_build:
            raise ValueError('更新信息已变化，请重新检查更新。')
        parent = self.bundle.parent
        if not os.access(parent, os.W_OK):
            raise ValueError('应用目录没有写入权限，请使用可写的本地安装位置。')
        ticket = uuid.uuid4().hex
        stage = Path(tempfile.mkdtemp(prefix='.aiwork-update-', dir=parent))
        try:
            copy = stage / 'candidate.zip'
            shutil.copyfile(package, copy)
            if sha256(copy) != manifest['sha256']:
                raise ValueError('更新包校验失败，未修改当前应用。')
            validate_archive(copy, PRODUCTS[self.product][0])
            unpack = stage / 'unpacked'
            unpack.mkdir()
            subprocess.run(['/usr/bin/ditto', '-x', '-k', str(copy), str(unpack)], check=True, timeout=120)
            candidate = unpack / self.bundle.name
            checked_bundle(candidate, self.product, manifest)
            if not idle():
                raise ValueError('验证期间有新的工作开始，请结束后再更新。')
            self.status_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            backups = self.status_dir / 'backups'
            backups.mkdir(mode=0o700, exist_ok=True)
            backup = backups / (view['current']['build_id'] + '-' + ticket + '.zip')
            temp_backup = stage / 'previous.zip'
            subprocess.run(['/usr/bin/ditto', '-c', '-k', '--sequesterRsrc', '--keepParent',
                            str(self.bundle), str(temp_backup)], check=True, timeout=120)
            with zipfile.ZipFile(temp_backup) as old:
                if old.testzip() is not None:
                    raise ValueError('旧版本备份校验失败，未执行更新。')
            os.replace(temp_backup, backup)
            if not idle():
                raise ValueError('备份期间有新的工作开始，请结束后再更新。')
            atomic_json(self.status_dir / 'last-result.json',
                        {'state': 'pending', 'message': '已验证更新包，等待当前应用安全退出。'})
            helper = stage / 'install.sh'
            helper.write_text(INSTALL_SCRIPT, encoding='utf-8')
            subprocess.Popen(['/bin/sh', str(helper), str(os.getpid()), str(self.bundle), str(candidate),
                              str(stage), str(self.root), ticket, str(self.status_dir / 'last-result.json')],
                             start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {'message': '正在自动更新并重启，个人数据不会被覆盖。', 'build_id': expected_build}
        except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
            shutil.rmtree(stage, ignore_errors=True)
            raise ValueError(f'更新准备失败：{error}') from error


# The script is part of the local installed code, not obtained from the update
# package. All paths arrive as positional arguments; no shell interpolation.
INSTALL_SCRIPT = r'''#!/bin/sh
set -u
pid="$1"
app="$2"
new="$3"
stage="$4"
root="$5"
ticket="$6"
status="$7"
ready="$root/.updates/ready-$ticket"
old="$stage/previous"
write_status() {
    printf '{"state":"%s","message":"%s"}\n' "$1" "$2" > "$status.tmp-$ticket"
    /bin/mv -f "$status.tmp-$ticket" "$status"
}
waited=0
while /bin/kill -0 "$pid" 2>/dev/null; do
    [ "$waited" -lt 60 ] || { write_status failed "旧应用未安全退出，已取消更新。"; exit 1; }
    /bin/sleep 1
    waited=$((waited + 1))
done
[ -d "$app" ] && [ -d "$new" ] || { write_status failed "应用路径已变化，未替换。"; exit 1; }
/usr/bin/codesign --verify --deep --strict "$new" >/dev/null 2>&1 || {
    write_status failed "更新包二次签名校验失败。"; exit 1;
}
write_status installing "正在替换应用。"
/bin/mv "$app" "$old" || { write_status failed "无法备份运行目录。"; /usr/bin/open "$app"; exit 1; }
if ! /bin/mv "$new" "$app"; then
    /bin/mv "$old" "$app"
    write_status failed "替换失败，已恢复旧应用。"
    /usr/bin/open "$app"
    exit 1
fi
if ! /usr/bin/open -n "$app" --args --data-dir "$root" --update-ticket "$ticket"; then
    /bin/mv "$app" "$stage/failed"
    /bin/mv "$old" "$app"
    write_status failed "新版本启动失败，已恢复旧应用。"
    /usr/bin/open "$app"
    exit 1
fi
waited=0
while [ ! -f "$ready" ] && [ "$waited" -lt 45 ]; do
    /bin/sleep 1
    waited=$((waited + 1))
done
if [ -f "$ready" ]; then
    write_status success "更新成功，已重新启动并验证界面。"
    /bin/rm -f "$ready"
    /bin/rm -rf "$stage"
else
    write_status uncertain "已尝试启动新版，未收到界面确认；旧版已保留为 ZIP 备份。"
fi
'''
