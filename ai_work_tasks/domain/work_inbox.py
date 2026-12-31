"""One personal inbox, derived from authorized projections. Never advance a workflow here."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
import json
from typing import NamedTuple

from ai_work_tasks.domain import requirement_receipts
from ai_work_tasks.domain.requirements import LABELS, OWNER, STAGE_TASKS, latest_transfer, missing_for_submit, transitions_for
from ai_work_tasks.domain.work_index import positive_id


MESSAGE_LIMIT = 100


def fingerprint(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _day(value):
    try:
        return date.fromisoformat((value or '')[:10]).isoformat()
    except (ValueError, TypeError):
        return ''


def _related(req, tasks, role, actor):
    # The developer response already restricts records to personal work, including
    # assigned ZenTao tasks without a local split and issues bound to a story.
    if role == 'dev':
        return True
    if role == 'product':
        if not req.get('remote_seed') and not req.get('team_id'):
            return True  # Legacy personal records may contain display names.
        return (req.get('owner') == actor or any(t.get('owner') == actor for t in req.get('remote_tasks', []))
                or (not req.get('owner') and any(e.get('actor') == actor for e in req.get('logs', []))))
    if tasks:
        return any(t.get('can_work') for t in tasks)
    return (req['stage'] == role or any(e.get('actor') == actor and e.get('role') == role
                                        for e in req.get('logs', [])))


def _open_task(task):
    return task.get('can_work') and task.get('status') != 'done'


def _development_links(tasks):
    """Only an unambiguous open split can inherit a personal task's deadline."""
    owners = defaultdict(set)
    for task in tasks:
        if task['kind'] in STAGE_TASKS['dev'] and _open_task(task):
            ident = positive_id(task.get('remote_id'))
            if ident:
                owners['zt-' + ident].add(task['req_id'])
    links = defaultdict(list)
    for key, requirements in owners.items():
        if len(requirements) == 1:
            links[next(iter(requirements))].append(key)
    return links


class _Step(NamedTuple):
    kind: str
    reason: str
    detail: str
    intent: str = 'normal'
    priority: int = 2


