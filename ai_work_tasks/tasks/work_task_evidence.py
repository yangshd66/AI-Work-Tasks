"""Collect the current user's dated Git evidence on this computer."""
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from ai_work_tasks.runtime import TZ, configuration, default_data_dir, local_path


def git(repo, *args):
    return subprocess.run(
        ['git', '--no-optional-locks', '-C', str(repo), *args], capture_output=True,
        text=True, encoding='utf-8', errors='replace', check=True, timeout=20,
    ).stdout


def local_project(value):
    try:
        directory = Path(value).expanduser()
    except (RuntimeError, KeyError) as error:
        raise ValueError('请输入本机存在的项目目录绝对路径。') from error
    if not directory.is_absolute() or not directory.is_dir():
        raise ValueError('请输入本机存在的项目目录绝对路径。')
    try:
        directory = directory.resolve()
        root = Path(git(directory, 'rev-parse', '--show-toplevel').strip()).resolve()
        relative = directory.relative_to(root).as_posix()
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
        raise ValueError('请填写本机 Git 工作区或其中的项目目录。') from error
    return directory, root, '' if relative == '.' else relative


def read_repo(folder, base, owner_email, owner_name, day, refs=None, *, project_path=''):
    label = folder.relative_to(base).as_posix() if folder.is_relative_to(base) else str(folder)
    pathspec = [':(literal)' + project_path] if project_path else []
    start = day - timedelta(days=2)
    commits = []
    revisions = ['--all', 'HEAD'] if refs is None else refs
    raw = git(folder, 'log', *revisions, '--no-merges', '--since-as-filter=' + start.isoformat(),
              '--format=%x1e%H%x1f%ae%x1f%an%x1f%aI%x1f%s', '--numstat', '--no-renames', '-z', '--', *pathspec)
    for record in raw.split('\x1e'):
        header, _, paths = record.strip('\x00\n').partition('\x00')
        fields = header.split('\x1f', 4)
        if len(fields) != 5:
            continue
        sha, email, name, when, subject = fields
        moment = datetime.fromisoformat(when)
        if ((email.casefold() == owner_email or name.casefold() == owner_name)
                and moment.astimezone(TZ).date() == day):
            changes = {}
            for entry in paths.removeprefix('\n').split('\x00'):
                fields = entry.split('\t', 2)
                if len(fields) == 3:
                    added, removed, path = fields
                    changes[path] = sum(int(count) for count in (added, removed) if count.isascii() and count.isdigit())
            commits.append({
                'commit': sha[:12], 'subject': subject,
                'time': moment.astimezone(TZ).isoformat(),
                'files': list(changes),
                'changes': changes,
            })
    raw_status = git(folder, 'status', '--porcelain=v1', '--ignore-submodules=all',
                     '--no-renames', '-z', '--', *pathspec)
    return {
        'repo': label, 'commits': commits,
        'working_tree': [line for line in raw_status.split('\x00') if line][:50],
    }


def git_root(root=None):
    folder = os.environ.get('WORK_TASK_GIT_ROOT') or configuration(root).get('git_root')
    return local_path(root or default_data_dir(), folder).resolve() if folder else None


def identity(root, folder):
    settings = configuration(root)
    owner = []
    for key in ('email', 'name'):
        value = os.environ.get(f'WORK_TASK_GIT_{key.upper()}') or settings.get('git_' + key)
        if not value:
            try:
                value = git(folder, 'config', '--get', 'user.' + key).strip()
            except subprocess.CalledProcessError:
                value = ''
        owner.append(value.casefold())
    if not any(owner):
        raise ValueError('请设置 Git 作者邮箱或用户名。')
    return tuple(owner)


def repositories(base, prefixes=()):
    if base is None or not base.is_dir():
        return [], ['请配置本机 Git 仓库目录，或在任务中直接选择项目目录。']
    repos = sorted(folder for folder in base.iterdir() if (folder / '.git').exists()
                   and (not prefixes or folder.name.startswith(tuple(prefixes))))
    warnings = []
    if not repos:
        return [], ['目录中没有已检出的 Git 仓库。']
    jobs = []
    for repo in repos:
        jobs.append(repo)
        try:
            if (repo / '.gitmodules').is_file():
                paths = git(repo, 'config', '--file', '.gitmodules', '--get-regexp', r'^submodule\..*\.path$')
                for line in paths.splitlines():
                    child = repo / line.split(maxsplit=1)[1]
                    if (child / '.git').exists():
                        jobs.append(child)
        except (OSError, subprocess.SubprocessError):
            warnings.append(f'{repo.name}：未能读取子模块目录。')
    return jobs, warnings


def collect(day, root=None):
    base = git_root(root)
    jobs, warnings = repositories(base, configuration(root).get('repository_prefixes', []))
    results = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        def read(folder):
            return read_repo(folder, base, *identity(root, folder), day)
        futures = [(folder, pool.submit(read, folder)) for folder in jobs]
        for folder, future in futures:
            try:
                results.append(future.result())
            except (OSError, subprocess.SubprocessError, ValueError):
                warnings.append(f'{folder.relative_to(base)}：未能读取本地 Git 记录。')
    return {'repositories': results, 'warnings': warnings}
