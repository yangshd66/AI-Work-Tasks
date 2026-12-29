"""Detect locally installed external AI agents (CLI or desktop app) for the settings center.

Only reads what is installed on this machine: the path of the command, the version it prints,
whether a desktop app bundle exists, and whether the agent's own credential file shows a login.
Never starts a conversation or touches credential values. External agents are OFF by default:
the user explicitly confirms each one (stored in ``local.json`` under ``agents``) before it can
be used to start a run. Install / upgrade / login commands are shown for copying only — this
module never executes them.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ai_work_tasks.runtime import atomic, configuration, json_text, now

# name = shown name; commands = CLI binaries tried in order; apps = macOS app bundle names;
# tools = which AI Work tool ids this agent can back (see workspace_ai.TOOLS);
# package = npm package for update checks ('' when not distributed through npm);
# install = command shown to the user (copy only); login_cmd/login_hint/docs = login guidance.
AGENTS = (
    dict(id='codex', name='Codex', commands=('codex',), apps=(), tools=('codex', 'cli'),
         hint='Codex CLI 与桌面端', package='@openai/codex',
         install='npm install -g @openai/codex@latest',
         login_cmd='codex login',
         login_hint='在终端运行 codex login，或先打开 Codex 桌面端完成登录。',
         docs='https://github.com/openai/codex'),
    dict(id='claude', name='Claude Code', commands=('claude',), apps=(), tools=(),
         hint='Anthropic 的命令行编程助手', package='@anthropic-ai/claude-code',
         install='npm install -g @anthropic-ai/claude-code@latest',
         login_cmd='claude auth login',
         login_hint='在终端运行 claude auth login，或在 claude 里输入 /login 后按提示登录 Anthropic 账号。',
         docs='https://docs.anthropic.com/en/docs/claude-code'),
    dict(id='cursor', name='Cursor', commands=('cursor-agent', 'agent', 'cursor'), apps=('Cursor',),
         tools=('cursor',), hint='Cursor 编辑器与 cursor-agent', package='',
         install='curl https://cursor.com/install -fsS | bash',
         login_cmd='cursor-agent login',
         login_hint='在终端运行 cursor-agent login，或在 Cursor 编辑器内登录账号。',
         docs='https://cursor.com/cli'),
    dict(id='dsh', name='DeepSeek Harness', commands=('dsh',), apps=(), tools=(),
         hint='DeepSeek Harness 命令行', package='@deepseek-ai/dsh',
         install='npm install -g @deepseek-ai/dsh@latest',
         login_cmd='dsh',
         login_hint='在终端运行 dsh，按提示登录 DeepSeek 账号。',
         docs='https://platform.deepseek.com'),
    dict(id='codebuddy', name='CodeBuddy', commands=('codebuddy',), apps=(), tools=(),
         hint='CodeBuddy 命令行', package='@tencent-ai/codebuddy-code',
         install='npm install -g @tencent-ai/codebuddy-code@latest',
         login_cmd='codebuddy',
         login_hint='在终端运行 codebuddy，按提示登录腾讯云 CodeBuddy 账号。',
         docs='https://www.codebuddy.cn'),
    dict(id='workbuddy', name='WorkBuddy', commands=('workbuddy',), apps=('WorkBuddy',), tools=(),
         hint='WorkBuddy 桌面应用', package='', install='',
         login_cmd='',
         login_hint='打开 WorkBuddy 桌面应用并登录账号。',
         docs='https://www.workbuddy.cn'),
)
BY_ID = {item['id']: item for item in AGENTS}
APPS_DIR = Path('/Applications')
# A version call must never block the settings page for long.
TIMEOUT = 4
# Update lookup (npm view) is slower than a version print; keep it bounded too.
NPM_TIMEOUT = 8


def _app_version(name):
    """Read CFBundleShortVersionString from a macOS app bundle, or '' when unavailable."""
    try:
        info = APPS_DIR / (name + '.app') / 'Contents' / 'Info.plist'
        with info.open('rb') as handle:
            data = plistlib.load(handle)
        return str(data.get('CFBundleShortVersionString') or '')
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ''


def _app_path(name):
    bundle = APPS_DIR / (name + '.app')
    return str(bundle) if bundle.is_dir() else ''


def _read_json(path):
    try:
        with path.open(encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------
# Gatekeeper pre-check (macOS)
#
# Assess the executable behind the npm or desktop launcher before probing its version.
# macOS can reject a revoked signature even when the file has no quarantine attribute.
# ---------------------------------------------------------------------------------------------
_GATEKEEPER_CACHE = {}  # native path -> (file stamp, timestamp, verdict)


def _realpath(path):
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def _package_version(exe):
    """Version printed in the launcher's package.json (no process spawn)."""
    try:
        folder = Path(_realpath(exe)).parent
    except (OSError, ValueError):
        return ''
    for candidate in (folder / 'package.json', folder.parent / 'package.json'):
        try:
            data = json.loads(candidate.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        version = str(data.get('version') or '') if isinstance(data, dict) else ''
        if version:
            return version[:60]
    return ''


def _codex_native_binary(exe):
    """Resolve the ChatGPT wrapper and both the current and legacy npm vendor layouts."""
    try:
        base = Path(_realpath(exe)).parent
        bundled = base.parent / 'CodexCLI.app/Contents/MacOS/codex'
        if base.name == 'bin' and bundled.is_file():
            return str(bundled)
        candidates = [base / 'node_modules']
        if base.name == 'bin':
            candidates.append(base.parent / 'node_modules')
        for modules in candidates:
            for vendor in modules.glob('@openai/codex-*/vendor/*'):
                for folder in ('bin', 'codex'):
                    hit = vendor / folder / 'codex'
                    if hit.is_file():
                        return str(hit)
    except (OSError, ValueError):
        return ''
    return ''


def _is_mach_o(path):
    """True for a native Mach-O executable (the only kind Gatekeeper actually blocks on launch).

    Shell / Node launcher scripts are reported as ``rejected: no usable signature`` by ``spctl``
    even though they run fine — Gatekeeper assesses the interpreter, not the script — so they
    must not be treated as blocked.
    """
    try:
        with open(path, 'rb') as handle:
            head = handle.read(4)
    except OSError:
        return False
    return head in (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf')


def _quarantined(path):
    """An unnotarised tool may already have been allowed by the user."""
    try:
        return any(name == 'com.apple.quarantine' for name in os.listxattr(path))
    except (OSError, AttributeError):
        return False


def gatekeeper_verdict(exe):
    """Return dict(ok, reason, path, fix, quarantined, notarized) for an executable on macOS without running it.

    A revoked certificate always blocks execution. Mere lack of notarisation only blocks
    quarantined tools. A replacement at the same path must get a fresh assessment.
    """
    real = _realpath(exe)
    verdict = dict(ok=True, reason='', path=real, fix='', quarantined=False, notarized=True)
    if sys.platform == 'darwin' and real:
        target = _codex_native_binary(real) if 'codex' in Path(real).name else ''
        target = target or (real if _is_mach_o(real) else '')
        verdict['path'] = target
        if target:
            try:
                stat = os.stat(target)
                stamp = (stat.st_ino, stat.st_ctime_ns)
            except OSError:
                return verdict
            cached = _GATEKEEPER_CACHE.get(target)
            if cached and cached[0] == stamp and time.time() - cached[1] < 300:
                return cached[2]
            quarantined = _quarantined(target)
            verdict['quarantined'] = quarantined
            spctl = shutil.which('spctl')
            if spctl:
                try:
                    result = subprocess.run([spctl, '--assess', '--type', 'execute', '-vv', target],
                                            capture_output=True, text=True, timeout=6, stdin=subprocess.DEVNULL)
                    text = (result.stderr or result.stdout or '')
                except (OSError, subprocess.SubprocessError):
                    text = ''
                    result = None
                lower = text.lower()
                if result is not None and result.returncode != 0:
                    # ``spctl`` also rejects perfectly runnable signed binaries with
                    # "the code is valid but does not seem to be an app" (e.g. Claude Code's
                    # claude.exe).
                    if not ('does not seem to be an app' in lower or 'valid but does not seem' in lower):
                        verdict['notarized'] = False
                        if 'cert_revoked' in lower or 'certificate has been revoked' in lower:
                            verdict['ok'] = False
                            verdict['reason'] = 'macOS 已拒绝运行此版本，签名证书已被吊销。'
                            verdict['fix'] = '请从官方渠道更新或重装该工具，然后重新检测。'
                        elif 'unnotarized' in lower:
                            verdict['reason'] = 'macOS Gatekeeper：该二进制有开发者签名但未经 Apple 公证。'
                        elif 'no usable signature' in lower or 'unsigned' in lower:
                            verdict['reason'] = 'macOS Gatekeeper：该二进制没有签名。'
                        else:
                            verdict['reason'] = 'macOS Gatekeeper 拒绝运行该二进制。'
                if verdict['ok'] and quarantined and not verdict['notarized']:
                    verdict['ok'] = False
                    verdict['reason'] += '首次启动时系统会弹出「已阻止恶意软件」并终止进程。'
                    verdict['fix_command'] = 'xattr -dr com.apple.quarantine "' + target + '"'
                    verdict['fix'] = ('请先核实工具来源。在「系统设置 → 隐私与安全性」查看拦截提示，'
                                      '或在终端执行 ' + verdict['fix_command'])
            _GATEKEEPER_CACHE[target] = (stamp, time.time(), verdict)
    return verdict


def _run_version(path):
    # Never launch a native binary Gatekeeper would block: that is what produces the
    #「已阻止恶意软件」dialog. Fall back to the package.json version instead. An un-notarised
    # binary the user has already allowed runs fine, but we still prefer package.json there
    # so a version probe can never be the thing that trips the system dialog.
    if sys.platform == 'darwin':
        try:
            verdict = gatekeeper_verdict(path)
        except Exception:  # noqa: BLE001 - a failed probe must not hide the tool
            verdict = dict(ok=True, notarized=True)
        if not verdict['ok'] or not verdict.get('notarized', True):
            packaged = _package_version(path)
            if packaged or not verdict['ok']:
                return packaged
    try:
        result = subprocess.run([path, '--version'], capture_output=True, text=True,
                                timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return _package_version(path)
    if result.returncode != 0:
        return ''
    # First non-empty line, trimmed; "codex-cli 0.180.0" and "2.1.158 (Claude Code)" both fit.
    for line in (result.stdout or '').splitlines():
        line = line.strip()
        if line:
            return line[:60]
    return _package_version(path)


def _read_json(path):
    try:
        with path.open(encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _login(spec, home=None):
    """Inspect the agent's own credential file (keys only) and report ('in'|'out'|'unknown', account).

    Only tells whether a login is present and which account label it carries (e-mail / short id);
    token values are never returned or logged.
    """
    root = Path(home) if home else Path.home()
    ident = spec['id']
    try:
        if ident == 'codex':
            data = _read_json(root / '.codex' / 'auth.json')
            if not isinstance(data, dict):
                return 'out', ''
            tokens = data.get('tokens') if isinstance(data.get('tokens'), dict) else {}
            ok = bool(tokens.get('access_token') or tokens.get('id_token') or data.get('OPENAI_API_KEY'))
            return ('in', '') if ok else ('out', '')
        if ident == 'claude':
            data = _read_json(root / '.claude.json')
            if not isinstance(data, dict):
                return 'out', ''
            oauth = data.get('oauthAccount') if isinstance(data.get('oauthAccount'), dict) else {}
            email = str(oauth.get('emailAddress') or '')
            return ('in', email) if (email or oauth.get('accountUuid')) else ('out', '')
        if ident == 'cursor':
            data = _read_json(root / '.cursor' / 'cli-config.json')
            if not isinstance(data, dict):
                return 'out', ''
            auth = data.get('authInfo') if isinstance(data.get('authInfo'), dict) else {}
            email = str(auth.get('email') or '')
            return ('in', email) if (email or auth.get('userId')) else ('out', '')
        if ident == 'dsh':
            path = root / '.dsh' / '.credentials.yaml'
            if not path.is_file():
                return 'out', ''
            text = path.read_text(encoding='utf-8', errors='replace')[:20000]
            return ('in', '') if ('records' in text and len(text.strip()) > 20) else ('out', '')
        if ident == 'codebuddy':
            # No readable login record on disk: installed but state cannot be verified.
            return ('unknown', '') if (root / '.codebuddy').is_dir() else ('out', '')
        if ident == 'workbuddy':
            data = _read_json(root / '.workbuddy' / 'auth' / 'workbuddy-desktop.info')
            if not isinstance(data, dict):
                return 'out', ''
            account = data.get('account') if isinstance(data.get('account'), dict) else {}
            ok = bool(data.get('auth')) and account.get('lastLogin') is not False
            return ('in', str(account.get('uid') or '')[:8]) if ok else ('out', '')
    except (OSError, ValueError):
        return 'unknown', ''
    return 'unknown', ''


def _semver(text):
    match = re.search(r'(\d+)\.(\d+)\.(\d+)', str(text or ''))
    return tuple(int(part) for part in match.groups()) if match else ()


def _newer(latest, current):
    return bool(_semver(latest) and _semver(current) and _semver(latest) > _semver(current))


def _npm_latest(package):
    """Latest published version of an npm package, or '' when npm is unavailable / offline."""
    npm = shutil.which('npm') or 'npm'
    try:
        result = subprocess.run([npm, 'view', package, 'version'], capture_output=True, text=True,
                                timeout=NPM_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ''
    if result.returncode != 0:
        return ''
    for line in (result.stdout or '').splitlines():
        text = line.strip()
        if re.fullmatch(r'v?\d+\.\d+\.\d+[\w.+-]*', text):
            return text[:40].lstrip('v')
    return ''


def _find_command(spec, which=None, *, assess=True):
    """Keep PATH priority, but avoid a blocked macOS Codex when another copy is usable."""
    which = which or shutil.which
    names = spec['commands']
    codex = spec['id'] == 'codex'
    if codex:
        if sys.platform == 'darwin':
            names = (*names, str(APPS_DIR / 'ChatGPT.app/Contents/Resources/codex-cli/bin/codex'))
        names = (*names, str(Path.home() / '.local/bin/codex'))
    blocked = ''
    for name in names:
        path = which(name)
        if not path:
            continue
        if codex and sys.platform == 'darwin' and assess and not gatekeeper_verdict(path)['ok']:
            blocked = blocked or path
            continue
        return ('codex' if codex else name), path
    # Keep the first blocked path visible in Settings so the user can repair it.
    return ('codex', blocked) if blocked else ('', '')


def detect(which=None, find_apps=None, home=None):
    """Return one dict per known agent. ``which``/``find_apps``/``home`` are injectable for tests."""
    find_apps = find_apps or (lambda: True)
    rows = []
    for spec in AGENTS:
        command, path = _find_command(spec, which)
        version = _run_version(path) if path else ''
        app_name = app_path = ''
        if find_apps():
            for name in spec['apps']:
                app_path = _app_path(name)
                if app_path:
                    app_name = name + '.app'
                    if not version:
                        version = _app_version(name)
                    break
        login, account = _login(spec, home)
        gate = dict(ok=True, reason='', path='', fix='')
        if path and os.name != 'nt':
            try:
                gate = gatekeeper_verdict(path)
            except Exception:  # noqa: BLE001 - a failed probe must not hide the tool
                gate = dict(ok=True, reason='', path='', fix='')
        rows.append(dict(id=spec['id'], name=spec['name'], tools=list(spec['tools']), hint=spec['hint'],
                         installed=bool(path or app_path), command=command, path=path,
                         app=app_name, app_path=app_path, version=version,
                         package=spec['package'], install=spec['install'], upgrade=spec['install'],
                         login_cmd=spec['login_cmd'], login_hint=spec['login_hint'], docs=spec['docs'],
                         login=login, login_account=account, latest='', outdated=False,
                         gatekeeper=gate))
    return rows


def _command_for(spec, which=None):
    return _find_command(spec, which)[1]


def checked_command(spec):
    """Use the same executable as Settings for chat, login, CLI runs and app-server."""
    exe = _command_for(spec)
    if exe and os.name != 'nt':
        gate = gatekeeper_verdict(exe)
        if not gate['ok']:
            raise ValueError(f'{spec["name"]} 被 macOS 拦截，无法启动。{gate["reason"]}{gate["fix"]}')
    return exe


def _enabled(root, rows):
    """External agents are OFF unless the user explicitly enabled them (``local.json.agents``)."""
    cfg = configuration(root)
    stored = cfg.get('agents')
    stored = stored if isinstance(stored, dict) else {}
    updates = cfg.get('agent_updates')
    updates = updates if isinstance(updates, dict) else {}
    for row in rows:
        value = stored.get(row['id'])
        row['enabled'] = bool(row['installed'] and value is True)
        gate = row.get('gatekeeper') or {}
        row['blocked'] = bool(row['installed'] and row.get('path') and not gate.get('ok', True))
        if not row['installed']:
            row['state'] = 'missing'
        elif not row['enabled']:
            row['state'] = 'off'
        elif row['blocked']:
            row['state'] = 'blocked'
        elif row.get('login') == 'out':
            row['state'] = 'login'
        else:
            row['state'] = 'ready'
        row['ready'] = row['state'] == 'ready'
        cached = updates.get(row['id'])
        cached = cached if isinstance(cached, dict) else {}
        latest = str(cached.get('latest') or '')
        row['latest'] = latest
        row['outdated'] = bool(latest and _newer(latest, row.get('version')))
    return rows


def state(root):
    rows = _enabled(root, detect())
    return {'agents': rows, 'installed': sum(1 for r in rows if r['installed']),
            'enabled': sum(1 for r in rows if r['ready']),
            'updates': sum(1 for r in rows if r['outdated'])}


def brief(root):
    """Cheap counts for the status bar (no subprocess, no network): installed / enabled / updates."""
    cfg = configuration(root)
    stored = cfg.get('agents') if isinstance(cfg.get('agents'), dict) else {}
    updates = cfg.get('agent_updates') if isinstance(cfg.get('agent_updates'), dict) else {}
    installed = enabled = count = 0
    for spec in AGENTS:
        present = bool(_find_command(spec, assess=False)[1] or any(_app_path(name) for name in spec['apps']))
        installed += present
        on = bool(present and stored.get(spec['id']) is True)
        enabled += on
        cached = updates.get(spec['id'])
        if on and isinstance(cached, dict) and cached.get('outdated'):
            count += 1
    return {'installed': installed, 'enabled': enabled, 'updates': count}


def refresh_login(ident):
    """Re-read one agent's login state (and account label) after a login flow finishes."""
    spec = BY_ID.get(str(ident))
    if not spec:
        return 'unknown', ''
    return _login(spec)


def account_meta(ident, home=None):
    """Static guidance + login state for one agent id (used by the accounts page)."""
    spec = BY_ID.get(str(ident))
    if not spec:
        return dict(agent_name='自定义', login='unknown', login_account='', login_cmd='',
                    login_hint='', docs='')
    login, account = _login(spec, home)
    return dict(agent_name=spec['name'], login=login, login_account=account,
                login_cmd=spec['login_cmd'], login_hint=spec['login_hint'], docs=spec['docs'])


def require_ready(root, ident):
    """Refuse to start an agent that is not installed, not explicitly enabled, blocked by the OS, or not logged in."""
    spec = BY_ID.get(str(ident))
    if not spec:
        raise ValueError('未知的外部智能体。')
    exe = checked_command(spec)
    if not (exe or any(_app_path(name) for name in spec['apps'])):
        raise ValueError(f'本机未安装 {spec["name"]}。请先到「设置 → 外部智能体」查看安装步骤。')
    cfg = configuration(root)
    stored = cfg.get('agents') if isinstance(cfg.get('agents'), dict) else {}
    if stored.get(spec['id']) is not True:
        raise ValueError(f'{spec["name"]} 默认停用。请先到「设置 → 外部智能体」确认并启用，再启动。')
    login, _ = _login(spec)
    if login == 'out':
        raise ValueError(f'尚未检测到 {spec["name"]} 的登录状态。{spec["login_hint"] or "请先登录。"}')
    return dict(id=spec['id'], name=spec['name'], login=login)


def toggle(root, ident, enabled):
    spec = BY_ID.get(str(ident))
    if not spec:
        raise ValueError('未知的外部智能体。')
    if not isinstance(enabled, bool):
        raise ValueError('请检查开关状态。')
    cfg = configuration(root)
    stored = dict(cfg['agents']) if isinstance(cfg.get('agents'), dict) else {}
    stored[spec['id']] = enabled
    cfg['agents'] = stored
    atomic(root / 'local.json', json_text(cfg))
    return state(root)


def check_updates(root, latest=None):
    """Ask npm for the latest version of each installed npm-based agent; remember the result."""
    lookup = latest or _npm_latest
    rows = detect()
    targets = [(row['id'], row['package'], row['version']) for row in rows if row['installed'] and row['package']]
    found = {}
    if targets:
        with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
            versions = list(pool.map(lambda item: lookup(item[1]), targets))
        for (ident, _package, _current), version in zip(targets, versions):
            if version:
                found[ident] = version
    if found:
        cfg = configuration(root)
        cached = dict(cfg['agent_updates']) if isinstance(cfg.get('agent_updates'), dict) else {}
        current = {row['id']: row['version'] for row in rows}
        for ident, version in found.items():
            cached[ident] = {'latest': version, 'outdated': _newer(version, current.get(ident, '')),
                             'checked': now().isoformat(timespec='seconds')}
        cfg['agent_updates'] = cached
        atomic(root / 'local.json', json_text(cfg))
    return state(root)
