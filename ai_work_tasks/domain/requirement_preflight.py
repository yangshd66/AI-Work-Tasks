"""Evidence for the forward handoff, using only the current employee's projection."""
from ai_work_tasks.domain.requirements import STAGE_TASKS, missing_for_submit


def _row(key, label, level, detail):
    return dict(key=key, label=label, level=level, detail=detail)


def _scope(req):
    stage = req['stage']
    required = missing_for_submit(req, 'review' if stage == 'draft' else 'handoff')
    if required and stage in ('draft', 'review', 'handoff'):
        return _row('scope', '需求完整性', 'block', '请补齐' + '、'.join(required) + '。')
    doc = req.get('doc') or {}
    missing = [label for key, label in (('features', '功能说明'), ('acceptance', '验收条件'))
               if not (doc.get(key) or '').strip()]
    if missing:
        return _row('scope', '需求完整性', 'warn', '当前文档缺少' + '、'.join(missing) + '，请和产品核对。')
    return _row('scope', '需求完整性', 'pass', '已填写功能说明和验收条件。')


def _recipient(req, tasks, role, target):
    if target == 'acceptance':
        owners = [req.get('owner')]
    else:
        owners = [t.get('owner') for t in tasks if t.get('kind') in STAGE_TASKS[target]]
    label = {'ui': '设计分工', 'dev': '研发分工', 'qa': '测试分工', 'acceptance': '验收分工'}[target]
    if role == 'dev' and not owners:
        return _row('recipient', label, 'unknown', '个人视图无法确认测试分工，请与产品核对接收人。')
    if not owners or not all((name or '').strip() for name in owners):
        return _row('recipient', label, 'warn', '尚未明确全部接收人，请核对负责人和分工。')
    return _row('recipient', label, 'pass', f'已指定 {len(set(owners))} 名接收人。')


def _work(tasks, role, draft):
    """A final design or test task can be saved together with the handoff."""
    pending = [t for t in tasks if t.get('status') != 'done']
    planned = any(draft.get('task_id') and t.get('id') == draft['task_id'] and t.get('can_work', True)
                  and not t.get('waiting') for t in pending)
    label = '设计任务' if role == 'ui' else '测试任务'
    left = len(pending) - int(planned)
    if left:
        return _row('work', label, 'block', f'还有 {left} 项待完成，请核对前置任务及其他人的进度。')
    if planned:
        return _row('work', label, 'pass', '最后 1 项将在确认交接时完成。')
    return _row('work', label, 'pass', f'{len(tasks)} 项任务均已完成。')


def _design(tasks, draft):
    # Older versions of the same link are not proof of a new version.
    saved = [(t.get('deliverables') or [{}])[-1] for t in tasks if t.get('status') == 'done']
    link = (draft.get('deliverable') or '').strip()
    if not link and (draft.get('task_id') or not any(t.get('deliverables') for t in tasks)):
        return _row('design', '设计稿', 'block', '请填写本次交付的设计稿链接。')
    if any(not d.get('url') for d in saved):
        return _row('design', '设计稿', 'warn', '部分已完成的设计任务没有稿件链接，请补充说明。')
    if link and (draft.get('task_id') or not any(d.get('url') == link for d in saved)):
        saved.append(dict(url=link, version=draft.get('note')))
    if any(not (d.get('version') or '').strip() for d in saved):
        return _row('design', '设计稿', 'warn', '有设计稿未标版本，请说明本轮更新范围并核对访问权限。')
    return _row('design', '设计稿', 'pass', '已提供稿件链接和版本，请人工确认研发可访问。')


def _development(handoff, tasks):
    total = handoff.get('dev_count', len(tasks))
    done = handoff.get('dev_done', sum(t.get('status') == 'done' for t in tasks))
    if not total:
        yield _row('development', '研发任务', 'unknown', '没有本地研发分工，请核对禅道任务与交付范围。')
        return
    yield _row('development', '研发任务', 'block' if done < total else 'pass',
               f'团队已完成 {done}/{total} 项。' + ('请等待全部交付。' if done < total else ''))
    finished = [t for t in tasks if t.get('status') == 'done']
    if finished:
        missing = sum(not any(d.get('url') or d.get('label') for d in t.get('deliverables', [])) for t in finished)
        yield _row('evidence', '交付材料', 'warn' if missing else 'pass',
                   f'本人有 {missing} 项已完成任务缺少交付材料，请在提测说明中补充。' if missing else
                   f'本人 {len(finished)} 项已完成任务均有交付链接或说明。')


def _remote_risks(req, tasks):
    """One story may span several projects. Trust explicit links or a matching project only."""
    project = req.get('remote_project_id')
    states = {t['remote_id']: t.get('remote_status') for t in tasks if t.get('remote_id')}
    for remote in req.get('remote_tasks', []):
        key = remote['id']
        if key in states or (project and remote.get('project_id') == project):
            states[key] = remote.get('status')
    held = sum(s in ('pause', 'paused', 'cancel', 'canceled', 'cancelled') for s in states.values())
    missing = sum(not s for s in states.values())
    if held or missing:
        yield _row('remote_tasks', '禅道任务状态', 'warn' if held else 'unknown',
                   f'本人关联任务中，{held} 项暂停或取消，{missing} 项状态不明。请同步并核对提测范围。')


