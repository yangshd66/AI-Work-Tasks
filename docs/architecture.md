# AI Work 前后端架构与渐进迁移规范

## 目标与边界

AI Work 是长期维护的本地优先工作台。禅道和 GitLab 仍是业务与代码事实源，用户信息及凭据仍使用原本机目录和系统凭据库。业务关系、代码工作区、AI 会话分别建模，不能把代码仓库当作产品。

**迁移首要约束：原页面原样、原交互原样、原数据原样。** 不因换框架重新设计视觉。所有页面继续共用现有 CSS 主题变量、间距、图标、Shoelace 和 flatpickr；未经另行产品确认，不切换组件库、不重做布局。先以相同测试数据记录截图、关键 DOM 与交互，再逐页替换，保留旧入口。性能及行为修复独立验收。

参考成熟 Vue 工程通用组织方式（API、components、布局、业务页面、stores、hooks、styles），本项目独立实现；不引入其他业务仓库的源代码、素材、私有依赖或内部配置。

## 整体结构（当前实际与目标）

```text
desktop/                         本机窗口、数据根路径、打包与更新
frontend/                        Vue 3 + TypeScript + Vite + Pinia
  src/app/                       应用初始化、与旧壳层桥接；未来路由
  src/api/                       统一 API 客户端与请求/响应解码
  src/shared/components/         可复用的基础按钮、图标、加载等视觉组件
  src/features/
    work-index/  dashboard/  tasks/  bugs/  chat/  projects/  accounts/
      api.ts                     功能接口（WorkspaceTransport 之上）
      types.ts                   请求/响应的类型契约
      store.ts                   页面状态（Pinia）
      selectors.ts               无 DOM 的业务展示计算
      components/                业务组件
      mount.ts                   挂到旧壳层根元素，导出到 legacyBridge
ai_work_tasks/
  __main__.py                    现有 HTTP、授权、API 入口
  domain/                        纯业务规则，无存储、HTTP 与进程依赖
  application/                   用例协调、权限、连接上下文及数据契约
  integrations/
    zentao_tasks.py              禅道协议适配
    agent_runtime/               CLI 事件、命令、app-server 协议与会话池
    workspace_chat.py            会话持久化、SSE 事件流、账号、登录和调度
  core/                          本机配置、既有基础存储与项目配置
  tasks/                         既有工时、任务与审核流程
  workbench/workspace.py          既有工作台 API 兼容门面
  web/                           旧页面壳层和既有设计令牌；打包后的 Vue 资源
tests/                           Python 用例、协议测试、隔离数据测试
frontend/src/**/*.test.ts         TypeScript 功能单测
```

在每个业务功能内由页面组合业务组件，业务组件可依赖 shared，但不得直接访问其他功能的内部 store。API 客户端处理请求与错误，页面不拼接上游 URL，不持有公司 Token。共同状态由 Pinia 管理，局部控件状态留组件内，跨域依赖显式输入。样式从现有令牌取得，禁止在业务组件中另造主题。

后端依赖流：HTTP/兼容门面 → application 用例 → domain 规则；应用层通过明确端口调用 integrations；domain 不能 import integrations、web 或数据库。用户数据、文件和远端副作用留适配层，在应用层做权限、身份、幂等与必要的人工确认。旧 JSON 数据格式先兼容，不做一次性迁移。保持测试替身可替换远端、智能体和时钟。

## 第一批落地

- 新前端工程已接入旧工作台：类型契约、统一 API 客户端、基础组件（按钮 / 图标 / 加载态）与「工作归类」功能的 selectors / store 已就位，构建产物 `aiw-frontend.js` 随旧壳层加载并经桌面自检验证。原试点页「禅道工作」已移除，其归类能力改为通过 `project-sync` 整合进项目树（产品 → 主项目，项目 / 执行 → 节点），不再单独展示；旧壳层继续负责导航与渲染，后续页面按功能逐个迁入 Vue。
- **会话页已整体迁入 Vue**（`frontend/src/features/chat/`：`types` / `api` / `markdown` / `highlight` / `selectors`（纯函数，vitest）/ `store`（Pinia）/ `components/`（ChatPage、ChatSidebar、ChatHeader、ChatMessages、ChatMessage、ChatToolSteps、ChatUsage、ChatComposer、ChatModelPicker、CodeBlock、MarkdownBody）/ `mount.ts`）。旧壳层通过 `legacyBridge.mountChat(el, icons, runtime, openKey)` 挂到 `#chat-vue`，页面函数只负责 `unmountChat()` / `showSessions()` 和少量 `data-action` 桥接（`chat-new`、`chat-context-save`、`chat-task-new`、`chat-open-task`、`agent-login-*`）；原 `workspace.js` 中约 980 行会话实现已删除。接入约定与项目列表一致：`navigate()` / `shell()` 重建 DOM 前先卸载，bundle 缺失时才回退旧 markup。
- **会话事件流**：回合进行中，后端把 job 事件写入带绝对游标的环形队列（丢弃时记录 `_events_dropped`），`GET /api/workspace/chat-events?token=&id=&cursor=` 以 SSE 推送（`id:` 行携带游标，支持 `Last-Event-ID` 续传）；同一动作的 POST 形式返回 `events + cursor`，供不支持流式或 SSE 失败的场景轮询。前端 `api.openChatStream` 用 `fetch` + `ReadableStream` 自行解析 SSE（多行 data、注释、CRLF），连续失败两次后 `fallbackPoll` 降级为 POST 轮询并显示「轮询」状态；事件先入队，再由 `requestAnimationFrame` 一次性 `applyEvent` 到 pending 消息，历史消息行 keyed 且不重渲染。Markdown 渲染为自写解析器输出 AST 后由 Vue 模板递归渲染，不使用 `innerHTML`；代码高亮为自写正则 tokenizer，无第三方运行时依赖，满足离线与 CSP。
- 工作归类拆成纯领域规则与应用用例：`domain/work_index.py` 负责归组与「镜像到项目树」的合并规则（按远端编号去重、不改写本地配置），`application/work_index.py` 负责只读读取与身份校验，`workbench/workspace.py` 的 `project-sync` 在锁内落盘。业务归属逻辑不与网络请求混写。
- CLI 协议事件与命令构造独立为无副作用模块；Codex 会话默认走 **常驻 `codex app-server`**（`agent_runtime/session.py`）：按「CLI 真实登录身份 + 本地账号 + 工作目录」隔离常驻进程，同一键复用初始化与 thread（`thread/start` / `thread/resume`），`item/agentMessage/delta` 逐字输出，`turn/completed` 的 completed / interrupted / failed 分别对应完成、停止、失败；`turn/interrupt` 取消，进程中断时报错而不重跑。**同一常驻进程上的多个会话按 threadId / turnId 订阅各自的事件**（`AppServerClient.subscribe(predicate)` inbox 分发），一个会话的回合不会把 delta 写进另一个会话。**只有 `turn/start` 之前的失败才回退到一次性的 `codex exec`**，回退时沿用原始消息，同一提示词不会执行两次。服务器发起的审批 / 提问一律拒绝，不自动放行；权限与 CLI 路径一致（`workspace-write` 沙箱、`on-request` 审批）。消息记录 `runtime`、`timing`（启动 / 首字 / 回合耗时；`startup_ms` 仅在真正测得时记录）和 `fallback` 原因。`APP_SERVER_ENABLED=False` 可整体回到 CLI。协议、复用、隔离、取消、断线和回退均有模拟服务测试，并以 PATH 注入的模拟 `codex` 对真实后端做过端到端验证（流式、停止、并发、SSE → 轮询降级、回退），不消耗模型额度。
- 账号：「设为当前」对 Codex / Claude Code / Cursor 只是记录偏好，工具仍以本机登录身份回答。`accounts-state` 返回每行的 `identity`（工具当前登录身份）与 `identity_match`；仅当该行就是当前登录账号时允许切换，否则明确提示先「重新登录」。应用启动后（`TaskServer` 与页面初始化各触发一次，进程内去重）后台读取已登录工具的额度，不依赖进入设置页。
- Python 源码模式在尚未构建前端时可使用旧页面；桌面打包必须先通过 TS 类型检查、前端测试和构建，包内必须包含 Vue 资源及第三方许可。构建使用现有兼容 Node，不改变用户全局安装。