def _next(req, role, actor, tasks, cases, bugs):
    """Suggest a single next decision, accounting for the same gates as the detail page."""
    stage = req['stage']
    if role == 'product':
        if stage in ('draft', 'review', 'handoff'):
            missing = missing_for_submit(req, 'handoff' if stage != 'draft' else 'review')
            if missing:
                return _Step('todo', '待补充', '补齐' + '、'.join(missing) + '后再交接。')
        if stage == 'draft':
            return _Step('todo', '需求草稿', '核对需求范围、负责人和验收条件，再提交评审。')
        if stage == 'acceptance':
            return _Step('confirm', '待验收', '核对交付物和回归结果，逐项验收或写明退回原因。')
        if stage == 'release':
            return _Step('confirm', '待发布', '核对上线范围和遗留风险，发布后确认结果。')
        return _Step('confirm', LABELS[stage], '核对分工与验收条件，确认后' + transitions_for(
            stage, role, req.get('needs_ui', True))[0]['action'] + '。')

    mine = [t for t in tasks if _open_task(t)]
    ready = sorted((t for t in mine if not t.get('waiting')), key=lambda t: _day(t.get('end')) or '9999')
    handoff = req['handoff']
    others = {t['id'] for t in tasks if not t.get('can_work')}
    my_bugs = [b for b in bugs if b.get('task_id') not in others and (not b.get('owner') or b['owner'] == actor)]
    if role == 'dev' and any(b['status'] == 'active' for b in my_bugs):
        return _Step('todo', '待修复', '核对复现步骤与失败证据，修复并自测后再提测。', 'quality', 0)
    if mine and not ready:
        return _Step('risk', '前置阻塞', '本人任务仍有未完成的前置项，请核对依赖和交付进度。', 'blocked', 0)
    waiting = any(t['status'] != 'done' and not t.get('can_work') for t in tasks)
    if role == 'qa':
        if not cases:
            return _Step('todo', '待补用例', '先从禅道引用用例或手动新增，再执行测试。')
        # A Bug may link to a development task, but the case's test assignment
        # determines who can record the regression. Unassigned cases are shared.
        current = req.get('test_round', handoff.get('test_round') or 1)
        my_cases = [c for c in cases if c.get('task_id') not in others]
        case_ids = {c.get('id') for c in my_cases}
        my_bugs = [b for b in my_bugs if not b.get('case_id') or b['case_id'] in case_ids]
        if (any(c['status'] == 'fail' and c.get('round', 1) == current for c in my_cases)
                or any(b['status'] == 'active' for b in my_bugs)):
            return _Step('todo', '回归异常', '核对失败用例和关联缺陷，记录证据并退回研发。', 'quality', 0)
        if any(b['status'] == 'resolved' for b in my_bugs):
            return _Step('todo', '待回归', '复测已修复缺陷，核对本轮实际结果后关闭或重新打开。', 'quality')
        if any(c['status'] != 'pass' or c.get('round', 1) != current for c in my_cases):
            return _Step('todo', '待执行', '根据提测说明核对本轮范围，执行尚未通过的用例。')
        # Other testers' work still prevents the requirement from moving forward.
        waiting = (waiting or any(c['status'] != 'pass' or c.get('round', 1) != current for c in cases)
                   or any(b['status'] != 'closed' for b in bugs))
    if ready and not (role == 'qa' and len(tasks) == 1):
        reason = {'ui': '待设计', 'dev': '待研发', 'qa': '待记录测试结果'}[role]
        next_step = {'ui': '交付设计稿链接和版本', 'dev': '提交改动链接或交付说明', 'qa': '确认测试任务完成情况'}[role]
        return _Step('todo', reason, f"先处理「{ready[0]['title']}」，{next_step}。")
    if role == 'dev':
        if handoff['active_bugs'] or handoff['dev_done'] < handoff['dev_count']:
            return _Step('risk', '等待协作', '团队仍有待修复缺陷或未完成的研发任务，请核对进度后再提测。', 'blocked')
        return _Step('confirm', '待提测', '核对改动与自测证据，填入提测说明并确认提交。')
    if waiting:
        return _Step('risk', '等待协作', '同阶段其他任务仍在处理中，请核对团队进度。', 'blocked')
    if role == 'ui':
        if not handoff['design']:
            return _Step('todo', '待设计', '核对验收条件，补充设计稿链接及版本。')
        return _Step('confirm', '待交付', '核对最新设计稿和开发标注，确认交接研发。')
    return _Step('confirm', '待提交验收', '核对本轮通过记录和缺陷状态，确认交给产品验收。')


def _events(req, role, actor, tasks):
    # Only surface event metadata, never raw logs, private notes, links or other
    # people's task descriptions. One current event per category avoids history floods.
    logs = req.get('logs', [])
    transfer = latest_transfer(req)
    receipt = req.get('receipt') or {}
    if receipt.get('sender') == actor:
        last = requirement_receipts.latest_response(req)
        if last:
            yield '接手进度', f"本轮已有 {receipt['accepted']}/{receipt['total']} 人接手，查看最新回执。", (
                last['time'], receipt['sent_at'], receipt['accepted'])
    if transfer and transfer.get('actor') != actor:
        origin, target = transfer.get('from'), transfer.get('to')
        reason = '已退回' if req.get('rejected') else '交接更新'
        yield reason, f"{LABELS.get(origin, '上游')} → {LABELS.get(target, '下一阶段')}，请查看流转记录。", (
            transfer.get('time', ''), origin, target)
    change = next((e for e in logs if e.get('role') == 'product' and e.get('from') == e.get('to')
                   and str(e.get('note', '')).startswith('需求内容更新为')), None)
    if change and change.get('actor') != actor:
        yield '需求变更', f"需求已更新至 v{req.get('version', 1)}，请核对范围与验收条件。", (
            change.get('time', ''), req.get('version', 1))
    if tasks and any(t.get('can_work') for t in tasks):
        split = next((e for e in logs if e.get('role') == 'product'
                      and str(e.get('note', '')).startswith('拆分为 ')), None)
        if split and split.get('actor') != actor:
            yield '分工变更', '请核对本人负责的任务、前置依赖和计划时间。', (split.get('time', ''),)
    if role != 'ui' and req['handoff'].get('design'):
        design = req['handoff']['design'][-1]
        yield '设计更新', '请核对最新设计稿版本与交付标注。', (
            design.get('time', ''), design.get('version', ''), design.get('url', ''))


