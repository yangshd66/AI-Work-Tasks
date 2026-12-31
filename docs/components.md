# 组件库

旧页面由本地服务直接提供静态资源，Shoelace 和 flatpickr 的发布产物放在 `ai_work_tasks/web/vendor/`，通过 `/vendor/<lib>/<file>` 加载。Vue 3 功能在 `frontend/` 用 npm 和 Vite 构建，通过 `legacyBridge.ts` 接入旧页面，见[架构规范](architecture.md)。

> 为什么不用 CDN：页面带 `Content-Security-Policy: default-src 'self'`（见 `ai_work_tasks/__main__.py`），浏览器会拦截所有外部脚本；而且桌面版必须离线可用。

## 选型（2026-12）

| 需求 | 选定 | 备选（未采用）及原因 |
|---|---|---|
| 基础组件（按钮 / 输入 / 下拉 / 对话 / 进度 / 提示） | **Shoelace 2.20.1**（MIT） | Web Awesome：Shoelace 的继任者，但 `date-picker` / `date-input` 是 Pro 付费；TDesign Web Components：整包 7.4 MB，含 mermaid/markdown 等重依赖 |
| 日期选择器 | **flatpickr 4.6.13**（MIT，零依赖，自带简中） | litepie-datepicker：是 Vue 3 组件，无构建环境不可用；vanilla-calendar-pro：体积更大；easepick：GPL |

Shoelace 免费版**没有**日期选择器（官方文档 404），所以日期单独用 flatpickr 补齐。两者都是 Web 标准（Shoelace 基于 Lit 的 Web Components；flatpickr 是普通 DOM），互不冲突。

## 文件清单

```
ai_work_tasks/web/
├── components.css          # 主题桥接：把组件库的变量接到项目的设计令牌上
├── components.js           # 统一入口：主题跟随、资源基路径、日期输入自动升级
└── vendor/
    ├── shoelace/           # @shoelace-style/shoelace 2.20.1 的 cdn/ 子集（3.1 MB）
    │   ├── shoelace-autoloader.js   # 按需注册 <sl-*>，业务代码不用手动 import
    │   ├── components/              # 每个组件一个目录
    │   ├── chunks/                  # 组件依赖的公共分块（相对路径引用，勿改名）
    │   ├── themes/light.css         # 只用它的 color-scheme，颜色由 components.css 决定
    │   ├── assets/icons/            # 仅保留内置组件用到的 18 个图标（原包 2052 个 / 8.4 MB）
    │   └── LICENSE
    └── flatpickr/          # flatpickr 4.6.13（100 KB）
        ├── flatpickr.min.js / .css
        ├── l10n/zh.js      # 简体中文（zh-tw.js 繁体备用）
        └── LICENSE
```

服务端只放行 `web/vendor/` 这一个目录（`workspace.vendor_asset()`），路径解析后仍限制在该目录内，`..` 穿越会被拒绝。项目自己的静态文件仍走 `workspace.ASSETS` 白名单。

## 主题：一套令牌，组件自动跟随

项目的视觉由 `workspace.css` 的设计令牌驱动（五套配色 × 浅/深/跟随系统）。`components.css` 做的事情只有一件：**把 Shoelace 的 `--sl-*` 和 flatpickr 的 `.flatpickr-*` 全部接到这些令牌上**。

```css
/* components.css 节选 */
--sl-color-primary-500: var(--accent);                       /* 主色跟 accent */
--sl-input-background:    var(--surface);                    /* 输入框背景跟 surface */
--sl-input-border-color:  var(--border);
.sl-theme-dark { color-scheme: dark; }                        /* 由 components.js 切换 */
.flatpickr-calendar { background: var(--surface); color: var(--text); }
```

于是切换配色或明暗时，第三方组件**不需要单独维护一套主题**。`theme.js` 切换后会广播 `aiwork:appearance` 事件，`components.js` 监听它来切换 `sl-theme-light / sl-theme-dark` 类。

**新增/修改组件样式时**：优先在 `components.css` 里改变量映射，不要在业务 CSS 里写死颜色。

## 日期选择器：业务代码只写原生 input

业务代码**照旧写原生控件**，升级由 `components.js` 自动完成：

```html
<!-- 自动变成 flatpickr（中文、跟随主题、继承 min/max） -->
<input type="date" name="start" min="2026-01-01" max="2026-12-31">

<!-- 日期区间 -->
<input type="date" name="range" data-date="range">

<!-- 日期 + 时间（等价 datetime-local，也可以直接写 type="datetime-local"） -->
<input type="datetime-local" name="finished_at">

<!-- 显示清空按钮 -->
<input type="date" name="reset_at" data-date="clear">
```

工作方式：

- `MutationObserver` 监听整棵文档，任何地方用 `innerHTML` 重绘插入了新的日期输入，都会被就地升级（幂等，已升级的跳过）。
- 原 `<input>` 被保留并改为 `type="hidden"`，**值仍是 ISO 格式（`2026-12-15`）**，所以现有表单读取（`form.reset_at.value`、`FormData`）完全不用改。旁边会生成一个可见的 `altInput`，显示 `2026年12月15日`。
- 原生 `min` / `max` 属性会传给日历。
- 日历弹层挂在 `<body>`，并通过 **Popover API** 进入浏览器顶层，这样在 `<dialog showModal()>` 里也能盖在对话框之上，且不会被表单的 `overflow` 裁切。
- 选完日期会向原 input 派发 `input` + `change` 事件，沿用现有的脏检查逻辑。