## 核心业务工作台迁移（工作台 / 我的任务 / Bug）

三个页面按同一接入模式迁入 Vue：`frontend/src/features/<模块>/` = `types.ts` + `api.ts` + `selectors.ts`（纯函数，vitest）+ `store.ts`（Pinia）+ `components/` + `mount.ts`；旧壳层 `workspace.js` 只保留导航、CSRF、详情请求与复杂弹窗，页面函数在 `#content` 内挂到各自的根元素（`#dashboard-vue` / `#tasks-vue` / `#bugs-vue`），`navigate()` / `shell()` 重建 DOM 前先 `unmountX()`；bundle 缺失时回退旧 markup。

**传输契约与挂载时序。** 所有 Vue 功能只依赖 `WorkspaceTransport = (action, body) => Promise<unknown>`，由壳层的 `featureTransport` 提供（`day-state` 走 `GET /api/work-tasks`，其余 `post(action, body)`），不拼接 URL、不持有 Token。壳层先 `app.mount(el)` 再 `configure(transport, seed)`，因此 **组件 `onMounted` 里的首屏加载必须先 `await nextTick()` 等待 transport**（三个 store 统一提供 `start()`）；直接在 `onMounted` 发请求会读到 null transport 而显示空态。

**Vue ↔ 壳层的两种衔接方式。**

- 槽位模式（任务页）：Vue 渲染列表、筛选、hero 与 footer（保存状态 / 保存 / 取消 / 恢复，`TaskFooter.vue`），并输出一个空的 `<div id="task-legacy-slot">`；壳层把旧版编辑表单 / 工时区的 HTML 填进去。模板里该 slot 无子节点，Vue 不会 patch 其内容，**用户未保存的输入在 Vue 重渲染后依然保留**。为此 `showDetail(key, detail, message)` 与 `rendered()` 返回 `Promise`（`await nextTick()`），壳层 `await` 之后再填 slot。工作台的能力评分卡同理通过 `#score-slot`（`display: contents`）由壳层注入。
- 事件桥：Vue → 壳层用 `document.dispatchEvent(new CustomEvent(...))`：`aiw:task-open {key}`（行点击后由壳层读详情）、`aiw:bug-bound {id,key}` / `aiw:bug-resolved {id,message}`（写回成功后壳层刷新通知）、`aiw:syncing {syncing}`（壳层 `synchronize()` 开始 / 结束时通知共享同步 store 显示 spinner）。按钮一律保留 `data-action` / `data-id`，让旧 `dispatch` 继续处理归档、删除、完成、进入会话等已有弹窗；Vue 内的搜索框加 `data-vue="1"` 让旧 `#search` 监听器跳过。需要 Vue 内部触发写回的场景（Bug 关联 / 解除 / 解决）用 `InjectionKey`（`bugs/actions.ts`，因 `<script setup>` 不能导出）由 `mount.ts` 提供实现，避免组件直接依赖壳层。

**统一同步。** 服务端 `sync-all` 用同一个禅道客户端（60s 缓存）一次完成 `connections.sync → merge_project_work → bugs + annotate_bugs`，`record_sync` 持久化到 `state.sync`；登录后 `autoSyncAfterLogin` 后台调用，各页面从同一份快照读取，不重复请求。前端 `features/work-index/sync.ts` 的 `useSyncStore` 是唯一的同步状态源（`meta / syncing / error / updatedAt / failed`，`run()` 复用 in-flight Promise），工作台、任务页、Bug 页和状态栏 `#sb-sync`（`mountSyncStatus`）都读它，因此一处刷新全部同步显示。Bug 归属由 `annotate_bugs` 给出 `bound`（人工绑定 `auto=false` 优先于自动识别）与 `owner`（`{profile_id, product_id, by}`）；无法核实的归属只报告不猜，写回禅道一律需要用户在对话框中明确确认。

**失败即保留。** 刷新失败时 store 保留上一次有效 `state`，只设置 `error`，页面在列表顶部显示原因并提供重试；详情读取失败显示错误而不是空表单；`load()` 用序号丢弃旧响应，避免切换任务时被慢请求覆盖。

**测试方式。** 纯规则（筛选、归属、周视图、状态文案）在 `selectors.test.ts` 中直接测；挂载行为用 `/* @vitest-environment jsdom */` 的 `mount.test.ts`：以 `createApp` + `createPinia` 挂载真实页面组件，用 fake transport 返回与 Python 端同形的脱敏载荷，按壳层同样的顺序「先 mount 再 configure」，断言 `data-action` 可被旧分发器识别、slot 存在且不被 patch、错误可见且保留旧数据。jsdom 不实现 `<dialog>.showModal()`，测试文件内以 polyfill 设置 `open` 属性。服务端 `tests/test_workspace.py::WorkspaceTests` 覆盖 `sync-all` 的拒绝路径（未连接禅道时不得写盘）。

**已知后续。** 旧版 Bug 页的回退 markup 与函数（`bugsListHTML` 等）仍在 `workspace.js` 中，待确认所有安装都带 bundle 后可删；任务编辑表单与工时区仍是旧 markup 经 slot 注入（工时草稿由壳层 `collectWeekRows` 直接读 DOM，迁入 Vue 需先把草稿搬进 store），是下一步迁入 `features/tasks/components/` 的候选；能力评分卡仍由旧接口渲染。

## 应用壳层与设置中心（6.0）

**统一根应用。** `frontend/src/app/` = `main.ts`（`mountApp`）+ `App.vue` + `router.ts` + `shellStore.ts` + `pinia.ts` + `layouts/`。壳层 `shell()` 在有 bundle 且首次配置就绪时调用 `mountApp(#app, icons, snapshot)` **只挂一次**；之后每次 `shell()` 只 `update(snapshot)` + `setPage(page, key)` + `await rendered()`，不再 `app.innerHTML` 整页重建。`#page-actions` / `#week-caption` / `#content` / `#settings-body` 由 Vue 布局留空，壳层同步填充；业务页面仍经各 `features/<x>/mount` 挂进 `#content`。bundle 缺失、角色未选或首次配置未完成时走原有 `innerHTML` 回退分支（`rolePicker()` / `setupPage()` 不变）。

