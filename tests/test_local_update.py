"""Local updater: manifests, safe archives, authorization and update exclusion."""
from datetime import datetime, timezone, timedelta
import io
import json
from pathlib import Path
import platform
import stat
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import zipfile

from desktop.local_update import (LocalUpdater, atomic_json, validate_archive, sha256, INFO, feed_dir,
                                  github_url)
from ai_work_tasks.__main__ import TaskServer


def info(build, at):
    return dict(product='tasks', bundle_id='com.aiwork.tasks', build_id=build,
                built_at=at.isoformat(), version='1.2.0', revision='abc123',
                arch=platform.machine(), dirty=False)


class LocalUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / 'AI Work Tasks.app'
        self.old = info('old-build', datetime.now(timezone.utc) - timedelta(hours=1))
        offline = patch('desktop.local_update.fetch_manifest', side_effect=OSError('offline'))
        offline.start()
        self.addCleanup(offline.stop)
        self.new = info('new-build', datetime.now(timezone.utc))
        atomic_json(self.app / INFO, self.old)
        self.feed = feed_dir(self.root, 'tasks')
        self.feed.mkdir(parents=True)
        self.archive = self.feed / 'AI-Work-Tasks-new-build.zip'
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr('AI Work Tasks.app/Contents/Info.plist', b'fixture')
        self.manifest = dict(self.new, archive=self.archive.name, size=self.archive.stat().st_size,
                             sha256=sha256(self.archive))
        self.updater = LocalUpdater('tasks', self.root / 'data', self.app)

    def test_version_discovery_and_no_downgrade(self):
        atomic_json(self.feed / 'latest.json', self.manifest)
        self.assertTrue(self.updater.state()['available'])
        self.assertEqual(self.updater.state()['latest']['build_id'], 'new-build')
        atomic_json(self.app / INFO, dict(self.new))
        self.assertFalse(self.updater.state()['available'])

    def test_wrong_product_hash_or_busy_never_replaces(self):
        atomic_json(self.feed / 'latest.json', dict(self.manifest, product='manage'))
        self.assertFalse(self.updater.state()['available'])
        atomic_json(self.feed / 'latest.json', dict(self.manifest, sha256='0'*64))
        with self.assertRaisesRegex(ValueError, '校验失败'):
            self.updater.prepare_and_start('new-build', lambda: True)
        atomic_json(self.feed / 'latest.json', self.manifest)
        with self.assertRaisesRegex(ValueError, '正在运行'):
            self.updater.prepare_and_start('new-build', lambda: False)
        self.assertEqual(json.loads((self.app/INFO).read_text()), self.old)
        self.assertEqual(list(self.root.glob('.aiwork-update-*')), [])

    def test_zip_traversal_and_escaping_link_rejected(self):
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr('AI Work Tasks.app/Contents/Info.plist', b'fixture')
            z.writestr('AI Work Tasks.app/../../outside', b'bad')
        with self.assertRaisesRegex(ValueError, '异常路径'):
            validate_archive(self.archive, 'AI Work Tasks')
        with zipfile.ZipFile(self.archive, 'w') as z:
            z.writestr('AI Work Tasks.app/Contents/Info.plist', b'fixture')
            link=zipfile.ZipInfo('AI Work Tasks.app/Contents/evil')
            link.create_system=3
            link.external_attr=(stat.S_IFLNK|0o777)<<16
            z.writestr(link,'../../outside')
        with self.assertRaisesRegex(ValueError, '越界'):
            validate_archive(self.archive, 'AI Work Tasks')

    def test_source_server_has_no_update_and_enforces_token_and_exclusion(self):
        with TaskServer(0, self.root / 'server-data') as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            calls=[]
            try:
                def post(action, token=True):
                    request=Request(server.address+'/api/workspace/'+action, data=b'{"build_id":"new-build"}',
                                    headers={'Content-Type':'application/json',
                                             **({'X-Notebook-Token':server.token} if token else {})})
                    with urlopen(request,timeout=3) as r:
                        return json.load(r)
                self.assertFalse(post('app-update-state')['enabled'])
                with self.assertRaises(HTTPError) as error:
                    post('app-update-install', False)
                self.assertEqual(error.exception.code,403)
                with self.assertRaises(HTTPError) as error:
                    post('app-update-install')
                self.assertEqual(error.exception.code,400)
                self.assertFalse(server.updating)
                server.update_install=lambda value: calls.append(value) or {'message':'ok'}
                server.update_shutdown=lambda: calls.append('shutdown')
                server.active_posts=1
                with self.assertRaises(HTTPError) as error:
                    post('app-update-install')
                self.assertEqual(error.exception.code,409)
                self.assertEqual(calls,[])
                server.active_posts=0
                self.assertEqual(post('app-update-install')['message'],'ok')
                self.assertEqual(calls,['new-build','shutdown'])
                with self.assertRaises(HTTPError) as error:
                    post('role')
                self.assertEqual(error.exception.code,409)
            finally:
                server.shutdown()
                thread.join(2)


