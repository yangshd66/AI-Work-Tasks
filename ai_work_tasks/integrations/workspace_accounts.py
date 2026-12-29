"""Model / tool accounts bound on this device (one place per agent, with quota awareness).

Each external agent (Codex, Claude Code, Cursor, DeepSeek Harness, CodeBuddy, WorkBuddy) uses its
own login on disk; here we record which account(s) the user bound to it, which one is active, and
whether to switch to the next account when the current one has used up its quota. Custom
OpenAI-compatible providers can also be registered with a base URL + model + API key; the key is
stored in the system keyring (never returned to the browser).

Usage percentages come from two places: a **live reading** from the vendor's usage endpoint
(``workspace_usage`` — Codex, Cursor, Claude Code subscriptions; cached for a few minutes), or a
number the user entered by hand for tools that publish nothing. This module never invents a quota.
"""
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from ai_work_tasks.runtime import atomic, configuration, json_text, now
from ai_work_tasks.core.workspace_connections import forget_secret
from ai_work_tasks.integrations import workspace_agents as agents
from ai_work_tasks.integrations import workspace_usage

# Built-in agents (their login lives in the tool's own config) plus one custom provider type.
AGENT_IDS = tuple(item['id'] for item in agents.AGENTS) + ('custom',)
AGENT_NAMES = {**{item['id']: item['name'] for item in agents.AGENTS}, 'custom': '自定义模型'}
CUSTOM_FIELDS = ('base_url', 'api_key', 'model')
_PRIMED = False  # whether the startup usage refresh has been scheduled in this process


def _store(root):
    cfg = configuration(root)
    block = cfg.get('accounts')
    if not isinstance(block, dict):
        block = {}
    items = [dict(row) for row in block.get('items', []) if isinstance(row, dict) and row.get('id')]
    active = dict(block.get('active') or {}) if isinstance(block.get('active'), dict) else {}
    return cfg, dict(version=1, items=items, active=active, autoSwitch=bool(block.get('autoSwitch')))


def _save(root, cfg, block):
    cfg['accounts'] = block
    atomic(root / 'local.json', json_text(cfg))


def _keyring_name(ident):
    return 'AI Work Tasks/account/' + ident


def _set_secret(ident, secret, label):
    try:
        from ai_work_tasks.core.workspace_connections import vault
        vault().set_password(_keyring_name(ident), label or ident, secret)
        forget_secret('account')
    except Exception as error:
        raise ValueError('无法写入系统凭据库，请检查授权后重试（或先不填写 API Key）。') from error


def _drop_secret(ident):
    try:
        from ai_work_tasks.core.workspace_connections import vault
        vault().delete_password(_keyring_name(ident), '')
        forget_secret('account')
    except Exception:
        pass


def _live_for(agent, row_email, current):
    """The vendor reading a bound row may show. Only the account signed in on this machine right
    now has one; a row naming another e-mail (or any row, when the tool is signed out) shows
    「未获取」for live usage and keeps whatever manual number it carries."""
    if agent == 'custom':
        return None
    if not current:
        return workspace_usage.cached(agent, '')
    if row_email and row_email != current:
        return dict(agent=agent, windows=[], plan='', reason='', status='never', status_label='尚未获取额度',
                    fetched_at=0, stale=False)
    return workspace_usage.cached(agent, current)


# Accounts of these tools are switched by the tool's own ``login`` command (it rewrites the
# credential file); nothing here can sign a different account in on its behalf.
CLI_LOGIN_AGENTS = ('codex', 'claude', 'cursor')


def identity_match(agent, row_email, current):
    """Whether a bound row names the account the tool is signed in as right now.

    ``True`` only when both sides are known and equal. ``False`` when the row names another
    account. ``None`` when it cannot be verified: the tool is signed out, the row carries no
    e-mail, or the tool publishes no stable identity (DeepSeek Harness, CodeBuddy).
    """
    if agent == 'custom':
        return True
    row_email = str(row_email or '').strip().lower()
    if not row_email or not current:
        return None
    return row_email == str(current).strip().lower()


