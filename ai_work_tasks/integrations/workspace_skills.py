"""Role-specific Markdown skills. Only files with our frontmatter are managed."""
import hashlib
import json
import re
import uuid
from contextlib import contextmanager
from pathlib import Path

from ai_work_tasks.runtime import atomic, disk_lock, json_text


ARCHIFY_DIR = '~/.agents/skills/archify'
ARCHIFY_PROMPT = (
    f'使用本机 Archify 绘图。先读 {ARCHIFY_DIR}/SKILL.md，按其中的指南用 Node.js 运行同目录下的 bin/archify.mjs。'
    '缺少技能、运行环境或写入权限时说明原因，不自行安装。\n'
    '只查阅任务相关资料，标出关键判断、异常路径和结果。不读取凭据或个人数据，不上传资料，不发布。\n'
    '默认在当前工作区的 .archify/ 下新建独立目录，保留图源和中文交互式 HTML。'
    '运行 Archify 校验，返回文件路径及校验结果，失败时说明未通过的步骤。'
)
ARCHIFY = (
    'Archify 交互图',
    '用本机 Archify 把需求、代码或 Mermaid 画成可离线编辑的 HTML 架构图、流程图或时序图。',
    ARCHIFY_PROMPT,
)


EXAMPLES = {
    'dev': {
        'vue': ('Vue 页面开发', '根据需求、Figma 和接口约定实现或检查 Vue 页面。',
                '1. 从任务路由追踪菜单、页面组件和子模块，沿用项目现有组件与状态管理方式。\n'
                '2. 对照设计与接口检查字段、单位、权限和交互，补齐涉及的加载、空数据和失败状态。\n'
                '3. 验证列表筛选、详情往返及表单提交等受影响路径，记录验证结果和未覆盖项。'),
        'java': ('Java 接口设计', '开发或评审 Java 接口、业务服务与数据访问逻辑。',
                 '1. 对照接口文档和调用方核对字段、可空性、错误码与兼容要求。\n'
                 '2. 沿用现有分层，明确权限校验、事务边界及重试时的重复写入行为。\n'
                 '3. 用正常与边界输入验证接口，对数据变更补充回滚或异常场景。'),
        'python': ('Python 开发规范', '实现或检查 Python 服务、数据处理和自动化脚本。',
                   '1. 核对仓库支持的 Python 版本、运行入口和输入输出约定。\n'
                   '2. 将业务计算与文件、网络操作分开，显式处理超时、空输入及重复执行。\n'
                   '3. 使用临时目录和替代服务验证关键分支，记录可复现的测试命令。'),
        'archify': ARCHIFY,
    },
    'product': {
        'requirements': ('需求梳理与验收', '把原始文档、讨论记录整理成可交接的需求。',
                         '1. 标明资料来源、目标用户、触发场景和本次范围，分开记录已确认事项与待确认问题。\n'
                         '2. 按用户路径拆分功能，列出涉及的数据、权限和异常分支。\n'
                         '3. 为每条需求提供可观察的验收条件，关联设计任务和待确认负责人。'),
        'archify': ARCHIFY,
    },
    'ui': {
        'figma': ('Figma 设计交接', '检查设计稿与需求对应关系，整理开发标注。',
                  '1. 针对每条需求记录 Figma 页面、节点链接及适用版本。\n'
                  '2. 说明复用组件、布局约束、交互与状态差异，核对长文本、无权限和错误反馈。\n'
                  '3. 输出设计变更清单和未定细节，无法访问的节点明确标为待核对。'),
        'archify': ARCHIFY,
    },
    'qa': {
        'test-cases': ('测试用例设计', '从需求、设计和研发变更提取测试场景与回归范围。',
                       '1. 按验收条件关联用例，区分主流程、权限、边界输入与失败恢复。\n'
                       '2. 写明适用环境、前置数据、操作和预期结果，标注受影响的历史功能。\n'
                       '3. 将待执行用例与已验证结果分开，记录复现步骤、版本和实际证据。'),
    },
    'admin': {
        'coordination': ('任务协调与信息核对', '核对任务资料完整性，汇总进度、风险和待确认问题。',
                         '1. 核对任务关联的需求、验收条件、设计和开发资料是否齐全，标明缺失项及负责人。\n'
                         '2. 按任务阶段汇总进度和阻塞原因，区分已确认事项与待确认问题。\n'
                         '3. 输出可执行的协调清单，保留原始资料出处，不代替各角色审核。'),
    },
}

SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
DOCUMENT = re.compile(
    r'---\nname: ([a-z0-9-]+)\ndescription: (.+?)\nmetadata:\n'
    r'  ai-work-role: ([a-z]+)\n  ai-work-name: (.+?)\n---\n([\s\S]+)'
)
ACTIVE = 'SKILL.md'
ARCHIVED = '.SKILL.md.deleted'
SETTING = 'skills-directory.json'


def _document(role, ident, name, description, content):
    # JSON-quoted strings are also YAML scalars. No YAML execution or dependency.
    return (f'---\nname: {ident}\ndescription: {json.dumps(description, ensure_ascii=False)}\n'
            f'metadata:\n  ai-work-role: {role}\n  ai-work-name: {json.dumps(name, ensure_ascii=False)}\n'
            f'---\n\n{content}\n')


def _role(role):
    if not isinstance(role, str) or role not in EXAMPLES:
        raise ValueError('请选择有效的角色。')
    return role


def _directory(root):
    try:
        configured = json.loads((root / SETTING).read_text(encoding='utf-8'))['directory']
    except FileNotFoundError:
        configured = ''
    if not configured:
        return root / 'skills', False
    return Path(configured), True


def _check(directory, role, shared):
    if not directory.is_absolute() or (shared and not directory.is_dir()):
        raise ValueError('共享 Skills 目录不可用，请重新选择或切回个人目录。')
    folder = directory / role
    if (folder.resolve() != folder or directory.is_symlink() or folder.is_symlink()
            or (folder.exists() and not folder.is_dir())):
        raise ValueError('Skills 目录不可用，请选择真实目录。')


def _entry(folder, role):
    """Ignore foreign documents, symlinks and ambiguous archive collisions."""
    if (not SLUG.fullmatch(folder.name) or len(folder.name) > 64 or not folder.is_dir()
            or folder.is_symlink() or folder.resolve() != folder):
        return None
    active, archive = folder / ACTIVE, folder / ARCHIVED
    if active.is_symlink() or archive.is_symlink() or active.exists() == archive.exists():
        return None
    path = active if active.exists() else archive
    if not path.is_file() or path.stat().st_size > 256 * 1024:
        return None
    data = path.read_bytes()
    try:
        match = DOCUMENT.fullmatch(data.decode('utf-8').replace('\r\n', '\n'))
        if not match or match[1] != folder.name or match[3] != role:
            return None
        name, description = json.loads(match[4]), json.loads(match[2])
    except ValueError:
        return None
    content = match[5].strip()
    if not all(isinstance(field, str) and field.strip() for field in (name, description, content)):
        return None
    return _record(path, role, name, description, content, data)


def _record(path, role, name, description, content, data):
    ident = path.parent.name
    return {'id': ident, 'name': name, 'description': description, 'content': content,
            'version': hashlib.sha256(str(path).encode() + b'\0' + data).hexdigest(),
            'builtin': ident in EXAMPLES[role]}


def _state(directory, role, shared):
    _check(directory, role, shared)
    folder = directory / role
    skills, deleted = [], []
    # Keep shared checkouts untouched until someone explicitly edits a skill.
    for ident, fields in EXAMPLES[role].items():
        path = folder / ident / ACTIVE
        if path.parent.exists() or path.parent.is_symlink():
            continue
        document = _document(role, ident, *fields)
        if shared:
            skills.append(_record(path, role, *fields, document.encode()))
        else:
            path.parent.mkdir(parents=True)
            atomic(path, document)
    if folder.is_dir():
        for child in folder.iterdir():
            item = _entry(child, role)
            if item:
                (deleted if (child / ARCHIVED).exists() else skills).append(item)
    order = list(EXAMPLES[role])
    skills.sort(key=lambda item: (order.index(item['id']) if item['builtin'] else len(order), item['name']))
    return {'role': role, 'directory': str(directory), 'shared': shared, 'skills': skills,
            'deleted': sorted(deleted, key=lambda item: item['name'])}


