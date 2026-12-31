"""macOS verified application replacement and Windows manual download discovery.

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
import base64
import hashlib
import http.client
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
RELEASES = f'https://github.com/{GITHUB_REPO}/releases'
PUBLIC_KEY = '''-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA0xUMR0csZ77moxbSIj7M
MN5gGMPKtF4+Bm9oGoiEcF2+HYoYHyuRGQlSyAdeUQu0kqfpmQRn9mwPD1wjnnnk
blmNM4IMjuxwFvUzHrOs1fzG5RfKeH+4JMJGA/LFYglCxNYunedYgfCsXOsNhSnG
TZUPegSTGJuI1uU1Ian1jSCKtxqweTSw9RzLkAXpqrtMqWeTVuZ739HwTZV5srpF
BAzgBous3Yv+w87k3KyqRKHKE6KEAmz3arw8CCKATUA8QClGSsYwg0w6jCUhkVnm
9vy8QiQpgVgVk/z+jROamyzf8MYADi2/wI1hQmgKExVY3zw1Vh23NEomDQEDGTZz
qRT0e5CwVjh3xsnxHayzI2PL+vDe6qT4IV+dxiJiuCIm0FutV29nea9rmtjcRz//
iEY5hS3OLLyJyiWdJOWwShqolAcTplCp3dsvlPGwGINFV48Ah/p30Xk/sY6rnwaj
UOaRaFrs63NViZ5wfPanM/Vu3VM4vlkMFVDSnnyynf0LAgMBAAE=
-----END PUBLIC KEY-----
'''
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


def _github_request(url, accept):
    # Never consult gh, netrc or environment tokens, even on the developer's Mac.
    return urllib.request.Request(github_url(url), headers={
        'Accept': accept, 'User-Agent': 'AI-Work-Updater',
    })


def windows_release(state, product):
    """Only offer the exact product's installer. Never execute or install a GitHub response."""
    request = _github_request(f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest',
                              'application/vnd.github+json')
    with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as response:
        raw = response.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise ValueError('发布信息过大。')
    release = json.loads(raw)
    if not isinstance(release, dict) or release.get('draft') or release.get('prerelease'):
        raise ValueError('没有有效的正式版信息。')
    tag = str(release.get('tag_name', ''))
    if not re.fullmatch(r'v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}', tag):
        raise ValueError('正式版版本号无效。')
    version = tag[1:]
    current = state['current']['version']
    if tuple(map(int, version.split('.'))) <= tuple(map(int, current.split('.'))):
        state.update(message='暂无更高版本。')
        return
    name = PRODUCTS[product][1] + '-Windows-x64-Setup.exe'
    download = f'{RELEASES}/download/{tag}/{name}'
    assets = release.get('assets')
    if not isinstance(assets, list):
        raise ValueError('缺少附件列表。')
    for asset in assets:
        if (isinstance(asset, dict) and asset.get('name') == name and asset.get('state') == 'uploaded'
                and asset.get('browser_download_url') == download
                and type(asset.get('size')) is int and 0 < asset['size'] <= MAX_ARCHIVE):
            state.update(available=True, download_url=download, latest={'version': version, 'size': asset['size']},
                         message='下载后请退出工作台，再运行安装包。个人数据会保留。')
            return
    state.update(message=f'{tag} 暂未提供此产品的 Windows 安装包，请稍后再检查。')


def signed_bytes(manifest):
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def verify_manifest(document):
    manifest = document.copy()
    try:
        signature = base64.b64decode(manifest.pop('signature'), validate=True)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('更新清单缺少有效签名。') from error
    with tempfile.TemporaryDirectory() as folder:
        key, sig = Path(folder) / 'public.pem', Path(folder) / 'signature'
        key.write_text(PUBLIC_KEY, encoding='ascii')
        sig.write_bytes(signature)
        result = subprocess.run(['/usr/bin/openssl', 'dgst', '-sha256', '-verify', str(key),
                                 '-signature', str(sig)], input=signed_bytes(manifest),
                                capture_output=True, timeout=10)
        if result.returncode:
            raise ValueError('更新清单签名校验失败。')
    return manifest


def fetch_manifest(product):
    slug = PRODUCTS[product][1]
    url = f'{RELEASES}/latest/download/{slug}-latest.json'
    with urllib.request.urlopen(_github_request(url, 'application/octet-stream'), timeout=GITHUB_TIMEOUT) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('GitHub 更新清单过大。')
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError('GitHub 更新清单格式无效。')
    manifest = verify_manifest(document)
    check_info(manifest, product)
    if (not BUILD_RE.fullmatch(str(manifest.get('tag') or ''))
            or manifest.get('archive') != f'{slug}-{manifest["build_id"]}.zip'
            or not re.fullmatch('[a-f0-9]{64}', str(manifest.get('sha256') or ''))
            or type(manifest.get('size')) is not int or not 0 < manifest['size'] <= MAX_ARCHIVE):
        raise ValueError('GitHub 更新清单不完整。')
    return manifest


