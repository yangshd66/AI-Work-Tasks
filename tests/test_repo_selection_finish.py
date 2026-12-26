"""Repository selection by stable key, and finishing non-code ZenTao tasks without a merge request.

Everything here runs on temporary directories, fake ZenTao / GitLab data and mock clients: no real
configuration, credentials, chat history, business system or model is ever touched.
"""
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from ai_work_tasks import work_task_plan as plan
from ai_work_tasks.project_settings import find_repo, resolve
from ai_work_tasks.work_tasks import TaskStore, ZenTaoError, monday
from ai_work_tasks.workspace import Workspace
from ai_work_tasks.workspace_ai import Runs
from ai_work_tasks.zentao_tasks import Rejected, ZenTao


def repos(*rows):
    base = [dict(id='fe-main', side='frontend', name='ui', path='g/ui', url='http://gl/g/ui', local_path='/code/ui', branch='', note=''),
            dict(id='be-main-api', side='backend', name='api', path='g/api', url='http://gl/g/api', local_path='/code/api', branch='', note=''),
            dict(id='be-main-gw', side='backend', name='gateway', path='g/gateway', url='http://gl/g/gateway', local_path='', branch='', note='')]
    base = [r for r in base if not rows or r['id'] in rows or r['path'] in rows]
    return base


class FindRepoTests(unittest.TestCase):
    def test_matches_by_id_path_and_keeps_position_for_legacy_rows(self):
        rows = repos()
        self.assertEqual(find_repo(rows, {'repo_id': 'be-main-gw'})[0]['path'], 'g/gateway')
        self.assertEqual(find_repo(rows, {'repo_id': 'g/api'})[0]['id'], 'be-main-api')
        self.assertEqual(find_repo(rows, {'repo_id': 'G/API'})[0]['id'], 'be-main-api')
        # A legacy task only stored a position.
        self.assertEqual(find_repo(rows, {'repo_index': 1})[0]['id'], 'be-main-api')
        # A legacy task only stored the flat checkout / link it resolved to.
        self.assertEqual(find_repo(rows, {'local_path': '/code/api'})[0]['id'], 'be-main-api')
        self.assertEqual(find_repo(rows, {'gitlab': 'http://gl/g/gateway/'})[0]['id'], 'be-main-gw')

    def test_bound_repository_that_disappeared_is_reported_not_swapped(self):
        rows = repos('fe-main', 'be-main-api')
        self.assertEqual(find_repo(rows, {'repo_id': 'be-main-gw'}), ({}, True))
        self.assertEqual(find_repo(rows, {'repo_index': 3}), ({}, True))
        # ``repo_index`` is only a binding when the side actually offers a choice: a project with no
        # repositories stores 0 by default and that must never read as "lost".
        self.assertEqual(find_repo([], {'repo_index': 0}), ({}, False))
        self.assertEqual(find_repo([], {'repo_id': 'gone'}), ({}, True))
        # A task that never chose anything is not "lost" either.
        self.assertEqual(find_repo(rows, {}), ({}, False))


class WorkspaceRepoTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        from bind_fixture import bind_open
        bind_open(self, self.root)
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        self.role = 'dev'
        self.ws.action('role', {'role': self.role})
        patcher = patch('ai_work_tasks.workspace.local_project', side_effect=lambda p: (Path(p), Path(p), ''))
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, action, task=None, **params):
        if task:
            params.update(key=task['key'], revision=task['revision'])
        return self.ws.action(action, dict(role=self.role, **params))

    def project(self, rows):
        return self.call('profile-save', project='平台', sides=['frontend', 'backend'], repositories=rows)['id']

    def test_both_sides_pick_from_repositories_and_remember_the_choice(self):
        pid = self.project(repos())
        front = self.call('save', name='页面', profile_id=pid, side='frontend', repo_id='fe-main')['task']
        back = self.call('save', name='接口', profile_id=pid, side='backend', repo_id='g/api')['task']
        gate = self.call('save', name='网关', profile_id=pid, side='backend', repo_id='be-main-gw')['task']
        self.assertEqual((front['repo_id'], front['local_path']), ('fe-main', '/code/ui'))
        self.assertEqual((back['repo_id'], back['local_path'], back['gitlab']), ('be-main-api', '/code/api', 'http://gl/g/api'))
        self.assertEqual((gate['repo_id'], gate['local_path'], gate['gitlab']), ('be-main-gw', '', 'http://gl/g/gateway'))
        # The per-side pick list the frontend renders, with a stable id each.
        self.assertEqual([r['id'] for r in back['side_repos']['backend']], ['be-main-api', 'be-main-gw'])
        self.assertEqual([r['id'] for r in front['side_repos']['frontend']], ['fe-main'])
        self.assertFalse(back['repo_missing'])

    def test_reordering_repositories_never_moves_a_task_to_another_repository(self):
        pid = self.project(repos())
        back = self.call('save', name='接口', profile_id=pid, side='backend', repo_id='g/api')['task']
        # The main project reorders its blocks: the gateway now comes first.
        rows = repos()
        rows[1], rows[2] = rows[2], rows[1]
        project = self.ws.read()['profiles'][pid]
        self.call('profile-save', **dict(project, revision=project['revision'], repositories=rows))
        detail = self.call('detail', key=back['key'])['task']
        self.assertEqual((detail['repo_id'], detail['local_path']), ('be-main-api', '/code/api'))
        self.assertEqual(detail['repo_index'], 1)

    def test_removed_repository_is_flagged_and_never_silently_replaced(self):
        pid = self.project(repos())
        gate = self.call('save', name='网关', profile_id=pid, side='backend', repo_id='be-main-gw')['task']
        project = self.ws.read()['profiles'][pid]
        self.call('profile-save', **dict(project, revision=project['revision'], repositories=repos('fe-main', 'be-main-api')))
        detail = self.call('detail', key=gate['key'])['task']
        self.assertTrue(detail['repo_missing'])
        self.assertEqual((detail['local_path'], detail['gitlab'], detail['repo_id']), ('', '', ''))
        # Saving the stale task again is refused until the user picks a repository.
        with self.assertRaisesRegex(ValueError, '重新选择仓库'):
            self.call('save', name=detail['name'], key=detail['key'], revision=detail['revision'])
        # Choosing one of the remaining repositories clears the flag.
        fixed = self.call('save', name=detail['name'], key=detail['key'], revision=detail['revision'],
                          repo_id='g/api')['task']
        self.assertEqual((fixed['repo_missing'], fixed['repo_id']), (False, 'be-main-api'))

    def test_invalid_choice_is_rejected_and_client_cannot_pick_another_sides_repository(self):
        pid = self.project(repos())
        with self.assertRaisesRegex(ValueError, '重新选择仓库'):
            self.call('save', name='坏', profile_id=pid, side='backend', repo_id='fe-main')
        with self.assertRaisesRegex(ValueError, '重新选择仓库'):
            self.call('save', name='坏', profile_id=pid, side='backend', repo_id='nope')

    def test_sub_project_inherits_main_repositories_and_keeps_its_own_binding(self):
        pid = self.project(repos())
        sub = self.call('profile-save', project='平台一期', parent_id=pid, zentao_id='42',
                        backend=dict(repos=[dict(branch='1.0/api'), dict(branch='1.0/gw')]))['id']
        back = self.call('save', name='子接口', profile_id=sub, side='backend', repo_id='g/gateway')['task']
        self.assertEqual((back['repo_id'], back['gitlab'], back['branch']), ('be-main-gw', 'http://gl/g/gateway', '1.0/gw'))
        # Legacy ``repo_index`` on a sub project still resolves to the same repository.
        legacy = self.call('save', name='旧子任务', profile_id=sub, side='backend', repo_index=0)['task']
        self.assertEqual(legacy['repo_id'], 'be-main-api')

    def test_legacy_flat_project_still_resolves_to_its_single_repository(self):
        legacy = self.call('profile-save', project='旧项目', stack='Vue', local_path='/tmp/old',
                           gitlab='http://git.example.test/a/old')['id']
        task = self.call('save', name='旧任务', profile_id=legacy)['task']
        self.assertEqual((task['local_path'], task['gitlab'], task['repo_missing']),
                         ('/tmp/old', 'http://git.example.test/a/old', False))

    def test_inherited_frontends_with_same_basename_survive_reorder(self):
        rows = repos()
        rows[0].pop('id')
        rows.append(dict(rows[0], path='reports/ui', url='http://gl/reports/ui', local_path='/code/reports'))
        pid = self.project(rows)
        sub = self.call('profile-save', project='第二期', parent_id=pid, branch='release')['id']
        task = self.call('save', name='报表', profile_id=sub, side='frontend', repo_id='reports/ui')['task']
        self.assertEqual(len({r['id'] for r in task['side_repos']['frontend']}), 2)
        self.assertEqual([r['path'] for r in task['side_repos']['backend']], ['g/api', 'g/gateway'])
        self.assertEqual((task['local_path'], task['branch']), ('/code/reports', 'release'))
        self.call('profile-save', **dict(self.ws.read()['profiles'][pid], repositories=rows[::-1]))
        task = self.call('detail', key=task['key'])['task']
        self.assertEqual((task['repo_path'], task['repo_index']), ('reports/ui', 0))

    def test_legacy_selection_persists_and_profile_change_uses_new_repositories(self):
        rows = repos()
        pid = self.project(rows)
        task = self.call('save', name='旧版选仓', profile_id=pid, side='backend', repo_index=1)['task']
        self.call('profile-save', **dict(self.ws.read()['profiles'][pid], repositories=rows[::-1]))
        task = self.call('detail', key=task['key'])['task']
        self.assertEqual(task['repo_path'], 'g/gateway')
        other = self.call('profile-save', project='第二项目', sides=['frontend'],
                          repositories=[dict(side='frontend', path='new/app', url='http://gl/new/app')])['id']
        moved = self.call('save', task, name='迁移', profile_id=other, side='frontend', repo_id='new/app')['task']
        self.assertEqual(moved['repo_path'], 'new/app')

    def test_bound_repository_cannot_be_restored_from_an_obsolete_override(self):
        pid = self.project(repos())
        view = resolve(self.ws.read(), dict(id='1', local_path='/code/stale',
                       workspace=dict(profile_id=pid, side='backend', repo_id='gone', gitlab='http://gl/g/stale')))
        self.assertTrue(view['repo_missing'])
        self.assertEqual((view['local_path'], view['gitlab']), ('', ''))


