"""Refresh the default branch's download table from published GitHub assets."""
import argparse
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

from desktop import downloads as dl


def section(pair, chip, unsigned):
    mac, windows = pair['macOS'], pair['windows']
    checksum = f'{dl.RELEASES}/download/{windows}/Windows-SHA256SUMS.txt'
    notice = 'Windows 安装包未签名。'
    if unsigned:
        notice += 'Mac 版尚未使用 Apple Developer ID 签名和公证。'
    return '\n\n'.join([
        dl.START,
        f'点击下表即可下载，无需登录 GitHub。Windows 推荐安装包 EXE，Mac 请先确认使用 {chip}。',
        dl.download_table(mac, windows, chip),
        '[Windows 安装与更新](#windows-安装与更新) · [macOS 安装与更新](#macos-安装与一键更新) · '
        f'[查看最新正式版]({dl.RELEASES}/latest)',
        f'{notice}首次打开时系统可能提示风险。Windows 用户可核对 [SHA-256 清单]({checksum})。',
        dl.END,
    ])


def version(tag):
    preview = dl.PREVIEW.fullmatch(tag)
    stable = preview[1] if preview else tag
    if not dl.STABLE.fullmatch(stable):
        raise ValueError('首页版本号无效')
    return tuple(map(int, stable[1:].split('.')))


def select_releases(previous):
    """Use the latest complete set per platform. Never trust a queued event's tag."""
    latest = dl.github('latest')
    tag = latest['tag_name']
    if not dl.STABLE.fullmatch(tag) or not dl.STABLE.fullmatch(previous['macOS']):
        raise ValueError('需要三段式正式版标签')
    files = dl.assets(latest, tag, False)
    releases = {tag: latest}
    pair = dict(previous)
    for platform, required in (('macOS', set(dl.MAC_FILES.values())), ('windows', dl.WINDOWS_FILES)):
        current = previous[platform]
        if version(tag) >= version(current) and required <= files:
            pair[platform] = tag
            continue
        # Missing attachments, a partial build, or a late run for an older release.
        if current not in releases:
            releases[current] = dl.github('tags/' + current)
        available = dl.assets(releases[current], current, bool(dl.PREVIEW.fullmatch(current)))
        if not required <= available:
            raise ValueError(f'{platform} 没有完整的可用附件，保留原首页')
        print(f'{platform} 保留 {current}')
    chip, unsigned = dl.mac_details(releases[pair['macOS']]['body'])
    return pair, chip, unsigned


def verify_public(pair):
    """Probe the exact public links without sending the Actions token or downloading packages."""
    for tag, names in ((pair['macOS'], dl.MAC_FILES.values()), (pair['windows'], dl.WINDOWS_FILES)):
        for name in sorted(names):
            req = Request(f'{dl.RELEASES}/download/{tag}/{name}', method='HEAD')
            for delay in (2, 5, 0):
                try:
                    with urlopen(req, timeout=15) as response:
                        if response.status != 200:
                            raise OSError('下载地址不可用')
                    break
                except OSError:
                    if not delay:
                        raise RuntimeError(f'{tag} 的 {name} 无法匿名访问，保留原首页') from None
                    time.sleep(delay)


def refresh(root, *, check=False):
    readme = root / 'README.md'
    config = root / '.github/downloads.json'
    body = readme.read_bytes().decode('utf-8')
    if dl.START not in body or dl.END not in body:
        raise ValueError('README 缺少下载区标记')
    previous = json.loads(config.read_text(encoding='utf-8'))
    pair, chip, unsigned = select_releases(previous)
    block = section(pair, chip, unsigned)
    if '\r\n' in body:
        block = block.replace('\n', '\r\n')
    updated = dl.replace_section(body, block)
    verify_public(pair)
    print(f"macOS {pair['macOS']} · Windows {pair['windows']} · 7 个公开链接已验证")
    if check or (body == updated and previous == pair):
        return
    readme.write_bytes(updated.encode('utf-8'))
    config.write_bytes((json.dumps(pair, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true', help='核对正式版和公开链接，不写入文件')
    args = parser.parse_args()
    refresh(Path(__file__).resolve().parents[1], check=args.check)
