"""Task labels: what *kind* of work a task is, independent of its stage.

Kept in their own module so both the data layer (validation in workspace.py) and the prompt builder
(workspace_ai.py) can import them without a cycle.
"""

LABEL_NAMES = {'dev': '开发', 'bug': '修 Bug', 'optimize': '优化'}
# Short, tool-facing instructions. They are injected into the AI prompt right after the role line.
LABEL_RULES = {
    'dev': '按需求和 UI 设计实现功能：先核对需求说明、验收条件与设计稿，列出涉及的页面路由和接口，再按项目开发约定编码，运行本地检查并记录变更。',
    'bug': '这是修复任务：先定位禅道 Bug 对应的复现路径与相关代码，说明根因后再做最小修复；不要顺手重构无关代码。完成后记录根因、改动和验证步骤。',
    'optimize': '这是优化任务：先梳理相关模块的结构和依赖，找出可拆分、可复用或性能瓶颈点，给出拆分方案后再实施；保证行为不变并补充必要的自测。',
}
# Human-facing explanation for the UI tooltip.
LABEL_HELP = {
    'dev': '开发：按需求和 UI 设计实现新功能。',
    'bug': '修 Bug：关联禅道 Bug，按「定位分析 → 修复代码 → 提交改动 → 回写禅道」依次进行，每步保留处理记录。',
    'optimize': '优化：梳理并拆分代码，做更深入的代码改进。可单独使用，也可与开发 / 测试同时存在。',
}
# ``dev`` and ``bug`` are exclusive: a task is either building something or fixing something.
LABEL_CONFLICT = ('dev', 'bug')
