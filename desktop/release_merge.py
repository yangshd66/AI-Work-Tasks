"""Prepare a release in an isolated worktree, keeping the developer's checkout untouched."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import subprocess
import tempfile

from desktop.local_update import GITHUB_REPO


def run_git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                          encoding='utf-8', errors='replace')


def git(root, *args):
    result = run_git(root, *args)
    if result.returncode:
        raise SystemExit(f'Git {args[0]} 失败，请检查仓库、网络及访问权限。')
    return result.stdout.strip()


def check_origin(root):
    urls = {prefix + GITHUB_REPO + suffix
            for prefix in ('https://github.com/', 'git@github.com:', 'ssh://git@github.com/')
            for suffix in ('', '.git')}
    for flags in ((), ('--push',)):
        if git(root, 'remote', 'get-url', *flags, '--all', 'origin') not in urls:
            raise SystemExit(f'origin 的拉取和推送地址必须指向 GitHub 仓库 {GITHUB_REPO}。')


def require_clean(root):
    if git(root, 'status', '--porcelain', '--untracked-files=normal'):
        raise SystemExit('工作区存在未提交文件，请先检查、提交并推送后再发布。')
    git_dir = Path(git(root, 'rev-parse', '--absolute-git-dir'))
    for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply'):
        if (git_dir / name).exists():
            raise SystemExit('存在未完成的 Git 操作，请先处理后再发布。')


def fetch_branches(root, branch):
    check_origin(root)
    names = ('master',) if branch == 'master' else ('master', branch)
    refs = [f'refs/heads/{name}:refs/remotes/origin/{name}' for name in names]
    if run_git(root, 'fetch', '--no-tags', '--no-recurse-submodules', 'origin', *refs).returncode:
        raise SystemExit(f'无法更新远端分支，请检查网络并确认 {branch} 已推送到 origin。')
    remote = git(root, 'rev-parse', f'refs/remotes/origin/{branch}')
    if git(root, 'rev-parse', 'HEAD') != remote:
        raise SystemExit(f'{branch} 与远端不一致，请先同步并推送开发代码。')
    base = git(root, 'rev-parse', 'refs/remotes/origin/master')
    if branch != 'master':
        if 'branch refs/heads/master' in git(root, 'worktree', 'list', '--porcelain').splitlines():
            raise SystemExit('本地 master 已在其他工作树中使用，请先处理该工作树。')
        local = git(root, 'for-each-ref', '--format=%(objectname)', 'refs/heads/master')
        if local and run_git(root, 'merge-base', '--is-ancestor', local, base).returncode:
            raise SystemExit('本地 master 有未推送或分叉的提交，请先处理。')
    return base


@dataclass(frozen=True)
class ReleasePlan:
    original: Path
    branch: str
    source: str
    base: str
    root: Path
    revision: str

    def push(self):
        """Only called after the exact merged revision has passed all build checks."""
        require_clean(self.original)
        require_clean(self.root)
        if (git(self.original, 'branch', '--show-current') != self.branch or
                git(self.original, 'rev-parse', 'HEAD') != self.source or
                git(self.root, 'rev-parse', 'HEAD') != self.revision):
            raise SystemExit('构建期间分支或代码发生变化，已停止发布。')
        if fetch_branches(self.original, self.branch) != self.base:
            raise SystemExit('构建期间远端 master 已更新，请重新执行发布。')
        if self.branch == 'master':
            return
        if self.revision != self.base:
            result = run_git(self.original, 'push', '--no-follow-tags', 'origin',
                             f'{self.revision}:refs/heads/master')
            if result.returncode:
                raise SystemExit('推送 master 失败，已停止发版。请核对远端状态和分支保护规则。')
        # Fetch into the local branch without force. Git refuses non-fast-forwards
        # or a branch checked out by another worktree during the build.
        result = run_git(self.original, 'fetch', '--no-tags', '--no-recurse-submodules', 'origin',
                         'refs/heads/master:refs/heads/master')
        if result.returncode or git(self.original, 'rev-parse', 'refs/heads/master') != self.revision:
            raise SystemExit('远端 master 可能已更新，但本地同步核对失败。已停止发版，请先检查两端。')
        print(f'master 已同步到 {self.revision[:12]}。', flush=True)


@contextmanager
def prepare(root):
    root = Path(root).resolve()
    branch = git(root, 'branch', '--show-current')
    if branch not in ('1.0/dev', '1.1/dev', 'master'):
        raise SystemExit('请在 1.0/dev、1.1/dev 或 master 上发布，其他分支不会自动合并。')
    require_clean(root)
    source = git(root, 'rev-parse', 'HEAD')
    base = fetch_branches(root, branch)
    if branch == 'master':
        yield ReleasePlan(root, branch, source, base, root, source)
        return
    print(f'准备将 {branch} 合并到最新 master，原目录保留在 {branch}。', flush=True)
    with tempfile.TemporaryDirectory(prefix='ai-work-release-') as folder:
        work = Path(folder).resolve() / 'merged'
        git(root, 'worktree', 'add', '--detach', str(work), base)
        try:
            merged = run_git(work, '-c', 'rerere.enabled=false', 'merge', '--ff', '--no-edit',
                             '-m', f'task 合并 {branch} 到 master 发布', source)
            if merged.returncode:
                paths = git(work, '-c', 'core.quotePath=false', 'diff', '--name-only', '--diff-filter=U')
                if paths:
                    raise SystemExit(f'合并冲突，已停止推送和发版。请在 {branch} 合入 origin/master，'
                                     f'解决冲突并推送后重试。\n冲突文件：\n{paths}')
                raise SystemExit('合并到 master 失败，未推送或发版。请检查 Git 身份、签名和合并配置。')
            require_clean(work)
            yield ReleasePlan(root, branch, source, base, work, git(work, 'rev-parse', 'HEAD'))
        finally:
            # Only the disposable tree we just created may contain failed builds/conflicts.
            if run_git(root, 'worktree', 'remove', '--force', str(work)).returncode:
                print('临时工作树登记清理失败，请检查 git worktree list。', flush=True)
