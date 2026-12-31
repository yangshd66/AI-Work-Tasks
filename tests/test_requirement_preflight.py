"""Role-specific preflight evidence must not change work or invent unavailable results."""
from copy import deepcopy
from unittest import TestCase

from ai_work_tasks.domain import requirement_preflight as preflight
from ai_work_tasks.domain.requirements import OWNER, transitions_for


class PreflightRulesTests(TestCase):
    def setUp(self):
        self.req = dict(title='检索', product_id='prod', project_id='proj', owner='pm', needs_ui=True,
                        doc=dict(features='筛选', acceptance='匹配项可见'), handoff={})
        self.item = dict(requirement=self.req, tasks=[], cases=[], bugs=[])

    def inspect(self, stage, **draft):
        role = OWNER[stage]
        self.req['stage'] = stage
        draft['to'] = transitions_for(stage, role, self.req['needs_ui'])[0]['to']
        before = deepcopy((self.item, draft))
        rows = preflight.checks(self.item, role, draft)
        self.assertEqual(before, (self.item, draft))
        self.assertEqual(len(rows), len({c['key'] for c in rows}))
        return {c['key']: c['level'] for c in rows}

    def test_review_and_handoff_require_different_evidence(self):
        self.req['doc'].clear()
        self.assertEqual(self.inspect('draft')['scope'], 'warn')
        self.assertEqual(self.inspect('review')['scope'], 'block')
        self.req['doc'].update(features='筛选', acceptance='匹配项可见')
        self.assertEqual(self.inspect('handoff')['pages'], 'warn')
        self.req['needs_ui'] = False
        self.assertNotIn('pages', self.inspect('handoff'))
        self.assertEqual(self.inspect('handoff')['recipient'], 'warn')
        self.item['tasks'].append(dict(kind='backend', owner='api'))
        self.assertEqual(self.inspect('handoff')['recipient'], 'pass')

    def test_design_draft_is_not_saved_and_old_version_cannot_substitute_for_new_one(self):
        link = 'https://design.example.test/d'
        self.assertEqual(self.inspect('ui')['design'], 'block')
        self.assertEqual(self.inspect('ui', deliverable=link)['design'], 'warn')
        self.assertEqual(self.inspect('ui', deliverable=link, note='v1')['design'], 'pass')
        previous = [dict(url=link, version='v1')]
        self.item['tasks'] = [dict(id='a', kind='ui', status='done', deliverables=previous),
                              dict(id='b', kind='ui', status='reopened', deliverables=previous)]
        self.assertEqual(self.inspect('ui', task_id='b')['design'], 'block')
        preview = self.inspect('ui', task_id='b', deliverable=link)
        self.assertEqual((preview['work'], preview['design']), ('pass', 'warn'))
        self.item['tasks'][1]['waiting'] = 1
        self.assertEqual(self.inspect('ui', task_id='b', deliverable=link)['work'], 'block')

    def test_developer_uses_aggregates_without_guessing_hidden_assignments(self):
        self.req['handoff'].update(dev_count=2, dev_done=1, active_bugs=1)
        self.item['tasks'] = [dict(kind='frontend', status='done', deliverables=[])]
        report = self.inspect('dev')
        self.assertEqual({k for k in report if report[k] == 'block'}, {'development', 'submission', 'bugs'})
        self.assertEqual((report['recipient'], report['evidence']), ('unknown', 'warn'))
        self.req['handoff'].update(dev_done=2, active_bugs=0)
        self.req['needs_ui'] = False
        self.item['tasks'][0]['deliverables'] = [dict(label='已交付')]
        clean = self.inspect('dev', note='调整筛选，已自测空列表')
        self.assertNotIn('design', clean)
        self.assertNotIn('block', clean.values())
        self.assertEqual(clean['evidence'], 'pass')

    def test_only_flag_visible_bound_or_same_project_tasks(self):
        self.req.update(remote_project_id='3', remote_tasks=[dict(id='8', project_id='9', status='cancel')])
        self.assertNotIn('remote_tasks', self.inspect('dev'))
        self.item['tasks'] = [dict(kind='backend', remote_id='12', status='done')]
        self.assertEqual(self.inspect('dev')['remote_tasks'], 'unknown')
        self.req['remote_tasks'].append(dict(id='12', status='done'))
        self.assertNotIn('remote_tasks', self.inspect('dev'))
        for status in ('cancel', 'pause'):
            self.req['remote_tasks'][0].update(project_id='3', status=status)
            self.assertEqual(self.inspect('dev')['remote_tasks'], 'warn')

    def test_regression_uses_current_cases_and_bugs_without_promoting_old_passes(self):
        self.req['test_round'] = 2
        self.item['tasks'] = [dict(id='test', kind='test', status='pending')]
        self.assertEqual(self.inspect('qa')['cases'], 'block')
        case = dict(status='pending', round=2, results=[dict(status='pass', round=1)])
        self.item['cases'] = [case]
        self.item['bugs'] = [dict(status='resolved')]
        report = self.inspect('qa', task_id='test')
        self.assertEqual((report['cases'], report['bugs'], report['work']), ('block', 'block', 'pass'))
        case.update(status='pass', round=1)
        self.assertEqual(self.inspect('qa')['cases'], 'warn')
        case.update(round=2)
        self.assertEqual(self.inspect('qa')['evidence'], 'warn')
        case.update(expected='通过', actual='通过')
        self.item['bugs'][0].update(status='closed')
        self.assertNotIn('block', self.inspect('qa', task_id='test').values())

    def test_product_acceptance_and_release_cannot_infer_deployment(self):
        self.assertEqual(self.inspect('acceptance')['cases'], 'warn')
        self.item['cases'] = [dict(status='pass', expected='有结果', actual='有结果')]
        self.item['bugs'] = [dict(status='active')]
        self.assertEqual(self.inspect('acceptance')['bugs'], 'warn')
        self.assertEqual(self.inspect('release')['release'], 'unknown')
