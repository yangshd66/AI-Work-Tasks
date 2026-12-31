"""Explicit opt-in ranking. Never give the model record text, identity or navigation parameters."""
from datetime import date
import json
from uuid import uuid4

from ai_work_tasks.application import work_inbox
from ai_work_tasks.domain.personal_plan import FLAGS


def _legacy_candidates(view):
    # Older clients do not supply a plan filter and use the original inbox order.
    unique = {}
    for item in view['items']:
        if item['kind'] in ('todo', 'confirm', 'risk') and item['target'] != 'sync':
            day = item['time'] if item['target'] == 'hours' else ''
            unique.setdefault((item['target'], item['key'], day), item)
        if len(unique) == 12:
            break
    return list(unique.values())


def _choices(service, body):
    view = work_inbox.action(service, 'requirements-inbox', {})
    if 'plan_filter' in body:
        selected = body['plan_filter']
        if selected not in ('all', *FLAGS):
            raise ValueError('请选择有效的工作分类。')
        plan = [p for p in view['plan'] if selected == 'all' or selected in p['flags']][:12]
        by_id = {item['id']: item for item in view['items']}
        items = [dict(by_id[p['id']], due=p['due'], flags=p['flags']) for p in plan]
    else:
        items = _legacy_candidates(view)
    if not items or body.get('token') != view['token'] or body.get('ids') != [i['id'] for i in items]:
        raise FileExistsError('待办已变化，请重新读取。')
    today = date.fromisoformat(view['today'])
    facts = []
    for index, item in enumerate(items, 1):
        try:
            days = (date.fromisoformat(item['due']) - today).days
        except ValueError:
            days = None
        fact = dict(index=index, kind=item['kind'], target=item['target'], priority=item['priority'], days=days)
        if 'flags' in item:
            fact.update(urgent='urgent' in item['flags'], waiting='waiting' in item['flags'],
                        handoff='handoff' in item['flags'])
        facts.append(fact)
    return items, facts


def action(service, body):
    items, facts = _choices(service, body)
    runner = service.ws._summary_runner({'use_cli_default': True})
    if runner is None:
        raise ValueError('未启用可用的 Codex，请按工作台建议处理。')
    prompt = ('仅依据下列匿名数据，选出最值得优先处理的一项。priority 越小越紧急，days 是距到期天数，'
              '负数为逾期，null 为未知。urgent 表示需优先处理，handoff 表示待本人接手，waiting 表示尚有阻塞。'
              '兼顾交接和时限，优先推荐能立即处理的事项。不要推断未提供的事实。'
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
    if facts != latest or items != current:
        raise FileExistsError('待办已变化，请重新读取。')
    return dict(id=current[index - 1]['id'], reason=reason.strip())
