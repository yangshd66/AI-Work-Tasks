"""Exercise the homepage workflow without creating a tag or touching a real repository."""
from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from desktop import downloads as dl, homepage


MAC = 'v1.0.7'
WIN = 'windows-v1.0.7-preview.1'
NEW = 'v1.0.8'
DMGS = set(dl.MAC_FILES.values())


def release(tag, files, *, chip='Apple 芯片', unsigned=True):
    preview = bool(dl.PREVIEW.fullmatch(tag))
    return dict(tag_name=tag, draft=False, prerelease=preview,
                body='' if preview else dl.download_section(tag, None, chip, unsigned=unsigned),
                assets=[dict(name=name, state='uploaded', size=100) for name in sorted(files)])


class HomepageTests(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        ctx.enter_context(redirect_stdout(io.StringIO()))
        self.root = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        self.readme = self.root / 'README.md'
        self.config = self.root / '.github/downloads.json'
        self.config.parent.mkdir()
        previous = {'macOS': MAC, 'windows': WIN}
        self.config.write_text(json.dumps(previous), encoding='utf-8')
        self.prefix = '# 团队工作台\n\n## 下载 AI Work\n\n'
        self.suffix = '\n\n## 保留手写说明\n示例 v1.0.7\n'
        old = homepage.section(previous, 'Apple 芯片', True)
        self.readme.write_bytes((self.prefix + old + self.suffix).encode())
        self.releases = {'latest': release(NEW, DMGS),
                         'tags/' + MAC: release(MAC, DMGS),
                         'tags/' + WIN: release(WIN, dl.WINDOWS_FILES)}
        ctx.enter_context(patch.object(dl, 'github', side_effect=self.releases.__getitem__))
        self.request = ctx.enter_context(patch.object(homepage, 'urlopen'))
        self.request.return_value.__enter__.return_value.status = 200
        ctx.enter_context(patch.object(homepage.time, 'sleep'))

    def contents(self):
        return self.readme.read_bytes(), self.config.read_bytes()

    def check_pair(self, mac, windows):
        pair = json.loads(self.config.read_bytes())
        self.assertEqual((pair['macOS'], pair['windows']), (mac, windows))
        content = self.readme.read_text(encoding='utf-8')
        self.assertTrue(content.startswith(self.prefix))
        self.assertTrue(content.endswith(self.suffix))
        links = re.findall(r'\]\((https://[^)]+/download/[^)]+)\)', content)
        self.assertEqual(len(links), 7)
        self.assertEqual(set(links), {f'{dl.RELEASES}/download/{mac}/{name}' for name in DMGS} |
                         {f'{dl.RELEASES}/download/{windows}/{name}' for name in dl.WINDOWS_FILES})
        return content

    def test_repository_homepage_matches_template(self):
        root = Path(__file__).resolve().parents[1]
        readme = (root / 'README.md').read_text(encoding='utf-8')
        pair = json.loads((root / '.github/downloads.json').read_bytes())
        self.assertIn(homepage.section(pair, *dl.mac_details(readme)), readme)

    def test_mac_first_then_windows_then_no_op(self):
        homepage.refresh(self.root)
        text = self.check_pair(NEW, WIN)
        self.assertIn('v1.0.7 预览版 1', text)
        self.assertIn('v1.0.8 正式版', text)
        self.assertEqual(self.request.call_count, 7)
        for call in self.request.call_args_list:
            request = call.args[0]
            self.assertEqual(request.get_method(), 'HEAD')
            self.assertFalse(request.has_header('Authorization'))
            self.assertIn(request.full_url, text)
        self.releases['latest'] = release(NEW, DMGS | dl.WINDOWS_FILES)
        homepage.refresh(self.root)
        text = self.check_pair(NEW, NEW)
        self.assertNotIn('预览版', text)
        self.assertEqual(text.count('v1.0.8 正式版'), 2)
        before = self.contents()
        homepage.refresh(self.root)
        self.assertEqual(self.contents(), before)

    def test_incomplete_windows_keeps_last_stable_and_checksum(self):
        self.releases['latest'] = release(NEW, DMGS | dl.WINDOWS_FILES)
        homepage.refresh(self.root)
        self.releases['tags/' + NEW] = self.releases['latest']
        tag = 'v1.0.10'
        self.releases['latest'] = release(tag, DMGS | dl.WINDOWS_FILES, chip='Intel', unsigned=False)
        self.releases['latest']['assets'][-1]['size'] = 0
        homepage.refresh(self.root)
        text = self.check_pair(tag, NEW)
        self.assertIn('Intel', text)
        self.assertNotIn('Apple 芯片', text)
        self.assertNotIn('尚未使用 Apple Developer ID', text)

    def test_partial_mac_does_not_drop_the_other_product(self):
        self.releases['latest'] = release(NEW, {dl.MAC_FILES['Manage']} | dl.WINDOWS_FILES)
        homepage.refresh(self.root)
        self.check_pair(MAC, NEW)

    def test_delayed_event_cannot_downgrade_either_platform(self):
        self.releases['latest'] = release(NEW, DMGS | dl.WINDOWS_FILES)
        homepage.refresh(self.root)
        self.releases['tags/' + NEW] = self.releases['latest']
        self.releases['latest'] = release(MAC, DMGS | dl.WINDOWS_FILES)
        homepage.refresh(self.root)
        self.check_pair(NEW, NEW)

    def test_check_only_never_writes(self):
        before = self.contents()
        homepage.refresh(self.root, check=True)
        self.assertEqual(self.request.call_count, 7)
        self.assertEqual(self.contents(), before)

    def test_reject_unpublished_or_unavailable_assets_and_bad_markers(self):
        before = self.contents()
        for name in ('draft', 'prerelease'):
            with patch.dict(self.releases['latest'], {name: True}), self.assertRaises(ValueError):
                homepage.refresh(self.root)
        with patch.dict(self.releases['tags/' + WIN]['assets'][0], state='new'), self.assertRaises(ValueError):
            homepage.refresh(self.root)
        self.request.side_effect = OSError('offline')
        with self.assertRaises(RuntimeError):
            homepage.refresh(self.root)
        self.assertEqual(self.contents(), before)
        for invalid in (dl.START, dl.END, dl.START + dl.START + dl.END, dl.END + dl.START):
            self.readme.write_text(invalid, encoding='utf-8')
            with self.assertRaises(ValueError):
                homepage.refresh(self.root)
            self.assertEqual(self.readme.read_text(encoding='utf-8'), invalid)
