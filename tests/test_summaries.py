"""AI summaries, daily / weekly reports and smart hour suggestions (7.0)."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ai_work_tasks.application import development as dev
from ai_work_tasks.application import summaries
from ai_work_tasks.domain.development import build_record
from ai_work_tasks.runtime import now
from ai_work_tasks.tasks.work_hour_suggest import accept, estimate_hours, suggest
from ai_work_tasks.workbench.workspace import Workspace


def commit(sha, subject, day='2026-12-28', files=('a.vue',), changes=None):
    return {'commit': sha, 'subject': subject, 'time': f'{day}T10:00:00+08:00', 'files': list(files),
            'changes': changes or {f: 40 for f in files}}


def task(ident, name, **extra):
    return dict(id=ident, name=name, active=True, remaining=8, status='doing', **extra)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.day = '2026-12-28'
        self.task = task('1001', '登录页改版')
        self.record = build_record(self.task, commits=[commit('abc123', 'task #1001 登录页改版')],
                                   hours=[{'id': '1', 'date': self.day, 'work': '开发', 'hours': 2, 'status': 'written'}])

    def test_rule_summary_has_eight_sections_with_sources(self):
        summary = summaries.rule_summary(self.record, self.day)
        self.assertEqual(tuple(summary['sections']), summaries.SUMMARY_SECTIONS)
        self.assertEqual(summary['sections']['今日完成工作']['text'], '登录页改版')
        self.assertEqual(summary['sections']['今日完成工作']['sources'][0]['id'], 'abc123')
        self.assertEqual(summary['sections']['验证结果']['state'], 'unverified')
        self.assertIn('未验证', summary['sections']['验证结果']['text'])
        self.assertIn('已提交 2 小时', summary['sections']['工时内容']['text'])
        self.assertTrue(any('没有已执行的验证' in w for w in summary['warnings']))

    def test_model_rewrite_keeps_sources_and_never_adds_facts(self):
        fake = lambda key, text: '{"sections": {"今日完成工作": "完成登录页改版。", "验证结果": "全部通过。"}, "warnings": []}'
        summary = summaries.model_summary(self.root, self.task, self.record, self.day, runner=fake)
        self.assertEqual(summary['engine'], 'model')
        self.assertEqual(summary['sections']['今日完成工作']['text'], '完成登录页改版。')
        # Sources stay those of the facts, not of the model's text.
        self.assertEqual(summary['sections']['今日完成工作']['sources'][0]['id'], 'abc123')
        broken = lambda key, text: 'not json'
        fallback = summaries.model_summary(self.root, self.task, self.record, self.day, runner=broken)
        self.assertEqual(fallback['engine'], 'rules')
        self.assertTrue(any('未成功' in w for w in fallback['warnings']))

    def test_without_a_model_the_rules_text_is_returned(self):
        summary = summaries.model_summary(self.root, self.task, self.record, self.day, runner=None)
        self.assertEqual(summary['engine'], 'rules')
        self.assertTrue(any('未配置 AI 模型' in w for w in summary['warnings']))

    def test_empty_record_is_empty_not_invented(self):
        summary = summaries.rule_summary(build_record(self.task), self.day)
        self.assertTrue(all(section['state'] == 'empty' or '未' in section['text'] for section in summary['sections'].values()))
        self.assertTrue(any('没有可整理的研发记录' in w for w in summary['warnings']))

    def test_cache_is_reused_when_the_record_is_unchanged(self):
        data = {}
        fp = 'abc'
        summaries.store_summary(data, 'zt-1001', fp, {'engine': 'rules'}, self.day)
        self.assertEqual(summaries.cached(self.root, data, 'zt-1001', fp)['summary'], {'engine': 'rules'})
        self.assertIsNone(summaries.cached(self.root, data, 'zt-1001', 'changed'))
        self.assertIsNone(summaries.cached(self.root, data, 'zt-1002', fp))

    def test_daily_and_weekly_reports_split_written_and_draft_hours(self):
        t2 = task('1002', '列表筛选')
        r1 = dict(self.record, name='登录页改版', task_id='1001', pending=[{'kind': 'mr', 'id': '9', 'reason': '待审阅'}])
        r2 = build_record(t2, commits=[commit('def456', 'task #1002 列表筛选')],
                          hours=[{'id': '2', 'date': self.day, 'work': 'x', 'hours': 3, 'status': 'draft'}])
        r2.update(name='列表筛选', task_id='1002')
        start, end = date(2026, 12, 28), date(2026, 12, 28)
        daily = summaries.report(self.root, {'zt-1001': r1, 'zt-1002': r2}, 'daily', start, end)
        self.assertEqual(daily['hours'], {'written': 2, 'draft': 3})
        self.assertIn('登录页改版', daily['sections']['今日完成工作']['text'])
        self.assertIn('待审阅', daily['sections']['未完成事项']['text'])
        self.assertEqual(tuple(daily['sections']), tuple(summaries.report_sections('daily')))
        weekly = summaries.report(self.root, {'zt-1001': r1, 'zt-1002': r2}, 'weekly', start, end + timedelta(days=6))
        self.assertEqual(tuple(weekly['sections']), tuple(summaries.report_sections('weekly')))
        self.assertIn('已提交 2 小时，草稿 3 小时', weekly['sections']['工时统计']['text'])
        empty = summaries.report(self.root, {}, 'daily', start, end)
        self.assertTrue(any('没有研发记录' in w for w in empty['warnings']))
        md = summaries.to_markdown(daily)
        self.assertTrue(md.startswith('# 日报 2026-12-28'))
        self.assertIn('## 实际工时', md)
        self.assertNotIn('## ', summaries.to_feishu(daily))


class SuggestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.day = date(2026, 12, 28)
        self.task = task('1001', '登录页改版')
        self.record = build_record(self.task, commits=[commit('abc123', 'task #1001 登录页改版', files=('a.vue', 'b.vue'),
                                                                  changes={'a.vue': 60, 'b.vue': 20})])

    def test_estimate_is_conservative_and_capped(self):
        self.assertEqual(estimate_hours(self.record, self.day, capacity=20, room=8), 2)
        self.assertEqual(estimate_hours(self.record, self.day, capacity=1, room=8), 1)
        self.assertEqual(estimate_hours(self.record, self.day, capacity=8, room=0), 0)

    def test_suggestion_comes_from_facts_only(self):
        rows = suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [], ceiling=8)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['task_id'], rows[0]['hours'], rows[0]['status']), ('1001', 2, 'suggested'))
        self.assertEqual(rows[0]['work'], '登录页改版')
        self.assertIn('估算', rows[0]['basis'])
        self.assertIn('Git', rows[0]['basis'])
        # No evidence for an AI ratio: it stays empty rather than defaulting to 80.
        self.assertEqual(rows[0]['ai'], '')
        self.assertEqual(suggest(self.root, self.day, [self.task], {'1001': build_record(self.task)}, [], [], ceiling=8), [])

    def test_session_only_day_still_gets_a_description(self):
        record = build_record(self.task, sessions=[{'id': 's1', 'title': '梳理登录流程', 'updated': '2026-12-28T11:00:00+08:00'}])
        rows = suggest(self.root, self.day, [self.task], {'1001': record}, [], [], ceiling=8)
        self.assertEqual(rows[0]['work'], 'AI 辅助：梳理登录流程')

    def test_locked_draft_and_room_rules(self):
        history = [{'task_id': '1001', 'date': '2026-12-29'}]
        self.assertEqual(suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [], history=history), [])
        self.assertEqual(suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [{'task_id': '1001', 'hours': 1}]), [])
        self.assertEqual(suggest(self.root, self.day, [self.task], {'1001': self.record}, [{'task_id': 'x', 'hours': 8}], []), [])
        self.assertEqual(suggest(self.root, self.day, [dict(self.task, status='done')], {'1001': self.record}, [], []), [])

    def test_explicit_hours_replace_the_estimate_but_are_capped(self):
        rows = suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [], hours={'1001': 5}, ceiling=8)
        self.assertEqual(rows[0]['hours'], 5)
        with self.assertRaises(ValueError):
            suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [], hours={'1001': 9}, ceiling=8)
        with self.assertRaises(ValueError):
            suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [], hours={'1001': 0}, ceiling=8)

    def test_accept_turns_a_suggestion_into_a_draft_row(self):
        rows = suggest(self.root, self.day, [self.task], {'1001': self.record}, [], [], ceiling=8)
        accepted = accept(rows, '1001', hours=3, work='登录页改版与联调')
        self.assertEqual(accepted['status'], 'draft')
        self.assertEqual((accepted['hours'], accepted['work']), (3, '登录页改版与联调'))
        # The draft row carries only what save_draft accepts: a plain log row, no suggestion fields.
        self.assertEqual(accepted['mode'], 'log')
        self.assertNotIn('basis', accepted)
        self.assertNotIn('ai', accepted)
        with self.assertRaises(ValueError):
            accept(rows, '9999')


class WorkspaceFlowTests(unittest.TestCase):
    """``dev-suggest → dev-accept → dev-report`` through the real ``Workspace.action`` with the
    Git / GitLab reads patched out: the same task is never proposed twice, a locked task is left
    alone, and the report's hour totals agree with the work-task state."""

    def setUp(self):
        from ai_work_tasks.integrations.workspace_ai import Runs
        self.root = Path(tempfile.mkdtemp())
        self.ws = Workspace(self.root, Runs())
        self.addCleanup(self.ws.runs.cancel)
        probe = patch('ai_work_tasks.integrations.workspace_agents._login', return_value=('in', ''))
        probe.start()
        self.addCleanup(probe.stop)
        gate = patch('ai_work_tasks.integrations.workspace_agents.gatekeeper_verdict', return_value=dict(ok=True, reason='', path='', fix=''))
        gate.start()
        self.addCleanup(gate.stop)
        self.ws.action('role', {'role': 'dev'})
        self.configure()
        # One ZenTao-bound task inside the current week: only such tasks take hours.
        self.today = now().date()
        self.data = self.ws.store.read()
        self.week = self.ws.store.week(self.data, self.today)
        self.week['tasks']['7001'] = dict(id='7001', name='登录页改版', active=True, remaining=32, status='doing',
                                          mapping=dict(repo='r', version='v1/dev'))
        self.ws.store.write(self.data)
        self.record = build_record(self.week['tasks']['7001'], commits=[commit('abc123', 'task #7001 登录页改版', day=self.today.isoformat())])

    def configure(self):
        from ai_work_tasks.runtime import atomic, json_text
        (self.root / 'login.md').write_text('## 登录地址\nhttp://zentao.example.test\n\n## 账号\nalice\n\n## 密码\nsecret\n', encoding='utf-8')
        (self.root / 'token.txt').write_text('mock-token\n', encoding='utf-8')
        atomic(self.root / 'local.json', json_text({'zentao_url': 'http://zentao.example.test', 'zentao_account': 'alice',
                                                    'zentao_login_file': 'login.md', 'gitlab_url': 'http://gitlab.example.test:6883',
                                                    'gitlab_account': 'alice', 'gitlab_token_file': 'token.txt'}))

    def call(self, action, **params):
        return self.ws.action(action, dict(role='dev', **params))

    def _records(self, record=None):
        """Patch the integration reads under ``dev.record`` so the real record assembly (links,
        hours, transitions) runs; ``record`` replaces the assembled record when given."""
        record = record or self.record
        return patch.object(dev, 'record', return_value=record)

    def _reads(self):
        """Patch only Git / GitLab / chat reads; hours and notes come from the real store."""
        from contextlib import ExitStack
        stack = ExitStack()
        for target, value in (('commits_of', ([], 'r')), ('merge_requests_of', ([], 'g/r')), ('sessions_of', [])):
            stack.enter_context(patch.object(dev, target, return_value=value))
        return stack

    def test_suggest_then_accept_writes_one_draft_row_and_never_repeats(self):
        day = self.today.isoformat()
        # The suggestion comes from a record with a commit on the day (no facts → no suggestion).
        with self._records(dict(self.record, events=[dict(kind='commit', id='abc123', source='git', origin='auto',
                                                           at=f'{day}T10:00:00+08:00', title='task #7001 登录页改版',
                                                           files=['a.vue'], changes={'a.vue': 60})])):
            first = self.call('dev-suggest', date=day)
        self.assertEqual([r['task_id'] for r in first['suggestions']], ['7001'])
        self.assertEqual(first['draft']['rows'], [])          # suggestions are not drafts
        # After accepting, the real record (no Git reads in the test) no longer proposes the task
        # because it is already in the draft.
        with self._reads():
            self.call('dev-accept', date=day, task_id='7001', rows=first['suggestions'], work='登录页改版', hours=3)
            again = self.call('dev-suggest', date=day)
            self.assertEqual(again['suggestions'], [])          # already in the draft → not proposed again
        state = self.ws.store.state(day)
        rows = [r for r in state['draft']['rows'] if r['task_id'] == '7001']
        self.assertEqual([(r['hours'], r['status'], r['mode']) for r in rows], [(3, 'draft', 'log')])
        # A stale suggestion for the same task is refused (duplicate id), not written twice.
        with self.assertRaises(ValueError):
            self.call('dev-accept', date=day, task_id='7001', rows=first['suggestions'], work='重复', hours=2)
        state = self.ws.store.state(day)
        self.assertEqual([r['hours'] for r in state['draft']['rows'] if r['task_id'] == '7001'], [3])

    def test_locked_task_is_never_suggested(self):
        # Hours already written on a later day lock every earlier day for that task.
        later = self.today + timedelta(days=1)
        data = self.ws.store.read()
        week = self.ws.store.week(data, later)
        week['logs']['x'] = dict(id='x', task_id='7001', date=later.isoformat(), hours=2, work='已写入', status='written')
        self.ws.store.write(data)
        with self._reads():
            result = self.call('dev-suggest', date=self.today.isoformat())
        self.assertEqual(result['suggestions'], [])
        self.assertIn('7001', result['locked_tasks'])

    def test_report_hours_match_the_work_task_state(self):
        day = self.today.isoformat()
        with self._reads():
            self.call('dev-accept', date=day, task_id='7001', rows=[dict(task_id='7001', work='登录页改版', hours=2, status='suggested')], work='登录页改版')
        data = self.ws.store.read()
        week = self.ws.store.week(data, self.today)
        week['logs']['y'] = dict(id='y', task_id='7001', date=day, hours=1, work='已写入', status='written')
        self.ws.store.write(data)
        with self._reads():
            report = self.call('dev-report', kind='daily', start=day, end=day)
        self.assertEqual(report['hours'], {'written': 1, 'draft': 2})
        self.assertIn('markdown', report)
        saved = self.call('dev-report-save', kind='daily', start=day, end=day, title='日报', sections={'今日完成工作': 'x'}, markdown='# d')
        self.assertEqual(self.call('dev-report-list')['reports'][0]['id'], saved['report']['id'])
        self.call('dev-report-delete', id=saved['report']['id'])
        self.assertEqual(self.call('dev-report-list')['reports'], [])

    def test_summary_is_cached_until_the_record_changes(self):
        with self._reads(), patch.object(summaries, 'model_summary', return_value=dict(sections={'a': {'text': 't', 'sources': [], 'state': 'ok'}}, warnings=[], engine='model')):
            first = self.call('dev-summarize', key='zt-7001')
            second = self.call('dev-summarize', key='zt-7001')
        self.assertFalse(first['cached'])
        self.assertTrue(second['cached'])
        self.assertEqual(first['fingerprint'], second['fingerprint'])
        state = self.call('dev-summary-state', key='zt-7001')
        self.assertTrue(state['cached'])


if __name__ == '__main__':
    unittest.main()
