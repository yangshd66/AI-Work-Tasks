"""Read-only ownership grouping: explicit references only, no duplicate work."""
import unittest

from ai_work_tasks.integrations.workspace_work_index import assigned_work
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError


class MockZenTao:
    account = 'developer'

    def assigned(self):
        return [
            dict(id='18', name='No title-based match', project_id='831', status='doing', url=''),
            dict(id='19', name='Same title', project_id='999', status='doing', url=''),
            dict(id='18', name='No title-based match', project_id='831', status='doing', url=''),
            dict(id='20', name='Conflict', project_id='831', product_id='7', status='doing', url=''),
        ]

    def bugs(self):
        return [
            dict(id='18', title='Different object same number', product_id='59', raw_status='active', url=''),
            dict(id='21', title='Bug in known project', project_id='831', product_id='60', raw_status='active', url=''),
            dict(id='22', title='Bug unknown ownership', raw_status='closed', url=''),
        ]

    def products(self):
        return [{'id':'59','name':'Product A'}, {'id':'60','name':'Product B'},
                {'id':'7','name':'Other explicit product'}, {'id':'100','name':'Unrelated'}]

    def project_relation(self, ident):
        if ident == '999':
            raise ZenTaoError('permissions unavailable')
        if ident == '831':
            return {'id':'831', 'name':'Project A', 'products':[{'id':'59','name':'Product A'},
                                                               {'id':'60','name':'Product B'}]}
        raise AssertionError(ident)


class WorkIndexTests(unittest.TestCase):
    def test_multi_product_ids_unknown_and_conflict(self):
        result = assigned_work(MockZenTao())
        rows = {x['key']:x for x in result['items']}
        self.assertEqual(result['counts'], dict(tasks=3,bugs=3,unclassified=2))
        self.assertEqual(rows['task:18']['product_ids'], ['59','60'])
        self.assertEqual(rows['bug:18']['product_ids'], ['59'])
        self.assertEqual(rows['bug:18']['relationship'], 'product-only')
        self.assertEqual(rows['task:19']['product_ids'], [])
        self.assertEqual(rows['task:20']['relationship'], 'conflict')
        groups = {g['id']:g for g in result['groups']}
        self.assertNotIn('100', groups)
        self.assertTrue(any('task:18' in c['item_keys'] for c in groups['59']['projects']))
        self.assertTrue(any('task:18' in c['item_keys'] for c in groups['60']['projects']))
        self.assertEqual(groups['7']['projects'][0]['name'], '待确认项目')
        self.assertEqual(rows['bug:22']['closed'], True)
        self.assertEqual(len(result['items']), 6)
        self.assertEqual(len(result['warnings']), 2)

    def test_completion_groups_do_not_confuse_cancelled_with_done(self):
        class Statuses(MockZenTao):
            def assigned(self):
                return [
                    dict(id='1', name='open', status='wait'),
                    dict(id='2', name='paused', status='pause'),
                    dict(id='3', name='done', status='done'),
                    dict(id='4', name='closed', status='closed'),
                    dict(id='5', name='cancelled', status='cancel'),
                    dict(id='6', name='closed cancellation', status='closed', closed_reason='cancel'),
                ]
            def bugs(self):
                return [dict(id='1',title='active',raw_status='active'),
                        dict(id='2',title='resolved',raw_status='resolved')]
        result = assigned_work(Statuses())
        scopes = {row['key']:row['completion'] for row in result['items']}
        self.assertEqual(scopes, {'task:1':'open','task:2':'open','task:3':'done',
                                  'task:4':'done','task:5':'cancelled','task:6':'cancelled',
                                  'bug:1':'open','bug:2':'done'})

    def test_task_scope_for_legacy_task_and_project_views(self):
        import shutil, subprocess
        from pathlib import Path
        node = shutil.which('node')
        if not node:
            self.skipTest('node not installed')
        source = Path(__file__).resolve().parents[1] / 'ai_work_tasks/web/task-scope.js'
        script = source.read_text(encoding='utf-8') + """
const assert = require('assert');
assert.equal(TaskScope.scopeOf({status:'wait'}), 'open');
assert.equal(TaskScope.scopeOf({status:'pause'}), 'open');
assert.equal(TaskScope.scopeOf({status:'done'}), 'done');
assert.equal(TaskScope.scopeOf({status:'closed'}), 'done');
assert.equal(TaskScope.scopeOf({status:'cancel'}), 'cancelled');
assert.equal(TaskScope.scopeOf({status:'closed',closed_reason:'cancel'}), 'cancelled');
assert.equal(TaskScope.scopeOf({status:'done',archived:true}), 'removed');
assert.equal(TaskScope.openCount([{status:'wait'},{status:'done'},{status:'cancel'}], '2026-12-28'), 1);
"""
        subprocess.run([node,'-e',script],check=True,capture_output=True,text=True)

    def test_partial_source_failure_keeps_other_results(self):
        class Partial(MockZenTao):
            def bugs(self):
                raise ZenTaoError('unavailable')
        result = assigned_work(Partial())
        self.assertEqual(result['sources'], {'task':True,'bug':False})
        self.assertEqual(result['counts']['bugs'], 0)
        self.assertTrue(result['warnings'])

    def test_both_sources_fail(self):
        class Unavailable(MockZenTao):
            def assigned(self):
                raise ZenTaoError('unavailable')
            def bugs(self):
                raise ZenTaoError('unavailable')
        with self.assertRaises(ZenTaoError):
            assigned_work(Unavailable())
