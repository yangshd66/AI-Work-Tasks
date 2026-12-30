"""AI work summaries and daily / weekly reports, built from real development records.

Two products live here:

* **AI 整理工作成果** — for one task / Bug (or one day), the record is turned into the eight
  sections the user asked for (今日完成、进度说明、变更摘要、Bug 根因与方案、验证结果、未完成及风险、
  交付说明、工时内容). Sections are first filled *deterministically* from the record (facts,
  each with ``sources`` pointing at the events it came from); the model is only asked to rewrite
  what is already there and may not add facts. When no model is configured the deterministic
  text is returned as-is and marked ``engine: 'rules'``.
* **日报 / 周报** — the same facts aggregated over a date range, with written vs. draft hours
  kept apart and every section traceable to the records it was built from.

Summaries are cached by ``domain.development.summary_fingerprint``: an unchanged record returns
the earlier text instead of calling the model again. Drafts persist under ``reports`` of
``禅道任务.json``; nothing is ever sent anywhere by this module.
"""
from datetime import date, timedelta
import json
import re

from ai_work_tasks.domain.development import (DELIVERED, empty_summary, is_verified, report_sections,
                                              summary_fingerprint, work_content_from_record)
from ai_work_tasks.runtime import now

SUMMARY_SECTIONS = ('今日完成工作', '进度说明', '变更摘要', 'Bug 根因与方案', '验证结果', '未完成事项及风险', '交付说明', '工时内容')
MAX_SOURCES = 12


def _sources(events):
    return [{'kind': e['kind'], 'id': e.get('id', ''), 'at': e.get('at', ''), 'title': e.get('title', '')[:120],
             'url': e.get('url', '')} for e in events[:MAX_SOURCES]]


def _section(text, events, state='ok'):
    return {'text': text, 'sources': _sources(events), 'state': state if text else 'empty'}


def _day_events(record, day):
    return [e for e in record.get('events', ()) if str(e.get('at', ''))[:10] == day]


def _strip(subject):
    from ai_work_tasks.domain.development import BUG_REFERENCE, COMMIT_PREFIX, TASK_REFERENCE
    text = COMMIT_PREFIX.sub('', BUG_REFERENCE.sub('', TASK_REFERENCE.sub('', subject or '')))
    return text.strip(' #：:，,')


