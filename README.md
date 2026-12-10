# AI Work Tasks

本机禅道任务工作台。按周维护任务与开发资料，读取本机 Git 提交，生成可编辑的整数工时草稿，由用户核对后在页面确认写入禅道。

## 独立运行

需要 Python 3.9 或以上和 Git。页面服务只监听本机，网页可在普通浏览器里使用。

1. 在项目根目录创建 `.local`，复制 `local.example.json` 为 `.local/local.json`。设置 `zentao_url`、`zentao_account` 及本机 Git 仓库父目录 `git_root`。也可在每个任务的配置抽屉直接选择一个 Git 项目。Git 作者默认读取各仓库的 Git 配置，可通过 `git_name` 和 `git_email` 覆盖。
2. 在启动进程的环境中设置 `WORK_TASK_ZENTAO_PASSWORD`，或用 `zentao_login_file` 引用仓库之外的本地 Markdown 登录文件。该文件可用「登录地址」「账号」「密码」三个二级标题分别记录一项。兼容当前使用任务详情与日志 JSON 页面及表单的禅道部署，首次使用请先确认能导入单个任务。
3. 执行 `python3 -m ai_work_tasks --open`。端口默认自动分配，可用 `--port` 指定。用 `--data-dir` 或 `AI_WORK_TASKS_DATA_DIR` 即可指定另一个本机数据目录。
4. 导入任务，配置所属项目，读取并检查草稿。用于周末完结的 GitLab 合并请求需要另填 `gitlab_url`、`gitlab_account`，并设置只读 API Token 环境变量 `WORK_TASK_GITLAB_TOKEN` 或指定 `gitlab_token_file`。看板使用北京时间。

Codex 用户可以从此仓库打开项目，使用 `.agents/skills/daily-work-tasks`。定时提醒由使用者在自己的设备上配置。手动打开页面即可生成草稿。

## 分享范围

| 可以进入 Git 的内容 | 保存在各自本机的内容 |
| --- | --- |
| 通用网页、任务配置与附件管理、Git 归属和草稿算法、禅道与 GitLab 连接代码、空配置样例、Codex Skill | 实例地址和别名、个人账号与 Token、工作目录、公司仓库和分支清单、任务历史、工作日志、附件、开发聊天关联、备份和提醒 |

默认 `.local/` 已忽略。指定自定义数据目录时，建议放在版本库以外。公开发布前用示例配置和虚构数据验证一遍。
