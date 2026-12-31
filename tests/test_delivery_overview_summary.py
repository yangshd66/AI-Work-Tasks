"""The overview sends only aggregate counters, even when a signal names a person."""
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.application import delivery_summary


class OverviewSummaryTests(TestCase):
    def setUp(self):
        self.ws = Mock(app='manage')
        self.ws.read.return_value = {'role': 'admin'}
        self.ws.setup.return_value = {'ready': True}
        self.runner = self.ws._summary_runner.return_value
        self.runner.return_value = '请核对交接情况。'
        self.facts = {'需求总数': 3, '需跟进需求': 2, '待接手需求': 1, '未明确负责人需求': 1,
                      '前置阻塞需求': 1, '质量风险需求': 2}

    def summary(self, facts):
        with patch.object(delivery_summary, 'configuration', return_value={}):
            return delivery_summary.action(self.ws, dict(role='admin', facts=facts,
                attention={'owners': ['模拟姓名'], 'detail': '模拟原文'}, project='模拟项目'))

    def test_overlapping_signals_are_not_added_or_forwarded(self):
        self.assertEqual(self.summary(self.facts)['text'], '请核对交接情况。')
        prompt = self.runner.call_args.args[1]
        self.assertEqual(json.loads(prompt.splitlines()[-1]), self.facts)
        self.assertIn('各类数量不能相加', prompt)
        self.assertIn('待接手含部分接手', prompt)
        self.assertNotIn('模拟', prompt)

    def test_unlisted_and_non_numeric_facts_never_reach_runner(self):
        for extra in ({'模拟姓名': 1}, {'owners': ['模拟姓名']}, {'待接手需求': '模拟原文'},
                      {'需跟进需求': True}, {'前置阻塞需求': -1}, {'质量风险需求': 0.5}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.summary({**self.facts, **extra})
        self.ws._summary_runner.assert_not_called()
