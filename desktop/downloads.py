"""Shared GitHub download table. Editing the table never creates a release or replaces assets."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from desktop.local_update import GITHUB_REPO, RELEASES

STABLE = re.compile(r'v[0-9]+\.[0-9]+\.[0-9]+')
PREVIEW = re.compile(r'windows-(v[0-9]+\.[0-9]+\.[0-9]+)-preview\.([0-9]+)')
PRODUCTS = ('Tasks', 'Manage')
MAC_FILES = {p: f'AI-Work-{p}-macOS.dmg' for p in PRODUCTS}
WINDOWS_FILES = {f'AI-Work-{p}-Windows{suffix}' for p in PRODUCTS for suffix in ('-x64-Setup.exe', '.zip')}
WINDOWS_FILES.add('Windows-SHA256SUMS.txt')
START = '<!-- ai-work-downloads -->'
END = '<!-- /ai-work-downloads -->'


def download_table(mac, windows, chip, products=PRODUCTS):
    rows = [
        '| 系统与版本 | 员工端 · AI Work Tasks | 管理端 · AI Work Manage |',
        '| :--- | :---: | :---: |',
    ]
    if windows:
        preview = PREVIEW.fullmatch(windows)
        if not preview and not STABLE.fullmatch(windows):
            raise ValueError('Windows 标签无效')
        version = f'{preview[1]} 预览版 {preview[2]}' if preview else f'{windows} 正式版'
        cells = [f'**Windows 10 / 11** · x64<br>[{version}]({RELEASES}/tag/{windows})']
        for product in PRODUCTS:
            base = f'{RELEASES}/download/{windows}/AI-Work-{product}-Windows'
            cells.append(f'[安装包 EXE]({base}-x64-Setup.exe) · [便携版 ZIP]({base}.zip)')
        rows.append('| ' + ' | '.join(cells) + ' |')
    if mac:
        if not STABLE.fullmatch(mac) or chip not in ('Apple 芯片', 'Intel'):
            raise ValueError('macOS 标签或架构无效')
        cells = [f'**macOS** · {chip}<br>[{mac} 正式版]({RELEASES}/tag/{mac})']
        for product in PRODUCTS:
            url = f'{RELEASES}/download/{mac}/{MAC_FILES[product]}'
            cells.append(f'[安装包 DMG]({url})' if product in products else '本版未提供')
        rows.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(rows)


def download_section(mac, windows, chip, products=PRODUCTS, *, unsigned=True):
    parts = [
        START, '## 下载 AI Work',
        '产品、UI、研发和测试人员选 **员工端**，团队管理员选 **管理端**。无需登录 GitHub。',
        download_table(mac, windows, chip, products),
    ]
    tips = []
    if windows:
        tips.append('- **Windows**　推荐运行 EXE 安装。使用便携版时，请完整解压 ZIP 后再打开程序。')
    if mac:
        tips.append('- **Mac**　打开 DMG，将应用拖入「应用程序」文件夹，再从该文件夹启动。')
    if windows and mac:
        tips.append('- **更新**　在「设置 → 关于」检查正式版。Windows 下载后退出程序再安装，Mac 可在应用内更新。')
    elif mac:
        tips.append('- **更新**　在「设置 → 关于」检查并安装正式版更新。')
    parts.append('\n'.join(tips))
    if windows:
        parts.append('员工端与管理端的数据分开保存，覆盖安装会保留数据。试用前建议备份本机数据。')
        parts.append(f'Windows 安装包尚未签名，可用 PowerShell 的 `Get-FileHash` 对照 [SHA-256 清单]'
                     f'({RELEASES}/download/{windows}/Windows-SHA256SUMS.txt)。'
                     '已内置 Python 和网页资源。如缺少 [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)，'
                     '请按提示安装。')
    if mac and unsigned:
        parts.append('Mac 版尚未使用 Apple Developer ID 签名和公证，macOS 可能拦截首次打开。')
    parts.append(END)
    return '\n\n'.join(parts)


def replace_section(body, section):
    """Keep release notes and manual additions outside the managed section intact."""
    if START in body or END in body:
        if body.count(START) != 1 or body.count(END) != 1 or body.index(START) > body.index(END):
            raise ValueError('下载区标记异常，保留原说明')
        return body.split(START)[0] + section + body.split(END)[1]
    # Before this table existed the two publishers emitted different introductions.
    if re.match(r'^macOS（(Apple 芯片|Intel)）首次安装请下载下方 DMG，', body):
        first, _, notes = body.partition('\n')
        if not first.rstrip().endswith(('无需登录 GitHub。', 'macOS 可能拦截首次打开。')):
            raise ValueError('无法确认旧版 macOS 安装说明')
        return section + '\n\n## 本版更新\n\n' + notes.lstrip()
    if body.startswith('适用于 Windows 10 / 11 x64。选一个产品下载，'):
        old, end, notes = body.partition('员工端与管理端的数据分开保存，覆盖安装会保留数据。')
        prefixes = ('适用于 Windows', '| 产品 |', '| --- |', '| 员工端 AI Work Tasks |',
                    '| 管理端 AI Work Manage |', '已内置 Python', '安装包尚无 Windows', '「设置 → 关于」')
        lines = [line for line in old.splitlines() if line.strip()]
        if end and len(lines) == len(prefixes) and all(s.startswith(p) for s, p in zip(lines, prefixes)):
            return section + notes
    raise ValueError('无法识别原下载区，保留原说明')


def github(path, *, body=None):
    command = ['gh', 'api', f'repos/{GITHUB_REPO}/releases/{path}']
    data = None
    if body is not None:
        command += ['--method', 'PATCH', '--input', '-']
        data = json.dumps({'body': body}).encode()
    return json.loads(subprocess.check_output(command, input=data))


def assets(release, tag, preview):
    if release['tag_name'] != tag or release['draft'] or release['prerelease'] != preview:
        raise ValueError('发布标签或发布状态不匹配')
    return {asset['name'] for asset in release['assets']
            if asset['state'] == 'uploaded' and asset['size'] > 0}


def mac_details(body):
    intro = body.split(END)[0]
    arch = re.search(r'(?:^macOS（|\*\*macOS\*\* · )(Apple 芯片|Intel)', intro)
    if not arch:
        raise ValueError('无法识别 macOS 架构')
    return arch[1], '尚未使用 Apple Developer ID' in intro


def sync(mac, windows, *, preview_notes=False):
    """Validate both channels before updating either release's body."""
    if not STABLE.fullmatch(mac) or not (mac == windows or PREVIEW.fullmatch(windows)):
        raise ValueError('无效的发布组合')
    stable = github('tags/' + mac)
    files = assets(stable, mac, False)
    products = [p for p, name in MAC_FILES.items() if name in files]
    if not products:
        raise ValueError('未找到 macOS 安装包')
    chip, unsigned = mac_details(stable['body'])
    section = download_section(mac, windows, chip, products, unsigned=unsigned)
    if preview_notes:
        print(section)
        return
    releases = [stable]
    if windows != mac:
        releases.append(github('tags/' + windows))
    available = assets(releases[-1], windows, windows != mac)
    if not WINDOWS_FILES <= available:
        raise ValueError('Windows 附件不完整，保留原说明')
    changes = [(r, replace_section(r['body'], section)) for r in releases]
    for release, body in changes:
        if body == release['body']:
            continue
        path = str(release['id'])
        current = github(path)
        if (current['body'] != release['body'] or
                assets(current, release['tag_name'], release['prerelease']) !=
                assets(release, release['tag_name'], release['prerelease'])):
            raise ValueError('发布说明或附件在操作期间发生变化')
        updated = github(path, body=body)
        if (updated['body'].splitlines() != body.splitlines() or updated['draft'] or
                updated['tag_name'] != release['tag_name'] or updated['prerelease'] != release['prerelease']):
            raise ValueError('发布说明核对失败')
        print(updated['html_url'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--pair', type=Path, help='同步已发布的 macOS 正式版和 Windows 预览版说明')
    action.add_argument('--stable', help='Windows 附件上传完成后刷新同一正式版的说明')
    action.add_argument('--preview-notes', help='为待发布的 Windows 预览版生成说明')
    args = parser.parse_args()
    if args.preview_notes:
        sync(github('latest')['tag_name'], args.preview_notes, preview_notes=True)
    elif args.stable:
        sync(args.stable, args.stable)
    else:
        pair = json.loads(args.pair.read_text(encoding='utf-8'))
        preview = PREVIEW.fullmatch(pair['windows'])
        if preview and preview[1] == pair['macOS']:
            sync(pair['macOS'], pair['windows'])
        else:
            print('当前首页没有配套的独立预览版，保留各版发布说明。')
