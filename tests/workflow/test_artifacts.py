"""Isolation, validation, versioning, adoption, archive/restore and conflicts."""
import json

from ai_work_tasks import workflow
try:
    from .support import ALICE, BOB, LOCAL, STORY, WorkflowCase, task
except ImportError:  # ``unittest discover -s tests/workflow``
    from support import ALICE, BOB, LOCAL, STORY, WorkflowCase, task


class ValidationTests(WorkflowCase):
    def test_rejects_unknown_name_op_and_body(self):
        good = {'op': 'list', 'kind': 'requirement'}
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'nope', good, task=self.dev, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {'op': 'delete', 'kind': 'requirement'},
                          task=self.dev, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', 'list', task=self.dev, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {}, task=self.dev, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'list', 'kind': 'nope'})
        # Handoff operations are validated the same way.
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'handoff', {'op': 'save'}, task=self.dev, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {'op': 'export'}, task=self.dev, actor=ALICE)

    def test_rejects_empty_or_spoofed_task_and_actor(self):
        listing = {'op': 'list', 'kind': 'requirement'}
        for bad_task in ({}, None, 'zt-501', task('../x'), task(''), task('zt-0'), task('zt-01'), task('zt-12345678901'),
                         task('local-xyz'), task('local-' + 'f' * 31), task('501'), task('zt-501', id='999'),
                         task('zt-501', zentao_task_id='999'), task('zt-501', project_id='x' * 65), task('zt-501', name='n' * 201),
                         task('zt-501', stage='s' * 40), task('zt-501', role='r' * 20), task('zt-501', project_id=True)):
            with self.assertRaises(workflow.WorkflowError, msg=repr(bad_task)):
                workflow.action(self.root, 'artifacts', listing, task=bad_task, actor=ALICE)
        # Any identity the server cannot confirm is an authorisation failure (403), not a bad request (400).
        self.assertIsInstance(workflow.Forbidden('x'), PermissionError)
        self.assertNotIsInstance(workflow.Forbidden('x'), workflow.WorkflowError)
        for bad_actor in ('', '   ', None, 7, ['a'], 'x' * 300, 'a\x00b'):
            with self.assertRaises(workflow.Forbidden, msg=repr(bad_actor)):
                workflow.action(self.root, 'artifacts', listing, task=self.dev, actor=bad_actor)
        self.assertRaises(workflow.Forbidden, workflow.action, self.root, 'handoff', {'op': 'export'}, task=self.dev, actor='')
        self.assertEqual(workflow.action(self.root, 'artifacts', listing, task=self.dev, actor=ALICE)['items'], [])

    def test_accepts_zentao_and_local_task_keys(self):
        for key in ('zt-1', 'zt-501', 'zt-9999999999', LOCAL):
            result = workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'}, task=task(key), actor=ALICE)
            self.assertEqual(result['items'], [])
        # The key may be given as ``id`` only with the ``zt-`` prefix; a bare number is not a key.
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'},
                          task={'id': '501'}, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'},
                          task={'key': 'zt-501', 'id': '7'}, actor=ALICE)

    def test_task_scope_keeps_zentao_ids_separate_from_local_story(self):
        scope = workflow.validate_task(task('zt-501', story_id='local-story-9', zentao_story_id='88', zentao_project_id='3'), ALICE)
        self.assertEqual(scope['key'], 'zt-501')
        self.assertEqual(scope['id'], '501')
        self.assertEqual(scope['zentao_story_id'], '88')
        self.assertEqual(scope['zentao_project_id'], '3')
        self.assertEqual(scope['zentao_task_id'], '501')
        self.assertNotIn('story_id', scope, 'local story_id is never confused with the ZenTao story')
        self.assertNotIn('local-story-9', json.dumps(scope))
        local = workflow.validate_task(task(LOCAL, zentao_story_id='88'), ALICE)
        self.assertEqual(local['zentao_task_id'], '', 'a pure local task has no ZenTao task number')
        self.assertEqual(local['zentao_story_id'], '88', 'but may still reference a ZenTao story')
        # Invalid ZenTao numbers are dropped rather than trusted.
        dirty = workflow.validate_task(task('zt-501', zentao_story_id='../88', zentao_project_id='abc'), ALICE)
        self.assertEqual((dirty['zentao_story_id'], dirty['zentao_project_id']), ('', ''))


