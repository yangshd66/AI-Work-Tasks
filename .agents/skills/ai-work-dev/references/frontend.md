# Vue 3 与旧页面

## 找到真正的渲染入口

- 新业务页面优先放在 `frontend/src/features/<功能>/`，使用 Vue 3、TypeScript、Vite、Pinia。先查 `frontend/src/app/legacyBridge.ts` 的导出及 `ai_work_tasks/web/` 的调用点，判断当前页面由谁挂载。修旧页面的小缺陷可直接改原入口，无需顺便迁移整页。
- 旧壳层负责导航、工作区快照和请求传输。迁移通过 `window.AIWFrontend` 显式暴露挂载、刷新和卸载能力。一个 DOM 区域只有一个渲染方。离开页面清理监听、定时器、异步回调和 Vue 实例，返回时不重复绑定。保留源码模式未构建时的兼容入口。
- 不向 `workspace.js` 继续堆放可独立维护的大段业务逻辑。已有功能只补必要的桥接，避免同一规则在 Vue、旧页面和 Python 各维护一份。

## 模块分工

| 位置 | 责任 |
| --- | --- |
| `types.ts`、`api.ts` | 契约与响应解码。复用 `src/api/workspaceClient.ts` 的 transport，校验 unknown，页面不保存凭据或直连禅道 |
| `selectors.ts`、`selectors.test.ts` | 纯函数处理筛选、排序、分组和展示计算，覆盖空值、缺失关系及边界 |
| `store.ts` | Pinia 管理共享快照与派生状态。临时表单和展开状态留在组件内，不跨功能访问私有 store |
| `components/*.vue` | 使用 `<script setup lang="ts">`，声明 props 和 emits，列表使用稳定业务 ID，共用控件先查 `src/shared/components/` |

按需建文件。遵守 strict 和 noUncheckedIndexedAccess，不用 any 或关闭检查绕过类型错误。异步操作防重复提交和旧响应覆盖新状态，保存后同步列表与详情，失败保留输入。外部文本默认转义。

## 样式与验收

沿用 `workspace.css` 令牌、图标与 `components.css` 映射。日期、下拉等先查 [组件规范](../../../../docs/components.md) 相关章节。禁止新增 CDN、手改 vendor、直接改构建产物。依赖确需变更时同步锁文件，保持本地 CSP、Safari 15 / Chrome 100 构建目标。

验证真实入口中的交互、空态、错误态和返回页面。迁移时用相同脱敏数据、尺寸、主题比较前后截图和关键 DOM，确认 Vue 确实挂载，不能只看到旧壳回退。视觉改动检查深浅色和窄窗口。
