"""Exercise the shared library through independent, isolated employee workspaces."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.application import requirement_experience, requirement_team
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class RequirementExperienceTests(TestCase):
    site = 'https://zentao.example.test'
    roles = {'pm': 'product', 'designer': 'ui', 'worker': 'dev', 'other': 'dev', 'tester': 'qa'}

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        share = root / 'share'
        share.mkdir()
        self.work = {}
        for actor, role in self.roles.items():
            ws = self.work[actor] = Workspace(root / actor, Mock(), requirement_adapter=Mock())
            ws.root.mkdir(exist_ok=True)
            atomic(ws.root / 'local.json', json_text(dict(
                zentao_account=actor, zentao_url=self.site, zentao_keyring=True,
                gitlab_account=actor, gitlab_url='https://gitlab.example.test', gitlab_keyring=True)))
            profiles = {actor + pid: dict(id=actor + pid, product_id=pid) for pid in ('59', '60')}
            atomic(ws.path, json_text(dict(ws.read(), role=role, profiles=profiles)))
            ws.action('requirements-team-set', dict(role=role, directory=str(share), confirm=True))
        self.team = requirement_team.Team(requirement_team.configure(str(share), self.site), self.site,
                                          self.work['pm'].read()['profiles'])
        self.library = self.team.folder / requirement_experience.LIBRARY
        self.snapshots = {}
        for key, product in (('one', '59'), ('two', '59'), ('three', '60')):
            req = dict(id=key, code='REQ-' + key, title='内部标题', product_id='pm' + product, owner='pm',
                       stage='done', updated_at='t1', doc={'features': '需求原文不可复制'})
            task = dict(id='fe', req_id=key, kind='frontend', status='done', owner='worker', title='内部任务')
            snapshot = dict(requirement=req, tasks=[task], cases=[], bugs=[])
            self.snapshots[key] = snapshot, self.team.push(snapshot)[0]
        for actor, ws in self.work.items():
            ws.action('requirements-team-refresh', dict(role=self.roles[actor]))

    def call(self, who='worker', action='list', req='one', item=None, **fields):
        body = dict(role=self.roles[who], id=req, expected_updated_at='t1')
        if action != 'list':
            body.update(confirm=True)
            if action == 'save':
                body.update(title='空状态检查', content='切换筛选后复查空列表', step='实现与自测')
            if item:
                body.update(experience_id=item['id'], expected_revision=item['revision'])
        return self.work[who].action('requirements-experience-' + action, dict(body, **fields))['items']

    def test_scoped_publication_only_uses_reviewed_text_and_trusted_source(self):
        before = self.work['worker'].requirements_path.read_bytes()
        self.assertEqual(self.call(), [])
        self.assertFalse(self.library.exists())
        [entry] = self.call(action='save', author='forged', source='bad', product='60', extra='hidden')
        self.assertEqual((entry['author'], entry['role'], entry['source'], entry['scope'], entry['mine']),
                         ('worker', 'dev', 'REQ-one', 'product', True))
        self.assertEqual(self.call(action='save'), [entry])
        self.assertEqual(self.call('designer', req='two'), [dict(entry, mine=False)])
        self.assertEqual(self.call('tester', req='three'), [])
        [team] = self.call(action='save', item=entry, scope='team')
        self.assertEqual(self.call('pm', req='three'), [dict(team, mine=False)])
        with self.assertRaisesRegex(ValueError, '原产品'):
            self.call(action='save', item=team, req='three', scope='product')
        self.assertEqual(self.work['worker'].requirements_path.read_bytes(), before)
        self.assertEqual(self.team.revision('one'), self.snapshots['one'][1])
        raw = self.library.read_text()
        for hidden in ('内部任务', '需求原文不可复制', '内部标题', 'forged', 'hidden'):
            self.assertNotIn(hidden, raw)
        self.work['worker'].requirement_adapter.connect.assert_not_called()

    def test_author_ownership_edit_conflicts_archive_and_restore(self):
        [first] = self.call('pm', 'save')
        for action in ('save', 'archive'):
            with self.assertRaisesRegex(ValueError, '本人'):
                self.call('designer', action, item=first, archived=True)
        [edited] = self.call('pm', 'save', item=first, content='复查空列表和错误态')
        self.assertEqual(edited['created_at'], first['created_at'])
        self.assertNotEqual(edited['revision'], first['revision'])
        with self.assertRaises(FileExistsError):
            self.call('pm', 'archive', item=first, archived=True)
        [hidden] = self.call('pm', 'archive', item=edited, archived=True)
        self.assertTrue(hidden['archived'])
        self.assertEqual(self.call('worker'), [])
        with self.assertRaisesRegex(ValueError, '恢复'):
            self.call('pm', 'save', item=hidden)
        [active] = self.call('pm', 'archive', item=hidden, archived=False)
        self.assertFalse(active['archived'])
        self.assertEqual(self.call('tester')[0]['content'], '复查空列表和错误态')

    def test_manual_review_role_and_visibility_before_mutation(self):
        for fields in [dict(confirm=False), dict(title=''), dict(content=' '), dict(step='a' * 61),
                       dict(content='a' * 2001), dict(scope='org'), dict(title='a\nb'), dict(content='a\x00b'),
                       dict(content='请看 https://example.test/'), dict(title='私密 token=placeholder'),
                       dict(content='user@example.test'), dict(content='138-0000-0000'),
                       dict(content='见 /Users/example/path')]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.call(action='save', **fields)
        with self.assertRaises(FileNotFoundError):
            self.call('other', 'save')
        with self.assertRaises(FileExistsError):
            self.call('worker', 'save', role='product')
        with self.assertRaises(FileExistsError):
            self.call('worker', 'save', expected_updated_at='t0')
        self.assertFalse(self.library.exists())

    def test_local_only_or_offline_or_team_changed(self):
        ws = self.work['pm']
        data = ws.requirements_read()
        data['requirements'].append(dict(id='private', stage='draft', updated_at='t1'))
        atomic(ws.requirements_path, json_text(data))
        with self.assertRaisesRegex(ValueError, '先共享'):
            self.call('pm', 'save', req='private')
        data['sync_states'][self.site + '|pm']['online'] = False
        atomic(ws.requirements_path, json_text(data))
        with self.assertRaisesRegex(FileExistsError, '离线'):
            self.call('pm', 'save')
        snapshot, revision = self.snapshots['one']
        snapshot['requirement']['title'] = '其他设备已更新'
        self.team.push(snapshot, revision)
        with self.assertRaisesRegex(FileExistsError, '同步'):
            self.call('worker', 'save')
        self.assertFalse(self.library.exists())

    def test_switching_account_during_read_does_not_publish(self):
        original = requirement_experience._load

        def change_account(*args):
            result = original(*args)
            atomic(self.work['worker'].root / 'local.json', (self.work['pm'].root / 'local.json').read_text())
            return result

        with patch.object(requirement_experience, '_load', side_effect=change_account):
            with self.assertRaises(FileExistsError):
                self.call(action='save')
        self.assertFalse(self.library.exists())

    def test_no_overwrite_of_damaged_foreign_or_redirected_library(self):
        for raw in ('{', '{"schema":1,"team_id":"other","items":[]}'):
            self.library.write_text(raw)
            with self.assertRaisesRegex(ValueError, '经验库'):
                self.call(action='save')
            self.assertEqual(self.library.read_text(), raw)
        self.library.unlink()
        target = self.work['tester'].root / 'outside.json'
        self.library.symlink_to(target)
        with self.assertRaisesRegex(ValueError, '经验库'):
            self.call(action='save')
        self.assertTrue(self.library.is_symlink())
        self.assertFalse(target.exists())
