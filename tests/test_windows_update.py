"""The Windows desktop only offers a download link for an exact, newer public installer."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from desktop.local_update import RELEASES, LocalUpdater, atomic_json, create_build_info


class WindowsUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, value in [('platform', 'win32'), ('frozen', True), ('_MEIPASS', str(self.root))]:
            change = patch.object(sys, name, value, create=True)
            change.start()
            self.addCleanup(change.stop)
        self.info = self.root / 'ai-work-build.json'
        atomic_json(self.info, create_build_info('tasks', 'deadbeef', version='1.0.9'))
        self.updater = LocalUpdater('tasks', self.root / 'data')
        self.name = 'AI-Work-Tasks-Windows-x64-Setup.exe'
        self.url = f'{RELEASES}/download/v1.0.10/{self.name}'
        self.asset = dict(name=self.name, browser_download_url=self.url, state='uploaded', size=34567)

    def check(self, **changes):
        release = dict(tag_name='v1.0.10', assets=[self.asset])
        release.update(changes)
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(release).encode())) as get:
            self.updater.set_automatic(False)
            self.assertFalse(self.updater.summary()['automatic'])
            get.assert_not_called()
            result = self.updater.state()
            self.assertEqual(get.call_count, 1)
            self.assertFalse(get.call_args.args[0].has_header('Authorization'))
            return result

    def test_newer_exact_download_and_no_in_place_install(self):
        result = self.check()
        self.assertTrue(result['available'])
        self.assertEqual(result['download_url'], self.url)
        self.assertEqual(result['latest']['version'], '1.0.10')
        with self.assertRaisesRegex(ValueError, 'Windows'):
            self.updater.prepare_and_start('unused', lambda: True)

    def test_no_wrong_product_external_url_downgrade_or_preview(self):
        for change in [dict(tag_name='v1.0.9'), dict(tag_name='v1.0.8'), dict(draft=True),
                       dict(prerelease=True), dict(tag_name='v1.0.10/other'), dict(assets=[]),
                       dict(assets=[dict(self.asset, name=self.name.replace('Tasks', 'Manage'))]),
                       dict(assets=[dict(self.asset, browser_download_url='https://example.org/file')])]:
            with self.subTest(change=change):
                result = self.check(**change)
                self.assertFalse(result['available'])
                self.assertNotIn('download_url', result)

    def test_offline_or_mismatched_local_metadata(self):
        with patch('urllib.request.urlopen', side_effect=OSError('offline')):
            result = self.updater.state()
            self.assertTrue(result['failed'])
            self.assertFalse(result['available'])
        atomic_json(self.info, create_build_info('manage', 'deadbeef', version='1.0.9'))
        with patch('urllib.request.urlopen') as get:
            self.assertFalse(self.updater.state()['enabled'])
            get.assert_not_called()