def rule_summary(record, day=None):
    """Deterministic eight-section summary of ``record`` (optionally limited to ``day``)."""
    events = record.get('events', ())
    scoped = _day_events(record, day) if day else events
    commits = [e for e in scoped if e['kind'] == 'commit']
    mrs = [e for e in scoped if e['kind'] == 'merge_request']
    sessions = [e for e in scoped if e['kind'] == 'session']
    hours = [e for e in scoped if e['kind'] == 'hours']
    notes = [e for e in scoped if e['kind'] == 'note']
    verifications = [e for e in scoped if e['kind'] == 'verification']
    done = list(dict.fromkeys(_strip(e['title']) for e in commits if _strip(e['title'])))
    done += [e['title'] for e in notes if e.get('title')]
    sections = {}
    sections['今日完成工作'] = _section('；'.join(done) if done else '', commits + notes)
    total = record.get('counts', {}).get('commit', 0)
    merged = [e for e in mrs if e.get('delivery') == DELIVERED]
    progress = []
    if commits:
        files = {f for e in commits for f in e.get('files', ())}
        lines = sum(sum((e.get('changes') or {}).values()) for e in commits)
        progress.append(f'本阶段共 {len(commits)} 条提交，涉及 {len(files)} 个文件，增删约 {lines} 行。')
    if merged:
        progress.append('已合并 ' + '、'.join(f'!{e["id"]}' for e in merged[:5]) + '。')
    elif mrs:
        progress.append('有 ' + '、'.join(f'!{e["id"]}' for e in mrs[:5]) + ' 尚未合并。')
    if sessions:
        progress.append(f'期间进行 {len(sessions)} 次 AI 会话。')
    sections['进度说明'] = _section(''.join(progress), commits + mrs + sessions)
    sections['变更摘要'] = _section('；'.join(f'{_strip(e["title"])}（{", ".join(e.get("files", ())[:4])}{" 等" if len(e.get("files", ())) > 4 else ""}）'
                                             for e in commits[:10]), commits)
    bug = record.get('bug') or ''
    fix_notes = [e for e in verifications if e.get('title', '').startswith(('triage', 'fix'))]
    if bug or fix_notes:
        text = (f'Bug #{bug}。' if bug else '') + '；'.join(e['title'] for e in fix_notes[:3])
        sections['Bug 根因与方案'] = _section(text, fix_notes)
    else:
        sections['Bug 根因与方案'] = _section('', [])
    verified = [e for e in verifications if is_verified({'result': e.get('result', '')})]
    unverified = [e for e in verifications if not is_verified({'result': e.get('result', '')})]
    text = ''
    if verified:
        text += '已执行并通过：' + '；'.join(e['title'] for e in verified[:5]) + '。'
    if unverified:
        text += '未执行或结果未知：' + '；'.join(e['title'] for e in unverified[:5]) + '。'
    if not verifications:
        text = '本阶段没有记录到已执行的测试，相关改动标记为「未验证」。'
    sections['验证结果'] = _section(text, verifications, 'ok' if verified else 'unverified')
    pending = record.get('pending') or []
    risks = [p['reason'] + (f'（!{p["id"]}）' if p.get('kind') == 'mr' else f'（{p["id"]}）') for p in pending[:5]]
    if mrs and not merged:
        risks.append('合并请求尚未合并，交付未完成。')
    sections['未完成事项及风险'] = _section('；'.join(risks), mrs, 'warn' if risks else 'empty')
    deliver = ''
    if merged:
        deliver = '已合并：' + '；'.join(f'!{e["id"]} {e.get("title", "")} {e.get("url", "")}' for e in merged[:5])
    elif mrs:
        deliver = '待审阅：' + '；'.join(f'!{e["id"]} {e.get("title", "")} {e.get("url", "")}' for e in mrs[:5])
    else:
        deliver = '尚无合并请求，未交付。'
    sections['交付说明'] = _section(deliver, mrs)
    written = sum(int(e.get('hours') or 0) for e in hours if e.get('status') == 'written')
    draft = sum(int(e.get('hours') or 0) for e in hours if e.get('status') != 'written')
    content = work_content_from_record(record, day) if day else '；'.join(done)
    hour_text = (f'已提交 {written} 小时' if written else '') + ('，' if written and draft else '') + \
                (f'草稿 {draft} 小时' if draft else '') + (f'。内容：{content}' if content else '。')
    sections['工时内容'] = _section(hour_text if (written or draft or content) else '本阶段未记录工时。', hours)
    warnings = []
    if not events:
        warnings.append('没有可整理的研发记录。请先同步禅道、关联代码目录，或人工补充工作说明。')
    if commits and not verifications:
        warnings.append('有代码改动但没有已执行的验证记录，验证结果标记为未验证。')
    return {'sections': {name: sections[name] for name in SUMMARY_SECTIONS}, 'warnings': warnings, 'engine': 'rules'}


PROMPT = '''你是研发工作成果整理助手。下面是从 Git、GitLab、AI 会话和工时记录中提取的事实（JSON）。
请只根据这些事实，把每个小节改写成简洁的中文说明；不要添加事实、不要推测、不要写没有记录的测试结果。
事实为空的小节写「暂无记录」。保留提交号、合并请求编号和链接。输出 JSON：{"sections": {小节名: 文本}, "warnings": []}。
事实：
'''


