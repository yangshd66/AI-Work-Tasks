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
    work-index/
      api.ts                     功能接口
      types.ts                   请求/响应的类型契约
      store.ts                   页面状态
      selectors.ts               无 DOM 的业务展示计算
      components/                业务组件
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
