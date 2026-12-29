"""Local updater: manifests, safe archives, authorization and update exclusion."""
from contextlib import contextmanager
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

    def _github(self, manifest=None, assets=None, fail_download=False):
        manifest = manifest or self.manifest
        assets = assets if assets is not None else [manifest['archive'], 'AI-Work-Tasks-latest.json']
        release = {'tag_name': 'AI-Work-Tasks-v1.2.0-x', 'draft': False, 'prerelease': False,
                   'assets': [{'name': n, 'browser_download_url': f'https://github.com/x/y/releases/download/v1/{n}'}
                              for n in assets]}
        calls = []

        def fake_release(product, repo=None):
            calls.append(('release', product))
            return release
        def fake_json(url, accept='application/vnd.github+json'):
            calls.append(('json', url))
            return manifest
        def fake_download(url, target, limit=512 * 1024 * 1024):
            calls.append(('download', url))
            if fail_download:
                raise OSError('network down')
            target.write_bytes(self.payload)
        return calls, fake_release, fake_json, fake_download

    def test_github_release_is_preferred_and_downloaded(self):
        calls, fake_release, fake_json, fake_download = self._github()
        with patch('desktop.local_update.fetch_release', fake_release), \
             patch('desktop.local_update.github_json', fake_json), \
             patch('desktop.local_update.github_download', fake_download):
            state = self.updater.state()
        self.assertTrue(state['available'])
        self.assertEqual(state['source'], 'github')
        self.assertEqual(state['latest']['build_id'], 'new-build')
        self.assertIn(('download', f'https://github.com/x/y/releases/download/v1/{self.manifest["archive"]}'), calls)
        package = self.updater.remote_dir / self.manifest['archive']
        self.assertEqual(package.read_bytes(), self.payload)

    def test_hash_mismatch_rejects_github_package(self):
        bad = dict(self.manifest, sha256='0' * 64)
        _, fake_release, fake_json, fake_download = self._github(manifest=bad)
        with patch('desktop.local_update.fetch_release', fake_release), \
             patch('desktop.local_update.github_json', fake_json), \
             patch('desktop.local_update.github_download', fake_download):
            state = self.updater.state()
        self.assertFalse(state['available'])
        self.assertIn('校验失败', state['message'])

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
        with patch('desktop.local_update.fetch_release', offline):
            state = self.updater.state()
        self.assertTrue(state['available'])
        self.assertEqual(state['source'], 'local')
        self.assertEqual(state['latest']['build_id'], 'local-build')

    def test_products_never_shadow_each_other(self):
        """Each product lists its own tag prefix; a Manage release must not look like a Tasks one."""
        from desktop.local_update import release_prefix
        self.assertTrue(release_prefix('tasks').startswith('AI-Work-Tasks-'))
        self.assertNotEqual(release_prefix('tasks'), release_prefix('manage'))

    def test_only_github_hosts_are_allowed(self):
        for bad in ('http://github.com/x', 'https://evil.example.com/x', 'https://github.com.evil.com/x',
                    'https://user:pw@github.com/x', 'https://github.com:8443/x'):
            with self.assertRaises(ValueError):
                github_url(bad)
        self.assertEqual(github_url('https://api.github.com/repos/a/b'), 'https://api.github.com/repos/a/b')
