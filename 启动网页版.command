#!/bin/zsh
# 双击即可用浏览器打开 AI Work 网页版工作台。
# 使用本项目的 .local/ 数据目录；如需与桌面版共用数据，把下面 DATA_DIR 改成桌面版目录即可。
cd "$(dirname "$0")" || exit 1

DATA_DIR="${AI_WORK_TASKS_DATA_DIR:-}"
export AI_WORK_TASKS_DATA_DIR="$DATA_DIR"

# 复用已存在的实例，避免重复启动。
if [ -f .local/web.pid ]; then
  OLD_PID=$(cat .local/web.pid 2>/dev/null)
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    URL=$(cat .local/web.url 2>/dev/null)
    if [ -n "$URL" ]; then
      open "$URL"
      exit 0
    fi
  fi
fi

mkdir -p .local
# 首次运行提示：保持窗口打开，方便看到输出。
echo "正在启动 AI Work 网页版…"
echo "关闭此窗口或按 Ctrl+C 即停止服务。"
echo

# 后台启动服务，记录地址后自动打开浏览器，再保持窗口。
python3 -m ai_work_tasks --port 0 > .local/web.log 2>&1 &
SERVER_PID=$!
echo $SERVER_PID > .local/web.pid

# 等待服务打印地址（最多 10 秒）。
for i in {1..20}; do
  URL=$(head -1 .local/web.log 2>/dev/null)
  if [[ "$URL" == http* ]]; then
    echo "$URL" > .local/web.url
    open "$URL"
    break
  fi
  sleep 0.5
done

if [[ "$URL" != http* ]]; then
  echo "启动失败，日志如下："
  cat .local/web.log
  rm -f .local/web.pid
  read -k1 "?按任意键关闭"
  exit 1
fi

echo "工作台地址：$URL"
echo "此窗口保持打开状态；关闭窗口会同时停止服务。"
trap 'kill $SERVER_PID 2>/dev/null; rm -f .local/web.pid .local/web.url; exit 0' INT TERM
wait $SERVER_PID
