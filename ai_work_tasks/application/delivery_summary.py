"""Read-only management commentary. Only aggregate counters are sent to the local CLI."""
import json
from uuid import uuid4

from ai_work_tasks.runtime import configuration


COUNTERS = frozenset((
    '需求总数', '草稿需求', '待评审需求', '待交接需求', 'UI设计需求', '研发中需求', '测试中需求', '待验收需求',
    '待发布需求', '已发布需求', '延期需求', '三日内到期需求', '退回需求', '任务总数', '任务完成', '任务延期', '待修复缺陷',
    '待回归缺陷', '已关闭缺陷', '用例总数', '通过用例', '失败用例',
))


def action(workspace, body):
    def check():
        if (workspace.app != 'manage' or body.get('role') != 'admin'
                or workspace.read().get('role') != 'admin' or not workspace.setup()['ready']):
            raise FileExistsError('仅已完成配置的管理员可汇总交付情况。')
        return configuration(workspace.root)

    identity = check()
    facts = body.get('facts')
    if (not isinstance(facts, dict) or not facts or not set(facts) <= COUNTERS
            or any(type(count) is not int or not 0 <= count <= 100_000_000 for count in facts.values())):
        raise ValueError('交付统计格式有误，请刷新后重新生成。')
    if not facts.get('需求总数'):
        raise ValueError('当前范围没有需求，请调整筛选条件。')
    runner = workspace._summary_runner({'use_cli_default': True})
    if not runner:
        raise ValueError('请在设置中启用并登录 Codex，或直接复制本地简报。')
    prompt = ('请为项目负责人写一份简短的交付简报，使用中文，最多 300 字。仅依据下列当前筛选范围的'
              '共享需求统计，分别概括交付情况、需要关注的风险及建议核对的事项。关键结论列出对应数字。'
              '用例、任务、需求和协作缺陷按各自口径列示，不能相加或视为全公司禅道数据。'
              '不要推断项目、人员、趋势、原因或承诺日期。不要使用任何工具或读取文件。\n'
              + json.dumps(facts, ensure_ascii=False, sort_keys=True))
    text = runner('delivery-' + uuid4().hex, prompt).strip()
    if check() != identity:
        raise FileExistsError('账号或连接已切换，请刷新后重试。')
    if not text:
        raise ValueError('模型未返回简报，可先使用本地汇总。')
    return {'text': text[:4000]}