**共享状态。** `app/pinia.ts` 导出单例 `appPinia()`，根应用与所有 feature mount 共用同一个 Pinia，因此 `useSyncStore` / `useAccountsStore` 在工作台、任务页、Bug 页、设置 → 账号 和状态栏之间天然同步，切页不重复请求。壳层把账号读数经 `appMount.accounts(state)` 直推共享 store；`markDirty()` 经 `tasksMount.setDirty()` 驱动任务页 footer 文案。

**路由。** `router.ts` 用 `createWebHashHistory`（兼容本地 Python 服务），路由名即页面键：`home / tasks / task(/tasks/:key) / bugs / profiles / profile(/profiles/:id) / sessions / session(/sessions/:id) / settings / settings-section(/settings/:section)`；组件为透传，页面渲染仍由 feature mount 负责。壳层 ↔ 路由双向桥接：`navigate()` 调 `syncRoute(push)` 写入路由（跨页 `push`、页内选区 `replace`）；`router.afterEach → onRouteChanged(to)` 把前进 / 后退 / 深链转回 `navigate(page, key)`，`routing` 标志防止循环，`leave()` 拒绝未保存离开时 `router.replace` 回退历史。`week` / `scope` 继续作为 query 参数由各 feature 读取。

**布局。** `layouts/MainLayout.vue` 复用 `.shell / aside / nav / .page-head / .statusbar` 类名和既有折叠（`.shell.folded`）规则，导航按钮保留 `data-action="nav"` 让 `dispatch` 继续执行 `leave()` 守卫；⌘B 经 `appMount.setFolded()` 写入 `shellStore.folded` 并持久化 `aiw.nav.folded`。`layouts/SettingsLayout.vue` 是独立全屏布局（无主菜单）：左列「返回」+ 搜索（⌘F / ⌘,）+ 分组导航，右列 `#settings-body` 由壳层按分区填充；分区键即路由名，`SETTINGS_GROUPS` 定义五组：个性化（外观 / 通用设置 / 快捷键）、工作区（本机工作区 / 连接配置）、智能体（外部智能体 / 账号与用量 / Skills 仓库）、数据管理（已归档任务）、其他（关于与更新）。「返回」目标由 `shellStore.returnTo` 记录（`setPage` 进入设置时写入），`settings-back` 动作经 `leave()` 后 `navigate(returnTo.page, returnTo.key)` 恢复进入前的页面与选中项。

**分区归属。** 6.0 把个人习惯类设置归入「通用设置」（开发软件 / 默认模型 / AI 工具优先级 / 默认 Skills → `defaults-save`），「本机工作区」只保留代码目录与 Git 提交者（`workspace-save` → `connections-save` 部分字段），「快捷键」列出壳层与会话输入框真实注册的快捷键；「连接配置」的「本机 Git」只做跳转。所有分区都是现有能力，没有占位页。

**状态栏。** `layouts/StatusBar.vue` 直接内嵌 `UsageStrip` 与 `SyncStatus`（共享 store），显示软件 / 智能体更新、今日 / 本周 / 本月工时（本月进度以 8h × 当月已过工作日为基准）和快捷动作；`.sb-month` / 智能体文案在 ≤1250px 收起，用量条名称在 ≤1050px 收起。

**壳层回归测试。** `frontend/src/legacy/shell.test.ts` 在 Node 环境显式 `new JSDOM()` 并 `eval` 真实的 `task-scope.js` + `workspace-projects.js` + `workspace.js`，验证登录后只发一次 `sync-all`、手动同步仍走 `sync`、账号页在首次 / 切换 / 重建后都恰好挂载一个 Vue 节点。端到端用 jsdom 加载真实服务页面与真实 bundle（只伪造 `/api/workspace` 的就绪标志），覆盖菜单、设置分区、返回、⌘B、深链、前进后退、无重复挂载。

## 研发工作自动化（7.0）

**业务关联模型。** 禅道产品 → 主项目、项目 / 执行 → 子项目、需求 → 验收上下文、任务 / Bug → 研发工作对象；工作对象再挂仓库 / 分支 / AI 会话 / 提交 / MR / 验证 / 工时草稿 / 交付记录。复用 `work_index`，不另建模型；关联全部用禅道 / GitLab 的真实 ID。规则集中在 `domain/development.py`（纯函数，不 import integrations）：`commit_targets(subject)` 解析 `task #N` / `fix bug #N` / `#N`，`merge_request_targets(title, description, commits)` 读 MR 标题 / 描述 / 提交里的编号，`delivery_state(state, merged_at)` 只有 **merged** 才算交付（`delivered`），已关闭未合并是 `rejected`，待审阅是 `pending`。`owned_deliveries(candidates, tasks, manual=)` 只把 MR 分给明确引用它的任务：引用多个任务或未引用 → 进 `pending` 让用户确认（同分支多任务不再按"分支上最新 MR"归属）。

**人工修正不被自动覆盖。** 自动关联每次读取时重算，与人工绑定通过 `merge_links(stored, found)` 合并：`禅道任务.json` 顶层 `links[task_id] = {commits, mrs, removed}`，`removed` 永久屏蔽自动发现（解除后不再回来），重新绑定可撤销屏蔽。`_pending()` 列出已合并未引用 / 已关闭未合并 / 待审阅的 MR 和未引用编号的提交，由用户在任务详情「交付物」里逐条「属于本任务 / 不属于」。

**研发记录。** `application/development.record(root, key, task, data)` 把本地 Git（`commits_of`，按天读、按作者）、GitLab MR（`merge_requests_of`，只读）、绑定会话（`sessions_of` 读 `chats.json`）、工时（`hours_of`：草稿 + 已写入）、流转与 Bug 步骤（`transitions_of`）、人工说明（`workspace.notes`）汇成一条时间线；`build_record` + `dedupe_events` 去重，自动事实与人工备注分开（`origin: auto | manual`），每条带 `source`。`fingerprint` 随记录内容变化，供成果整理缓存。

**任务开发抽屉与会话。** 在「开发」中选择智能体和项目目录，再新建或绑定聊天。Codex 打开桌面端。发出首条消息后，重新打开抽屉或点击「刷新绑定」，工作台只关联同目录、带本次唯一标记的会话。可以取消等待或手工绑定。解除绑定保留历史消息。

Cursor、Claude Code、CodeBuddy 和 DeepSeek Harness 通过工作台续接。开聊时，抽屉指定的目录优先于任务解析的目录。继续开发时，`dev-launch` 区分工作台会话 ID（`session_id`）与智能体线程 ID（`thread`）。本机已有记录就打开原历史。只有外部线程时，原消息仍在原工具中查看，工作台从本次发言开始记录。首条 `chat-send` 通过 `resume_thread` 复核任务、智能体、线程和目录，绑定失效或不支持续接时提示用户。目录和线程参数只在内存传递。选择模型后，输入栏、会话标题与发送请求使用同一份草稿。更换智能体会开启独立的智能体线程。

