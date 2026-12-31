/* Multi-role workbench: one place that says which menu, pages and abilities each role has.
 *
 * The bound role (chosen once per data directory, locked) keeps driving the real workbench; the
 * role *preview* reuses the same tables to render any employee role with demo data. Pages shared
 * by every role (sessions, settings, current role) are listed once; business pages differ. Admin
 * is deliberately excluded: the preview never grants the Manage console. */

export type EmployeeRole = 'product' | 'ui' | 'dev' | 'qa'
export type WorkRole = EmployeeRole | 'admin'

export const EMPLOYEE_ROLES: EmployeeRole[] = ['product', 'ui', 'dev', 'qa']

export const ROLE_META: Record<WorkRole, { name: string; short: string; icon: string; tagline: string }> = {
  product: { name: '产品经理', short: '产品', icon: 'notes', tagline: '整理需求、拆分任务、跟踪研发与验收' },
  ui: { name: 'UI 设计', short: 'UI', icon: 'pen', tagline: '关联需求、维护设计稿版本并交付设计' },
  dev: { name: '研发', short: '研发', icon: 'code', tagline: '维护项目与任务、记录工时和交付' },
  qa: { name: '测试', short: '测试', icon: 'test', tagline: '执行用例、记录 Bug、回归与提测' },
  admin: { name: '管理员', short: '管理员', icon: 'settings', tagline: '查看项目周期与整体流转' }
}

/* Business pages per role. Each entry: route key, label, icon, and whether the nav groups it under
 * 工作台 (first block) or 工作空间. Shared pages follow every role's list. */
export interface RolePage { key: string; label: string; icon: string; group: 'work' | 'space' }

export const ROLE_PAGES: Record<EmployeeRole, RolePage[]> = {
  product: [
    { key: 'home', label: '工作台', icon: 'home', group: 'work' },
    { key: 'mine', label: '我的需求', icon: 'notes', group: 'work' },
    { key: 'pool', label: '需求池', icon: 'layer', group: 'work' },
    { key: 'projects', label: '项目', icon: 'folder', group: 'work' }
  ],
  ui: [
    { key: 'home', label: '工作台', icon: 'home', group: 'work' },
    { key: 'designs', label: '我的设计任务', icon: 'pen', group: 'work' }
  ],
  dev: [
    { key: 'home', label: '工作台', icon: 'home', group: 'work' },
    { key: 'tasks', label: '我的任务', icon: 'tasks', group: 'work' },
    { key: 'bugs', label: 'Bug', icon: 'bug', group: 'work' },
    { key: 'projects', label: '项目', icon: 'folder', group: 'work' }
  ],
  qa: [
    { key: 'home', label: '工作台', icon: 'home', group: 'work' },
    { key: 'tests', label: '我的测试任务', icon: 'test', group: 'work' }
  ]
}

/** Shared pages every role lists after its business pages (same order as the legacy nav). */
export const SHARED_PAGES: RolePage[] = [
  { key: 'sessions', label: '会话', icon: 'terminal', group: 'space' }
]

export function pagesOf(role: EmployeeRole): RolePage[] {
  return [...ROLE_PAGES[role], ...SHARED_PAGES]
}

export const REQUIREMENT_PAGES = ['mine', 'pool', 'designs', 'tests', 'collaboration'] as const
export type RequirementPage = typeof REQUIREMENT_PAGES[number]

/** The preview calls the project list "projects". In the real app it has an existing profiles route.
 * Preserve the personal ZenTao inbox for every employee alongside local requirement work. */
export function workPages(role: EmployeeRole): RolePage[] {
  const pages = ROLE_PAGES[role].map(p => p.key === 'projects' ? { ...p, key: 'profiles' } : p)
  if (role === 'dev') pages.splice(2, 0, { key: 'collaboration', label: '需求协作', icon: 'notes', group: 'work' })
  else {
    const tasks = ROLE_PAGES.dev.find(p => p.key === 'tasks')!
    pages.push({ ...tasks, label: '禅道任务' })
    if (role === 'qa') pages.push(ROLE_PAGES.dev.find(p => p.key === 'bugs')!)
  }
  return [...pages, ...SHARED_PAGES]
}

export function isRequirementPage(page: string): page is RequirementPage {
  return REQUIREMENT_PAGES.some(name => name === page)
}

export function usesRequirementPage(role: unknown, page: string): boolean {
  if (!isEmployeeRole(role)) return false
  if (page === 'home') return role !== 'dev'
  return isRequirementPage(page) && workPages(role).some(item => item.key === page)
}

export function isEmployeeRole(value: unknown): value is EmployeeRole {
  return typeof value === 'string' && (EMPLOYEE_ROLES as string[]).includes(value)
}