def _public(row, block, meta):
    ident = row['id']
    agent = row.get('agent', 'custom')
    info = meta.get(agent, {}) if agent != 'custom' else {}
    usage = row.get('usage') if isinstance(row.get('usage'), dict) else {}
    percent = usage.get('percent')
    if not isinstance(percent, (int, float)) or isinstance(percent, bool):
        percent = None
    else:
        percent = max(0, min(100, int(round(percent))))
    current = meta.get('_identity', {}).get(agent, '')
    email = str(row.get('email') or '').strip().lower()
    live = _live_for(agent, email, current)
    matched = identity_match(agent, email, current)
    return dict(id=ident, agent=agent, agent_name=AGENT_NAMES.get(agent, agent),
                label=str(row.get('label') or ''),
                email=str(row.get('email') or ''), plan=str(row.get('plan') or ''),
                model=str(row.get('model') or ''), base_url=str(row.get('base_url') or ''),
                has_key=bool(row.get('has_key')), created_at=str(row.get('created_at') or ''),
                active=block.get('active', {}).get(agent) == ident,
                login=str(info.get('login') or 'unknown') if agent != 'custom' else ('in' if row.get('has_key') else 'out'),
                login_account=str(info.get('login_account') or '') if agent != 'custom' else str(row.get('email') or ''),
                usage=dict(percent=percent, reset_at=str(usage.get('reset_at') or ''),
                           updated_at=str(usage.get('updated_at') or '')),
                live=live,
                # Which account the tool itself is signed in as, and whether this row is it.
                identity=str(current or ''), identity_match=matched,
                note=('本机工具登录' if agent != 'custom' else 'API Key 存于系统凭据库'))


def state(root):
    _cfg, block = _store(root)
    rows = block['items']
    meta = {}
    # Which account of each tool is signed in right now (e-mail / stable id): live readings are
    # keyed by it, so two bound rows of one tool never show each other's numbers.
    identities = {}
    for agent in AGENT_IDS:
        if agent == 'custom':
            continue
        meta[agent] = agents.account_meta(agent)
        identities[agent] = workspace_usage.identity(agent) if meta[agent].get('login') == 'in' else ''
    meta['_identity'] = identities
    for row in rows:
        if row.get('agent') and row['agent'] not in meta:
            meta[row['agent']] = agents.account_meta(row['agent'])
    items = [_public(row, block, meta) for row in rows]
    groups = []
    standalone = []
    for agent in AGENT_IDS:
        mine = [item for item in items if item['agent'] == agent]
        info = meta.get(agent, {})
        login = str(info.get('login') or 'unknown')
        login_account = str(info.get('login_account') or '')
        # Antumi-style: every built-in agent gets its own group with「添加账号」, even when
        # nothing is bound yet. A tool that is already signed in on this machine shows a
        # synthetic「当前 · 已登录」card (from the tool's own login record) so the user sees
        # the account, can「重新登录」or「改名」(which creates a bound row) — instead of the
        # agent silently disappearing from this page.
        virtual = None
        live = _live_for(agent, '', identities.get(agent, ''))
        if agent != 'custom' and not mine and login == 'in':
            ident = identities.get(agent, '')
            virtual = dict(id='', agent=agent, agent_name=AGENT_NAMES.get(agent, agent),
                           label=ident or login_account or AGENT_NAMES.get(agent, agent),
                           email=ident or login_account,
                           plan=(live or {}).get('plan') or '',
                           model='', base_url='', has_key=False, created_at='', active=True,
                           login='in', login_account=login_account or ident,
                           usage=dict(percent=None, reset_at='', updated_at=''), live=live,
                           note='本机工具登录', virtual=True)
            mine = [virtual]
            items.append(virtual)
            standalone.append(dict(id=agent, name=AGENT_NAMES.get(agent, agent),
                                   login_account=login_account or identities.get(agent, '')))
        groups.append(dict(id=agent, name=AGENT_NAMES.get(agent, agent),
                           login=login, login_account=login_account or identities.get(agent, ''),
                           identity=identities.get(agent, ''),
                           login_cmd=str(info.get('login_cmd') or ''),
                           login_hint=str(info.get('login_hint') or ''),
                           login_exec=agent in ('codex', 'claude', 'cursor'),
                           docs=str(info.get('docs') or ''),
                           active=str(block['active'].get(agent) or ''),
                           virtual=bool(virtual),
                           accounts=[item['id'] for item in mine if item['id']]))
    return dict(accounts=items, groups=groups, standalone=standalone, active=block['active'],
                autoSwitch=block['autoSwitch'], agent_ids=list(AGENT_IDS),
                agent_names=AGENT_NAMES)


def secret(root, ident):
    """Read a stored custom-model API key for an internal caller. Never sent to the browser."""
    try:
        from ai_work_tasks.core.workspace_connections import vault
        return vault().get_password(_keyring_name(ident), '') or ''
    except Exception:  # noqa: BLE001 - a missing key is a normal state
        return ''


def active_account(root, agent):
    _cfg, block = _store(root)
    ident = block['active'].get(agent)
    row = next((r for r in block['items'] if r['id'] == ident and r.get('agent') == agent), None)
    return dict(row) if row else None