**AI 开发上下文。** `development.context(root, key, task, data, full=, role=)`：「开始 AI 开发」自动收集任务 / 需求 / 验收 / 设计 / Bug 描述 / 本地目录 / 分支 / 技术栈 / 规范 / 近期记录 / 提交 / MR；完整版复用 `workspace_ai.prompt`，轻量版只含名称 / 禅道 / 分支 / 版本 / 技术栈 / 验收；缺失资料列入 `missing` 而不是编造；不读凭据；12000 字截断。前端先在 `dialog` 里预览、可编辑，进会话后 `chatMount.prefill(text)` 只预填不自动发送；有绑定会话就打开最新一条，否则按任务新建。

**AI 整理与报告。** `application/summaries.rule_summary(record, day)` 按事实生成 8 个小节（今日完成 / 进度 / 变更摘要 / Bug 根因方案 / 验证结果 / 未完成及风险 / 交付说明 / 工时内容），每节带 `sources`；没有实际执行过的检查标 `unverified`。`model_summary(..., runner)` 让模型只改写文字、保留来源、失败回退规则文本。结果按 `fingerprint` 缓存在顶层 `summaries`（数据没变就复用）。`report(root, records, kind, start, end)` 生成日报（6 项）/ 周报（8 项），工时分 `written` / `draft`，`to_markdown` / `to_feishu` 导出；草稿存顶层 `reports`，只由用户保存、不自动发送。

**智能工时。** `tasks/work_hour_suggest.suggest(root, day, tasks, records, logs, drafts, hours=, ceiling=, history=)`：只对当天有事实（提交 / 会话 / 验证 / 说明）的活跃任务出建议；小时按变更规模估算并受任务剩余容量与当天余量双重封顶，`basis` 写明"工时为估算"；`ai` 比例无依据留空（不固定 80%）；锁定任务（更晚日期已写入）、已有草稿 / 已写入的任务不再建议；不凑满 8 小时。建议只在内存里，用户在「今日工时 → AI 建议」tab 里逐条改小时 / 内容后「加入草稿」（`dev-accept` → `accept_suggestion` → `save_draft(append=True)`），仍走每日上限 / 锁定 / 版本检查；同一任务重复采纳会被拒绝。

**Bug 处理流程。** Bug 详情末尾的 `BugDevPanel.vue` 折叠块读取绑定任务的研发记录（`dev-record` 支持 `bug` 参数）：显示已有已合并的修复（避免重复提交）、代码 MR / 提交 / 验证步骤、关联任务；「方案草稿」可从记录生成后编辑，「写入处理记录」只把文本填入解决表单（不自动写禅道）；「开始 AI 分析」走与任务相同的会话预填路径。解决与关闭仍分开，未确认不自动解决 / 关闭。

**页面接入。** 任务详情 `#task-legacy-slot` 末尾挂独立子应用 `mountDevPanel(el, icons, transport, key, onDevelop, open)`（动作行常显：开始 AI 开发 / 关联会话 / 添加说明；研发记录 / 交付物 / AI 整理三块 `<details>` 默认折叠）。工作台 `DevTodayTile` 显示今日研发记录 + 待核对交付物（`dev-pending` 展开时才读 GitLab）。`#/reports` 路由挂 `mountReports`。工时对话框新增「AI 建议」tab（壳层 `daySuggestHTML` / `daySuggest` / `daySuggestAccept`）。所有动作经 `WorkspaceTransport` 走 `Workspace.action()` 的 `dev-*` 分支（`development_action` / `report_action`），读在锁外、写在 `store.lock()` 内。

**数据桶兼容。** 7.0 在 `禅道任务.json` 顶层增加 `links` / `summaries` / `reports`，它们不是周桶：`Workspace.records()`、`bug_bound()`、`state()` 等遍历和 `TaskStore.weeks(data)` 都跳过没有 `tasks` 映射的顶层键，老数据无需迁移。

**测试。** `tests/test_development.py`（解析 / 交付状态 / 人工绑定 / MR 归属 / 记录 / 上下文）、`tests/test_summaries.py`（8 小节来源 / 模型改写 / 缓存 / 日报周报 / 工时估算与锁定 / `Workspace.action` 全链路：建议 → 采纳不重复、锁定不建议、报告工时与状态一致、草稿保存删除）；`frontend/src/legacy/shell.test.ts` 覆盖任务详情挂载 / 卸载研发块与 `#/reports`。

## 多角色工作台与需求协作（8.3）

**角色与入口。** 员工端在首次配置后锁定角色。`features/roles/index.ts` 的 `workPages` 定义正式菜单，`pagesOf` 定义示例菜单。壳层用 `usesRequirementPage` 判断页面是否适合绑定角色，越界地址回到该角色首页。管理员沿用原有入口。

| 角色 | 正式页面 | 需求操作 |
|---|---|---|
| 产品经理 | 工作台、我的需求 `#/mine`、需求池 `#/pool`、项目 | 起草、查询、编辑、复制、归档与恢复、任务拆分、评审、交接、验收和确认发布 |
| UI 设计 | 工作台、我的设计任务 `#/designs` | 开始任务，提交设计稿链接和版本 |
| 研发 | 原工作台、我的任务、需求协作 `#/collaboration`、Bug、项目 | 登记交付、标记修复、提交测试 |
| 测试 | 工作台、我的测试任务 `#/tests`、Bug | 维护用例与执行结果、登记缺陷、退回研发、回归、提交验收 |

各角色保留会话、设置和原有禅道任务入口。产品、UI、测试菜单把原任务页标为「禅道任务」。研发的「需求协作」按本人负责或关联的工作筛选，可通过禅道任务编号打开「我的任务」和会话。

**正式页面。** `workspace.js` 将本机角色、产品项目目录和已有请求通道交给 `mountRequirements`。详情、编辑和拆分沿用当前列表路径，后缀分别为 `/<id>`、`/edit:<id>`、`/split:<id>`。保存新需求后替换编辑地址。共享组件通过 `requirementContext` 获得正式 Pinia store。切页时卸载应用并忽略迟到的响应，角色或账号变化时清除暂存内容。编辑输入在本次会话内暂存，点击保存才写入磁盘。

**读写边界。** `Workspace.requirement_action` 通过 `application/requirement_sync.py` 核对绑定角色、连接和本机项目。原有 `application/requirements.py` 和 `domain/requirements.py` 继续处理关联记录和阶段校验。`需求.json` 在 requirements、tasks、cases、bugs 之外按禅道站点和账号保存 sync_states。旧文件首次同步时按需补充。普通草稿仍保存在本机。需求修改、任务拆分、提测、回归和确认发布均不触发禅道写回、GitLab 操作或实际发布。

- `requirements-list/get` 读取需求及其关联记录。写操作包括 `requirements-save/split/archive/transition/task/case/bug`。正式页面提交 `expected_updated_at`，服务端在文件锁内比对版本，冲突时保留原文件。成功后原子写入并返回该需求及其完整子记录。日志中的操作者取自本机配置。
- 拆分需先预览并确认。校验任务负责人和依赖关系，已有交付、处理中任务、用例或缺陷时禁止整体覆盖。取消 UI 设计前须移除已有设计任务。交接后修改正文会保留旧版本。
- 退回须填写原因并重新打开对应任务。设计稿使用网页链接。研发提测前须完成研发任务并修复活动缺陷。测试提交验收前须完成测试任务，已有用例全部通过，缺陷全部回归关闭。归档后只允许恢复，确认发布后保留只读记录。

