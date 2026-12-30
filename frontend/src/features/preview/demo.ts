/* Demo business data for the role preview. One shared set for every preview role so actions in one
 * role are visible in the next (a design submitted as UI shows up for the developer, a Bug filed
 * by QA reopens the developer's task …). Nothing here touches ZenTao, GitLab, work hours or the
 * real role binding. Reset restores exactly this seed. */
import type { BugRecord, Requirement, SplitTask, TestCase } from '../requirements/domain'

export interface DemoProduct { id: string; name: string; executions: { id: string; name: string }[] }
export const DEMO_PRODUCTS: DemoProduct[] = [
  { id: 'gridview', name: 'Gridview', executions: [{ id: 'v16', name: '智算一体化 V1.6' }, { id: 'v17', name: '智算一体化 V1.7' }] },
  { id: 'sacp', name: 'SACP', executions: [{ id: 's30', name: 'SACP 3.0' }] }
]
/** One demo person per employee role (used as the transition actor) plus the two dev sub-roles. */
export const DEMO_PEOPLE: Record<'product' | 'ui' | 'dev' | 'qa', string> & { frontend: string; backend: string } = { product: '林晓', ui: '陈默', dev: '赵一', qa: '周琪', frontend: '赵一', backend: '孙敏' }

const T = '2026-12-30T09:00:00'
const doc = (background: string, goal: string, scenarios: string, features: string, pages: string, rules: string, exceptions: string, acceptance: string, attachments = '') =>
  ({ background, goal, scenarios, features, pages, rules, exceptions, acceptance, attachments })

export function demoRequirements(): Requirement[] {
  return [
    {
      id: 'r1', code: 'REQ-001', title: '告警列表支持按级别筛选', productId: 'gridview', projectId: 'v16', source: '客户反馈', priority: 2,
      owner: DEMO_PEOPLE.product, due: '2027-01-08', needsUi: true, stage: 'review', version: 1, createdAt: T, updatedAt: T,
      doc: doc('运维人员反馈告警列表过长，致命告警常被普通告警淹没，平均响应时间超过 30 分钟。',
        '致命 / 严重告警 5 分钟内被处理；列表首屏可只看关键告警。',
        '值班工程师打开告警页，切换「仅看致命」，确认影响范围后进入处理。',
        '在告警列表增加级别筛选（全部 / 致命 / 严重 / 一般 / 轻微）；与现有产品筛选可叠加；记住上次选择。',
        '列表上方筛选条新增「级别」下拉；选中后 URL 带参数，刷新保持；空结果展示空态与「清除筛选」。',
        '筛选参数合法值 fixed；非法值回退为「全部」；权限沿用告警页查看权限。',
        '接口超时展示重试；无数据展示空态；浏览器后退恢复上一次筛选。',
        '1. 选择「致命」后列表只显示致命告警\n2. 刷新页面后筛选保持\n3. 与产品筛选叠加结果正确\n4. 非法参数回退为全部',
        'https://www.figma.com/design/demo/alarm-filter\n告警中心 PRD v2.docx'),
      logs: [{ time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'draft', to: 'review', note: '初稿完成，提交评审' }],
      revisions: []
    },
    {
      id: 'r2', code: 'REQ-002', title: '节点详情导出诊断包', productId: 'gridview', projectId: 'v16', source: '内部规划', priority: 3,
      owner: DEMO_PEOPLE.product, due: '2026-12-28', needsUi: false, stage: 'dev', version: 1, createdAt: T, updatedAt: T,
      doc: doc('现场排障需要手动收集日志、指标与配置，耗时长且容易遗漏。',
        '一键导出最近 24 小时的诊断包，脱敏后可发给研发。',
        '运维在节点详情点击「导出诊断包」，等待打包完成后下载。',
        '后端打包日志、指标、配置为 zip；前端展示进度与下载入口；不需要新页面，复用现有按钮样式。',
        '节点详情页右上角新增按钮；导出中按钮 loading；完成后 toast 提示下载。',
        '诊断包脱敏：去掉 token、密码字段；大小上限 200 MB。',
        '节点离线时提示不可导出；打包失败展示原因。',
        '1. 导出的 zip 包含三类文件且已脱敏\n2. 超过 200 MB 时提示\n3. 节点离线给出提示'),
      logs: [{ time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'draft', to: 'review', note: '提交评审' },
        { time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'review', to: 'handoff', note: '评审通过' },
        { time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'handoff', to: 'dev', note: '纯后端需求，无需设计' }],
      revisions: []
    },
    {
      id: 'r3', code: 'REQ-003', title: '登录页支持企业微信扫码', productId: 'sacp', projectId: 's30', source: '客户反馈', priority: 1,
      owner: DEMO_PEOPLE.product, due: '2026-12-25', needsUi: true, stage: 'acceptance', version: 2, createdAt: T, updatedAt: T,
      doc: doc('企业客户要求使用企业微信统一登录。',
        '支持企业微信扫码登录，覆盖 90% 企业用户。', '用户在登录页点击「企业微信登录」，扫码确认后进入工作台。',
        '登录页增加企业微信入口；回调换取用户信息；首次登录绑定账号。',
        '登录页右侧增加二维码区域；扫码状态有等待 / 成功 / 失败三态。',
        '仅企业微信组织内用户可登录；未绑定用户提示联系管理员。',
        '二维码过期自动刷新；网络失败展示重试。',
        '1. 扫码后 3 秒内进入工作台\n2. 非组织内用户被拒绝并提示\n3. 二维码 2 分钟过期后自动刷新',
        'https://www.figma.com/design/demo/wecom-login'),
      logs: [{ time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'draft', to: 'review', note: '' },
        { time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'review', to: 'handoff', note: '' },
        { time: T, role: 'product', actor: DEMO_PEOPLE.product, from: 'handoff', to: 'ui', note: '交接设计' },
        { time: T, role: 'ui', actor: DEMO_PEOPLE.ui, from: 'ui', to: 'dev', note: '设计稿 v1.2 已交付', deliverable: 'https://www.figma.com/design/demo/wecom-login' },
        { time: T, role: 'dev', actor: DEMO_PEOPLE.frontend, from: 'dev', to: 'qa', note: '前后端已完成，提测' },
        { time: T, role: 'qa', actor: DEMO_PEOPLE.qa, from: 'qa', to: 'acceptance', note: '回归通过', deliverable: '用例 12/12 通过' }],
      revisions: [{ version: 1, time: T, by: DEMO_PEOPLE.product, summary: '交接后修改（v1 → v2）', doc: doc('企业客户要求统一登录。', '支持扫码登录。', '', '', '', '', '', '') }]
    }
  ]
}

