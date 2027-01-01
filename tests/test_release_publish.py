"""Check release sequencing with synthetic build outputs and no network or signing key."""
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from desktop import release, release_merge
from desktop.local_update import create_build_info


class PublishTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.output = root / 'dist'
        self.plan = Mock(original=root, root=root / 'merged', source='a' * 40, revision='b' * 40)
        self.previous = {'tagName': 'v1.0.7', 'assets': []}
        self.latest = stack.enter_context(patch.object(release, 'latest_release', return_value=self.previous))
        self.sign = stack.enter_context(patch.object(release, 'sign_manifest', side_effect=lambda data: data))
        self.gh = stack.enter_context(patch.object(release, 'gh', return_value='release-url'))
        self.git = stack.enter_context(patch.object(release, 'git', return_value=''))

    def make_packages(self, revision=None):
        for product, (_, slug, _) in release.PRODUCTS.items():
            feed = release.feed_dir(self.output, product)
            feed.mkdir(parents=True, exist_ok=True)
            data = create_build_info(product, (revision or self.plan.revision)[:12], version='1.0.8')
            archive = feed / f'{slug}-{data["build_id"]}.zip'
            archive.write_bytes(b'fixture')
            release.atomic_json(feed / 'latest.json', dict(data, archive=archive.name, sha256=release.sha256(archive)))
            (self.output / f'{slug}-macOS.dmg').write_bytes(b'dmg')

    def publish(self):
        return release.publish_github(self.output, ('tasks', 'manage'), '1.0.8', '修复', self.plan, self.previous)

    def test_preflight_checks_remote_source_before_unpublished_merge(self):
        with patch.object(release.shutil, 'which', return_value='gh'), patch.object(subprocess, 'run') as run:
            self.assertEqual(release.preflight(self.plan), self.previous)
        self.assertIn('/commits/' + self.plan.source, run.call_args.args[0][2])
        self.sign.assert_called_once_with({'revision': self.plan.revision})
        self.plan.push.assert_not_called()

    def test_merged_checkout_build_does_not_reenter_publisher(self):
        with patch.object(subprocess, 'run') as run:
            release.build_release(self.plan, self.output, 'both', '1.0.8', True)
        tests, build = run.call_args_list
        for call in (tests, build):
            self.assertEqual(call.kwargs, {'cwd': self.plan.root, 'check': True})
            self.assertEqual(call.args[0][0], sys.executable)
        self.assertIn('unittest', tests.args[0])
        command = build.args[0]
        self.assertNotIn('--publish-github', command)
        self.assertIn('--publish-only', command)
        self.assertIn('--smoke', command)
        self.assertEqual(command[command.index('--output') + 1], str(self.output))
        self.assertEqual(command[command.index('--version') + 1], '1.0.8')

    def test_both_products_signed_before_push_and_release_targets_merge(self):
        self.make_packages()
        order = Mock()
        order.attach_mock(self.sign, 'sign')
        order.attach_mock(self.plan.push, 'push')
        order.attach_mock(self.gh, 'gh')
        self.assertEqual(self.publish(), 'release-url')
        self.assertEqual([call[0] for call in order.mock_calls], ['sign', 'sign', 'push', 'gh'])
        args = self.gh.call_args.args
        self.assertEqual(args[:4], ('create', 'v1.0.8', '--target', self.plan.revision))
        self.assertEqual(len([a for a in args if a.endswith('.dmg')]), 2)

    def test_wrong_revision_or_racing_release_never_advances_master(self):
        self.make_packages(self.plan.source)
        with self.assertRaisesRegex(SystemExit, '不匹配'):
            self.publish()
        self.make_packages()
        self.git.return_value = 'existing tag'
        with self.assertRaisesRegex(SystemExit, '已有'):
            self.publish()
        self.git.return_value = ''
        self.latest.return_value = {'tagName': 'v1.0.9'}
        with self.assertRaisesRegex(SystemExit, '其他正式版'):
            self.publish()
        self.plan.push.assert_not_called()
        self.gh.assert_not_called()

    def test_push_failure_stops_upload_and_upload_failure_reports_published_head(self):
        self.make_packages()
        self.plan.push.side_effect = SystemExit('push rejected')
        with self.assertRaisesRegex(SystemExit, 'push rejected'):
            self.publish()
        self.gh.assert_not_called()
        self.plan.push.side_effect = None
        self.gh.side_effect = subprocess.CalledProcessError(1, ['gh'])
        with self.assertRaisesRegex(SystemExit, 'master 已同步.*草稿'):
            self.publish()
        self.gh.assert_called_once()

    def test_refuse_redirected_push(self):
        with patch.object(release_merge, 'git', side_effect=[
            'https://github.com/yangshd66/AI-Work-Tasks.git', 'git@github.com:example/fork.git'
        ]), self.assertRaisesRegex(SystemExit, 'origin'):
            release_merge.check_origin(self.plan.original)