def save(root, body):
    cfg, block = _store(root)
    ident = str(body.get('id') or '').strip()
    agent = str(body.get('agent') or '').strip()
    if agent not in AGENT_IDS:
        raise ValueError('请选择有效的账号类型。')
    label = str(body.get('label') or '').strip()[:80]
    email = str(body.get('email') or '').strip()[:160]
    plan = str(body.get('plan') or '').strip()[:60]
    model = str(body.get('model') or '').strip()[:120]
    base_url = str(body.get('base_url') or '').strip()[:300]
    api_key = body.get('api_key')
    old = next((r for r in block['items'] if r['id'] == ident), None) if ident else None
    if old and old.get('agent') != agent:
        raise ValueError('不能更改已保存账号的类型，请新建一个账号。')
    if old and not ident:
        raise ValueError('账号标识无效。')
    if agent == 'custom':
        if not label:
            raise ValueError('请填写账号名称。')
        if base_url:
            url = urlsplit(base_url)
            if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
                raise ValueError('请填写有效的 API 地址（http/https，不要在地址里包含凭据）。')
            base_url = base_url.rstrip('/')
        else:
            raise ValueError('请填写 API 地址。')
        if not model:
            raise ValueError('请填写模型名称。')
        if api_key is not None and (not isinstance(api_key, str) or '\0' in api_key or len(api_key) > 4000):
            raise ValueError('请检查 API Key 格式。')
    else:
        if not label:
            label = AGENT_NAMES[agent]
    if ident:
        row = next((r for r in block['items'] if r['id'] == ident), None)
        if not row:
            raise ValueError('账号不存在，请刷新。')
    else:
        ident = uuid.uuid4().hex[:12]
        row = dict(id=ident, agent=agent, created_at=now().isoformat(timespec='seconds'),
                   usage={'percent': None, 'reset_at': '', 'updated_at': ''})
        block['items'].append(row)
    row.update(agent=agent, label=label, email=email, plan=plan,
               model=model if agent == 'custom' else (model or ''), base_url=base_url,
               updated_at=now().isoformat(timespec='seconds'))
    secret = api_key.strip() if isinstance(api_key, str) else ''
    if secret:
        _set_secret(ident, secret, label)
        row['has_key'] = True
    if agent != 'custom':
        row.pop('base_url', None)
    # First account of an agent becomes its active one.
    if not block['active'].get(agent):
        block['active'][agent] = ident
    _save(root, cfg, block)
    return ident


def _materialise(block, agent):
    """Turn the tool's own login into a bound row (id '') so it can carry a name / usage."""
    row = next((r for r in block['items'] if r['id'] == '' and r.get('agent') == agent), None)
    if row is None:
        row = dict(id=uuid.uuid4().hex[:12], agent=agent, created_at=now().isoformat(timespec='seconds'),
                   email=agents.account_meta(agent).get('login_account') or '', plan='', model='', base_url='',
                   usage={'percent': None, 'reset_at': '', 'updated_at': ''})
        row['label'] = AGENT_NAMES.get(agent, agent)
        block['items'].append(row)
        if not block['active'].get(agent):
            block['active'][agent] = row['id']
    return row


def rename(root, ident, label, agent=''):
    """Change only the display name of an account (Antumi「改名」). An empty ``ident`` means
    the tool's own login card: materialise it into a bound row first."""
    ident = str(ident or '').strip()
    label = str(label or '').strip()[:80]
    if not label:
        raise ValueError('请填写账号名称。')
    cfg, block = _store(root)
    if not ident:
        agent = str(agent or '').strip()
        if agent not in AGENT_IDS or agent == 'custom':
            raise ValueError('账号不存在，请刷新。')
        row = _materialise(block, agent)
    else:
        row = next((r for r in block['items'] if r['id'] == ident), None)
        if not row:
            raise ValueError('账号不存在，请刷新。')
    row['label'] = label
    row['updated_at'] = now().isoformat(timespec='seconds')
    _save(root, cfg, block)


def update_usage(root, body):
    """Record a manually measured monthly usage (0–100%) and when the quota resets."""
    cfg, block = _store(root)
    ident = str(body.get('id') or '').strip()
    if not ident:
        agent = str(body.get('agent') or '').strip()
        if agent not in AGENT_IDS or agent == 'custom':
            raise ValueError('账号不存在，请刷新。')
        row = _materialise(block, agent)
    else:
        row = next((r for r in block['items'] if r['id'] == ident), None)
    if not row:
        raise ValueError('账号不存在，请刷新。')
    raw = body.get('percent')
    if raw in (None, ''):
        percent = None
    else:
        try:
            percent = int(round(float(raw)))
        except (TypeError, ValueError) as error:
            raise ValueError('请填写 0–100 的已用百分比。') from error
        if percent < 0 or percent > 100:
            raise ValueError('已用百分比需在 0–100 之间。')
    reset_at = str(body.get('reset_at') or '').strip()[:40]
    if reset_at and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', reset_at):
        raise ValueError('重置日期格式为 YYYY-MM-DD。')
    row['usage'] = dict(percent=percent, reset_at=reset_at, updated_at=now().isoformat(timespec='seconds'))
    _save(root, cfg, block)


