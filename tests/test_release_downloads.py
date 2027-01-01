"""The public download links must match the files, roles and release channels."""
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from desktop import downloads

ROOT = Path(__file__).resolve().parents[1]
MAC = 'v1.0.7'
WIN = 'windows-v1.0.7-preview.1'
NOTES = '员工端新增交付检查。\r\n共享需求支持确认接手和撤销。'
OLD_MAC = ('macOS（Apple 芯片）首次安装请下载下方 DMG，拖入应用程序文件夹。'
           ' 本版尚未使用 Apple Developer ID 签名和公证，macOS 可能拦截首次打开。\r\n\r\n' + NOTES)
OLD_WIN = """适用于 Windows 10 / 11 x64。选一个产品下载，运行安装包后从开始菜单打开。

| 产品 | 安装包 | 便携版 |
| --- | --- | --- |
| 员工端 AI Work Tasks | 安装 | ZIP |
| 管理端 AI Work Manage | 安装 | ZIP |

已内置 Python 和网页资源。

安装包尚无 Windows 代码签名。

「设置 → 关于」检查后续正式版。员工端与管理端的数据分开保存，覆盖安装会保留数据。"""
DMGS = ['AI-Work-Tasks-macOS.dmg', 'AI-Work-Manage-macOS.dmg']
WIN_FILES = ['AI-Work-Tasks-Windows-x64-Setup.exe', 'AI-Work-Manage-Windows-x64-Setup.exe',
             'AI-Work-Tasks-Windows.zip', 'AI-Work-Manage-Windows.zip', 'Windows-SHA256SUMS.txt']


def release(tag, body, files, preview=False):
    return dict(id=2 if preview else 1, tag_name=tag, draft=False, prerelease=preview,
                html_url=f'{downloads.RELEASES}/tag/{tag}', body=body,
                assets=[dict(name=name, state='uploaded', size=123) for name in files])


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.mac = release(MAC, OLD_MAC, DMGS)
        self.win = release(WIN, OLD_WIN + '\n\n其他说明', WIN_FILES, True)
        self.writes = []

        def request(path, *, body=None):
            item = {'tags/' + MAC: self.mac, 'tags/' + WIN: self.win, '1': self.mac, '2': self.win}[path]
            if body is not None:
                self.assertEqual(path, str(item['id']))
                self.writes.append(path)
                item['body'] = body
            return item.copy()

        api = patch.object(downloads, 'github', side_effect=request)
        self.api = api.start()
        self.addCleanup(api.stop)
        output = patch('sys.stdout', new_callable=io.StringIO)
        self.output = output.start()
        self.addCleanup(output.stop)

    def test_readme_matches_selected_releases(self):
        config = json.loads((ROOT / '.github/downloads.json').read_text(encoding='utf-8'))
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        chip, _ = downloads.mac_details(readme)
        table = downloads.download_table(config['macOS'], config['windows'], chip)
        self.assertIn(table, readme)
        self.assertIn(f"{downloads.RELEASES}/download/{config['windows']}/Windows-SHA256SUMS.txt", readme)

    def test_existing_release_pages_keep_notes_and_can_be_updated_twice(self):
        downloads.sync(MAC, WIN)
        self.assertEqual(self.writes, ['1', '2'])
        self.assertTrue(self.mac['body'].endswith(NOTES))
        self.assertTrue(self.win['body'].endswith('其他说明'))
        for page in (self.mac['body'], self.win['body']):
            self.assertEqual(page.count('/releases/download/'), 7)
            for tag, files in ((MAC, DMGS), (WIN, WIN_FILES)):
                for name in files:
                    self.assertEqual(page.count(f'{downloads.RELEASES}/download/{tag}/{name})'), 1)
            self.assertIn('v1.0.7 预览版 1', page)
            self.assertIn('Apple 芯片', page)
            self.assertIn('尚未使用 Apple Developer ID', page)
        downloads.sync(MAC, WIN)
        self.assertEqual(self.writes, ['1', '2'])

    def test_invalid_pair_never_changes_either_page(self):
        for change in (dict(prerelease=False), dict(draft=True), dict(tag_name='other'),
                       dict(assets=self.win['assets'][:-1]), dict(body=OLD_WIN.replace('已内置', '手动修改\n已内置'))):
            with self.subTest(change=list(change)), patch.dict(self.win, change), self.assertRaises(ValueError):
                downloads.sync(MAC, WIN)
        with patch.dict(self.mac['assets'][0], state='new'), patch.dict(self.mac['assets'][1], size=0):
            with self.assertRaises(ValueError):
                downloads.sync(MAC, WIN)
        self.assertFalse(self.writes)

    def test_refuses_concurrent_edit_and_broken_markers(self):
        self.api.side_effect = [self.mac, self.win, dict(self.mac, body='新说明')]
        with self.assertRaisesRegex(ValueError, '发生变化'):
            downloads.sync(MAC, WIN)
        with self.assertRaises(ValueError):
            downloads.replace_section(downloads.START + '手工说明', '新表')
        self.assertFalse(self.writes)

    def test_same_tag_after_windows_upload_and_single_product_mac(self):
        section = downloads.download_section(MAC, None, 'Intel', ['Tasks'], unsigned=False)
        self.assertNotIn('Windows', section)
        self.assertNotIn(DMGS[1], section)
        self.mac = release(MAC, '前言\n' + section + '\n' + NOTES, DMGS[:1] + WIN_FILES)
        downloads.sync(MAC, MAC)
        result = self.mac['body']
        self.assertEqual(self.writes, ['1'])
        self.assertTrue(result.startswith('前言\n'))
        self.assertTrue(result.endswith(NOTES))
        self.assertIn('Intel', result)
        self.assertNotIn('预览版', result)
        self.assertNotIn('尚未使用 Apple Developer ID', result)
        self.assertNotIn(DMGS[1], result)
        self.assertIn(f'/download/{MAC}/{WIN_FILES[0]}', result)

    def test_preview_template_only_reads_stable_release(self):
        downloads.sync(MAC, WIN, preview_notes=True)
        self.api.assert_called_once_with('tags/' + MAC)
        self.assertIn(DMGS[1], self.output.getvalue())
        self.assertIn(WIN_FILES[0], self.output.getvalue())
        self.assertNotIn(NOTES, self.output.getvalue())


class ReleaseApiTests(unittest.TestCase):
    def test_api_patch_only_sends_body(self):
        with patch.object(downloads.subprocess, 'check_output', return_value=b'{}') as command:
            downloads.github('1', body='下载')
        args, kwargs = command.call_args
        self.assertIn('PATCH', args[0])
        self.assertEqual(json.loads(kwargs['input']), {'body': '下载'})