手动触发（一般不需要）：`window.AIW.mount(container)`。

## 下拉菜单：用 `sl-dropdown`，不用手写 `<details>`

账号卡的「…」菜单已经改为 Shoelace 组件，定位 / 视口翻转 / 外点关闭 / Esc / 键盘导航全部由组件负责：

```js
import nothing  // autoloader 会按需注册

menuItem('account-delete', '删除', 'trash', 'danger', data(a.id))
// 生成 <sl-menu-item type="normal" data-action="account-delete" data-tone="danger">
```

`menuItem()` 与 `button()` 共用同一套 `data-action`，所以全局点击分发器不用区分来源；点击后 `workspace.js` 会调用 `dropdown.hide()` 关闭菜单。

## 进度条：`.meter` 是项目自己的组件

状态栏、账号卡、悬停卡共用一个 `.meter`（`workspace.css`），由 `meterHTML(pct)` 生成，按用量自动取色：<60% 主色、60–85% 警告色、≥85% 危险色。这是项目自己的 CSS 组件，不属于第三方库，但同样在 `components.css` 之外维护。

## 角色菜单与预览条（8.0）

左下角「研发 · 角色已锁定」按钮（`button.who`）弹出的是 `.role-menu`，不是 `sl-dropdown`：它是 Vue `MainLayout.vue` 的一部分，用 `role="menu"` / `role="menuitem"` + `aria-expanded` 手写，原因是折叠态需要固定定位到侧栏图标下方（`left:60px; width:260px`），且菜单项要标注「当前绑定」并触发 `aiw:preview` 事件而不是 `data-action`。新写需要折叠态定位的侧栏弹层时沿用这个模式；页面内的下拉仍优先 `sl-dropdown`。

预览期间的 `.preview-strip`（顶部条）、`.pm-row`（工作台 / 列表行按钮）、`.tag.<stage>`（需求阶段色：`draft / review / handoff / ui / dev / qa / acceptance / release / done`）、`.req-*`（需求详情 / 编辑）、`.ai-panel`（AI 助手）都是项目自己的类，统一定义在 `workspace.css` 末尾「8.0 · 多角色工作台」区块。它们只用现有令牌（`--surface`、`--text`、`--line`、`--accent` 等），不引入新变量；深浅色与五套配色下自动跟随，不需要额外覆盖。

## 升级流程

1. **Shoelace**：从 npm 下载新版本的 tarball（`npm pack @shoelace-style/shoelace@<ver>` 或从 jsDelivr 拉 `.tgz`），用其中的 `package/cdn/{components,chunks,themes,shoelace-autoloader.js}` 覆盖 `web/vendor/shoelace/` 对应目录。`assets/icons/` 只保留内置组件实际用到的图标（见上）。升级后**务必**在浏览器里确认 `window.customElements.get('sl-dropdown')` 为函数且控制台无报错。
2. **flatpickr**：替换 `flatpickr.min.js` / `.css` 与 `l10n/zh.js`，版本号写入本文件。
3. 升级后在浅色 / 深色 × 五套配色下各看一眼账号页和任意一个带日期的表单。
4. 把新版本号更新到本文件和 `README.md`。

## Vue 层要不要再引一套 Vue 组件库（2026-12 复评）

**结论：不引入，继续用 Shoelace + flatpickr。** `frontend/` 的 Vue 3 模块与旧壳层共用同一个 `#content`，同一套设计令牌。再引 Element Plus / Naive UI / Ant Design Vue 会：

- 与 Shoelace 功能重叠（按钮 / 输入 / 弹窗 / 下拉各两套），包体多出 1–3 MB，与「桌面版离线、CSP `default-src 'self'`」约束相悖；
- 两套主题变量都要桥接到 `workspace.css` 的令牌，`components.css` 翻倍；
- Vue 组件库的日期选择器（如 `el-date-picker`）比 flatpickr 重，且没有额外收益。

Vue 模块需要基础控件时，**继续用原生 `<input>` / `<select>`**（日期自动升级为 flatpickr），或直接在模板里写 `<sl-*>`（Web Components 在 Vue 里可原生使用）。只有当某个交互在 Shoelace 里确实没有（例如虚拟滚动表格）时，才单独评估按需引入，并记录在本文件。

## 约定

- **不要**在 `workspace.html` 里引入任何外部 CDN；旧页面直接加载的第三方资源放 `web/vendor/`。
- **不要**修改 `vendor/` 里的文件（升级时整体替换）。需要覆盖样式时写在 `components.css`，需要改行为时写在 `components.js`。
- 新页面 / 新表单直接写原生 `<input type="date">`、`<select>`，日期会自动升级；需要更丰富的交互（下拉菜单、对话框、提示）时用 `<sl-dropdown>`、`<sl-dialog>`、`<sl-tooltip>`，并在 `components.css` 里补它们的变量映射。
- 图标：Shoelace 内置图标在 `vendor/shoelace/assets/icons/`，项目自己的图标在 `workspace.js` 的 `icons` 表（`icon('name')`）。
