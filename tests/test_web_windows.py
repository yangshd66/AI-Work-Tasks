"""Windows web launcher behavior, without installing dependencies or opening a real browser."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from desktop import web_windows as launcher


class WindowsWebTests(unittest.TestCase):
    def test_build_only_when_missing_or_outdated(self):
        with tempfile.TemporaryDirectory(prefix='网页版 测试 ') as directory, \
                patch.object(launcher, 'ROOT', Path(directory)), \
                patch.object(launcher, 'build_frontend') as build:
            front = launcher.ROOT / 'frontend'
            (front / 'src').mkdir(parents=True)
            for filename in ('package.json', 'package-lock.json', 'vite.config.ts', 'tsconfig.json', 'src/App.vue'):
                (front / filename).touch()
            launcher.ensure_frontend()
            build.assert_called_once_with(verify=False)
            build.reset_mock()
            bundle = launcher.ROOT / 'ai_work_tasks/web/aiw-frontend.js'
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b'/* test */')
            launcher.ensure_frontend()
            build.assert_not_called()
            newer = bundle.stat().st_mtime + 5
            os.utime(front / 'src/App.vue', (newer, newer))
            launcher.ensure_frontend()
            build.assert_called_once_with(verify=False)

    def test_product_selection_and_browser_option(self):
        for selection, product, flags in [('', 'tasks', []), ('2', 'manage', ['--no-open'])]:
            with self.subTest(app=product), patch('sys.argv', ['web_windows', *flags]), \
                    patch('builtins.input', return_value=selection), patch('builtins.print'), \
                    patch.object(launcher, 'ensure_frontend'), patch.object(launcher, 'web_python', return_value='python'), \
                    patch.object(launcher.subprocess, 'call', return_value=0) as start:
                self.assertEqual(launcher.main(), 0)
                command = ['python', '-m', 'ai_work_tasks', '--app', product]
                if not flags:
                    command.append('--open')
                start.assert_called_once_with(command, cwd=launcher.ROOT)
