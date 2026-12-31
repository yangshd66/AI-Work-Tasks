"""Explicit opt-in ranking. Never give the model record text, identity or navigation parameters."""
from datetime import date
import json
from uuid import uuid4

from ai_work_tasks.application import work_inbox


def _choices(service, body):
    view = work_inbox.action(service, 'requirements-inbox', {})
    # A due-date warning and an action can refer to the very same task.
    unique = {}
    for item in view['items']:
        if item['kind'] in ('todo', 'confirm', 'risk') and item['target'] != 'sync':
            day = item['time'] if item['target'] == 'hours' else ''
            unique.setdefault((item['target'], item['key'], day), item)
        if len(unique) == 12:
            break
    items = list(unique.values())
    if not items or body.get('token') != view['token'] or body.get('ids') != [i['id'] for i in items]:
        raise FileExistsError('待办已变化，请重新读取。')
    today = date.fromisoformat(view['today'])
    facts = []
    for index, item in enumerate(items, 1):
        try:
            days = (date.fromisoformat(item['due']) - today).days
        except ValueError:
            days = None
        facts.append(dict(index=index, kind=item['kind'], target=item['target'],
                          priority=item['priority'], days=days))
    return items, facts


def action(service, body):
    items, facts = _choices(service, body)
    runner = service.ws._summary_runner({'use_cli_default': True})
    if runner is None:
        raise ValueError('未启用可用的 Codex，请按工作台建议处理。')
    prompt = ('仅依据下列匿名数据，选出最值得优先处理的一项。priority 越小越紧急，days 是距到期天数，'
              '负数为逾期，null 为未知。兼顾待确认交接与阻塞风险。不要推断未提供的事实。'
              '只返回一个 JSON 对象，index 为原序号，reason 用一句简短中文说明排序理由，不超过 80 字。\n'
              + json.dumps(facts, ensure_ascii=False))
    try:
        result = json.loads(runner('inbox-' + uuid4().hex, prompt))
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError('本次排序不可用，请按工作台建议处理。') from None
    index = result.get('index') if isinstance(result, dict) else None
    reason = result.get('reason') if isinstance(result, dict) else None
    if (type(index) is not int or not 1 <= index <= len(items)
            or not isinstance(reason, str) or not 0 < len(reason.strip()) <= 100):
        raise ValueError('排序结果不完整，请按工作台建议处理。')
    current, latest = _choices(service, body)
    if facts != latest:
        raise FileExistsError('待办已变化，请重新读取。')
    return dict(id=current[index - 1]['id'], reason=reason.strip())
