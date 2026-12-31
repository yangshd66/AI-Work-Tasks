"""Editable, local starting points for each role. Never infer that an action was completed."""
from ai_work_tasks.domain.requirements import LABELS, STAGE_TASKS


def _short(text, limit=220):
    text = ' '.join((text or '').split())
    return text if len(text) <= limit else text[:limit] + '…'


def _sample(rows, render, limit=3):
    items = [_short(render(row), 85) for row in rows[:limit]]
    if len(rows) > limit:
        items.append(f'另有 {len(rows) - limit} 项')
    return '、'.join(items)


def steps(item, *, catalog=False):
    """Use the already scoped detail, including team totals but only visible work items."""
    req = item['requirement']
    stage, handoff = req['stage'], req['handoff']
    doc = req.get('doc', {})
    tasks = [t for t in item['tasks'] if t.get('can_work', True) and
             (stage not in STAGE_TASKS or t['kind'] in STAGE_TASKS[stage])]
    cases = item['cases']
    failed = [c for c in cases if c['status'] == 'fail']
    bugs = [b for b in item['bugs'] if b['status'] != 'closed']
    active = [b for b in bugs if b['status'] == 'active']
    event = next((e for e in req.get('logs', []) if e.get('to') == stage and
                  (e.get('from') != stage or e.get('brief') or e.get('role') == 'product' and stage == 'dev')), {})
    header = [f"{LABELS[stage]} · {_short(req.get('title'))}",
              '验收条件　' + (_short(doc.get('acceptance')) or '待补充')]
    if event.get('brief'):
        header.append('上游交接　' + _short(event['brief'], 400))
    if req.get('rejected') and event.get('note'):
        header.append('退回原因　' + _short(event['note']))
    features = '功能范围　' + (_short(doc.get('features')) or '待澄清')
    work = '当前分工　' + (_sample(tasks, lambda t: t['title']) or '暂无可见分工')
    designs = '设计稿　' + (_sample(list(reversed(handoff['design'])),
                                  lambda d: d['label'] + ' ' + d['version']) or '暂无交付')
    delivery = (f"研发交付　{handoff['dev_done']}/{handoff['dev_count']} 项完成"
                if handoff['dev_count'] else '研发交付　暂无拆分任务')
    if handoff.get('submission') and stage in ('qa', 'acceptance', 'release'):
        delivery += '\n提测说明　' + _short(handoff['submission'])
    tests = f"第 {handoff['test_round']} 轮　" if handoff['test_round'] else ''
    tests += (f"用例 {sum(c['status'] == 'pass' for c in cases)}/{len(cases)} 通过，{len(failed)} 项失败"
              if cases else '尚无测试用例')
    tests += f"，{len(bugs)} 个关联 Bug 未关闭"
    issues = []
    if failed:
        issues.append('失败用例　' + _sample(failed, lambda c: c['title'] + ' · ' + c.get('actual', '')))
    if bugs:
        issues.append('待修复或回归　' + _sample(bugs, lambda b: b['title'] + ' · ' + b.get('steps', '')))
    plan = []

    def add(key, label, purpose, *facts, condition='', applies=True):
        if not applies and not catalog:
            return
        draft = '\n'.join([*header, *facts, '待核对　' + purpose])
        plan.append(dict(id=key, label=label, purpose=purpose, draft=draft))
        if catalog:
            plan[-1].update(condition=condition, applies=applies)

    if stage in ('draft', 'review', 'handoff'):
        if stage == 'draft':
            add('clarify', '澄清需求', '明确用户、触发场景、范围和未决问题。', features,
                '目标　' + (_short(doc.get('goal')) or '待确认'))
        add('review', '核对验收条件', '把验收条件对应到用户操作、可见结果和异常处理。', features)
        target = '设计、研发和测试' if req.get('needs_ui', True) else '研发和测试'
        add('split', '拆分与交接', f'梳理{target}的分工、依赖、验收点和待确认负责人。', features, work)
    elif stage == 'ui':
        add('scope', '理解页面', '按用户路径确认页面范围、信息层级和交互。', features, work,
            '页面说明　' + (_short(doc.get('pages')) or '待补充'))
        add('design', '设计检查', '核对加载、空数据、无权限、异常和窄屏表现。', work, designs)
        add('deliver', '交付标注', '列出稿件版本、改动位置、开发标注和遗留问题。', designs, work)
    elif stage == 'dev':
        add('align', '核对开发范围', '核对设计版本、接口、权限和依赖。', features, designs, work)
        add('fix', '定位与修复', '从复现条件找出首次偏差，列出修复范围和回归路径。', work, *issues,
            condition='有活动缺陷或需求被退回时', applies=bool(active or req.get('rejected')))
        add('check', '实现与自测', '按验收点整理改动、实际自测证据和未覆盖项。', work, *issues)
        add('submit', '整理提测说明', '说明本次改动、验证方法、受影响路径和剩余风险。', delivery, work, *issues)
    elif stage == 'qa':
        add('coverage', '梳理测试覆盖', '将验收点映射到主流程、异常路径和边界用例。', features, designs, delivery)
        add('regress', '核对回归结果', '按本轮版本核对实际结果、修复证据和未执行项。', delivery, tests, *issues)
        add('return', '整理退回原因', '列出环境、复现步骤、期望与实际差异及待修复任务。', tests, *issues,
            condition='有活动缺陷或失败用例时', applies=bool(active or failed))
        add('report', '准备验收材料', '列出已验证的结果、未关闭项和产品验收建议。', tests, *issues,
            condition='无活动缺陷和失败用例时', applies=not (active or failed))
    elif stage in ('acceptance', 'release'):
        add('accept', '复核验收证据', '对照验收条件核对交付物和回归结果，标记缺失证据。', delivery, tests, *issues)
        add('release', '整理发布清单', '列出变更范围、剩余风险、发布前检查和回滚条件。', features, tests)
    return plan
