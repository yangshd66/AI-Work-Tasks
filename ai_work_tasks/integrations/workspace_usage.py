"""Real quota readings for the agents that publish them (same endpoints their own CLIs use).

Antumi reads a tool's usage from the vendor's usage endpoint with the token the tool itself
stored on this machine. We do the same, with the same limits:

* **Codex** — ``~/.codex/auth.json`` → ``GET chatgpt.com/backend-api/wham/usage``. ChatGPT sign-ins
  answer a 5-hour (``primary_window``) and a weekly (``secondary_window``) window; an API-key
  sign-in has no windows.
* **Cursor** — keychain ``cursor-access-token`` (or ``~/.cursor/auth.json``) → Connect RPC
  ``GetCurrentPeriodUsage`` on ``api2.cursor.sh``. One billing period, ``totalPercentUsed``.
* **Claude Code** — the OAuth credentials in the login keychain / ``.credentials.json`` →
  ``GET api.anthropic.com/api/oauth/usage``. Only a subscription sign-in has windows; an
  ``sk-ant-…`` API key has none, which is reported as a reason rather than as 0 %.
* WorkBuddy / CodeBuddy keep their tokens encrypted in the app's own store, so their usage stays
  a number the user enters by hand — nothing here ever invents a quota.

Every reading is cached per agent for a few minutes (``TTL``) because the state endpoint is polled.
Tokens never leave the process: only the parsed windows and the plan name are returned.
"""
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

TIMEOUT = 12
TTL = 180
_CACHE = {}  # agent -> (timestamp, reading)

CODEX_USAGE_URL = 'https://chatgpt.com/backend-api/wham/usage'
CURSOR_DASHBOARD_URL = 'https://api2.cursor.sh/aiserver.v1.DashboardService'
CLAUDE_USAGE_URL = 'https://api.anthropic.com/api/oauth/usage?cedar_ember=1'
CLAUDE_KEYCHAIN_SERVICE = 'Claude Code-credentials'
CURSOR_KEYCHAIN = ('cursor-access-token', 'cursor-user')

# Window kinds the front end knows. ``session`` is the vendor's 5-hour pool.
KIND_BY_MINUTES = ((300, 'session'), (1440, 'daily'), (10080, 'weekly'), (43200, 'monthly'))


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _clamp(percent):
    return max(0.0, min(100.0, round(percent, 1)))


def _kind(minutes, fallback):
    for size, kind in KIND_BY_MINUTES:
        if minutes is not None and abs(minutes - size) <= 1:
            return kind
    return fallback