### 跨设备交接与远端确认

1. 各设备从列表用 `requirements-team-set` 选择同一挂载目录。站点摘要区分目录，随机团队标识防止断挂后误连。产品经理用 `requirements-team-share` 逐条确认共享。团队文件只保存允许的业务字段，按禅道产品、项目或执行编号转换本机 ID，不共享本机工作区路径、配置或登录信息。缺少唯一映射时仍保留远端编号，创建任务前要核对本机绑定。
2. `requirement_team.py` 使用同一文件系统上的排他建目录、版本比对和原子替换。要求共享盘支持这些语义。单条快照含历史最多 8 MB，冲突先刷新，损坏或不可用时保留缓存。停用只隐藏记录，归档和恢复随共享保存。权限由共享目录控制，应用角色约束操作入口。若写入机器异常退出后持续提示正在保存，管理员应先确认无人写入，再检查残留的 `.writing` 目录。
3. 可见的正式列表打开时先读本机，每 30 秒检查团队更新，每 3 分钟同时读取禅道。编辑、详情、拆分和角色预览不轮询。手动「立即同步」执行 `requirements-sync`，仅刷新团队用 `requirements-team-refresh`。禅道适配器读取本人指派和已绑定项目。每轮最多处理 20 个目录范围，按需补查最多 20 条需求和 20 项关联任务。分批进度按本机账号保存在 `pull_cursors`。超限或部分失败时提示并保留旧数据。未返回的记录不会被当作删除。
4. `requirement_merge.py` 仅更新未编辑的自动导入稿。若团队已有相同禅道需求，优先合并未改动的导入稿，保留有修改的冲突项。远端状态单独显示，不推进本地阶段。手动关联或解除用 `requirements-story-bind`。已创建或待核对的任务锁定需求关联和重新拆分。
5. `requirement_publish.py` 仅允许产品经理逐项写回。`requirements-publish-preview` 核实归属，生成 5 分钟有效的单次预览票据。`requirements-publish-confirm` 再次校验账号、团队、版本和服务端计划，先持久化待核验标记，再提交创建。未知结果不会重发。`requirements-publish-reconcile` 按编号核对原始任务信息后关联，确实未创建时可在 5 分钟后经二次确认用 `requirements-publish-clear` 解除标记。无需修改团队文件。

### 8.4.1 公司禅道读取与归属

员工端沿用当前账号的页面 JSON 接口。所有列表按远端编号去重。已知总数时检查累计唯一编号数，页码异常、重复页和数据不全均提示错误。仅在页面不存在时尝试旧路径，登录过期或权限不足直接停止该查询。

| 用途 | 读取入口 | 处理规则 |
| --- | --- | --- |
| 产品 | `product-all-0--all` | 合并 `products` 的编号与名称和分页的 `productStats` |
| 某产品下的项目 | `project-all-all-0-order_desc-{product}` | 按产品读取 `projectStats`，排除全站 `projects` 下拉选项 |
| 项目任务 | `project-task-{project}-all` | 保持全状态过滤和排序，包含已完成、无需求的任务 |
| 个人工作 | `my-task-assignedTo`、`my-bug-assignedTo`、`project-view`、`story-view` | 在原始页核对编号后过滤账号和删除标记。按类型和编号去重。先用直接产品编号或项目唯一产品，多产品且缺编号时按需查需求 |
| 需求 | `project-story-{project}`、`product-browse-{product}-0-allstory-0-story` | 项目页先核项目及完整分页，再筛选产品。仅绑定产品时由手动同步每次取一页，检查跨页重复并续读。归档、重复节点或项目读取失败均不扩大到产品范围 |

`application/task_wizard.py` 先处理 `zentao-wizard-tree` 的 `catalog_only` 请求，再按所选 `product` 读取项目。客户端切换产品后丢弃旧响应，关联任务时服务端重新检查详情。未提供参数的旧客户端仍可获取完整目录。项目及任务等连续翻页的查询每次最多 100 页，超过时报告未读全。

`domain/work_index.py` 使用产品编号定位主项目，使用产品编号和项目或执行编号共同定位子项目。同一远端项目在不同产品下可有独立仓库。已归档、同一范围存在重复记录或证据冲突时，停止自动绑定。项目归属每次核对最多 40 个项目，后续同步按 `project_sync_cursor` 续查。仅 `workspace.auto_profile_id` 仍与当前绑定相符的任务允许自动改挂。用户手动选择后清除此标记。旧数据不做破坏性清理。

### 8.4.2 研发个人工作

- 「同步禅道」继续使用现有账号。按站点和账号保存最近一次成功读取的个人指派摘要。任务和 Bug 分开刷新，失败时保留上次结果。已改派的任务退出个人列表，保留本机项目配置、周记录和会话。本人完成的记录可在历史中查看。
- `application/developer_scope.py` 按任务编号合并跨周副本、个人指派和本机任务。任务和 Bug 的编号空间独立。进行中包含已确认归属的未完结任务，暂停、历史、待确认分别展示，归档在设置中恢复。按选中分组生成项目树，项目详情默认跨周期按任务去重。全量项目配置仍供新增任务使用。
- 周工时读取范围不变。历史记录只在首次打开时补查详情与工时，优先按完成日期选择原周。写入本机缓存前重新核对账号、任务编号、指派和项目绑定。归属待确认时不自动选择仓库。旧版本本机创建及缺少指派账号字段的本机记录仍可访问。
- 需求列表和详情均先限定站点、账号和共享目录，再检查负责人、拆分任务负责人、禅道指派或有明确产品与需求编号的本人 Bug。研发只收到相关任务、缺陷和需求目录。共享记录及流程校验继续使用完整数据，避免个人筛选误删同事的交付或跳过阻塞项。
- `requirements-open-task` 先验证需求与本人任务，再复用 `zt-<编号>`。同一任务有多个会话时打开最近会话。`requirements-for-task` 优先查明确任务编号，再查同产品的需求编号。无关联时保留独立任务，冲突时提示核对。角色预览使用示例数据。

### 8.4.3 只读测试与 Bug

- `application/requirement_quality.py` 限制项目全量查询仅供测试角色使用。可选范围来自已绑定的产品与子项目、已同步需求的明确远端编号。无效、冲突或已归档的对象不参与。按需求查看时再次检查当前角色可见范围，读取后再核对一次，丢弃过期响应。
- `integrations/zentao_quality.py` 分页读取 `project-testtask`、`testtask-cases` 和 `project-bug`。按测试单、执行、用例及版本分别核验编号。展开步骤时按执行查回原版本的 `testcase-view`。某张测试单不可读时保留其余结果并提示不完整。
- 仅凭明确的需求、任务或用例关联显示需求下的缺陷。研发额外要求指派给本人或明确关联本人任务。无需求、任务、用例和测试单编号的 Bug 在测试角色的「未关联」中单列。项目查询不会导入为本机协作记录，也不会触发禅道写入。
- 回归用例见 `test_developer_scope.py`、`test_requirement_quality.py`、`test_zentao_quality.py` 和 Vue 各模块交互测试。正式多人试点还需用授权项目在两台设备上复核改派、权限变化、断网重试与并发冲突。

