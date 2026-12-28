"""Resolve menu.js routes to tracked component files without executing project code."""
import posixpath
import re
import subprocess
from collections import defaultdict

from ai_work_tasks.tasks.work_task_evidence import git

MENU_FILES = ('src/router/menu.js', 'src/router/menu.ts', 'router/menu.js', 'router/menu.ts')
JS_TOKENS = re.compile(
    r"""//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|"""
    r"""`(?:\\.|[^`\\])*`|[A-Za-z_$][\w$]*|[{}()[\]:,=>;]""",
    re.S,
)


def literal(token):
    if token[:1] in ("'", '"', '`') and not any(part in token for part in ('\\', '${')):
        return token[1:-1]
    return ''


def menu_components(source):
    """Read literal path and import properties from the same JavaScript object."""
    stack = []
    for match in JS_TOKENS.finditer(source):
        token = match[0]
        if token.startswith(('//', '/*')):
            continue
        if token == '{':
            if stack:
                stack[-1].append('{')
            stack.append([])
        elif token == '}' and stack:
            fields = stack.pop()
            route = component = ''
            for i, field in enumerate(fields[:-2]):
                if fields[i + 1] != ':':
                    continue
                key = literal(field) or field
                if key == 'path':
                    route = literal(fields[i + 2])
                elif key == 'component':
                    value = fields[i + 2:i + 12]
                    if ',' in value:
                        value = value[:value.index(',')]
                    for j, part in enumerate(value[:-2]):
                        if part == 'import' and value[j + 1] == '(':
                            component = literal(value[j + 2])
                            break
            if route.startswith('/') and component:
                yield route.rstrip('/') or '/', component
        elif stack:
            stack[-1].append(token)


def component_path(import_name, menu_file, project_path=''):
    if import_name.startswith('@/'):
        path = posixpath.join(project_path, 'src', import_name[2:])
    elif import_name.startswith(('./', '../')):
        path = posixpath.normpath(posixpath.join(posixpath.dirname(menu_file), import_name))
    elif import_name.startswith('/src/'):
        path = posixpath.join(project_path, import_name.lstrip('/'))
    else:
        return ''
    return path if not path.startswith(('../', '/')) else ''


def route_component_scopes(folder, revision, routes, *, project_path=''):
    """Return the tracked component and its directory for each configured route."""
    wanted = set(routes)
    if not wanted:
        return {}
    files = git(folder, 'ls-tree', '-rz', '--name-only', revision, '--').rstrip('\x00').split('\x00')
    tracked = set(files)
    scopes = defaultdict(set)
    menu_roots = (project_path, '') if project_path else ('',)
    for root in menu_roots:
        read_menu_scopes(folder, revision, root, wanted, tracked, scopes)
    return scopes


def read_menu_scopes(folder, revision, root, wanted, tracked, scopes):
    for relative in MENU_FILES:
        menu = posixpath.join(root, relative)
        if menu not in tracked:
            continue
        try:
            source = git(folder, 'show', f'{revision}:{menu}')
        except subprocess.CalledProcessError:
            continue
        for route, imported in menu_components(source):
            if route not in wanted:
                continue
            path = component_path(imported, menu, root)
            if not path:
                continue
            file = next((choice for choice in (path, path + '.vue', path + '.tsx', path + '.js', path + '.ts')
                         if choice in tracked), '')
            if file:
                directory = posixpath.dirname(file)
            elif any(name.startswith(path + '/') for name in tracked):
                directory = path
            else:
                continue
            if directory:
                scopes[route].add((file, directory))


def component_score(file, scopes):
    scores = []
    for component, directory in scopes:
        if file == component:
            scores.append(len(component))
        elif file.startswith(directory + '/'):
            scores.append(len(directory))
    return max(scores, default=0)
