"""Local updater: manifests, safe archives, authorization and update exclusion."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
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

from desktop.local_update import LocalUpdater, atomic_json, validate_archive, sha256, INFO, feed_dir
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
