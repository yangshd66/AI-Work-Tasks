#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ ! -x .venv/bin/python ]]; then
  echo '缺少项目 Python 虚拟环境，请按 README 安装桌面构建依赖。'
  exit 1
fi
echo '将发布员工端和管理端至 GitHub 公开仓库 yangshd66/AI-Work-Tasks。'
exec .venv/bin/python desktop/build.py --publish-github --publish-only --interactive