def github_download(manifest, target, progress):
    url = f'{RELEASES}/download/{manifest["tag"]}/{manifest["archive"]}'
    request = _github_request(url, 'application/octet-stream')
    partial = target.with_name('.' + target.name + '.part')
    partial.unlink(missing_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as response, partial.open('wb') as out:
            received = 0
            for block in iter(lambda: response.read(256 * 1024), b''):
                received += len(block)
                if received > manifest['size']:
                    raise ValueError('更新包体积超过清单大小。')
                out.write(block)
                progress(received, manifest['size'])
        if received != manifest['size'] or sha256(partial) != manifest['sha256']:
            raise ValueError('下载的更新包校验失败。')
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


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
        self.progress = {}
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

    def set_automatic(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('更新设置无效。')
        atomic_json(self.status_dir / 'preferences.json', {'automatic': enabled})
        return {'automatic': enabled}

    def summary(self):
        """Cheap local snapshot for ordinary workspace reads, including startup."""
        state = {'enabled': self.bundle is not None, 'available': False, 'current': {}, 'latest': {},
                 'automatic': True, 'message': '点击检查更新，查询 GitHub 上的新版本。'}
        for filename, key in [('preferences.json', 'automatic'), ('last-result.json', 'last_result')]:
            try:
                data = read_json(self.status_dir / filename)
                state[key] = data.get('automatic', True) if key == 'automatic' else data
            except (OSError, ValueError):
                pass
        if sys.platform == 'win32' and getattr(sys, 'frozen', False) and not self.bundle:
            state.update(windows=True, releases_url=f'{RELEASES}/latest')
            try:
                current = read_json(Path(sys._MEIPASS) / 'ai-work-build.json')
                check_info(current, self.product)
                if not re.fullmatch(r'[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}', str(current.get('version'))):
                    raise ValueError('本机版本信息无效。')
                state.update(enabled=True, current=current)
            except (OSError, ValueError):
                state.update(message='本机版本信息无效，请从 GitHub 下载 Windows 安装包。')
            return state
        if not self.bundle:
            state['message'] = '仅 macOS 安装版支持一键更新。'
            return state
        try:
            current = read_json(self.bundle / INFO)
            check_info(current, self.product)
            state['current'] = current
        except (OSError, ValueError):
            state.update(enabled=False, message='请先安装包含更新功能的版本。')
        return state

    def _candidate(self, state):
        current = state['current']
        current_time = check_info(current, self.product)
        error = ''
        try:
            latest = fetch_manifest(self.product)
        except urllib.error.HTTPError as exc:
            error = f'GitHub 检查失败（HTTP {exc.code}），请稍后重试。'
        except (OSError, http.client.HTTPException):
            error = '无法连接 GitHub，请检查网络后重试。'
        if error:
            state['warning'] = error
            try:
                latest, package, built = self._local_candidate()
            except FileNotFoundError:
                state.update(message=error, failed=True)
                return None
            state['source'] = 'local'
        else:
            state['source'] = 'github'
            built = check_info(latest, self.product)
            package = self.remote_dir / latest['archive']
        state['latest'] = {k: latest[k] for k in (
            'build_id', 'built_at', 'revision', 'version', 'dirty', 'notes', 'size') if k in latest}
        state['available'] = built > current_time and latest['build_id'] != current['build_id']
        if state['source'] == 'local':
            state['message'] = error + ('发现可用的本地更新。' if state['available'] else '本机暂无新版。')
        else:
            state['message'] = '发现 GitHub 新版本。' if state['available'] else '当前已是最新版本。'
        return latest, package

    def state(self):
        state = self.summary()
        if state['enabled']:
            try:
                if state.get('windows'):
                    windows_release(state, self.product)
                else:
                    self._candidate(state)
            except (OSError, ValueError, http.client.HTTPException, subprocess.SubprocessError) as error:
                state.update(failed=True, message=f'更新检查失败：{error}')
        return state

    def _progress(self, received, size):
        self.progress = {'phase': 'download', 'received': received, 'size': size}

    def prepare_and_start(self, expected_build, idle):
        self.progress = {'phase': 'check'}
        try:
            return self._install(expected_build, idle)
        except (OSError, http.client.HTTPException, subprocess.SubprocessError) as error:
            raise ValueError(f'更新失败，请检查网络和安装目录后重试。{error}') from error
        finally:
            self.progress = {}

    def _install(self, expected_build, idle):
        view = self.summary()
        if view.get('windows'):
            raise ValueError('Windows 请下载并运行安装包。')
        if not view['enabled']:
            raise ValueError(view['message'])
        if not idle():
            raise ValueError('仍有任务、会话或登录窗口正在运行，请等待结束后再更新。')
        found = self._candidate(view)
        if not found or not view['available'] or view['latest']['build_id'] != expected_build:
            raise ValueError(view['message'] if view.get('failed') else '更新信息已变化，请重新检查更新。')
        manifest, package = found
        parent = self.bundle.parent
        if not os.access(parent, os.W_OK):
            raise ValueError('应用目录不可写，请将应用拖到可写的应用程序目录后再更新。')
        if view['source'] == 'github':
            self.remote_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not package.is_file() or package.stat().st_size != manifest['size'] or sha256(package) != manifest['sha256']:
                self._progress(0, manifest['size'])
                github_download(manifest, package, self._progress)
        self.progress = {'phase': 'verify'}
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
