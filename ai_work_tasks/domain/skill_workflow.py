"""Local, explainable matching. Only visible facts and the role's skill metadata participate."""
import re


MAX_SKILLS = 8
MAIN = dict(product='requirements', ui='figma', qa='test-cases', admin='coordination')
# Terms describing a step and terms describing the actual work are deliberately separate.
STEP_TERMS = {
    'clarify': ('澄清', '需求分析', '需求调研'), 'review': ('评审', '验收条件', '需求审查'),
    'split': ('拆分', '分工', '排期'), 'scope': ('原型', '页面结构', '信息架构'),
    'design': ('视觉', '交互', '设计检查', '设计规范'), 'deliver': ('设计交付', '标注', '切图'),
    'align': ('架构', '开发范围', '方案评审'), 'fix': ('定位', '排查', '修复', '调试', 'debug', 'bug'),
    'check': ('代码审查', '自测', '单元测试', 'review'), 'submit': ('提测', '合并请求', '交付说明'),
    'coverage': ('用例', '测试覆盖', '测试计划'), 'regress': ('回归', '复测'),
    'return': ('退回', '复现', '缺陷报告'), 'report': ('测试报告', '测试总结'),
    'accept': ('验收', '交付核对'), 'release': ('发布', '上线', '回滚'),
    'progress': ('进度', '工期'), 'risk': ('风险', '延期'), 'follow': ('协调', '跟进', '待办'),
}
TOPICS = ('权限', '登录', '表格', '筛选', '导出', '审批', '分页', '同步', '性能', '兼容', '接口', '安全',
          '数据库', '告警', '图表', '表单', '支付', '缓存', '网络', '移动端', 'vue', 'react', 'java', 'python', 'sql')


def _contains(text, term):
    if term.isascii():
        return re.search(r'(?<![a-z])' + re.escape(term) + r'(?![a-z])', text) is not None
    return term in text


def recommend(role, step, config, library, defaults, context):
    """Skill order is stable across machines even if the filesystem listing order changes."""
    choices, reasons = [], []
    fixed = config['mode'] == 'fixed'
    pinned = config['skills'] if fixed else defaults
    if pinned is not None:
        choices.extend(pinned)
        reasons.append('本步固定组合' if fixed else '沿用角色默认技能')
    elif role in MAIN:
        if MAIN[role] in library:
            choices.append(MAIN[role])
            reasons.append('角色主技能')
    elif role == 'dev':
        for key in ('vue', 'java', 'python'):
            if key in library and _contains(context, key):
                choices.append(key)
        if choices:
            reasons.append('匹配分工技术栈')
    # An intentionally empty selection must never send extra instructions.
    if not fixed and defaults != []:
        candidates = []
        topics = [t for t in TOPICS if _contains(context, t)]
        for key, skill in library.items():
            if skill['builtin'] or key in choices:
                continue
            title = skill['name'].lower()
            meta = title + ' ' + skill['description'].lower()
            direct = step['label'] in title
            hits = [t for t in STEP_TERMS[step['id']] if _contains(meta, t)]
            matched = [t for t in topics if _contains(meta, t)]
            # A general domain guide may apply to multiple steps. A guide specifically
            # named for another step should not be selected for this one.
            if not direct and not hits and (not matched or any(
                    _contains(title, t) for terms in STEP_TERMS.values() for t in terms)):
                continue
            why = step['label'] if direct else '、'.join((hits + matched)[:2])
            score = 10 * int(direct) + 3 * min(len(hits), 2) + min(len(matched), 3)
            candidates.append((-score, key, why))
        for _, key, why in sorted(candidates)[:2]:
            if len(choices) >= MAX_SKILLS:
                break
            choices.append(key)
            reasons.append(f"{library[key]['name']}匹配「{why}」")
    missing = [s for s in choices if s not in library]
    if missing:
        reasons.append('有技能不可用，已跳过，请核对配置')
    result = [key for key in dict.fromkeys(choices) if key in library][:MAX_SKILLS]
    if not result:
        reasons.append('本步未选技能，可手工添加')
    return result, ' · '.join(reasons)


def settings(catalog, stage, saved):
    base = {s['id']: s for s in catalog}
    entries = saved.get('steps') or []
    indexed = {entry['id']: entry for entry in entries if entry['id'] in base}
    effective = []
    for key in dict.fromkeys([*indexed, *base]):
        step = base[key]
        option = indexed.get(key, dict(id=key, enabled=True, mode='auto', skills=[]))
        effective.append(dict(option, label=step['label'], condition=step.get('condition', '')))
    return dict(revision=saved.get('revision', 'initial'), stage=stage, custom=bool(entries), steps=effective)


def validate(catalog, entries):
    available = {s['id']: s for s in catalog}
    if not isinstance(entries, list) or len(entries) != len(available):
        raise ValueError('步骤不完整，请重新读取流程。')
    accepted = []
    for entry in entries:
        key = entry.get('id') if isinstance(entry, dict) else None
        if not isinstance(key, str) or key not in available:
            raise ValueError('步骤不属于当前阶段或重复。')
        available.pop(key)
        enabled, mode, ids = entry.get('enabled'), entry.get('mode'), entry.get('skills')
        if (type(enabled) is not bool or mode not in ('auto', 'fixed') or not isinstance(ids, list)
                or len(ids) > MAX_SKILLS or (mode == 'auto' and ids)
                or not all(isinstance(k, str) and k for k in ids) or len(set(ids)) != len(ids)):
            raise ValueError('请核对步骤开关、推荐模式和所选技能。')
        accepted.append(dict(id=key, enabled=enabled, mode=mode, skills=ids))
    regular = {s['id'] for s in catalog if not s.get('condition')}
    if not any(s['enabled'] and s['id'] in regular for s in accepted):
        raise ValueError('至少保留一个常规步骤。')
    return accepted
