"""Read-only evidence. An unreturned field, a short page or a prior run cannot prove delivery."""
from ai_work_tasks.domain.requirements import LABELS


def source_check(req, state, role):
    """Sync health describes the most recent pull, not the completeness of a particular story."""
    def check(level, detail):
        return dict(key='source', level=level, label='禅道同步范围', detail=detail)

    story = req.get('story_id')
    if not story:
        return check('unknown', '未关联禅道需求。请按当前工作区记录核对，不能据此判断禅道状态。')
    health = state.get('source_health', {})
    names = ('stories', 'assigned') if role == 'dev' else ('stories',)
    row = next((s for s in state.get('stories', []) if s['id'] == story and
                (not req.get('remote_product_id') or s.get('product_id') == req['remote_product_id'])), None)
    if not row:
        return check('unknown', '本机没有这条需求的禅道同步记录。请同步后再核对。')
    if any(health.get(k, {}).get('status') != 'ok' for k in names):
        return check('unknown', '禅道读取不完整或尚未同步，缓存可能已过期。请同步后核对最新分工和需求。')
    stamp = health['stories'].get('last_success', '')[:16].replace('T', ' ')
    if row.get('status') in ('closed', 'cancel', 'cancelled', 'canceled'):
        return check('warn', '禅道记录已关闭或取消，请核对是否仍需继续交付。')
    change = row.get('change') or {}
    fields = [f for f in ('标题', '负责人', '状态', '需求内容') if f in change.get('fields', [])]
    if fields:
        at = change.get('time', '')[:16].replace('T', ' ')
        return check('warn', f'{at} 曾检测到{"、".join(fields)}变化，请核对本次交付依据的版本。')
    if not stamp:
        return check('unknown', '缺少最近成功同步的时间，请核对禅道原记录。')
    return check('pass', f'最近成功同步 {stamp}。检查使用本机可见记录，不含实时测试和 Bug 结果。')


def quality_checks(data, cases):
    """Keep project reads advisory. A remote execution need not belong to this build."""
    rows = []

    def add(key, label, level, detail):
        rows.append(dict(key=key, label=label, level=level, detail=detail))

    partial = bool(data['warnings'])
    if partial:
        add('remote_scope', '读取范围', 'unknown', '禅道仅返回部分记录。以下数量只统计已读取且能关联的项目数据。')
    runs, bugs = data['runs'], data['bugs']
    failed = sum(r.get('result') == 'fail' for r in runs)
    passed = sum(r.get('result') == 'pass' for r in runs)
    pending = len(runs) - passed - failed
    if not runs:
        add('remote_runs', '禅道测试执行', 'unknown', '未读到本需求的测试执行记录，请核对关联和读取权限。')
    else:
        level = 'warn' if failed else 'unknown' if pending or partial else 'pass'
        add('remote_runs', '禅道测试执行', level,
            f'已读 {len(runs)} 条执行记录，通过 {passed}，失败 {failed}，其余 {pending}。请确认是否对应本轮构建。')
    active = sum(b.get('status') == 'active' for b in bugs)
    resolved = sum(b.get('status') == 'resolved' for b in bugs)
    unknown = sum(b.get('status') not in ('active', 'closed', 'resolved') for b in bugs)
    if not bugs:
        add('remote_bugs', '禅道 Bug', 'unknown', '未读到可关联的 Bug。仅凭当前权限和关联范围无法确认缺陷已清零。')
    else:
        level = 'warn' if active or resolved else 'unknown' if unknown or partial else 'pass'
        add('remote_bugs', '禅道 Bug', level,
            f'已读 {len(bugs)} 个，激活 {active}，已解决待核对 {resolved}，状态未知 {unknown}。请对照本轮回归记录。')
    linked = [c for c in cases if c.get('remote_case_id')]
    if linked:
        versions = {(r['test_task_id'], r['case_id'], r['id']): r['version'] for r in runs}
        missing = changed = 0
        for case in linked:
            key = (case.get('remote_test_task_id'), case['remote_case_id'], case.get('remote_run_id'))
            if not versions.get(key) or not case.get('remote_case_version'):
                missing += 1
            elif versions[key] != case['remote_case_version']:
                changed += 1
        level = 'warn' if changed else 'unknown' if missing or partial else 'pass'
        add('remote_versions', '已引用用例版本', level,
            f'{len(linked)} 条引用中，版本不同 {changed}，未核实 {missing}。版本变化时请核对步骤和预期。')
    return rows


def preview(item, target, checks):
    """Allowlist only rule headings, verdicts and counts. No record text or identifiers."""
    req = item['requirement']
    verdict = {'block': '需处理', 'warn': '请核对', 'unknown': '待确认', 'pass': '通过'}
    h = req['handoff']
    cases = [c for c in item['cases'] if c.get('round', 1) == h['test_round']]
    lines = [
        LABELS[req['stage']] + ' → ' + LABELS[target],
        '需要设计' if req.get('needs_ui', True) else '无需设计',
        f"已保存的设计交付 {len(h['design'])} 项，研发完成 {h['dev_done']}/{h['dev_count']} 项，"
        f"需求内激活 Bug {h['active_bugs']} 个。",
        f"当前测试轮次 {h['test_round']}，本轮用例 {len(cases)} 条，"
        f"通过 {sum(c.get('status') == 'pass' for c in cases)} 条。",
    ]
    lines.extend(f"{row['label']} · {verdict[row['level']]}" for row in checks)
    return '\n'.join(lines)