def _reset(value):
    """Epoch seconds / millis / ISO string → ISO string in local time, or ''."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            seconds = value / 1000 if value > 10_000_000_000 else value
            return time.strftime('%Y-%m-%d %H:%M', time.localtime(seconds))
        if isinstance(value, str) and value.strip():
            text = value.strip()
            if text.isdigit():
                return _reset(int(text))
            return text[:16].replace('T', ' ')
    except (OverflowError, OSError, ValueError):
        pass
    return ''


def _window(kind, percent, seconds, resets):
    percent = _num(percent)
    if percent is None:
        return None
    minutes = seconds / 60 if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else None
    return dict(kind=_kind(minutes, kind), used_percent=_clamp(percent), reset_at=_reset(resets))


def _get(url, headers, body=None):
    data = json.dumps(body).encode() if body is not None else None
    head = {'Accept': 'application/json', 'User-Agent': 'ai-work-tasks', **headers}
    if data is not None:
        head['Content-Type'] = 'application/json'
    request = urllib.request.Request(url, data=data, headers=head, method='POST' if data is not None else 'GET')
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode('utf-8'))


def _keychain(service, account=''):
    try:
        args = ['security', 'find-generic-password', '-s', service]
        if account:
            args += ['-a', account]
        result = subprocess.run(args + ['-w'], capture_output=True, text=True, timeout=6, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def _read_json(path):
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _done(agent, windows, plan='', reason=''):
    return dict(agent=agent, windows=[w for w in windows if w], plan=str(plan or ''),
                reason=str(reason or ''), fetched_at=int(time.time()))


# ----------------------------------------------------------------------------- Codex
def codex(home=None):
    root = Path(home) if home else Path.home()
    auth = _read_json(root / '.codex' / 'auth.json')
    if not isinstance(auth, dict):
        return _done('codex', [], reason='未登录')
    tokens = auth.get('tokens') if isinstance(auth.get('tokens'), dict) else {}
    if not tokens.get('access_token'):
        # API-key sign-in: there is no plan quota to read, which is not an error.
        return _done('codex', [], reason='API Key 登录没有额度窗口')
    headers = {'Authorization': 'Bearer ' + str(tokens['access_token']), 'User-Agent': 'codex-cli',
               'OpenAI-Beta': 'codex-1', 'originator': 'Codex Desktop'}
    if tokens.get('account_id'):
        headers['ChatGPT-Account-Id'] = str(tokens['account_id'])
    try:
        body = _get(CODEX_USAGE_URL, headers)
    except (urllib.error.URLError, OSError, ValueError) as error:
        return _done('codex', [], reason=f'读取失败：{_short(error)}')
    limit = body.get('rate_limit') if isinstance(body, dict) else None
    limit = limit if isinstance(limit, dict) else {}
    primary, secondary = limit.get('primary_window') or {}, limit.get('secondary_window') or {}
    windows = [_window('session', primary.get('used_percent'), primary.get('limit_window_seconds'), primary.get('reset_at')),
               _window('weekly', secondary.get('used_percent'), secondary.get('limit_window_seconds'), secondary.get('reset_at'))]
    return _done('codex', windows, plan=body.get('plan_type') if isinstance(body, dict) else '')


# ----------------------------------------------------------------------------- Cursor
def cursor(home=None):
    token = _keychain(*CURSOR_KEYCHAIN) if _darwin() else ''
    if not token:
        root = Path(home) if home else Path.home()
        auth = _read_json(root / '.cursor' / 'auth.json')
        token = str(auth.get('accessToken') or '') if isinstance(auth, dict) else ''
    if not token:
        return _done('cursor', [], reason='未登录')
    headers = {'Authorization': 'Bearer ' + token, 'Connect-Protocol-Version': '1'}
    try:
        body = _get(CURSOR_DASHBOARD_URL + '/GetCurrentPeriodUsage', headers, body={})
    except (urllib.error.URLError, OSError, ValueError) as error:
        return _done('cursor', [], reason=f'读取失败：{_short(error)}')
    body = body if isinstance(body, dict) else {}
    usage = body.get('planUsage') if isinstance(body.get('planUsage'), dict) else {}
    start, end = _num(body.get('billingCycleStart')), _num(body.get('billingCycleEnd'))
    seconds = (end - start) / 1000 if start is not None and end is not None and end > start else None
    windows = [_window('monthly', usage.get('totalPercentUsed'), seconds, body.get('billingCycleEnd'))]
    return _done('cursor', windows)


# ----------------------------------------------------------------------------- Claude Code
def claude(home=None):
    raw = _keychain(CLAUDE_KEYCHAIN_SERVICE) if _darwin() else ''
    if not raw:
        root = Path(home) if home else Path.home()
        path = root / '.claude' / '.credentials.json'
        raw = path.read_text(encoding='utf-8') if path.is_file() else ''
    try:
        credentials = json.loads(raw) if raw else None
    except ValueError:
        credentials = None
    oauth = credentials.get('claudeAiOauth') if isinstance(credentials, dict) else None
    if not isinstance(oauth, dict) or not oauth.get('accessToken'):
        # Signed in with an API key (or a keychain item the CLI keeps under another name):
        # no subscription quota exists, so say so instead of showing 0 %.
        return _done('claude', [], reason='API Key 登录没有额度窗口')
    headers = {'Authorization': 'Bearer ' + str(oauth['accessToken']), 'anthropic-beta': 'oauth-2025-04-20',
               'User-Agent': 'claude-cli/2.1.0 (external, cli)'}
    try:
        body = _get(CLAUDE_USAGE_URL, headers)
    except (urllib.error.URLError, OSError, ValueError) as error:
        return _done('claude', [], reason=f'读取失败：{_short(error)}')
    body = body if isinstance(body, dict) else {}
    five, seven = body.get('five_hour') or {}, body.get('seven_day') or {}
    windows = [_window('session', five.get('utilization'), 300 * 60, five.get('resets_at')),
               _window('weekly', seven.get('utilization'), 10080 * 60, seven.get('resets_at'))]
    return _done('claude', windows, plan=oauth.get('subscriptionType') or '')


# ----------------------------------------------------------------------------- entry point
READERS = {'codex': codex, 'cursor': cursor, 'claude': claude}
UNSUPPORTED = {
    'workbuddy': 'WorkBuddy 的登录凭据由其应用加密保存，无法读取额度；可点「记录用量」手动填写。',
    'codebuddy': 'CodeBuddy 不提供可读取的额度接口；可点「记录用量」手动填写。',
    'dsh': '该工具不提供可读取的额度接口；可点「记录用量」手动填写。',
}


def _darwin():
    import sys
    return sys.platform == 'darwin'


def _short(error):
    text = str(getattr(error, 'reason', None) or error)
    return text[:80]


def cached(agent):
    """The last reading for ``agent`` without touching the network (or '' when there is none)."""
    hit = _CACHE.get(agent)
    if hit:
        return dict(hit[1])
    if agent in READERS:
        return dict(agent=agent, windows=[], plan='', reason='', fetched_at=0)
    return dict(agent=agent, windows=[], plan='', reason=UNSUPPORTED.get(agent, '该工具不提供可读取的额度接口。'), fetched_at=0)


def reading(agent, home=None, force=False):
    """Return the agent's usage reading (cached ``TTL`` seconds unless ``force``)."""
    reader = READERS.get(agent)
    if not reader:
        return dict(agent=agent, windows=[], plan='', reason=UNSUPPORTED.get(agent, '该工具不提供可读取的额度接口。'), fetched_at=0)
    cached = _CACHE.get(agent)
    if cached and not force and time.time() - cached[0] < TTL:
        return cached[1]
    try:
        result = reader(home)
    except Exception as error:  # noqa: BLE001 - a usage probe must never break the page
        result = _done(agent, [], reason=f'读取失败：{str(error)[:80]}')
    _CACHE[agent] = (time.time(), result)
    return result


def invalidate(agent=None):
    if agent:
        _CACHE.pop(agent, None)
    else:
        _CACHE.clear()
