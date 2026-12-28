"""Detect locally installed external AI agents (CLI or desktop app) for the settings center.

Only reads what is installed on this machine: the path of the command, the version it prints,
and whether a desktop app bundle exists. Never starts a conversation or touches credentials.
The on/off switch is a local preference stored in ``local.json`` under ``agents``.
"""
import plistlib
import shutil
import subprocess
from pathlib import Path

from ai_work_tasks.runtime import atomic, configuration, json_text

# name = shown name; commands = CLI binaries tried in order; apps = macOS app bundle names;
# tools = which AI Work tool ids this agent can back (see workspace_ai.TOOLS).
AGENTS = (
    dict(id='codex', name='Codex', commands=('codex',), apps=(),
         tools=('codex', 'cli'), hint='Codex CLI 与桌面端'),
    dict(id='claude', name='Claude Code', commands=('claude',), apps=(),
         tools=(), hint='Anthropic 的命令行编程助手'),
    dict(id='cursor', name='Cursor', commands=('cursor-agent', 'agent', 'cursor'), apps=('Cursor',),
         tools=('cursor',), hint='Cursor 编辑器与 cursor-agent'),
    dict(id='dsh', name='DeepSeek Harness', commands=('dsh',), apps=(),
         tools=(), hint='DeepSeek Harness 命令行'),
    dict(id='codebuddy', name='CodeBuddy', commands=('codebuddy',), apps=(),
         tools=(), hint='CodeBuddy 命令行'),
    dict(id='workbuddy', name='WorkBuddy', commands=('workbuddy',), apps=('WorkBuddy',),
         tools=(), hint='WorkBuddy 桌面应用'),
)
BY_ID = {item['id']: item for item in AGENTS}
APPS_DIR = Path('/Applications')
# A version call must never block the settings page for long.
TIMEOUT = 4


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


def _run_version(path):
    try:
        result = subprocess.run([path, '--version'], capture_output=True, text=True,
                                timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ''
    if result.returncode != 0:
        return ''
    # First non-empty line, trimmed; "codex-cli 0.180.0" and "2.1.158 (Claude Code)" both fit.
    for line in (result.stdout or '').splitlines():
        line = line.strip()
        if line:
            return line[:60]
    return ''


def detect(which=None, find_apps=None):
    """Return one dict per known agent. ``which``/``find_apps`` are injectable for tests."""
    which = which or shutil.which
    find_apps = find_apps or (lambda: True)
    rows = []
    for spec in AGENTS:
        command = path = version = ''
        for name in spec['commands']:
            found = which(name)
            if found:
                command, path = name, found
                version = _run_version(found)
                break
        app_name = app_path = ''
        if find_apps():
            for name in spec['apps']:
                app_path = _app_path(name)
                if app_path:
                    app_name = name + '.app'
                    if not version:
                        version = _app_version(name)
                    break
        rows.append(dict(id=spec['id'], name=spec['name'], tools=list(spec['tools']), hint=spec['hint'],
                         installed=bool(path or app_path), command=command, path=path,
                         app=app_name, app_path=app_path, version=version))
    return rows


def _enabled(root, rows):
    """Merge the stored preference with what is actually installed. Installed agents default on."""
    stored = configuration(root).get('agents')
    stored = stored if isinstance(stored, dict) else {}
    for row in rows:
        value = stored.get(row['id'])
        row['enabled'] = bool(row['installed'] and value is not False) if value is None else bool(value)
        row['ready'] = bool(row['installed'] and row['enabled'])
    return rows


def state(root):
    rows = _enabled(root, detect())
    return {'agents': rows, 'installed': sum(1 for r in rows if r['installed']),
            'enabled': sum(1 for r in rows if r['ready'])}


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