def build(snapshot, role, actor, token, personal, health):
    today = snapshot['today']
    soon = (date.fromisoformat(today) + timedelta(days=2)).isoformat()
    rows = {}
    active_chat = set()

    def add(kind, target, key, title, reason, detail, action, *, due='', time='', priority=2,
            assistant=False, event=None, intent='normal', linked_tasks=None):
        due = _day(due)
        if kind not in ('message', 'resume') and due:
            priority = min(priority, 0 if due < today else 1 if due == today else 2 if due <= soon else 3)
        ident = fingerprint(token, kind, target, key, event)
        rows[ident] = dict(id=ident, kind=kind, title=title or '未命名', reason=reason, detail=detail,
                           action=action, target=target, key=key, priority=priority, due=due, time=time or '',
                           unread=kind == 'message', assistant=assistant, intent=intent)
        if linked_tasks is not None:
            rows[ident]['linked_tasks'] = linked_tasks

    def risk_if_due(target, key, title, due):
        due = _day(due)
        if due and due <= soon:
            reason = '已延期' if due < today else '今日到期' if due == today else '三日内到期'
            add('risk', target, key, title, reason, '核对交付进度，提前处理尚未解决的阻塞项。', '查看详情',
                due=due, intent='deadline')

    groups = defaultdict(lambda: dict(tasks=[], cases=[], bugs=[]))
    for name in ('tasks', 'cases', 'bugs'):
        for child in snapshot[name]:
            groups[child['req_id']][name].append(child)
    by_requirement = _development_links(snapshot['tasks']) if role == 'dev' else {}
    linked = set()
    personal_tasks = personal.get('tasks', {})
    for req in snapshot['requirements']:
        key, stage = req['id'], req['stage']
        group = groups[key]
        tasks = [t for t in group['tasks'] if t['kind'] in STAGE_TASKS.get(role, ())]
        if req.get('archived') or not _related(req, tasks, role, actor):
            continue
        title = req.get('title') or req.get('code') or '未命名需求'
        change = req.get('remote_change')
        if change:
            fields = '、'.join(change['fields'])
            add('message', 'requirement', key, title, '禅道变更',
                f'同步时发现{fields}发生变化，请与当前交付范围核对。', '查看变更',
                time=change['time'], event=('remote', change['time'], fields))
        if req.get('remote_seed') and req.get('story_status') in ('closed', 'cancel', 'cancelled'):
            continue
        for reason, detail, event in _events(req, role, actor, tasks):
            add('message', 'requirement', key, title, reason, detail, '查看变更', time=event[0], event=(reason, event))
        if stage == 'done' or not req['handoff']['can_work'] or (tasks and not any(t.get('can_work') for t in tasks)):
            continue
        links = sorted(by_requirement.get(key, []))
        deadlines = [_day(req.get('due'))] + [_day(t.get('end')) for t in tasks if _open_task(t)]
        for link in links:
            task = personal_tasks.get(link)
            if task and not task['pending']:
                deadlines.append(_day(task['deadline']))
        due = min(filter(bool, deadlines), default='')
        updated = req.get('updated_at')
        risk_if_due('requirement', key, title, due)
        if req.get('team_id') and not snapshot['sync']['online']:
            continue
        receipt = req.get('receipt') or {}
        if receipt.get('sender') == actor and receipt['status'] == 'unassigned':
            add('risk', 'requirement', key, title, '接收人待指定', '本轮交接没有明确负责人，请核对分工。',
                '查看交接', due=due, time=receipt['sent_at'], priority=1, event='unassigned', intent='assign',
                linked_tasks=[])
        pending = any(t.get('publish_id') and not t.get('remote_id') for t in group['tasks'])
        if pending and role == 'product':
            add('risk', 'requirement', key, title, '创建待核对', '核对禅道任务编号后再继续，避免重复创建。', '查看详情',
                due=due, priority=0, intent='verify', linked_tasks=[])
            continue
        if OWNER.get(stage) != role:
            continue
        if pending:
            add('risk', 'requirement', key, title, '等待协作', '请等待产品核对禅道任务的创建结果，再继续处理。',
                '核对进度', due=due, intent='blocked', linked_tasks=links)
            continue
        kind, reason, detail, intent, priority = _next(req, role, actor, tasks, group['cases'], group['bugs'])
        if receipt.get('mine') == 'pending':
            add('confirm', 'requirement', key, title, '待接手', '核对本轮交接说明和本人分工，再确认接手。',
                '查看交接', due=due, time=receipt['sent_at'], priority=1, event=('receipt', receipt['sent_at']),
                intent='receipt', linked_tasks=links)
        if req.get('rejected') and kind != 'risk':
            intent = 'returned'
            detail = '先核对退回原因。' + detail
        add(kind, 'requirement', key, title, reason, detail, '打开助手' if kind != 'risk' else '核对进度',
            due=due, time=updated, priority=0 if req.get('rejected') else priority, assistant=kind != 'risk',
            intent=intent, linked_tasks=links)
        if kind == 'todo':
            linked.update(links)
        if updated and kind != 'risk':
            add('resume', 'requirement', key, title, LABELS[stage], '继续处理最近更新的需求。', '继续处理', time=updated, priority=3)

    for chat in personal.get('chats', []):
        key = chat['task_key']
        if key in active_chat:
            continue
        active_chat.add(key)
        add('resume', 'chat', chat['id'], personal['tasks'][key]['name'], '最近会话',
            '回到关联任务的最近会话。', '继续会话', time=chat.get('updated'), priority=3)
    for key, task in personal_tasks.items():
        title, due = task['name'], task['deadline']
        if task['pending']:
            add('confirm', 'task', key, title, '归属待确认', '核对所属产品和项目，确认后再选择本地仓库。', '核对归属',
                due=due, intent='assign')
        elif key not in linked:
            add('todo', 'task', key, title, '我的任务', '核对任务说明和交付要求，继续处理。', '查看任务', priority=3, due=due)
        if key not in active_chat and task['updated']:
            add('resume', 'task', key, title, '最近任务', '继续处理最近更新的任务。', '查看任务', time=task['updated'], priority=3)
        risk_if_due('task', key, title, due)
        for day, draft in task.get('drafts', {}).items():
            reason = '写入待核对' if draft['sending'] else '待确认完成' if draft['finish'] else '工时待提交'
            detail = ('上次提交结果待核验，请先回读禅道记录，避免重复写入。' if draft['sending']
                      else '核对已保存的工时、工作内容和剩余工时，再确认提交。')
            add('confirm', 'hours', key, title, reason, detail, '核对工时', due=due,
                time=day, priority=0 if draft['sending'] else 1, event=day,
                intent='verify' if draft['sending'] else 'normal')
    for bug in personal.get('bugs', []):
        key = str(bug['id'])
        reason = '待回归' if bug.get('status') == 'resolved' else '禅道 Bug'
        detail = ('复核修复结果与回归证据，确认后再更新缺陷状态。' if role == 'qa' else
                  '核对复现步骤、实际结果和修复范围，完成后再登记解决。')
        add('todo', 'bug', key, bug.get('title') or 'Bug #' + key, reason, detail,
            '查看 Bug', due=bug.get('deadline'), priority=1, intent='quality')
        risk_if_due('bug', key, bug.get('title') or 'Bug #' + key, bug.get('deadline'))

    offline = snapshot['sync']['enabled'] and not snapshot['sync']['online']
    if offline or any(s.get('status') == 'error' for s in health.values()):
        add('risk', 'sync', '', '团队目录离线' if offline else '数据未完整同步', '同步异常',
            '当前显示上次读取的记录，恢复连接后重新同步。', '重新同步', priority=0)

    ordered = sorted(rows.values(), key=lambda r: r['time'], reverse=True)
    entries = [r for r in ordered if r['kind'] not in ('resume', 'message')]
    entries.sort(key=lambda r: (r['priority'], r['due'] or '9999'))
    messages = [r for r in ordered if r['kind'] == 'message'][:MESSAGE_LIMIT]
    recent = [r for r in ordered if r['kind'] == 'resume'][:4]
    return entries + messages + recent
