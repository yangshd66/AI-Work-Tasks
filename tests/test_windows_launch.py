"""Windows startup preflight is independent of the GUI and desktop dependencies."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch
import io
import sys
import unittest

from desktop import launch


class WindowsLaunchTests(unittest.TestCase):
    def test_webview2_checks_user_then_machine_in_the_32_bit_view(self):
        def open_key(hive, key, reserved, access):
            self.assertTrue(key.endswith(r'\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'))
            self.assertEqual(access, 1 if hive == 'user' else 3)
            if hive not in versions:
                raise FileNotFoundError
            return nullcontext(versions[hive])

        registry = SimpleNamespace(HKEY_CURRENT_USER='user', HKEY_LOCAL_MACHINE='machine',
                                   KEY_READ=1, KEY_WOW64_32KEY=2, OpenKey=open_key,
                                   QueryValueEx=lambda entry, name: (entry, None))
        with patch.dict(sys.modules, winreg=registry):
            for versions, expected in [
                ({}, False), ({'machine': '0.0.0.0'}, False), ({'user': '99.1.2.3'}, False),
                ({'user': '120.0.1.2'}, True), ({'machine': '100.1.2.3'}, True),
                ({'user': '', 'machine': '110.0.0.1'}, True),
            ]:
                with self.subTest(versions=versions):
                    self.assertEqual(launch.has_webview2(), expected)

    def test_self_test_reports_missing_runtime_without_a_popup_or_network(self):
        with patch.object(launch, 'has_webview2', return_value=False), \
                patch('sys.stderr', new_callable=io.StringIO) as error, \
                patch('webbrowser.open') as browse:
            self.assertFalse(launch.prepare_windows('tasks', test=True))
            self.assertIn('WebView2', error.getvalue())
            browse.assert_not_called()

    def test_installer_mutex_is_specific_to_the_frozen_product(self):
        with patch.object(launch, 'has_webview2', return_value=True), \
                patch.object(sys, 'frozen', True, create=True), \
                patch('ctypes.WinDLL', create=True) as dll:
            for product in ('manage', 'tasks'):
                self.assertTrue(launch.prepare_windows(product, test=True))
                dll.return_value.CreateMutexW.assert_called_with(None, False, 'com.aiwork.' + product)
