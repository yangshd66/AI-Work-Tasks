"""Codex task drawer lifecycle with a temporary store and a simulated app-server."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from ai_work_tasks.application import agent_bind
from ai_work_tasks.tasks import work_task_development as development


class CodexBindingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ws = str(self.root / 'code')
        Path(self.ws).mkdir()
        self.task = {'id': '42', 'name': '示例任务', 'local_path': self.ws}
        (self.root / 'local.json').write_text('{"agents":{"codex":true,"cursor":true}}', encoding='utf-8')
        self.path = self.root / agent_bind.FILE
        self.original = {'42': {'note': '保留'}, '43': {'workspace': self.ws}}
        self.path.write_text(json.dumps(self.original), encoding='utf-8')
        opener = patch.object(development, 'open_codex')
        reader = patch.object(development, 'codex_read', return_value={'data': []})
        self.open = opener.start()
        self.read = reader.start()
        self.addCleanup(opener.stop)
        self.addCleanup(reader.stop)

    def start(self):
        return agent_bind.new_chat(self.root, self.task, 'codex', '', 'reference.md')

    def refresh(self):
        return agent_bind.state(self.root, self.task)

    def item(self, marker, ident='thr_example', **extra):
        return dict({'id': ident, 'cwd': self.ws, 'preview': f'禅道开发 #42 [{marker}] · 示例任务'}, **extra)

    def test_custom_directory_is_used_in_both_the_url_and_the_prompt(self):
        other = self.root / 'other'
        other.mkdir()
        agent_bind.new_chat(self.root, self.task, 'codex', str(other))
        query = parse_qs(urlsplit(self.open.call_args.args[0]).query)
        self.assertEqual(query['path'], [str(other)])
        self.assertIn(str(other), query['prompt'][0])
        self.assertNotIn(self.ws, query['prompt'][0])

    def test_daily_page_cannot_open_another_agents_uuid_as_codex(self):
        agent_bind.bind(self.root, self.task, 'cursor', '3f2a9c1e-7b4d-4e8a-9c0d-5a6b7c8d9e0f')
        daily = development.DevelopmentChats(self.root, launch=self.open)
        with self.assertRaisesRegex(ValueError, '其他智能体'):
            daily.handle(self.task, {'action': 'continue'})
        self.open.assert_not_called()

    def test_only_matching_prompt_binds_once_and_keeps_existing_metadata(self):
        self.assertFalse(self.refresh()['pending'])
        started = self.start()
        self.read.assert_not_called()
        marker = started['pending_marker']
        self.assertEqual((started['mode'], started['agent'], started['pending']), ('url', 'codex', True))
        self.assertTrue(started['agents'])
        query = parse_qs(urlsplit(self.open.call_args.args[0]).query)
        self.assertEqual(query['path'], [self.ws])
        self.assertIn(f'[{marker}]', query['prompt'][0])
        self.assertIn('reference.md', query['prompt'][0])
        self.read.return_value = {'data': [self.item(marker, 'thr_elsewhere', cwd=str(self.root)),
                                           self.item(marker, preview=query['prompt'][0])]}
        result = self.refresh()
        self.assertEqual(self.read.call_args.args[0], 'thread/list')
        self.assertEqual(self.read.call_args.args[1]['cwd'], self.ws)
        self.assertFalse(result['pending'])
        self.assertEqual(result['pending_marker'], '')
        self.assertEqual(result['thread']['agent'], 'codex')
        self.assertEqual(result['thread']['id'], 'thr_example')
        self.assertNotIn(marker, result['thread']['title'])
        saved = agent_bind.read(self.root)
        self.assertEqual(saved['42']['note'], '保留')
        self.assertEqual(saved['43'], self.original['43'])
        self.assertNotIn('pending', saved['42'])
        self.assertEqual(self.refresh(), result)
        agent_bind.launch(self.root, self.task)
        self.open.assert_called_with('codex://threads/thr_example')
        self.read.assert_called_once()

    def test_missing_ambiguous_or_wrong_matches_and_read_failure_remain_pending(self):
        marker = self.start()['pending_marker']
        before = self.path.read_bytes()
        for items in ([], [self.item(marker, cwd='')], [self.item(marker + '0')], [self.item(marker, preview=42)],
                      [self.item(marker, 'bad-id')], [self.item(marker), self.item(marker, 'thr_copy')]):
            self.read.return_value = {'data': items}
            self.assertTrue(self.refresh()['pending'])
        self.read.side_effect = ValueError('模拟读取失败')
        self.assertTrue(self.refresh()['warning'])
        self.assertEqual(self.path.read_bytes(), before)
        self.read.side_effect = None
        self.read.return_value = {'data': [self.item(marker)]}
        self.assertEqual(self.refresh()['thread']['id'], 'thr_example')

    def test_cancel_and_restart_ignore_old_detection_and_old_cancel(self):
        old = self.start()['pending_marker']
        with self.assertRaises(FileExistsError):
            self.start()
        self.open.assert_called_once()

        def replace_pending(*_):
            agent_bind.unbind(self.root, self.task, pending_marker=old)
            self.start()
            return {'data': [self.item(old)]}

        self.read.side_effect = replace_pending
        current = self.refresh()
        self.assertIsNone(current['thread'])
        self.assertNotEqual(current['pending_marker'], old)
        with self.assertRaises(FileExistsError):
            agent_bind.unbind(self.root, self.task, pending_marker=old)
        cleared = agent_bind.unbind(self.root, self.task, pending_marker=current['pending_marker'])
        self.assertFalse(cleared['pending'])
        self.assertFalse(self.refresh()['pending'])
        self.read.assert_called_once()

    def test_manual_rebind_wins_over_late_detection_and_cancel(self):
        marker = self.start()['pending_marker']

        def rebind(*_):
            agent_bind.bind(self.root, self.task, 'codex', 'thr_manual')
            return {'data': [self.item(marker)]}

        self.read.side_effect = rebind
        self.assertEqual(self.refresh()['thread']['id'], 'thr_manual')
        with self.assertRaises(FileExistsError):
            agent_bind.unbind(self.root, self.task, pending_marker=marker)
        with self.assertRaises(FileExistsError):
            self.start()
        self.assertEqual(self.refresh()['thread']['id'], 'thr_manual')

    def test_overlapping_refresh_keeps_the_first_completed_binding(self):
        marker = self.start()['pending_marker']

        def finish_another_refresh(*_):
            self.read.side_effect = None
            self.read.return_value = {'data': [self.item(marker, 'thr_first')]}
            self.assertEqual(self.refresh()['thread']['id'], 'thr_first')
            return {'data': [self.item(marker, 'thr_late')]}

        self.read.side_effect = finish_another_refresh
        self.assertEqual(self.refresh()['thread']['id'], 'thr_first')
        self.assertEqual(agent_bind.read(self.root)['42']['thread']['id'], 'thr_first')

    def test_failed_launch_rolls_back_only_its_own_pending(self):
        self.open.side_effect = ValueError('无法打开')
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(agent_bind.read(self.root), self.original)

        def bind_then_fail(*_):
            agent_bind.bind(self.root, self.task, 'codex', 'thr_other')
            raise ValueError('无法打开')

        self.open.side_effect = bind_then_fail
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.refresh()['thread']['id'], 'thr_other')
        self.read.assert_not_called()

    def test_missing_workspace_does_not_open_an_unmatchable_chat(self):
        with self.assertRaises(ValueError):
            agent_bind.new_chat(self.root, self.task, 'codex', str(self.root / 'missing'))
        self.open.assert_not_called()
        self.assertEqual(agent_bind.read(self.root), self.original)