class IsolationTests(WorkflowCase):
    def test_actor_is_stored_as_digest_never_raw(self):
        self.save(content='正文')
        folders = [p.name for p in (self.root / 'workflow').iterdir()]
        self.assertEqual(len(folders), 1)
        self.assertEqual(len(folders[0]), 64)
        self.assertEqual(folders[0], workflow.actor_id(ALICE))
        self.assertEqual(folders[0], workflow.actor_id('  ' + ALICE + '  '), 'identity is stable and trimmed')
        names = [p.name for p in (self.root / 'workflow').rglob('*')]
        self.assertNotIn(ALICE, json.dumps(names))
        self.assertNotIn('alice', json.dumps(names).lower())

    def test_other_actor_cannot_see_or_touch_artifacts(self):
        created = self.save(content='仅 Alice 可见')
        # ``list`` succeeds for Bob but shows nothing of Alice's.
        self.assertEqual(workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'}, task=self.dev, actor=BOB)['items'], [])
        for body in ({'op': 'get', 'kind': 'requirement', 'id': created['id']},
                     {'op': 'history', 'kind': 'requirement', 'id': created['id']},
                     {'op': 'adopt', 'kind': 'requirement', 'id': created['id'], 'version': 1},
                     {'op': 'archive', 'kind': 'requirement', 'id': created['id']},
                     {'op': 'restore', 'kind': 'requirement', 'id': created['id']},
                     {'op': 'save', 'kind': 'requirement', 'id': created['id'], 'content': '覆盖'}):
            with self.assertRaises(workflow.WorkflowError, msg=body['op']):
                workflow.action(self.root, 'artifacts', body, task=self.dev, actor=BOB)
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record']['content'], '仅 Alice 可见')
        self.assertEqual(workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'}, task=self.dev, actor=BOB)['items'], [])

    def test_other_task_cannot_see_or_touch_artifacts(self):
        created = self.save(content='仅本任务可见')
        self.assertEqual(workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'}, task=self.qa, actor=ALICE)['items'], [])
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']},
                          task=self.qa, actor=ALICE)
        self.assertRaises(workflow.WorkflowError, workflow.action, self.root, 'artifacts', {'op': 'adopt', 'kind': 'requirement', 'id': created['id'], 'version': 1},
                          task=self.qa, actor=ALICE)
        # The task key is looked up by the server and is globally unique; project_id is carried in the scope for handoff checks.
        other_project = task('zt-501', project_id='other')
        self.assertEqual(workflow.validate_task(other_project, ALICE)['project_id'], 'other')

    def test_wrong_kind_cannot_read_artifact(self):
        created = self.save(kind='design', content='<p>x</p>')
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'adopt', 'kind': 'requirement', 'id': created['id'], 'version': 1})
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items'], [])


class VersionTests(WorkflowCase):
    def test_every_save_appends_an_immutable_version(self):
        created = self.save(content='v1')
        self.assertEqual((created['version'], created['saved_version'], created['versions'], created['status']), (1, 1, 1, 'draft'))
        self.assertIsNone(created['adopted'])
        self.assertFalse(created['archived'])
        second = self.save(kind='requirement', id=created['id'], title='需求', content='v2', data={'a': 1})
        self.assertEqual((second['version'], second['versions']), (2, 2))
        history = self.act('artifacts', {'op': 'history', 'kind': 'requirement', 'id': created['id']})
        self.assertEqual(history['versions'], [1, 2])
        self.assertEqual(history['status'], 'draft')
        self.assertIsNone(history['adopted'])
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id'], 'version': 1})['record']['content'], 'v1')
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id'], 'version': 2})['record']['content'], 'v2')
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record']['content'], 'v2',
                         'without a version the latest draft is returned while nothing is adopted')
        self.assertEqual(second['actor'], workflow.actor_id(ALICE))
        self.assertTrue(second['updated'])

    def test_regeneration_keeps_adopted_version_and_title(self):
        created = self.save(title='登录需求', content='人工确认的正文')
        self.assertEqual(self.adopt('requirement', created['id'])['adopted'], 1)
        ai = self.save(kind='requirement', id=created['id'], title='登录需求', content='AI 重新生成', source='ai')
        self.assertEqual(ai['version'], 2)
        self.assertEqual(ai['adopted'], 1, 'regeneration never replaces the adopted version')
        self.assertEqual(ai['status'], 'adopted')
        current = self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})
        self.assertEqual(current['record']['content'], '人工确认的正文', 'default get returns the adopted version')
        self.assertEqual(current['record']['source'], 'manual')
        self.assertEqual(current['version'], 1, 'get reports the version it returned')
        self.assertEqual(current['latest'], 2, 'and separately whether a newer draft exists')
        self.assertEqual(current['title'], '登录需求')
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id'], 'version': 2})['record']['content'], 'AI 重新生成')
        # Adopting the regeneration is an explicit decision.
        self.assertEqual(self.adopt('requirement', created['id'], version=2)['adopted'], 2)

    def test_adopt_requires_an_existing_version(self):
        created = self.save(content='v1')
        for version in (2, 0, -1, '1', None, True):
            with self.assertRaises(workflow.WorkflowError, msg=repr(version)):
                self.adopt('requirement', created['id'], version=version)
        self.assertIsNone(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['adopted'])

    def test_concurrent_edit_is_detected_by_revision(self):
        created = self.save(content='v1')
        seen = self.act('artifacts', {'op': 'list', 'kind': 'requirement'})
        self.assertEqual(len(seen['revision']), 32)
        self.save(kind='requirement', id=created['id'], title='需求', content='v2 by window 1', revision=seen['revision'])
        self.assertRaises(workflow.Conflict, self.save, kind='requirement', id=created['id'], title='需求', content='v3 by window 2',
                          revision=seen['revision'])
        self.assertRaises(workflow.Conflict, self.act, 'artifacts', {'op': 'adopt', 'kind': 'requirement', 'id': created['id'], 'version': 2,
                                                                     'revision': seen['revision']})
        self.assertRaises(workflow.Conflict, self.act, 'artifacts', {'op': 'archive', 'kind': 'requirement', 'id': created['id'],
                                                                     'revision': seen['revision']})
        self.assertRaises(workflow.Conflict, self.act, 'artifacts', {'op': 'restore', 'kind': 'requirement', 'id': created['id'],
                                                                     'revision': seen['revision']})
        self.assertEqual(self.act('artifacts', {'op': 'history', 'kind': 'requirement', 'id': created['id']})['versions'], [1, 2],
                         'the conflicting write was rejected')
        self.assertIsNone(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['adopted'])

    def test_revision_is_only_enforced_when_supplied(self):
        created = self.save(content='v1')
        self.adopt('requirement', created['id'])
        self.assertEqual(self.save(kind='requirement', id=created['id'], title='需求', content='v2')['version'], 2)
        self.assertEqual(self.adopt('requirement', created['id'], version=2)['adopted'], 2)


