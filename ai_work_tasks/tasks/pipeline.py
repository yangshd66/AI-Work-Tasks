"""Automation pipeline: zentao sync, review gate, Feishu webhook publish.

The pipeline automates reading and delivery. The human review step is a
mandatory gate: nothing is ever published without an explicit confirm action
recorded on this device. Publishing targets a Feishu custom-bot webhook that
the user configures in 连接设置; the webhook URL never leaves the device.
"""
import json
import re
from urllib import request as url_request
from urllib.error import HTTPError, URLError

from ai_work_tasks.runtime import atomic, configuration, json_text, now
from ai_work_tasks.tasks.work_tasks import clean

STEPS = ('sync', 'ai', 'review', 'publish')
LIMIT_PUBLISH = 200


def pipeline_store(root):
    return root / 'pipeline.json'


def read_state(root):
    try:
        state = json.loads(pipeline_store(root).read_text(encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault('history', [])
    state.setdefault('webhook', '')
    return state


def save_state(root, state):
    state['history'] = state['history'][:LIMIT_PUBLISH]
    atomic(pipeline_store(root), json_text(state))


def webhook_of(root):
    return configuration(root).get('feishu_webhook', '')


def save_webhook(root, url):
    url = (url or '').strip()
    if url:
        if not re.fullmatch(r'https://open\.feishu\.cn/open-apis/bot/v2/hook/[\w-]{10,}',
                            url):
            raise ValueError('请填写飞书自定义机器人 Webhook 地址（open.feishu.cn/open-apis/bot/v2/hook/…）。')
    cfg = configuration(root)
    cfg['feishu_webhook'] = url
    atomic(root / 'local.json', json_text(cfg))


def card(title, lines, color='green'):
    return {
        'msg_type': 'interactive',
        'card': {
            'config': {'wide_screen_mode': True},
            'header': {
                'template': color,
                'title': {'tag': 'plain_text', 'content': title[:60]},
            },
            'elements': [
                {'tag': 'div', 'text': {'tag': 'lark_md', 'content': line[:800]}}
                for line in lines[:12]
            ] + [{'tag': 'note', 'elements': [
                {'tag': 'plain_text', 'content': 'AI Work · 本机工作台 ' + now().strftime('%m-%d %H:%M')}]}],
        },
    }


def publish(root, title, lines, color='green'):
    url = webhook_of(root)
    if not url:
        raise ValueError('尚未配置飞书 Webhook。请在连接设置中填写机器人地址。')
    payload = json.dumps(card(title, lines, color), ensure_ascii=False).encode('utf-8')
    req = url_request.Request(url, data=payload, headers={'Content-Type': 'application/json'})
    try:
        with url_request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode('utf-8'))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
        raise ValueError('飞书 Webhook 发送失败，请检查机器人地址与网络。') from error
    if result.get('code') not in (0, None):
        raise ValueError('飞书返回错误：' + str(result.get('msg', ''))[:200])
    return result


def record(state, step, text, extra=None):
    state['history'].insert(0, dict(
        step=step, text=text[:400], time=now().isoformat(timespec='seconds'), **(extra or {})))
    del state['history'][LIMIT_PUBLISH:]


def digest_tasks(workspace_obj):
    """Collect board numbers from workspace state without leaking credentials."""
    local = workspace_obj.read()
    data = workspace_obj.store.read()
    active, review, released = 0, 0, 0
    for key, (week, task) in workspace_obj.records(local, data).items():
        work = task.get('workspace', {})
        if work.get('archived'):
            continue
        active += 1
        if work.get('stage') in ('release', 'done'):
            released += 1
        if work.get('pending_review'):
            review += 1
    return {'active': active, 'review': review, 'released': released}


def draft_lines(workspace_obj, today):
    """Rule-based daily digest assembled from local worklogs and tasks.

    No external model is involved: lines are assembled from data already on this
    device, and every line still goes through the human review gate.
    """
    local = workspace_obj.read()
    data = workspace_obj.store.read()
    records = workspace_obj.records(local, data)
    names = {task.get('id'): (task.get('name') or task.get('workspace', {}).get('name') or '未命名任务')
             for _, task in records.values()}
    logs = [log for bucket in data.values() if isinstance(bucket, dict)
            for log in bucket.get('logs', {}).values() if log.get('date') == today]
    lines = []
    if logs:
        total = round(sum(log['hours'] for log in logs), 1)
        lines.append(f'今日工时 {total:g} 小时 · {len(logs)} 条记录')
        for log in sorted(logs, key=lambda item: -item['hours'])[:6]:
            work = re.sub(r'\s+', ' ', str(log.get('work', ''))).strip()[:80]
            lines.append(f"{names.get(log.get('task_id'), '任务')}：{work or '已投入工时'}（{log['hours']:g} 小时）")
    else:
        lines.append('今日尚未填写工时，请在「每日工时」补录。')
    doing, waiting, review, release = [], 0, 0, 0
    for _, task in records.values():
        work = task.get('workspace', {})
        if work.get('archived'):
            continue
        waiting += 1
        if task.get('status') == 'doing':
            doing.append(names.get(task.get('id'), '未命名任务'))
        if work.get('pending_review'):
            review += 1
        if work.get('stage') == 'release':
            release += 1
    if doing:
        lines.append(f'进行中 {len(doing)} 项：' + '、'.join(doing[:5]) + ('等' if len(doing) > 5 else ''))
    lines.append(f'待发布 {release} 项，待审核 {review} 项，进行中共 {waiting} 项任务。')
    return lines[:12]