export function demoTasks(): SplitTask[] {
  const base = { reqId: 'r3', start: '2026-12-15', end: '2026-12-24', acceptance: '按验收条件逐条通过', status: 'done' as const }
  return [
    { ...base, id: 'r3-ui', kind: 'ui', title: '登录页支持企业微信扫码 · UI 设计', note: '登录页二维码区域与三态', owner: DEMO_PEOPLE.ui, estimate: 16, dependsOn: [], deliverables: [{ label: 'Figma 设计稿', url: 'https://www.figma.com/design/demo/wecom-login', version: 'v1.2' }] },
    { ...base, id: 'r3-fe', kind: 'frontend', title: '登录页支持企业微信扫码 · 前端', note: '二维码组件与轮询', owner: DEMO_PEOPLE.frontend, estimate: 12, dependsOn: ['r3-ui'], deliverables: [{ label: 'MR !231', url: 'https://gitlab.example.test/sacp/ui/-/merge_requests/231' }] },
    { ...base, id: 'r3-be', kind: 'backend', title: '登录页支持企业微信扫码 · 后端', note: 'OAuth 回调与账号绑定', owner: DEMO_PEOPLE.backend, estimate: 12, dependsOn: [], deliverables: [{ label: 'MR !88', url: 'https://gitlab.example.test/sacp/api/-/merge_requests/88' }] },
    { ...base, id: 'r3-qa', kind: 'test', title: '登录页支持企业微信扫码 · 测试', note: '12 条用例', owner: DEMO_PEOPLE.qa, estimate: 8, dependsOn: ['r3-fe', 'r3-be'], deliverables: [] },
    { reqId: 'r2', id: 'r2-be', kind: 'backend', title: '节点详情导出诊断包 · 后端', note: '打包与脱敏', owner: DEMO_PEOPLE.backend, estimate: 12, start: '2026-12-20', end: '2026-12-28', dependsOn: [], acceptance: '导出 zip 含三类文件且已脱敏', status: 'doing', deliverables: [] },
    { reqId: 'r2', id: 'r2-fe', kind: 'frontend', title: '节点详情导出诊断包 · 前端', note: '导出按钮与进度', owner: DEMO_PEOPLE.frontend, estimate: 4, start: '2026-12-20', end: '2026-12-28', dependsOn: ['r2-be'], acceptance: '导出中 loading，完成后提示下载', status: 'pending', deliverables: [] }
  ]
}

export function demoCases(): TestCase[] {
  return [
    { id: 'c1', reqId: 'r3', taskId: 'r3-qa', title: '企业微信扫码登录成功', precondition: '组织内账号已绑定', steps: '打开登录页 → 点击企业微信登录 → 扫码确认', expected: '3 秒内进入工作台', status: 'pass', actual: '2.1 秒进入' },
    { id: 'c2', reqId: 'r3', taskId: 'r3-qa', title: '二维码过期后自动刷新', precondition: '停留 2 分钟', steps: '等待二维码过期', expected: '自动展示新二维码', status: 'pass', actual: '自动刷新' },
    { id: 'c3', reqId: 'r3', taskId: 'r3-qa', title: '非组织内用户被拒绝', precondition: '使用个人微信扫码', steps: '扫码确认', expected: '提示联系管理员，不进入工作台', status: 'pass', actual: '提示正确' }
  ]
}

export function demoBugs(): BugRecord[] {
  return [
    { id: 'B-501', reqId: 'r3', taskId: 'r3-fe', title: '弱网下扫码成功但页面停留在等待态', severity: 2, status: 'resolved', steps: '限速 3G → 扫码 → 轮询超时未重试', regression: 'pending' }
  ]
}