### 8.5 从需求拆分到回归

1. 禅道仍提供已授权的产品、项目、需求正文、验收条件、任务指派、测试单与执行步骤。产品评审检查名称、产品、负责人、功能说明和验收条件。设计稿由 UI 交付。拆分方案按设计、前后端、测试编排，允许同阶段无环依赖。拆分只修改协作记录，创建禅道任务沿用逐项预览和确认。
2. `domain/requirement_handoff.py` 在个人筛选之前计算只读 `handoff`。研发可查看各版设计稿、团队完成数、未修复 Bug 数，仍只操作本人任务。未指定研发的公共问题对本需求相关研发可见。团队 UI 和测试按禅道登录账号核对分工，旧单机记录兼容显示名。前置任务完成后才能交付。研发提交材料、全部完成并修复活动缺陷后，附提测说明转测试。
3. `requirements-case-import` 复用现有详情查询。测试角色在测试阶段主动引用，服务端按产品、项目、需求、测试单、执行和用例版本复核，写入前再次检查需求版本及团队修订。按需求内的用例编号和版本去重。禅道测试单编号与本地拆分任务编号独立。用例从未执行开始，缺少有效关联时仍可手工录入。
4. 首次提测启动第 1 轮。再次提测或产品退回测试时保存此前用例结果、执行人及时间，清空当前实际结果。关联缺陷需先在本轮执行通过再关闭。回归失败重新打开缺陷，退回 UI 时下游任务也需重新交付。无用例、用例未全通过、有未关闭缺陷或测试任务未完成均不可验收。
5. 团队目录标识保持格式 1，8.5 共享需求兼容读取格式 1、2，下一次保存时按格式 2 写出，防止旧端覆盖新字段。团队应同时升级至 1.0.4 或更高版本。原有锁、修订校验、离线只读与共享字段白名单继续生效。提测说明、回归历史和协作 Bug 存在 AI Work 本机或团队目录，未增加禅道写入接口或管理员权限要求。

### 8.6 角色流程助手与交付看板

1. 正式需求详情通过 `requirements-assist-plan` 获取当前角色的步骤和技能选项。`domain/requirement_assist.py` 按阶段、缺陷与退回情况选择步骤，使用当前角色可见的业务信息和交接说明。角色预览使用独立的示例记录。
2. `requirements-assist-run` 在生成前后核对身份、阶段、分工、本机更新时间及团队修订。每步最多选 8 个本角色可用的 Skill，其指令按选择顺序与用户核对的输入组成一次只读 Codex 请求。未启用模型时仍可手工整理。前端按需求暂存草稿，身份变化清空，旧请求不可覆盖新页面。
3. 用户显式确认的 `brief` 随流转提交，服务端校验 `confirm_brief`，成功后写入流转记录。未确认的步骤草稿不进入共享快照。UI 可退回产品补充，研发按是否需要设计退回 UI 或产品，原有提测、回归和验收门槛继续生效。团队目录标识沿用格式 1，支持读取记录格式 1、2、3。历史含交接说明的记录保存为格式 3，其余沿用格式 2。使用新说明前应统一升级，避免旧客户端丢失字段。
4. 管理端 `#/delivery` 使用 `delivery-connect` 在本机按站点和账号记录用户确认的团队目录。`delivery-board` 只读投影其中未归档的共享需求，按产品和项目区分归属，显示阶段、责任人、任务、验收和回归风险。临期以北京时间的当天及随后两天为准，包括未完成任务到期，排除已延期和已发布需求。仅在选定并核对项目后按需查询禅道，结果独立统计，缺页和不可读的数据明确提示。
5. 本地简报保留当前筛选下的需求索引，`delivery-summary` 对交付数据仅接受白名单内的数值计数。用户主动生成后才调用 Codex，需求正文、人员、项目名、目录路径及禅道查询内容均不进入汇总请求。两类助手均不自动流转、修改禅道或发送消息。

### 8.7 默认流程、Skills 编排和团队经验

1. 正式员工端 `requirements-assist-plan` 与管理端 `delivery-workflow-plan` 复用 `application/skill_workflow.py`。本机需求文件的 `workflows` 按站点与账号、角色、阶段分开保存，不进团队快照。分别调用 `requirements-workflow-save` 和 `delivery-workflow-save` 保存或恢复默认。服务端对照步骤目录检查完整性、角色、条件、可用技能与顺序，锁内比较版本，恢复默认也更新版本号。
2. `domain/skill_workflow.py` 只使用角色可见信息。固定组合优先，自动模式继承个人角色默认技能或按技术栈、角色推荐基础技能，再按具体步骤、名称、简介和需求主题补充至多两项专用技能。显式空选择跳过推荐。失效技能跳过并提示。每步最多 8 项，只有点击生成后才使用一次只读模型调用。流程助手支持调整步骤顺序与启停，正式流转仍由需求状态和服务端验收规则决定。
3. 管理端以同一套编辑器排列简报检查项。服务端按当前流程与技能版本计算校验值，生成前比对并从同一份技能快照提取指令。请求中的自定义正文和伪造技能均不参与生成。没有流程校验值的旧入口仍只使用基础统计。
4. `requirements-experience-list/save/archive` 基于正式需求可见性、当前团队、需求修订、禅道产品 ID 和作者账号校验。可信协作目录的 `experiences.json` 使用独立格式 1、团队写锁和原子替换，容量上限 8 MB。经验按条目校验版本，作者可编辑、下架或恢复。应用仅显示同产品或已明确选为全团队的条目，文件访问仍取决于共享盘权限。团队目录离线时停止使用。引用是手工追加的可编辑资料，不会写入技能文件、自动触发模型或回写禅道。

### 8.8 工作台待办、交接提醒和工时一致性