class ArchiveTests(WorkflowCase):
    def test_archive_hides_and_restore_keeps_history(self):
        created = self.save(content='v1')
        self.adopt('requirement', created['id'])
        self.save(kind='requirement', id=created['id'], title='需求', content='v2')
        archived = self.act('artifacts', {'op': 'archive', 'kind': 'requirement', 'id': created['id']})
        self.assertTrue(archived['archived'])
        self.assertEqual(archived['status'], 'archived')
        self.assertEqual(archived['adopted'], 1, 'archive keeps the adopted pointer')
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items'], [])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement', 'status': 'draft'})['items'], [])
        self.assertEqual([i['status'] for i in self.act('artifacts', {'op': 'list', 'kind': 'requirement', 'status': 'all'})['items']], ['archived'])
        self.assertEqual([i['status'] for i in self.act('artifacts', {'op': 'list', 'kind': 'requirement', 'status': 'archived'})['items']], ['archived'])
        # Archived artifacts are read-only but still readable with full history.
        self.assertRaises(workflow.WorkflowError, self.save, kind='requirement', id=created['id'], title='需求', content='v3')
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['status'], 'archived')
        restored = self.act('artifacts', {'op': 'restore', 'kind': 'requirement', 'id': created['id']})
        self.assertFalse(restored['archived'])
        self.assertEqual(restored['status'], 'adopted')
        self.assertEqual(self.act('artifacts', {'op': 'history', 'kind': 'requirement', 'id': created['id']})['versions'], [1, 2])
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record']['content'], 'v1')
        self.assertEqual(len(self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items']), 1)
        self.assertEqual(self.save(kind='requirement', id=created['id'], title='需求', content='v3')['version'], 3)

    def test_restore_requires_revision_if_given(self):
        created = self.save(content='v1')
        seen = self.act('artifacts', {'op': 'list', 'kind': 'requirement'})
        self.act('artifacts', {'op': 'archive', 'kind': 'requirement', 'id': created['id']})
        self.assertRaises(workflow.Conflict, self.act, 'artifacts', {'op': 'restore', 'kind': 'requirement', 'id': created['id'], 'revision': seen['revision']})
        self.assertEqual(self.act('artifacts', {'op': 'restore', 'kind': 'requirement', 'id': created['id']})['status'], 'draft')


class ListAndInputTests(WorkflowCase):
    def test_list_filters_by_kind_and_status(self):
        requirement = self.save(kind='requirement', title='需求', content='r')
        design = self.save(kind='design', title='设计', content='d')
        case = self.save(kind='test', title='用例', content='t', case={'steps': 's'})
        self.adopt('requirement', requirement['id'])
        self.adopt('design', design['id'])
        self.save(kind='design', id=design['id'], title='设计', content='d2')
        by_kind = self.act('artifacts', {'op': 'list', 'kind': 'design'})
        self.assertEqual([i['id'] for i in by_kind['items']], [design['id']])
        self.assertEqual((by_kind['items'][0]['status'], by_kind['items'][0]['version'], by_kind['items'][0]['versions']), ('adopted', 2, 2))
        self.assertEqual(sorted(i['id'] for i in self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items']), [requirement['id']])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement', 'status': 'adopted'})['items'][0]['id'], requirement['id'])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement', 'status': 'draft'})['items'], [])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'test'})['items'][0]['id'], case['id'])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'test'})['items'][0]['case']['status'], 'pending')
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'handoff'})['items'], [])
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement', 'status': ''})['items'][0]['id'], requirement['id'])
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'list', 'kind': 'requirement', 'status': 'nope'})
        self.assertEqual(self.act('artifacts', {'op': 'list', 'kind': 'requirement'})['items'][0]['actor'], workflow.actor_id(ALICE))

    def test_save_validates_content_and_ids(self):
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'save', 'kind': 'requirement', 'content': 'x'})
        self.assertRaises(workflow.WorkflowError, self.save, content='   ')
        self.assertRaises(workflow.WorkflowError, self.save, content='a\x00b')
        self.assertRaises(workflow.WorkflowError, self.save, content='x' * 400_001)
        self.assertRaises(workflow.WorkflowError, self.save, data=object())
        self.assertRaises(workflow.WorkflowError, self.save, title='t' * 201)
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'save', 'kind': 'requirement', 'title': 't', 'content': 'c', 'source': 'robot'})
        for bad_id in ('../../index.json', '', 5, 'UNKNOWN'):
            with self.assertRaises(workflow.WorkflowError, msg=repr(bad_id)):
                self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': bad_id})
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'get', 'kind': 'requirement'})
        self.assertRaises(workflow.WorkflowError, self.act, 'artifacts', {'op': 'save', 'kind': 'requirement', 'id': 'nope', 'title': 't', 'content': 'c'})
        self.assertEqual([p.name for p in self.root.rglob('*') if p.is_file()], ['workflow-zt-501.lock'],
                         'a rejected save leaves nothing behind but the per-task lock file')

    def test_title_and_data_are_kept_with_each_version(self):
        created = self.save(title='标题', content='c', data={'list': [1, 2], 'nested': {'ok': True}})
        record = self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record']
        self.assertEqual(record['title'], '标题')
        self.assertEqual(record['data'], {'list': [1, 2], 'nested': {'ok': True}})
        self.assertEqual((record['version'], record['source']), (1, 'manual'))
        renamed = self.save(kind='requirement', id=created['id'], title='新标题', content='c2')
        self.assertEqual(renamed['title'], '新标题')
        self.assertEqual(self.act('artifacts', {'op': 'get', 'kind': 'requirement', 'id': created['id']})['record']['data'], {})


