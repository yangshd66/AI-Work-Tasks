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

## 多角色工作台与产品经理流程（8.0 / 8.1）

**角色菜单统一配置。** `frontend/src/features/roles/index.ts` 是五个角色（product / ui / dev / qa / admin）菜单与页面的唯一来源：`EMPLOYEE_ROLES`、`ROLE_META`（名称、首页、工作台标题）、`ROLE_PAGES`（每个角色侧栏可见的页面）、`SHARED_PAGES`（工作空间 / 会话 / 设置）。`shellStore.workNav` 据此计算当前导航，`MainLayout.vue` 渲染；管理员的菜单仍由旧壳层提供（管理员不参与预览）。

**角色预览是一层覆盖，不是路由。** 左下角「研发 · 角色已锁定」是可点击菜单（`button.who`，`aria-haspopup`）；选择员工角色后，壳层 `previewEnter(role)` 记住 `{page, key, scroll}`、卸载当前页面模块、把 `#content` 交给 `mountPreview()`，预览期间 `navigate()` 短路到 `appMount.setPage`，不触碰真实页面。`dispatch('nav')` 同样转发给 `previewMount.open(id)`。预览数据在独立的 Pinia store（`features/preview/store.ts`）里，与真实工作台共享同一个 Pinia 实例但**不读不写任何后端动作**：所有流转、拆分、Bug、用例都是内存操作，`fetch` 不会出现 `requirements-*`。Vue 布局 → 壳层的唯一通道是 `document` 上的 `aiw:preview` CustomEvent（`{role}` 切换 / `{exit:true}` 退出 / `{reset:true}` 重置）。退出时 `navigate(back.page, back.key)` 回到原页面并恢复滚动位置、筛选与草稿。顶部「角色预览 · 示例数据」条可直接切换其他角色或重置示例数据。

**产品经理业务链（预览内为模拟，后端有真实实现）。**

| 能力 | 前端 | 真实禅道 |
|---|---|---|
| 我的需求 / 需求池 / 新建 / 编辑（9 段正文、Markdown 预览、草稿自动保存、交接后修改版本 +1 保留 revisions） | `features/requirements/components/*`，规则在 `domain.ts` | **不写禅道**。后端 `Workspace.requirement_action` 把需求存到数据目录 `需求.json`（`requirements-save/list/get/split/transition/archive`，`disk_lock` 内写入，`domain/requirements.py` 纯规则镜像前端）；真实禅道需求写回仍需人工确认，未实现 |
| AI 产品经理助手（整理 / 场景 / 遗漏 / 验收标准 / 设计提示词 / 拆分建议 / 用例 / 进度） | `AiPanel.vue`，结果按 `## 标题` 切分，支持局部采纳 | **模拟**：`store.runAi` 用确定性模板生成，不调用模型、不消耗额度；接入真实模型时复用 `workspace_ai.Runs` |
| 需求拆分分派（UI / 前端 / 后端 / 测试，两步提交预览） | `SplitTasks.vue`，`validate_split` 校验名称与负责人 | 任务只存在预览 / `需求.json`；**不创建禅道任务**（禅道新增任务向导仍走 7.3 的 `task-new` 流程） |
| 跨角色流转（提交 → 评审 → 交接 → UI → 研发 → 测试 → 验收 → 发布；退回需备注并 reopen 下游任务；`needsUi=false` 跳过 UI） | `RequirementDetail.vue` 5 tab；`applyTransition` 纯函数 | 阶段与流转记录只在 `需求.json`；**不同步禅道需求状态** |
| UI 提交设计（链接必填，版本号）/ 研发完成提测 / QA 登记 Bug → 退回 → 修复 → 回归 → 通过 | 同上；研发「标记已修复」自动完成本轮 reopened 的研发任务，只需再「完成并提测」送回测试；QA 工作台另有「研发修复中」区块 | Bug 只在预览 / `需求.json`；真实禅道 Bug 流程见上文「Bug 处理流程」 |

**禅道接口现状（截至 8.1）。** 真实读写：登录、任务同步、任务详情 / 需求 / 验收信息读取、个人工时写入、Bug 读取与解决 / 关闭（人工触发）。**只读或未接入**：需求（`ZenTao.stories` 读取、`story-save` 沿用旧路径）、需求状态写回、从拆分任务批量创建禅道任务、设计稿 / MR 关联到禅道需求。以上均在文档与界面标注为「示例数据」或「模拟」。

**测试。** `frontend/src/legacy/preview.e2e.test.ts` 用真实构建的 bundle + 真实 `workspace.js` 在 jsdom 里跑完整演示链（研发绑定 → 我的任务 → 预览产品经理 → bucket → 新建 → 保存 → 拆分 → 交接 → UI 提交设计 → 研发提测 → QA 登记 Bug / 退回 → 研发修复 / 提测 → 回归 → 测试通过 → 验收 → 发布 → 流转记录 9 条 → 退出恢复 `#/tasks`），并断言全程未触发 `/workspace/role` 或确认框。`features/preview/{store,mount}.test.ts` 覆盖纯后端跳过 UI、AI 局部采纳不覆盖原文、草稿保存。后端 `tests/test_requirements.py`（7 用例）覆盖规则与 `Workspace` 动作、角色门禁。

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
