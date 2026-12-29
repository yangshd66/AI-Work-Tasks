"""CLI argv builders. No shell strings or subprocess side effects."""
from ai_work_tasks.integrations.agent_runtime.protocols import PROVIDER_NAMES, valid_thread


def build_app_server_command(ident, exe=''):
    """argv of the resident JSON-RPC process (``codex app-server``); '' for agents without one."""
    if ident != 'codex':
        return []
    if not exe:
        raise ValueError(f'未找到 {PROVIDER_NAMES.get(ident, ident)} 命令行，请到「设置 → 外部智能体」查看安装步骤。')
    return [exe, 'app-server']


def build_chat_command(ident, session, model, cwd, mode, first, exe=''):
    """argv for one turn of a local agent CLI; the prompt is written to stdin afterwards."""
    if not exe:
        raise ValueError(f'未找到 {PROVIDER_NAMES.get(ident, ident)} 命令行，请到「设置 → 外部智能体」查看安装步骤。')
    thread = valid_thread(session.get('thread'))
    args = []
    if ident == 'codex':
        if thread and not first:
            args = [exe, 'exec', 'resume', '--json', '--skip-git-repo-check']
            if model:
                args += ['-m', model]
            args += [thread, '-']
        else:
            args = [exe, 'exec', '--json', '--skip-git-repo-check', '--cd', cwd, '--sandbox', 'workspace-write']
            if model:
                args += ['-m', model]
            args += ['-']
    elif ident == 'cursor':
        args = [exe, '--trust', '-p', '--output-format', 'stream-json', '--stream-partial-output', '--workspace', cwd]
        if thread and not first:
            args += ['--resume', thread]
        if mode == 'plan':
            args += ['--mode', 'plan']
        if model:
            args += ['--model', model]
    elif ident == 'claude':
        args = [exe, '-p', '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
                '--permission-mode', 'plan' if mode == 'plan' else 'acceptEdits']
        if thread and not first:
            args += ['--resume', thread]
        if model:
            args += ['--model', model]
    elif ident == 'codebuddy':
        args = [exe, '-p', '--output-format', 'stream-json', '--include-partial-messages', '-y',
                '--permission-mode', 'plan' if mode == 'plan' else 'acceptEdits']
        if thread and not first:
            args += ['-r', thread]
        if model:
            args += ['--model', model]
    elif ident == 'dsh':
        args = [exe, '--profile', 'headless', '--json', '--approval-policy', 'never']
        if thread and not first:
            args += ['--session-id', thread]
        args += ['-']
    else:
        raise ValueError('这个智能体不支持在会话里直接对话。')
    return args