def skills_state(root, role):
    root = Path(root).resolve()
    with disk_lock(root, 'skills.lock'):
        directory, shared = _directory(root)
        return _state(directory, _role(role), shared)


def selected_skills(root, role, ids):
    """Resolve explicit selections in order. Missing rules invalidate the selection."""
    if not isinstance(ids, list) or not all(isinstance(ident, str) for ident in ids):
        raise ValueError('请选择要使用的 Skill。')
    if not ids:
        return []
    items = {item['id']: item for item in skills_state(root, role)['skills']}
    if any(ident not in items for ident in ids):
        raise ValueError('所选 Skill 已移除或不属于当前角色，请重新选择。')
    return [items[ident] for ident in dict.fromkeys(ids)]


@contextmanager
def _writer(directory):
    # Separate local profiles can share one folder, including a network volume.
    lock = directory / '.ai-work-skills.lock'
    try:
        lock.mkdir()
    except FileExistsError:
        raise FileExistsError('共享规范正在修改，请稍后重试。') from None
    try:
        yield
    finally:
        lock.rmdir()


def _fields(body):
    values = []
    for key, label, limit in (('name', '名称', 80), ('description', '用途', 512), ('content', '正文', 50000)):
        raw = body.get(key)
        value = raw.strip() if isinstance(raw, str) else ''
        if not value or len(value) > limit or '\0' in value or (key != 'content' and len(value.splitlines()) > 1):
            raise ValueError(f'Skill {label}需填写 1 到 {limit} 个字符，名称和用途须为单行。')
        values.append(value)
    return values


def _change(directory, role, name, body, state):
    ident = body.get('id')
    restoring = name == 'skill-restore'
    creating = name == 'skill-save' and not ident and not body.get('version')
    if creating:
        ident = 'skill-' + uuid.uuid4().hex[:12]
    else:
        items = state['deleted' if restoring else 'skills']
        current = next((item for item in items if item['id'] == ident), None)
        if not current or current['version'] != body.get('version'):
            raise FileExistsError('Skill 已在其他地方修改或移除，请保留输入并刷新核对。')
    folder = directory / role / ident
    active, archive = folder / ACTIVE, folder / ARCHIVED
    if name == 'skill-save' or restoring:
        title = _fields(body)[0] if not restoring else current['name']
        if any(item['id'] != ident and item['name'].casefold() == title.casefold() for item in state['skills']):
            raise ValueError('当前角色已有同名 Skill，请先修改名称。')
    if creating or not folder.exists():
        folder.mkdir(parents=True)
    if name == 'skill-save':
        atomic(active, _document(role, ident, *_fields(body)))
    elif restoring:
        archive.rename(active)
    elif active.exists():
        active.rename(archive)
    else:
        atomic(archive, _document(role, ident, *EXAMPLES[role][ident]))


def action(root, name, body):
    """Switch repositories without copying private rules, or modify one managed file."""
    root = Path(root).resolve()
    role = _role(body.get('role'))
    with disk_lock(root, 'skills.lock'):
        if name == 'skills-directory':
            raw = body.get('directory')
            if not isinstance(raw, str) or (raw.strip() and not Path(raw.strip()).expanduser().is_absolute()):
                raise ValueError('请选择共享目录的完整路径。')
            directory = Path(raw.strip()).expanduser().resolve() if raw.strip() else root / 'skills'
            shared = directory != root / 'skills'
            state = _state(directory, role, shared)
            atomic(root / SETTING, json_text({'directory': str(directory) if shared else ''}))
            return state
        if name not in ('skill-save', 'skill-delete', 'skill-restore'):
            raise ValueError('未知的 Skill 操作。')
        directory, shared = _directory(root)
        _check(directory, role, shared)
        if not shared and not directory.is_dir():
            # Not ``mkdir(exist_ok=True)``: a sandboxed Python (WorkBuddy's path broker) drops the
            # ``exist_ok`` flag and raises EEXIST on an existing directory. Checking first is correct
            # everywhere and costs nothing.
            directory.mkdir(mode=0o700)
        with _writer(directory):
            _change(directory, role, name, body, _state(directory, role, shared))
            return _state(directory, role, shared)