class StorageTests(WorkflowCase):
    def test_files_are_private_and_layout_is_predictable(self):
        created = self.save(kind='design', content='<p>x</p>')
        folder = self.root / 'workflow' / workflow.actor_id(ALICE) / STORY / 'artifacts'
        self.assertTrue((folder / 'design' / created['id'] / 'v0001.json').is_file())
        self.assertTrue((folder / 'index.json').is_file())
        files = [p for p in self.root.rglob('*') if p.is_file()]
        self.assertEqual(sorted(p.name for p in files), ['index.json', 'v0001.json', 'workflow-zt-501.lock'])
        for path in files:
            if path.parent.name == '.locks':
                continue  # created by runtime.disk_lock, not by this module
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path)
        record = json.loads((folder / 'design' / created['id'] / 'v0001.json').read_text(encoding='utf-8'))
        self.assertEqual(record['actor'], workflow.actor_id(ALICE))
        self.assertIn('preview', record)
        self.assertNotIn(ALICE, json.dumps(record))
        self.assertNotIn(str(self.root), json.dumps(record), 'absolute paths never leak into records')

    def test_corrupt_index_is_reported_as_conflict(self):
        folder = self.root / 'workflow' / workflow.actor_id(ALICE) / STORY / 'artifacts'
        folder.mkdir(parents=True)
        for content in ('[]', '{broken', '"text"'):
            (folder / 'index.json').write_text(content, encoding='utf-8')
            with self.assertRaises(workflow.Conflict):
                self.act('artifacts', {'op': 'list', 'kind': 'requirement'})

    def test_lock_file_is_scoped_to_task(self):
        self.save(content='x')
        self.assertEqual([p.name for p in (self.root / '.locks').iterdir()], ['workflow-zt-501.lock'])
        workflow.action(self.root, 'artifacts', {'op': 'list', 'kind': 'requirement'}, task=self.qa, actor=ALICE)
        self.assertEqual(sorted(p.name for p in (self.root / '.locks').iterdir()), ['workflow-zt-501.lock', 'workflow-zt-777.lock'])
