#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ ! -x .venv/bin/python ]]; then
  echo '缺少项目 Python 虚拟环境，请按 README 安装桌面构建依赖。'
  exit 1
fi
echo '将公开发布员工端和管理端。若从 1.0/dev 或 1.1/dev 发布，会在验证通过后将合并结果推送到 master。'
exec .venv/bin/python desktop/build.py --publish-github --publish-only --interactive