def model_summary(root, task, record, day=None, *, runner=None):
    """Rewrite the rule summary with the configured model (user-triggered); fall back to rules.

    ``runner`` is ``Runs`` (the existing agent run layer); it is called with a read-only job and
    the result is parsed as JSON. Any failure leaves the deterministic text in place, with a
    warning saying the model was not used.
    """
    rules = rule_summary(record, day)
    if runner is None:
        return dict(rules, warnings=rules['warnings'] + ['未配置 AI 模型，已按规则整理。'])
    payload = {'task': task.get('name', ''), 'day': day, 'sections': {k: v['text'] for k, v in rules['sections'].items()},
               'events': [{'kind': e['kind'], 'at': e.get('at'), 'title': e.get('title'), 'id': e.get('id'),
                           'hours': e.get('hours'), 'state': e.get('state')} for e in record.get('events', ())[:80]]}
    try:
        text = runner(record_key(task), PROMPT + json.dumps(payload, ensure_ascii=False))
        data = json.loads(text)
        rewritten = data.get('sections') if isinstance(data, dict) else None
        if not isinstance(rewritten, dict):
            raise ValueError('模型未返回小节。')
        for name in SUMMARY_SECTIONS:
            value = str(rewritten.get(name, '')).strip()
            if value and value != '暂无记录':
                rules['sections'][name]['text'] = value[:2000]
                rules['sections'][name]['state'] = 'ok'
        return dict(rules, engine='model', warnings=[str(w) for w in (data.get('warnings') or [])][:10])
    except (ValueError, OSError, TypeError, KeyError):
        return dict(rules, warnings=rules['warnings'] + ['AI 整理未成功，已保留按规则整理的结果。'])


def record_key(task):
    return 'summary:' + str(task.get('id') or task.get('key') or 'day')


def cached(root, data, key, fingerprint):
    """Earlier summary for ``key`` when the record has not changed; ``None`` otherwise."""
    entry = ((data.get('summaries') or {}).get(key)) if isinstance(data, dict) else None
    if entry and entry.get('fingerprint') == fingerprint:
        return entry
    return None


def store_summary(data, key, fingerprint, summary, day):
    data.setdefault('summaries', {})[key] = {'fingerprint': fingerprint, 'day': day, 'updated': now().isoformat(timespec='seconds'),
                                             'summary': summary}
    return data['summaries'][key]


# ---- Daily / weekly reports -------------------------------------------------------------

def _hours_split(records):
    written = sum(int(e.get('hours') or 0) for r in records for e in r.get('events', ()) if e['kind'] == 'hours' and e.get('status') == 'written')
    draft = sum(int(e.get('hours') or 0) for r in records for e in r.get('events', ()) if e['kind'] == 'hours' and e.get('status') != 'written')
    return written, draft


