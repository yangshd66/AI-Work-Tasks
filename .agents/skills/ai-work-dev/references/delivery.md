# 验证、提交与推送

## 按影响面验证

从仓库根目录执行，优先用项目虚拟环境。合并本次涉及的检查项。同一份代码已有可靠结果就复用，变更后重跑受影响部分，失败先定位原因。不要为了验证触发真实禅道写入、消耗模型额度或创建公开版本。

| 影响面 | 需要的检查 |
| --- | --- |
| 仅文档、技能 | 核对引用、命令和示例。技能另验 YAML、相对路径及典型任务的执行边界。无需应用构建 |
| Python 单一功能 | `python -m unittest discover -s tests -p 'test_work_index.py'`，按实际功能换文件。涉及共用入口、存储、角色或跨模块时运行 `python -m unittest discover -s tests` |
| 旧网页 JS、CSS | 修改的普通脚本用 `node --check 文件路径`，在脱敏页面操作受影响流程。涉及 Vue 桥接时加下一项 |
| Vue、TS 或前端构建 | 在 `frontend/` 运行 `npm run typecheck && npm test && npm run build`，页面变更还需真实交互验证。依赖缺失或锁文件变化再执行 `npm ci --no-audit --no-fund` |
| 桌面入口、打包或更新 | `python -m unittest discover -s tests -p 'test_local_update.py'`，并按[桌面规范](release.md)验证受影响产品 |
| 整批架构迁移交付 | 按 [架构文档](../../../../docs/architecture.md) 完成全套回归、脱敏浏览器操作、桌面自测、签名与本地包校验 |

网页验证可用 `python -m ai_work_tasks --data-dir "$(mktemp -d)" --port 0`，管理端加 `--app manage`，结束后只关闭自己启动的实例。不要借用正式用户目录。前端构建要求 Node 20.19+ 或 22.12+ 的兼容版本，优先使用已安装环境。

## 开发完成后默认提交并推送

1. 对照任务检查差异，运行 `git diff --check`。复查分支、已有暂存区和远端。只暂存本次文件或明确属于本次的代码块，不要全量暂存。若其他已暂存改动在不同文件，使用 `git commit --only -- 本次完整文件路径` 限定提交。混改同一文件需用独立索引或按块隔离，不用 --only 提交整份混改文件，不能重置他人改动。排除本地配置、密钥、业务记录、缓存、构建产物和安装包。
2. 用 `git diff --cached --stat`、`git diff --cached --check` 及相关差异核对实际提交内容。验证未通过、改动归属不清或存在冲突时先解决，不能安全分离时报告具体阻塞。
3. 默认一次需求一次提交。标题用 `task 中文改动摘要`、`fix 中文改动摘要` 或 `fix bug #编号 中文改动摘要`，正文简记范围、验证和遗留项。只读任务、无改动或用户要求不提交时跳过。
4. 确认当前本地分支和 GitHub 上的同名目标，核对待推提交，避免带出无关未推提交。确认 origin 指向本项目后，用 `branch=$(git branch --show-current) && test -n "$branch" && git push origin "HEAD:refs/heads/$branch"`。分离头、目标不明或远端分叉先查清，不强推、不切换到默认分支、不自动合并。失败保留本地提交并说明原因。
5. 核对远端分支包含本次提交。回复只列结果、验证、提交与推送状态、必要限制，末行附可复制的提交文案。提交推送后结束，不自动创建 PR、Release、发消息或写禅道。
