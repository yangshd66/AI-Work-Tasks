"""Pure provider metadata and session identifiers shared by runtimes."""
import re


PROVIDER_NAMES = {'codex': 'Codex', 'cursor': 'Cursor', 'claude': 'Claude Code', 'codebuddy': 'CodeBuddy',
                  'dsh': 'DeepSeek Harness', 'workbuddy': 'WorkBuddy', 'custom': '自定义模型'}


def valid_thread(thread):
    thread = str(thread or '').strip()
    return thread if re.fullmatch(r'[A-Za-z0-9][\w.:\-]{0,79}', thread) else ''