def _testing(req, cases, qa):
    # Only the collaboration cases in this round contribute evidence. Linked ZenTao cases
    # are templates until a tester actually executes them here.
    level = 'block' if qa else 'warn'
    if not cases:
        yield _row('cases', '回归用例', level, '没有协作用例，请新增或引用禅道用例后执行。')
        return
    current = req.get('test_round', 1)
    failed = sum(c.get('status') == 'fail' for c in cases)
    pending = sum(c.get('status') not in ('pass', 'fail') for c in cases)
    stale = sum(c.get('round', 1) != current for c in cases)
    if failed or pending:
        yield _row('cases', '回归用例', level, f'{failed} 项失败，{pending} 项待执行，请修复并重新验证。')
    elif stale:
        yield _row('cases', '回归用例', 'warn', f'有 {stale} 项记录不属于第 {current} 轮，请核对本轮结果。')
    else:
        yield _row('cases', '回归用例', 'pass', f'第 {current} 轮的 {len(cases)} 项协作用例均已通过。')
    passed = [c for c in cases if c.get('status') == 'pass' and c.get('round', 1) == current]
    missing = sum(not all((c.get(k) or '').strip() for k in ('expected', 'actual')) for c in passed)
    if missing:
        yield _row('evidence', '验证证据', 'warn', f'{missing} 项已通过用例缺少预期或实际结果，请补充。')


def _bugs(role, bugs, handoff):
    active = max(handoff.get('active_bugs', 0), sum(b.get('status') == 'active' for b in bugs))
    if role == 'dev':
        if active:
            return _row('bugs', '协作缺陷', 'block', f'团队还有 {active} 个 Bug 未修复，请先完成修复。')
        return _row('bugs', '协作缺陷', 'pass', '团队记录中没有待修复的 Bug，已修复项仍需测试回归。')
    retest = sum(b.get('status') not in ('active', 'closed') for b in bugs)
    if active or retest:
        return _row('bugs', '协作缺陷', 'block' if role == 'qa' else 'warn',
                    f'{active} 个待修复，{retest} 个待回归，请核对处理结果。')
    return _row('bugs', '协作缺陷', 'pass', '本需求的协作记录中没有未关闭的 Bug。')


def checks(item, role, draft):
    """Report facts and limitations. Only existing workflow requirements can block."""
    req, tasks = item['requirement'], item['tasks']
    stage, target = req['stage'], draft['to']
    handoff, doc = req.get('handoff') or {}, req.get('doc') or {}
    results = [_scope(req)]
    if role == 'product' and stage in ('draft', 'review', 'handoff'):
        if not (req.get('project_id') or req.get('remote_project_id')):
            results.append(_row('project', '项目归属', 'unknown', '没有明确的项目编号，请核对产品下的所属项目。'))
        if req.get('needs_ui', True) and not (doc.get('pages') or '').strip():
            results.append(_row('pages', '交互范围', 'warn', '未填写页面说明，请明确入口、空状态和异常交互。'))
    own_stage = [t for t in tasks if t.get('kind') in STAGE_TASKS.get(stage, ())]
    if role in ('ui', 'qa') and own_stage:
        results.append(_work(own_stage, role, draft))
    if role == 'ui':
        results.append(_design(own_stage, draft))
    if role == 'dev':
        results.extend(_development(handoff, own_stage))
        results.extend(_remote_risks(req, own_stage))
        if req.get('needs_ui', True) and not handoff.get('design'):
            results.append(_row('design', '设计依据', 'unknown', '没有可见的交付稿，请与设计核对实现版本。'))
        if (draft.get('note') or draft.get('deliverable') or '').strip():
            results.append(_row('submission', '提测说明', 'pass', '已提供提测说明，请核对改动范围、验证步骤和风险。'))
        else:
            results.append(_row('submission', '提测说明', 'block', '请填写改动范围和验证方法。'))
    if role == 'qa' and not handoff.get('submission'):
        results.append(_row('submission', '提测依据', 'unknown', '未找到研发提测说明，请确认待测版本和验证范围。'))
    if stage in ('qa', 'acceptance', 'release'):
        results.extend(_testing(req, item['cases'], role == 'qa'))
    if stage in ('dev', 'qa', 'acceptance', 'release'):
        results.append(_bugs(role, item['bugs'], handoff))
    if target in ('ui', 'dev', 'qa', 'acceptance'):
        results.append(_recipient(req, tasks, role, target))
    if stage == 'release':
        results.append(_row('release', '上线核实', 'unknown', '当前接口不能证明已上线，请核对实际发布版本与回退方案。'))
    return results