def remove(root, ident):
    cfg, block = _store(root)
    row = next((r for r in block['items'] if r['id'] == ident), None)
    if not row:
        raise ValueError('账号不存在，请刷新。')
    block['items'] = [r for r in block['items'] if r['id'] != ident]
    for agent, current in list(block['active'].items()):
        if current == ident:
            nxt = next((r['id'] for r in block['items'] if r.get('agent') == agent), '')
            if nxt:
                block['active'][agent] = nxt
            else:
                block['active'].pop(agent, None)
    if row.get('has_key'):
        _drop_secret(ident)
    _save(root, cfg, block)


def use(root, ident):
    """Make a bound row the account the workbench uses for its tool.

    For a tool whose sign-in lives in its own credential file (Codex, Claude Code, Cursor),
    「设为当前」only records a preference: the CLI keeps answering as whoever is signed in
    on this machine. To avoid a pretend switch, the row must be the account the tool is
    actually signed in as; anything else is refused with the way to really change accounts
    (the tool's own login command), and custom providers switch freely.
    """
    cfg, block = _store(root)
    row = next((r for r in block['items'] if r['id'] == ident), None)
    if not row:
        raise ValueError('账号不存在，请刷新。')
    agent = row.get('agent', 'custom')
    if agent != 'custom':
        info = agents.account_meta(agent)
        current = workspace_usage.identity(agent) if info.get('login') == 'in' else ''
        matched = identity_match(agent, row.get('email'), current)
        if matched is not True:
            name = AGENT_NAMES.get(agent, agent)
            if matched is None:
                raise ValueError(f'无法确认 {name} 当前登录的是哪个账号，不能切换。请先用「重新登录」登录要使用的账号，'
                                 '并在此账号里填写与之一致的邮箱。')
            raise ValueError(f'{name} 当前登录的是「{current}」，本程序不能代替工具切换登录身份。'
                             f'请先用「重新登录」登录「{row.get("email")}」，再设为当前。')
    block['active'][row['agent']] = ident
    _save(root, cfg, block)


def set_auto_switch(root, value):
    if not isinstance(value, bool):
        raise ValueError('请检查自动切换开关。')
    cfg, block = _store(root)
    block['autoSwitch'] = value
    _save(root, cfg, block)


def prime(root):
    """Refresh the usage of every tool that is signed in right now (application start).

    Reads the vendor once per tool for the account actually signed in; signed-out tools are
    skipped, not probed. Never raises: the next page load shows whatever was cached.
    """
    for agent in workspace_usage.READERS:
        try:
            if agents.account_meta(agent).get('login') != 'in':
                continue
            workspace_usage.reading(agent, workspace_usage.identity(agent), force=True)
        except Exception:  # noqa: BLE001 - a startup probe must never break the app
            continue


def start_prime(root):
    """Run ``prime`` in the background once per process; repeated calls are cheap no-ops."""
    global _PRIMED
    if _PRIMED:
        return
    _PRIMED = True

    def run():
        prime(Path(root))

    threading.Thread(target=run, name='accounts-prime', daemon=True).start()


def action(root, name, body):
    if name == 'accounts-state':
        return state(root)
    if name == 'accounts-prime':
        # The front end asks for this once after the page loads; the vendor readings then
        # fill in without waiting for a visit to Settings → 账号.
        start_prime(root)
        return state(root)
    if name == 'account-save':
        save(root, body)
        return state(root)
    if name == 'account-usage':
        update_usage(root, body)
        return state(root)
    if name == 'account-rename':
        rename(root, body.get('id'), body.get('label'), body.get('agent'))
        return state(root)
    if name == 'account-delete':
        remove(root, str(body.get('id') or ''))
        return state(root)
    if name == 'account-use':
        use(root, str(body.get('id') or ''))
        return state(root)
    if name == 'accounts-autoswitch':
        set_auto_switch(root, body.get('enabled'))
        return state(root)
    if name == 'account-usage-refresh':
        # Ask the vendor for fresh numbers (one agent, or every agent we can read), for the
        # account signed in right now. A tool that is not signed in is skipped, not probed.
        wanted = str(body.get('agent') or '').strip()
        for agent in ([wanted] if wanted else list(workspace_usage.READERS)):
            if agent in workspace_usage.READERS:
                workspace_usage.reading(agent, workspace_usage.identity(agent), force=True)
        return state(root)
    raise ValueError('账号操作不存在。')