class GitHubChannelTests(unittest.TestCase):
    """The GitHub Release channel downloads into the data dir and feeds the same verifier."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = self.root / 'AI Work Tasks.app'
        self.old = info('old-build', datetime.now(timezone.utc) - timedelta(hours=1))
        atomic_json(self.app / INFO, self.old)
        self.updater = LocalUpdater('tasks', self.root / 'data', self.app)
        self.payload = b'fixture-archive-bytes'
        self.manifest = dict(info('new-build', datetime.now(timezone.utc)),
                             archive='AI-Work-Tasks-new-build.zip', size=len(self.payload),
                             sha256=__import__('hashlib').sha256(self.payload).hexdigest())

    def test_anonymous_check_without_gh_or_credentials_never_downloads_zip(self):
        import os
        from desktop.local_update import RELEASES
        manifest = dict(self.manifest, tag='v1.2.1', notes='发布说明')
        with patch.dict(os.environ, {'GH_TOKEN': 'unused', 'GITHUB_TOKEN': 'unused'}), \
             patch('subprocess.run', side_effect=AssertionError('unexpected command')), \
             patch('desktop.local_update.verify_manifest', return_value=manifest), \
             patch('urllib.request.urlopen', return_value=io.BytesIO(b'{}')) as request:
            self.assertTrue(self.updater.summary()['automatic'])
            request.assert_not_called()
            state = self.updater.state()
        self.assertTrue(state['available'])
        self.assertEqual(state['source'], 'github')
        self.assertEqual(state['latest']['notes'], '发布说明')
        self.assertEqual(request.call_count, 1)
        req = request.call_args.args[0]
        self.assertEqual(req.full_url, RELEASES + '/latest/download/AI-Work-Tasks-latest.json')
        self.assertFalse(req.has_header('Authorization'))
        self.assertFalse(self.updater.remote_dir.exists())

    def test_no_network_on_workspace_reads_and_preferences_persist(self):
        with patch('urllib.request.urlopen', side_effect=AssertionError('unexpected network')):
            self.updater.set_automatic(False)
            self.assertFalse(LocalUpdater('tasks', self.root / 'data', self.app).summary()['automatic'])
            with self.assertRaises(ValueError):
                self.updater.set_automatic('false')

    def test_changed_or_busy_build_does_not_download(self):
        with patch('desktop.local_update.fetch_manifest', return_value=self.manifest), \
             patch('desktop.local_update.github_download') as download:
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.updater.prepare_and_start('new-build', lambda: False)
            with self.assertRaisesRegex(ValueError, '重新检查'):
                self.updater.prepare_and_start('another-build', lambda: True)
            download.assert_not_called()

    def test_install_hash_failure_cleans_partial_and_keeps_old_app(self):
        manifest = dict(self.manifest, tag='v1.2.1', sha256='0'*64)
        with patch('desktop.local_update.fetch_manifest', return_value=manifest), \
             patch('urllib.request.urlopen', return_value=io.BytesIO(self.payload)) as request:
            with self.assertRaisesRegex(ValueError, '校验失败'):
                self.updater.prepare_and_start('new-build', lambda: True)
        self.assertFalse(request.call_args.args[0].has_header('Authorization'))
        self.assertEqual(list(self.updater.remote_dir.iterdir()), [])
        self.assertEqual(json.loads((self.app / INFO).read_text()), self.old)

    def test_download_progress_and_anonymous_asset(self):
        from desktop.local_update import github_download
        package = self.root / 'ready.zip'
        progress = []
        with patch('urllib.request.urlopen', return_value=io.BytesIO(self.payload)):
            github_download(dict(self.manifest, tag='v1.2.1'), package, lambda *args: progress.append(args))
        self.assertEqual(package.read_bytes(), self.payload)
        self.assertEqual(progress[-1], (len(self.payload), len(self.payload)))

    def test_unsigned_manifest_never_falls_back(self):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{}')), \
             patch.object(self.updater, '_local_candidate') as local:
            state = self.updater.state()
        self.assertFalse(state['available'])
        self.assertIn('签名', state['message'])
        local.assert_not_called()

    def test_rate_limit_is_not_reported_as_up_to_date(self):
        with patch('urllib.request.urlopen', side_effect=HTTPError('url', 403, '', {}, None)):
            state = self.updater.state()
        self.assertTrue(state['failed'])
        self.assertIn('403', state['message'])

    def test_version_increases(self):
        from desktop.release import choose_version
        self.assertEqual(choose_version({'tagName':'v1.2.9'}, None, False), '1.2.10')
        with self.assertRaises(SystemExit):
            choose_version({'tagName':'v1.2.9'}, '1.2.8', False)

    def test_falls_back_to_local_feed_when_github_unreachable(self):
        local = feed_dir(self.root, 'tasks')
        local.mkdir(parents=True)
        archive = local / 'AI-Work-Tasks-local-build.zip'
        archive.write_bytes(b'local-zip')
        atomic_json(local / 'latest.json', dict(info('local-build', datetime.now(timezone.utc)),
                                               archive=archive.name, size=archive.stat().st_size,
                                               sha256=sha256(archive)))
        def offline(*args, **kwargs):
            raise OSError('offline')
        with patch('desktop.local_update.fetch_manifest', offline):
            state = self.updater.state()
        self.assertTrue(state['available'])
        self.assertEqual(state['source'], 'local')
        self.assertEqual(state['latest']['build_id'], 'local-build')

    def test_only_github_hosts_are_allowed(self):
        for bad in ('http://github.com/x', 'https://evil.example.com/x', 'https://github.com.evil.com/x',
                    'https://user:pw@github.com/x', 'https://github.com:8443/x'):
            with self.assertRaises(ValueError):
                github_url(bad)
        self.assertEqual(github_url('https://api.github.com/repos/a/b'), 'https://api.github.com/repos/a/b')