def report(root, records, kind, start, end, *, drafts=None):
    """Daily (``kind='daily'``) or weekly report over ``records`` keyed by task key."""
    weekly = kind == 'weekly'
    sections = {}
    scoped = {}
    for key, record in records.items():
        events = [e for e in record.get('events', ()) if start.isoformat() <= str(e.get('at', ''))[:10] <= end.isoformat()]
        if events:
            scoped[key] = dict(record, events=events)
    written, draft = _hours_split(scoped.values())
    commits = [(k, e) for k, r in scoped.items() for e in r['events'] if e['kind'] == 'commit']
    mrs = [(k, e) for k, r in scoped.items() for e in r['events'] if e['kind'] == 'merge_request']
    merged = [(k, e) for k, e in mrs if e.get('delivery') == DELIVERED]
    bugs = {k: r for k, r in scoped.items() if r.get('bug')}
    notes = [(k, e) for k, r in scoped.items() for e in r['events'] if e['kind'] == 'note']

    def by_task(rows):
        return '\n'.join(f'- {scoped[k].get("name", k)}：{_strip(e.get("title", "")) or e.get("title", "")}' for k, e in rows[:40])

    def named(rows):
        return '\n'.join(f'- {scoped[k].get("name", k)}（#{scoped[k].get("task_id", "")}）' for k, e in rows[:40])

    sections['今日完成工作'] = _section(by_task(commits) + ('\n' + by_task(notes) if notes else ''), [e for _k, e in commits + notes])
    if not weekly:
        bug_text = ''
        if bugs:
            bug_text = '\n'.join(f'- Bug #{r["bug"]}：{r.get("name", "")}' for r in bugs.values())
        fix_events = [(k, e) for k, r in scoped.items() for e in r['events'] if e['kind'] == 'verification']
        if fix_events:
            bug_text += ('\n' if bug_text else '') + by_task(fix_events)
        sections['Bug 处理情况'] = _section(bug_text, [e for _k, e in fix_events])
        mr_text = '\n'.join(f'- !{e["id"]} {e.get("state", "")} {e.get("title", "")} {e.get("url", "")}' for _k, e in mrs[:40])
        sections['代码提交及 MR'] = _section((f'共 {len(commits)} 条提交，{len(mrs)} 个合并请求（已合并 {len(merged)}）。' if commits or mrs else '')
                                             + (('\n' + mr_text) if mr_text else ''), [e for _k, e in commits[:20] + mrs[:20]])
        sections['实际工时'] = _section(f'已提交 {written} 小时，草稿 {draft} 小时。', [e for r in scoped.values() for e in r['events'] if e['kind'] == 'hours'])
        pending = [f'- {r.get("name", k)}：{p["reason"]}' for k, r in scoped.items() for p in (r.get('pending') or [])[:3]]
        unfinished = [f'- {scoped[k].get("name", k)}：合并请求 !{e["id"]} 尚未合并' for k, e in mrs if e.get('delivery') != DELIVERED]
        sections['未完成事项'] = _section('\n'.join(pending + unfinished), [], 'warn' if pending or unfinished else 'empty')
        sections['明日计划'] = _section('', [], 'empty')
    else:
        sections['本周重点工作'] = _section('\n'.join(f'- {r.get("name", k)}：{len([e for e in r["events"] if e["kind"] == "commit"])} 条提交' for k, r in scoped.items()),
                                            [e for r in scoped.values() for e in r['events'] if e['kind'] == 'commit'])
        sections['按产品和子项目分类的成果'] = _section('\n'.join(f'- {r.get("project") or "未归类"} / {r.get("name", k)}' for k, r in scoped.items()), [])
        sections['需求及任务完成情况'] = _section('\n'.join(f'- {r.get("name", k)}：{"已交付" if r.get("delivered") else "进行中"}' for k, r in scoped.items()),
                                                [e for _k, e in merged])
        sections['代码交付情况'] = _section('\n'.join(f'- !{e["id"]} {e.get("title", "")} 已合并 {e.get("url", "")}' for _k, e in merged), [e for _k, e in merged])
        sections['工时统计'] = _section(f'已提交 {written} 小时，草稿 {draft} 小时。', [])
        pending = [f'- {r.get("name", k)}：{p["reason"]}' for k, r in scoped.items() for p in (r.get('pending') or [])[:3]]
        sections['风险及待协调事项'] = _section('\n'.join(pending), [], 'warn' if pending else 'empty')
        sections['下周计划'] = _section('', [], 'empty')
    names = report_sections(kind)
    result = {'kind': kind, 'start': start.isoformat(), 'end': end.isoformat(),
              'sections': {name: sections.get(name, _section('', [])) for name in names},
              'hours': {'written': written, 'draft': draft},
              'counts': {'commits': len(commits), 'merge_requests': len(mrs), 'merged': len(merged), 'tasks': len(scoped)},
              'warnings': []}
    if not scoped:
        result['warnings'].append('所选日期范围内没有研发记录。')
    return result


def to_markdown(result, *, title=None):
    kind = '周报' if result.get('kind') == 'weekly' else '日报'
    lines = [f'# {title or kind} {result["start"]}' + (f' ~ {result["end"]}' if result['start'] != result['end'] else '')]
    for name, section in result['sections'].items():
        lines.append(f'\n## {name}')
        lines.append(section['text'] or '暂无记录')
    if result.get('warnings'):
        lines.append('\n> ' + '；'.join(result['warnings']))
    return '\n'.join(lines)


def to_feishu(result):
    """Plain text that keeps its structure when pasted into Feishu (no markdown tables)."""
    return to_markdown(result).replace('## ', '').replace('# ', '').replace('- ', '• ')