1. **8.8.1 个人工作台**。员工首页挂载 `features/inbox`。产品、设计和测试共用需求页的同步机制，研发首页独立轮询。仅在正式工作台可见时读取，退出即注销。服务端 `requirements-inbox` 先核对站点、账号、绑定角色与项目，再按已授权需求、当前分工和本机指派记录生成五类列表。界面不复制另一份任务或需求。研发和测试的指派 Bug 缓存仅存必要字段，失败保留，确认空列表后移除旧关联。
2. **8.8.2 下一步**。`domain/work_inbox.py` 检查前置依赖、验收条件、设计交付、待修复和待回归状态。可操作项可直接展开原有流程助手，阻塞项指向详情。可选的 `requirements-inbox-advice` 在服务器重新匹配最多 12 个去重对象，调用只读模型，完成后再次核对账号、候选和排序依据。模型只给出序号和理由，客户端用当前列表决定去向。未配置模型、超时或返回无效时仍可操作原列表。
3. **8.8.3 消息**。从可见记录提取交接、退回、分工、设计稿和需求更新。对禅道同一产品和需求，使用两次都能读到的标题、状态、负责人、正文分段摘要比较。首次读取、缺字段或翻页未读到都不产生变更。每类保留最近事件，最多显示最近 100 条消息。已读回执按站点、账号、角色和团队分开存放，更新时持有需求文件锁并复核消息仍可见。不会写进共享目录或外发消息。
4. **8.8.4 同步恢复**。沿用公司现有禅道接口。分别记录团队目录、本人任务、需求、Bug 的读取结果与最近成功时间。已核对的分页结果可以合并，失败不清空缓存。团队轮询与禅道读取独立校验版本。手动同步先刷新任务、项目归属和 Bug，再按绑定读取需求，只读重试不会补发工时或建单。可用 `tests/test_inbox_recovery.py` 在无网络环境复现分页中断、离线恢复、账号切换和重复消息。
5. **工时**。两个入口共用 `web/work-hours.js` 的完成表单和提交摘要。任务详情按天校验草稿版本后仅提交当前任务，日工时按当天版本确认。完成时回读禅道并校验累计耗时、任务状态、所选日期和实际时间。写入结果不明时先核验。状态栏和趋势复用 `TaskStore.task_summary` 的小时口径，已回读的日志与本地写入回执只计一次。

### 8.9 跨角色交接回执

1. **范围和轮次**。仅对已共享、未归档、未发布、存在跨角色交接日志的需求计算回执。以最近一次流转为界，产品在研发阶段直接退回研发也开始新一轮。普通任务进度不影响回执。交接后生成的正文版本和重新拆分记录使之前的确认失效。日志保持原有结构和 300 条上限，长回归流程会优先保留当前交接、最近一次范围变更及之后每人的最新决定。老客户端可读同一目录，确认和管理筛选需要新客户端。
2. **权限和保存**。`requirements-receipt` 接收需求 ID、角色、`expected_updated_at`、布尔值 `accepted` 和 `confirm=true`。账号取自本机连接，角色与工作台绑定一致。接收名单由当前阶段的拆分负责人去重得出，交给产品时取需求负责人。研发另核对个人可见任务，只有关联 Bug 不能代替任务接手。离线、建单结果待核对、共享版本不一致时禁止写入。按团队目录版本比较后写入同阶段日志，重复决定仅复核远端版本。接手不触发禅道写入、任务完成或需求流转。
3. **展示**。`domain/requirement_receipts.py` 从同一快照计算员工端人数、本人状态和管理端名单。员工的 `receipt` 不包含其他人的任务或名单。个人工作台按最新回执给交接人一条进度消息，沿用本机已读记录。管理端可按收发人搜索，待接手包含部分接手，按交接时间从早到晚显示。AI 汇总不增加人员信息。
4. **回归**。`tests/test_handoff_receipts.py` 在隔离目录验证五个员工工作区和管理端的跨设备协作。`tests/test_requirement_receipts.py` 覆盖账号去重、改派、变更后重置和长日志。Vue 详情、列表和看板另测离线、冲突刷新、保留草稿及组合筛选。

### 8.10 交付前检查

1. **入口和权限**。正式需求详情与产品编辑页使用同一 `PreflightDialog`。详情页支持提前检查，正式前进和跳过设计先检查再由人确认。退回和角色预览保留原行为。后端 `requirements-preflight` 要求绑定角色、需求 ID、当前版本与允许的正向目标。它与角色助手共用当前阶段、分工和团队版本校验。
2. **同一快照，两种用途**。`application/requirement_preflight.py` 在副本上模拟本次拟完成的设计或测试任务，并执行原流转校验。副本不提交，不改变任务、轮次、日志或回执。另从个人可见数据生成 `domain/requirement_preflight.py` 的角色检查项，研发仅使用本人工作明细和团队汇总。只有原有交付前置条件可阻止前进。确认后走原有带版本校验的写入流程。编辑页先保存文档，按新版本检查。
3. **禅道证据**。`domain/preflight_evidence.py` 区分已知问题、已满足条件和无法确认的记录。默认检查不发起额外禅道读取。按需调用 `requirements-preflight-quality` 时，服务端从当前需求确定产品和项目，复用测试单、执行记录和 Bug 的只读分页查询及个人范围过滤。按测试单、用例和执行编号匹配引用版本。空结果和部分失败不算通过，远端结果不更新本轮用例。
4. **可选复核**。`requirements-preflight-ai` 仅在预览后明确确认时运行。模型输入仅含固定检查标签、状态、统计和用户主动填写的补充材料。默认不含标题、人员、正文、链接、缺陷描述或原始日志。补充查询和模型调用前后都会核对账号、绑定、交付草稿与快照指纹。慢请求不持有存储锁，迟到结果丢弃。模型不可用时仍可人工检查。
5. **验证**。`test_requirement_preflight.py`、`test_preflight_flow.py`、`test_preflight_evidence.py` 分别验证角色规则、跨设备流程和证据边界。Vue 详情及编辑页测试覆盖取消、补充材料、重试和正式提交顺序。

### 8.11 管理端项目总览

1. **取数范围**。管理端沿用 `delivery-board` 的管理员、站点和账号检查。只分析已共享、未归档的需求。每次读取时由 `domain/delivery_attention.py` 计算 `attention`，不修改团队格式，不新增禅道请求或写入。项目级禅道统计仍独立展示，不归入某条需求或某个人。
2. **跟进规则**。每条需求给出当前环节的角色和负责人，另按延期、质量、退回、前置阻塞、未明确负责人、待接手、临期、验收排序，列出各项事实、跟进角色、明确关联的人和建议。时间按北京时间计算。延期任务只列该任务负责人，产品阶段看需求负责人。仅当前阶段未完成任务的直接前置未完成才提示依赖，多个任务共用一个前置时只算一次。部分接手只列尚未接手的人。已发布需求不生成跟进项。
3. **质量归属**。待修复缺陷按关联研发任务查找跟进人，待回归缺陷和本轮失败用例按关联测试任务查找。缺少关联不按其他任务或操作记录猜测。用例统计忽略明确属于历史轮次的用例，旧快照未注明轮次时兼容为当前记录。
4. **查询与定位**。`frontend/src/features/delivery` 按产品与项目编号对分组，默认展示前五组，按最高优先级和需跟进需求数排列。跟进原因和角色必须命中同一条建议。每组按需求去重，不同原因和角色可能重叠。定位时加载目标所在页，展开并聚焦需求。明细和本地简报保留命中需求的其他建议。旧响应没有 `attention` 时保留原有交付明细，缺失的风险统计不作为零上报。
5. **汇总与回归**。`delivery-summary` 白名单增加需跟进、待接手、当前分工未明确、前置阻塞和质量风险五类需求数。模型不接收跟进人、项目名、需求原文或逐条建议。后端的 `test_delivery_attention.py`、`test_delivery_board.py`、`test_delivery_overview_summary.py` 和前端的 `delivery.test.ts`、`overviewBrief.test.ts` 验证规则、权限、跨产品同号项目和汇总边界。

### 8.12 个人工作台的今日安排

