"""Double-click browser launcher for a Windows source checkout."""
import argparse
import subprocess
import sys
import venv

from desktop.build import ROOT, build_frontend


def ensure_frontend():
    front = ROOT / 'frontend'
    bundle = ROOT / 'ai_work_tasks/web/aiw-frontend.js'
    inputs = [front / name for name in ('package.json', 'package-lock.json', 'vite.config.ts', 'tsconfig.json')]
    inputs.extend(path for path in (front / 'src').rglob('*') if path.is_file())
    if bundle.is_file():
        built = bundle.stat().st_mtime_ns
        if bundle.stat().st_size and all(path.stat().st_mtime_ns <= built for path in inputs):
            return
    print('正在构建网页版，首次运行需要联网安装前端依赖。', flush=True)
    build_frontend(verify=False)


def web_python():
    """Only install missing Windows Credential Manager support into a private venv."""
    try:
        from keyring.backends.Windows import WinVaultKeyring  # noqa: F401
        return sys.executable
    except ImportError:
        pass
    folder = ROOT / 'desktop/build/web-venv'
    python = folder / 'Scripts/python.exe'
    check = [str(python), '-c', 'from keyring.backends.Windows import WinVaultKeyring']
    if python.is_file() and subprocess.run(check, stderr=subprocess.DEVNULL).returncode == 0:
        return str(python)
    print('正在为网页版本地配置 Windows 凭据库，依赖仅安装到项目专用环境。', flush=True)
    requirement = next(line for line in (ROOT / 'desktop/requirements.txt').read_text(
        encoding='utf-8').splitlines() if line.startswith('keyring=='))
    venv.create(folder, with_pip=True)
    subprocess.run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', requirement], check=True)
    subprocess.run(check, check=True)
    return str(python)


def main():
    parser = argparse.ArgumentParser(description='启动 AI Work 网页版')
    parser.add_argument('app', nargs='?', choices=('tasks', 'manage'))
    parser.add_argument('--no-open', action='store_true', help='只打印网址，不打开浏览器')
    args = parser.parse_args()
    app = args.app
    while not app:
        reply = input('1 员工端（默认）    2 管理端\n请选择，按回车确认：').strip()
        app = {'': 'tasks', '1': 'tasks', '2': 'manage'}.get(reply)
    ensure_frontend()
    command = [web_python(), '-m', 'ai_work_tasks', '--app', app]
    if not args.no_open:
        command.append('--open')
    print('请保持此窗口打开，按 Ctrl+C 停止本地服务。', flush=True)
    return subprocess.call(command, cwd=ROOT)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'启动失败，请检查网络和依赖，详见 docs/windows-source.md。\n{error}')