class NonCodeFinishTests(unittest.TestCase):
    """Finishing a ZenTao UI / 测试 task without a merge request, after the user's explicit confirm."""

    day = date(2026, 12, 15)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        from bind_fixture import bind_open
        bind_open(self, self.root)
        self.store = TaskStore(self.root)
        self.data = {}
        self.week = self.store.week(self.data, self.day)
        self.week_key = monday(self.day).isoformat()
        self.client = Mock()
        self.store.connect = lambda root: self.client
        self.logs = []
        addresses = patch('ai_work_tasks.work_tasks.company.addresses', return_value={'gitlab_url': 'http://git.example.test'})
        addresses.start()
        self.addCleanup(addresses.stop)

    def current(self):
        """The week as it is on disk now: submit() re-reads data under its own lock."""
        return self.store.read()[self.week_key]

    def task(self, **extra):
        base = dict(id='12345', name='UI 设计稿', active=True, remaining=8, consumed=2, status='doing',
                    task_type_raw='design', task_type='设计', deadline='2026-12-18')
        base.update(extra)
        self.week['tasks'][base['id']] = base
        self.store.write(self.data)
        return self.week['tasks'][base['id']]

    def remote(self, task, **extra):
        """Make ``client.details`` echo the task back as ZenTao would after the write."""
        state = dict(task, **extra)
        self.client.details.side_effect = lambda key: dict(state)
        self.client.worklog.side_effect = lambda key: [dict(line, date=str(line.get('date') or self.day.isoformat()))
                                                       for line in self.logs]

    def test_non_code_task_is_decided_by_zentao_type_only(self):
        self.assertTrue(plan.non_code_task(dict(task_type_raw='design')))
        self.assertTrue(plan.non_code_task(dict(task_type_raw='TEST')))
        self.assertFalse(plan.non_code_task(dict(task_type_raw='devel')))
        # Anything a client could post under another key is ignored.
        self.assertFalse(plan.non_code_task(dict(task_type_raw='devel', non_code=True, external=True, type='design')))

    def test_finish_without_merge_request_requires_explicit_confirmation(self):
        task = self.task()
        self.remote(task)
        body = dict(task_id='12345', hours=1)
        with self.assertRaisesRegex(ValueError, '确认'):
            self.store.finish(self.day, body)
        self.client.finish.assert_not_called()

        def finish(form, row, *, require_review=True):
            if require_review:
                raise AssertionError('non-code finish must not require a merge request')
            self.logs.append(dict(id='1', consumed=row['hours'], left=0, work=row['work']))
            self.remote(task, status='done', finished_at=row['finished_at'], consumed=3, review_url='', review_id='', ai='A80')

        self.client.finish.side_effect = finish
        self.client.verify_finish_form.return_value = '/task-finish-12345.html?onlybody=yes'
        with patch.object(self.store, 'delivery_for') as delivery, \
             patch('ai_work_tasks.work_tasks.company.addresses', return_value={'gitlab_url': ''}):
            result = self.store.finish(self.day, dict(task_id='12345', hours=1, confirmed=True))
            delivery.assert_not_called()
        self.assertEqual(result['finished'], 'UI 设计稿')
        self.assertFalse(result['requires_review'])
        self.assertEqual(result['review_url'], '')
        row = next(r for r in self.store.draft(self.current(), self.day)['rows'] if r['task_id'] == '12345')
        self.assertEqual((row['status'], row['external'], row['review_url']), ('written', True, ''))

    def test_development_direct_finish_needs_confirmation_but_no_planned_date(self):
        task = self.task(task_type_raw='devel', local_path='/code/api', deadline='')
        self.remote(task)
        mr = 'http://git.example.test/g/api/-/merge_requests/17'
        body = dict(task_id='12345', hours=0, review_url=mr, finished_at='2026-12-15T13:22')
        with patch.object(self.store, 'delivery_for', return_value=None):
            with self.assertRaisesRegex(ValueError, '确认'):
                self.store.finish(self.day, body)
            self.client.finish.assert_not_called()

            def done(form, row, *, require_review):
                self.assertTrue(require_review)
                self.assertEqual((row['hours'], row['finished_at']), (0, '2026-12-15 13:22'))
                self.remote(task, status='done', finished_at=row['finished_at'], consumed=2,
                            review_url=mr, review_id='17', ai='A80')
            self.client.finish.side_effect = done
            result = self.store.finish(self.day, dict(body, confirmed=True))
        self.assertEqual(result['review_url'], mr)

    def test_finish_form_requires_real_enabled_controls_for_the_current_task(self):
        client = ZenTao.__new__(ZenTao)
        client.base = 'https://tasks.example.test'
        fields = ''.join(f'<input name="{k}">' for k in ('currentConsumed', 'assignedTo', 'finishedDate', 'comment'))
        for form in [fields, '<form id="dataform" action="/task-finish-2.html">' + fields + '</form>',
                     '<form id="dataform"><fieldset disabled>' + fields + '</fieldset></form>']:
            with self.subTest(form=form), patch.object(client, 'request', return_value=form):
                with self.assertRaises(Rejected):
                    client.verify_finish_form('1', require_review=False)
        with patch.object(client, 'request', return_value='<form id="dataform">' + fields + '</form>'):
            self.assertTrue(client.verify_finish_form('1', require_review=False))
            with self.assertRaises(Rejected):
                client.verify_finish_form('1', require_review=True)

    def test_standard_non_code_form_submits_only_present_fields_and_checks_receipt(self):
        task = self.task()
        self.remote(task)
        client = ZenTao.__new__(ZenTao)
        client.base, client.account = 'https://tasks.example.test', 'alice'
        writes = []

        def request(path, payload=None, **kwargs):
            if payload is None:
                return ('<form id="dataform"><input name="currentConsumed"><input name="finishedDate">'
                        '<select name="assignedTo"></select><textarea name="comment"></textarea></form>')
            writes.append(payload)
            self.remote(task, status='done', consumed=3, finished_at=payload['finishedDate'], review_id='0')
            return '{"result":"success"}'

        client.request = request
        self.client.verify_finish_form.side_effect = client.verify_finish_form
        self.client.finish.side_effect = client.finish
        result = self.store.finish(self.day, dict(task_id='12345', confirmed=True, hours=1,
                                                 finished_at='2026-12-15T17:30', work='交互确认'))
        self.assertFalse(result['requires_review'])
        self.assertEqual(writes, [dict(currentConsumed='1', finishedDate='2026-12-15 17:30:00',
                                       assignedTo='alice', comment='交互确认')])
        saved = self.store.draft(self.current(), self.day)['rows'][0]
        self.assertFalse(saved['ai_submitted'])
        self.assertEqual(saved['status'], 'written')

    def test_timeout_keeps_pending_row_and_prevents_double_finish(self):
        self.remote(self.task())
        self.client.finish.side_effect = ZenTaoError('请求超时')
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.store.finish(self.day, dict(task_id='12345', confirmed=True, hours=1))
        self.client.finish.assert_called_once()
        self.assertEqual(self.store.draft(self.current(), self.day)['rows'][0]['status'], 'sending')

    def test_changed_preview_cannot_submit_a_different_delivery_type(self):
        self.remote(self.task())
        with self.assertRaisesRegex(ValueError, '重新预览'):
            self.store.finish(self.day, dict(task_id='12345', confirmed=True, requires_review=True))
        self.client.finish.assert_not_called()

    def test_development_task_still_requires_a_merge_request(self):
        task = self.task(name='接口开发', task_type_raw='devel', task_type='开发', local_path='/code/api')
        self.remote(task)
        self.client.verify_finish_form.return_value = '/task-finish-12345.html?onlybody=yes'
        # No delivery found: refused, and nothing is written to ZenTao.
        with patch('ai_work_tasks.work_tasks.TaskStore.delivery_for', return_value=None):
            with self.assertRaisesRegex(ValueError, '合并请求'):
                self.store.finish(self.day, dict(task_id='12345', hours=1, confirmed=True))
        self.client.finish.assert_not_called()

    def test_fake_client_flags_cannot_skip_delivery_for_a_development_task(self):
        task = self.task(name='接口开发', task_type_raw='devel', task_type='开发', local_path='/code/api')
        self.remote(task)
        self.client.verify_finish_form.return_value = '/task-finish-12345.html?onlybody=yes'
        with patch('ai_work_tasks.work_tasks.TaskStore.delivery_for', return_value=None):
            with self.assertRaisesRegex(ValueError, '合并请求'):
                self.store.finish(self.day, dict(task_id='12345', hours=1, confirmed=True,
                                                 external=True, non_code=True, task_type_raw='design'))
        self.client.finish.assert_not_called()

    def test_readback_mismatch_and_rejection_never_report_success(self):
        task = self.task()
        self.remote(task)
        self.client.verify_finish_form.return_value = '/task-finish-12345.html?onlybody=yes'
        # ZenTao rejects the form: the draft is kept, nothing is reported as written.
        self.client.finish.side_effect = Rejected('禅道拒绝了完成请求')
        with self.assertRaises(ValueError):
            self.store.finish(self.day, dict(task_id='12345', hours=1, confirmed=True))
        row = next(r for r in self.store.draft(self.current(), self.day)['rows'] if r['task_id'] == '12345')
        self.assertEqual(row['status'], 'draft')
        # ZenTao accepts but the read-back does not show the finish: the daily form re-submits
        # the kept draft row and must not be told it was written.
        self.client.finish.side_effect = lambda form, row, **kw: None
        self.remote(task)
        with self.store.lock():
            data = self.store.read()
            week = self.store.week(data, self.day)
            draft = self.store.draft(week, self.day)
            warnings = self.store.submit(data, week, self.day, {
                'version': draft['version'], 'confirmed': True}, recheck=False, only=row['id'])
        self.assertTrue(any('未' in line or '核对' in line for line in warnings), warnings)
        row = next(r for r in self.store.draft(self.current(), self.day)['rows'] if r['task_id'] == '12345')
        self.assertNotEqual(row['status'], 'written')
        # A merged task record that is still "doing" does not match the finish row.
        self.assertFalse(self.store.matched_finish(dict(task, status='doing'), dict(
            row, finished_at=row['finished_at'], external=True)))

    def test_finish_preview_states_whether_a_merge_request_is_needed(self):
        task = self.task()
        self.remote(task)
        with patch.object(self.store, 'delivery_for', return_value=None) as delivery:
            preview = self.store.finish_preview(self.day, dict(task_id='12345'))
        self.assertFalse(preview['requires_review'])
        self.assertIn('无需合并请求', preview['warning'])
        delivery.assert_not_called()
        dev = self.task(name='接口开发', task_type_raw='devel', task_type='开发', local_path='/code/api')
        self.remote(dev)
        with patch.object(self.store, 'delivery_for', return_value=None):
            preview = self.store.finish_preview(self.day, dict(task_id='12345'))
        self.assertTrue(preview['requires_review'])
        self.assertIn('合并请求', preview['warning'])

    def test_automatic_plan_never_proposes_a_finish_for_a_non_code_task(self):
        task = self.task(local_path='/code/ui')
        # The automatic plan (``any_day`` false) refuses to finish a non-code task even with a
        # pasted link and a confirmed flag: the user must use the explicit "complete" path.
        item = dict(task_id='12345', mode='finish', work='完成', hours=1, finished_at='2026-12-15 19:00',
                    review_url='http://git.example.test/a/ui/-/merge_requests/1', ai=80, confirmed=True)
        with self.assertRaisesRegex(ValueError, '直接确认完成'):
            self.store.save_draft(self.week, self.day, dict(version='', rows=[item]))
        rows, note = plan.proposals(self.root, self.day, [dict(task, mapping=None)], [], [])
        self.assertEqual(rows, [])

    def test_generation_is_not_blocked_by_a_non_code_task_without_a_directory(self):
        self.assertEqual(plan.generation_blockers([dict(id='1', active=True, status='doing', task_type_raw='design')]), [])
        self.assertTrue(plan.generation_blockers([dict(id='1', active=True, status='doing', task_type_raw='devel')]))


if __name__ == '__main__':
    unittest.main()