1. **范围与入口**。员工端 `#/home` 复用 Vue 收件箱。`requirements-inbox` 和 `requirements-inbox-read` 在现有可见事项基础上附带当前角色及 `plan`，不创建新数据表、不新增外部查询。旧响应沿用「今日待办」。每行只引用同一快照内一个行动项的 ID，前端拒绝未知、重复或指向消息和同步的引用。点击沿用既有需求、Bug、任务和工时入口。
2. **只列本人可跟进事项**。`domain/work_inbox.py` 按角色、分工、依赖和可见测试轮次计算下一步。往轮用例需重测，其他测试人员的失败不会直接列为本人的回归异常。离线的共享需求仍可提示日期和同步状态。仅有截止日提醒、协作消息或最近会话的记录不进入行动计划。
3. **合并与排序**。`domain/personal_plan.py` 按对象类型与编号合并提醒，工时按任务和日期保留。只合并唯一关联的本人未完成研发任务。归属待确认或跨需求绑定冲突时保留独立任务。选用需求、本人拆分任务与已确认关联任务中最早的有效截止日。工时日期不按任务期限判定逾期。待本人接手的需求先展示交接入口。优先核验未确定的写入结果，再看逾期、退回与质量问题、待接手、今天到期等。筛选条件可以重叠。
4. **可选排序**。当前分类至少两项时可主动调用 `requirements-inbox-advice`。服务端根据 `plan_filter` 重算候选并核对身份、前 12 项顺序和 ID。给模型的事实仅含序号、类型、优先级、距到期天数与布尔标记。模型返回后再次核对，界面丢弃分类切换或快照变化前的建议。未提供筛选键的旧客户端沿用旧候选顺序。排序不会修改事项、确认交接或提交工时。
5. **回归**。`test_personal_plan.py`、`test_inbox_intents.py`、`test_personal_plan_flow.py` 和 `inbox.test.ts` 覆盖跨年日期、归属冲突、交接前后、四角色可见范围、已读隔离和 AI 排序。

### 禅道接口扩展

| 接口变化 | 调整位置 | 必须保留的行为 |
| --- | --- | --- |
| 现有接口增加正文或自定义字段 | `integrations/zentao_tasks.py` 的 `ZenTao.STORY_DOCUMENT_FIELDS` 支持别名元组，如 `'goal': ('businessGoal',)`。也接受顶层或 `doc` 下的标准字段 | 只映射 `DOC_SECTIONS` 中的文本字段，去除 HTML，缺失值不清空已有正文 |
| 更换列表、详情或批量读取接口 | 在应用创建 `Workspace(..., requirement_adapter=...)` 时注入适配器，默认实现为 `application/requirement_zentao.py`。可用 `connect(root)` 替换客户端，保留 `base` 和 `account`。`pull(client, profiles, data, reuse=...)` 返回 stories、tasks、warnings 和可选的 pull_cursors | 禅道编号统一为十进制字符串。只传标准化业务字段，不能把完整响应交给页面或共享盘。账号和站点须与当前连接一致 |
| 更换建任务接口 | 适配器实现 `task_plan`、`verify_plan`、`create_task`、`verify_created`。只改传输时可复用现有计划和核验 | 不绕过预览、确认、归属和版本校验。若将来支持编辑需求、回写 Bug 或流程，逐项增加独立预览与确认，再开放入口 |

接口适配由应用代码决定。共享文件和前端请求不能指定动态模块或远端地址。使用 `tests/test_requirement_zentao.py` 验证自定义字段及分页，`test_requirement_publish.py` 验证可替换接口、跨设备关联和未知结果恢复，`test_requirement_team*.py` 验证共享盘读写与多角色冲突。

**角色预览。** 左下角角色菜单通过 `aiw:preview` 进入、切换、重置或退出预览。壳层保存进入前的页面、选中项和滚动位置。预览使用独立的 `features/preview/store.ts` 与内存示例，不注入正式需求接口，退出后恢复原页面。AI 产品经理助手仅在预览中提供模拟结果。可以在同一次预览中切换角色演练全流程，实际绑定保持不变。

**验证。** `tests/test_requirements.py` 覆盖规则、角色和阶段、关联数据保存、版本冲突与回归。`frontend/src/features/requirements/{store,detail}.test.ts` 覆盖异步切页、提交失败重试、用例及缺陷操作。`frontend/src/legacy/preview.e2e.test.ts` 加载构建后的 Vue 产物和实际壳层，验证正式菜单、保存后跳转、预览隔离与退出恢复。运行前先在 `frontend/` 构建。

## 迁移顺序及验收门槛

1. **基础**：前端构建、类型、基础组件与一个工作功能。真实浏览器确认 Vue 已挂载，而非回退；对比等尺寸、同主题、同脱敏数据的旧/新页面截图和关键元素位置，确保一致。
2. **智能体运行层**：完成 app-server 持久连接、身份隔离、初始化、thread/turn 生命周期、逐字输出、取消、断线恢复、授权请求与审计，使用相同 UI 契约。真实模型对照仅在获准的账号与模型额度下进行；通过后再按功能开关切换。不能因更快而降低权限。
3. **业务工作台**：项目关注、任务及 Bug 自动归属、账号用量、会话目录、设置等按功能迁移；项目归属与仓库映射明确分开。每批保留原行为及可验证回滚。
4. **壳层与复杂页面**：引入 Vue Router 统一路由历史，逐步接管应用布局和用户状态。迁移已通过的页面后再移除旧实现，禁止一开始就更换界面组件体系。
5. **多角色及部署**：再评估共享服务、身份验证/RBAC、协作数据、数据库、审计和 API 版本，先形成契约与原型，审批后实施。

日常开发按[变更影响范围](../.agents/skills/ai-work-dev/references/delivery.md)验证。每批架构迁移交付运行 Python 与前端单元测试、真实入口的脱敏浏览器操作、桌面自测、签名与本地更新包校验。提交备注写明实现范围、验证结果、未完成事项。默认仅显示未完成工作；已完成、已取消可独立查看，取消不计完成。尽可能使用同一应用正式入口，本机验证通过本地一键更新，不新增重复安装。公开发布需用户明确要求。

## 开发命令

```sh
cd frontend
npm ci --no-audit --no-fund  # Node.js 20.19+ 或 22.12+
npm run typecheck
npm test
npm run build
cd ..
python3 -m unittest discover -s tests -v
python3 desktop/build.py --app tasks --publish-only
```

构建脚本自动执行前端步骤。生成文件不提交 Git，锁文件、源代码和测试必须提交。桌面端启动后按用户偏好异步检查更新，工作区 GET 仅读本机状态。检查通过 GitHub Releases 的 `latest/download/AI-Work-<产品>-latest.json` 匿名读取签名清单，安装时重新检查并从签名指定的固定标签下载 ZIP。下载进度走只读接口，安装期间继续互斥写操作。网络不可达时允许同级本机更新源，清单签名、产品、架构、构建时间、SHA-256 或 codesign 验证失败则终止。发布逻辑单独位于 `desktop/release.py`，发布机使用 gh 和本机私钥。两产品共享一个正式 Release，单产品发布沿用另一产品的签名清单。操作详见 README。
