"""Read-only ownership grouping: explicit references only, no duplicate work."""
import unittest

from ai_work_tasks.domain.work_index import merge_work_into_profiles, profile_bindings
from ai_work_tasks.integrations.workspace_work_index import assigned_work
from ai_work_tasks.integrations.zentao_tasks import ZenTaoError


class MockZenTao:
    account = 'developer'

    def assigned(self, *, reuse=False):
        return [
            dict(id='18', name='No title-based match', project_id='831', status='doing', url=''),
            dict(id='19', name='Same title', project_id='999', status='doing', url=''),
            dict(id='18', name='No title-based match', project_id='831', status='doing', url=''),
            dict(id='20', name='Conflict', project_id='831', product_id='7', status='doing', url=''),
        ]

    def bugs(self, *, reuse=False):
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
        self.assertEqual(result['counts'], dict(tasks=3,bugs=3,unclassified=3))
        self.assertEqual(rows['task:18']['product_ids'], [])
        self.assertEqual(rows['bug:18']['product_ids'], ['59'])
        self.assertEqual(rows['bug:18']['relationship'], 'product-only')
        self.assertEqual(rows['task:19']['product_ids'], [])
        self.assertEqual(rows['task:20']['relationship'], 'conflict')
        groups = {g['id']:g for g in result['groups']}
        self.assertNotIn('100', groups)
        self.assertEqual([g['id'] for g in result['groups'] for c in g['projects']
                          if 'task:18' in c['item_keys']], [''])
        self.assertEqual(groups['7']['projects'][0]['name'], '待确认项目')
        self.assertEqual(rows['bug:22']['closed'], True)
        self.assertEqual(len(result['items']), 6)
        self.assertEqual(len(result['warnings']), 3)

    def test_personal_snapshot_classifies_22_objects_once_with_only_ambiguous_story_lookups(self):
        class Snapshot(MockZenTao):
            def assigned(self, *, reuse=False):
                return [dict(id=i, project_id=i % 9 + 1, story_id=i) for i in range(1, 19)] + [
                    dict(id=19, project_id=831, story_id=101),
                    dict(id=20, project_id=831, story_id=101),
                    dict(id=21, project_id=831, story_id=102)]

            def bugs(self, *, reuse=False):
                return [dict(id=19, project_id=831, product_id=59, story_id=999)]

            def project_relation(self, ident):
                if ident == '831':
                    return super().project_relation(ident)
                return {'id': ident, 'products': [{'id': 59, 'name': 'Product A'}] * 2}

            def products(self):
                raise AssertionError('unnecessary catalogue read')

            def story(self, ident):
                lookups.append(ident)
                return {'id': ident, 'product_id': {'101': 59, '102': 60}[ident],
                        'project_ids': ['12', '831']}

        lookups = []
        result = assigned_work(Snapshot())
        self.assertCountEqual(lookups, ['101', '102'])
        self.assertEqual(result['counts'], dict(tasks=21, bugs=1, unclassified=0))
        self.assertEqual(result['warnings'], [])
        grouped = [k for g in result['groups'] for c in g['projects'] for k in c['item_keys']]
        self.assertCountEqual(grouped, [r['key'] for r in result['items']])
        self.assertTrue(all(r['relationship'] == 'confirmed' for r in result['items']))
        self.assertEqual([r['key'] for r in result['items'] if r['product_id'] == '60'], ['task:21'])

    def test_inconsistent_or_inaccessible_story_never_creates_guessed_node(self):
        class Partial(MockZenTao):
            def assigned(self, *, reuse=False):
                return [dict(id=i, project_id=831, story_id=i) for i in range(1, 6)]

            def bugs(self, *, reuse=False):
                return [dict(id=1, project_id=831, story_id=6)]

            def project_relation(self, ident):
                return {'id': ident, 'products': [{'id': 59}, {'id': 60, 'name': 'Product B'}]}

            def products(self):
                raise AssertionError('unselected products do not need labels')

            def story(self, ident):
                if ident == '1':
                    raise ZenTaoError('sensitive server message')
                return {
                    '2': dict(id=22, product_id=59),
                    '3': dict(id=3, product_id=4),
                    '4': dict(id=4, product_id=59, project_ids=[832]),
                    '5': dict(id=5, product_id=59, project_id=832),
                    '6': dict(id=6, product_id=60),
                }[ident]

        result = assigned_work(Partial())
        self.assertNotIn('sensitive', str(result))
        self.assertEqual(result['counts']['unclassified'], 5)
        self.assertEqual({r['key']: r['relationship'] for r in result['items']},
                         {'task:1': 'unknown', 'bug:1': 'confirmed',
                          **{f'task:{i}': 'conflict' for i in range(2, 6)}})
        groups = {g['id']: g for g in result['groups']}
        self.assertEqual(set(groups), {'', '60'})
        self.assertEqual(next(r['product_name'] for r in result['items'] if r['kind'] == 'bug'), 'Product B')
        self.assertEqual(groups['60']['projects'][0]['item_keys'], ['bug:1'])

    def test_inaccessible_or_wrong_project_only_preserves_known_product(self):
        class Missing(MockZenTao):
            def assigned(self, *, reuse=False):
                return [dict(id=1, product_id=59, project_id=999, execution_id=10),
                        dict(id=2, product_id=59, project_id=831)]

            def bugs(self, *, reuse=False):
                return []

            def project_relation(self, ident):
                if ident == '999':
                    raise OSError('connection reset')
                return {'id': 832, 'products': [{'id': 59, 'name': 'Wrong project'}]}

            def products(self):
                raise ZenTaoError('no permission')

        result = assigned_work(Missing())
        self.assertTrue(all(r['relationship'] == 'product-only' for r in result['items']))
        self.assertEqual(result['groups'][0]['name'], '产品 #59')
        products, nodes, skipped = merge_work_into_profiles({}, result['groups'], iter(['A', 'rev']).__next__)
        self.assertEqual((products, nodes, skipped), (['A'], [], ['task:1', 'task:2']))

    def test_completion_groups_do_not_confuse_cancelled_with_done(self):
        class Statuses(MockZenTao):
            def assigned(self, *, reuse=False):
                return [
                    dict(id='1', name='open', status='wait'),
                    dict(id='2', name='paused', status='pause'),
                    dict(id='3', name='done', status='done'),
                    dict(id='4', name='closed', status='closed'),
                    dict(id='5', name='cancelled', status='cancel'),
                    dict(id='6', name='closed cancellation', status='closed', closed_reason='cancel'),
                ]
            def bugs(self, *, reuse=False):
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
            def bugs(self, *, reuse=False):
                raise ZenTaoError('unavailable')
        result = assigned_work(Partial())
        self.assertEqual(result['sources'], {'task':True,'bug':False})
        self.assertEqual(result['counts']['bugs'], 0)
        self.assertTrue(result['warnings'])

    def test_both_sources_fail(self):
        class Unavailable(MockZenTao):
            def assigned(self, *, reuse=False):
                raise ZenTaoError('unavailable')
            def bugs(self, *, reuse=False):
                raise ZenTaoError('unavailable')
        with self.assertRaises(ZenTaoError):
            assigned_work(Unavailable())


class MergeIntoProfilesTests(unittest.TestCase):
    """ZenTao product → main project, project / execution → sub project, matched by remote ID."""
    GROUPS = [
        {'id': '59', 'name': 'Product A', 'url': 'http://z/product-browse-59.html', 'projects': [
            {'id': '831', 'execution_id': '', 'name': 'Project A', 'item_keys': ['task:18', 'bug:18'],
             'url': 'http://z/project-view-831.html', 'begin': '', 'end': ''},
            {'id': '', 'execution_id': '900', 'name': 'Sprint 900', 'item_keys': ['bug:21'],
             'url': 'http://z/execution-task-900.html', 'begin': '2026-12-01', 'end': '2026-12-31'}]},
        {'id': '', 'name': '待归类', 'projects': [{'id': '', 'execution_id': '', 'name': '未关联项目',
                                                    'item_keys': ['task:19']}]},
        {'id': '7', 'name': 'Other', 'projects': [{'id': '', 'execution_id': '', 'name': '待确认项目',
                                                    'item_keys': ['task:20']}]},
    ]

    def setUp(self):
        self.counter = iter(range(100, 200))
        self.serial = lambda: f'p{next(self.counter)}'

    def test_creates_product_and_nodes_once_and_never_twice(self):
        profiles = {}
        created_products, created_nodes, skipped = merge_work_into_profiles(profiles, self.GROUPS, self.serial)
        self.assertEqual(len(created_products), 2)
        # Project 831 and execution 900 become nodes;「待确认项目」(a product / project conflict) and
        #「待归类」are never guessed into a node.
        self.assertEqual(len(created_nodes), 2)
        self.assertEqual(sorted(skipped), ['task:19', 'task:20'])
        product = next(p for p in profiles.values() if p['product_id'] == '59')
        self.assertEqual(product['project'], 'Product A')
        self.assertTrue(product['auto'])
        self.assertEqual(product['origin'], 'zentao')
        self.assertEqual(product['zentao_url'], 'http://z/product-browse-59.html')
        node = next(p for p in profiles.values() if p.get('zentao_id') == '831')
        self.assertEqual((node['parent_id'], node['project'], node['zentao_kind']), (product['id'], 'Project A', 'project'))
        sprint = next(p for p in profiles.values() if p.get('zentao_id') == '900')
        self.assertEqual((sprint['zentao_kind'], sprint['start'], sprint['end']), ('execution', '2026-12-01', '2026-12-31'))
        # A second sync with the same remote data adds nothing and keeps every local field.
        product.update(project='本地改名', local_path='/repo/x', stack='Vue', repositories=[{'id': 'fe-1'}])
        before = {k: dict(v) for k, v in profiles.items()}
        again = merge_work_into_profiles(profiles, self.GROUPS, self.serial)
        self.assertEqual(again, ([], [], ['task:19', 'task:20']))
        self.assertEqual(len(profiles), 4)
        after = next(p for p in profiles.values() if p['product_id'] == '59')
        self.assertEqual((after['project'], after['local_path'], after['stack']), ('本地改名', '/repo/x', 'Vue'))
        self.assertEqual(after['repositories'], [{'id': 'fe-1'}])
        self.assertEqual(after['zentao_name'], 'Product A')
        for ident, profile in before.items():
            self.assertEqual(profiles[ident]['revision'], profile['revision'])

    def test_matches_user_created_profiles_by_remote_id_without_rewriting_them(self):
        user_product = {'id': 'mine', 'project': '我的产品', 'product_id': '59', 'parent_id': '', 'revision': 'r1',
                        'local_path': '/code', 'repositories': [], 'stories': []}
        user_node = {'id': 'mynode', 'project': '我的节点', 'parent_id': 'mine', 'zentao_id': '831', 'revision': 'r2'}
        profiles = {'mine': user_product, 'mynode': user_node}
        created_products, created_nodes, skipped = merge_work_into_profiles(profiles, self.GROUPS, self.serial)
        # Only product #7 (not bound by the user) is created; #59 and node 831 are matched by remote ID.
        self.assertEqual(len(created_products), 1)
        self.assertEqual(len(created_nodes), 1)
        self.assertEqual(profiles['mine']['project'], '我的产品')
        self.assertNotIn('auto', profiles['mine'])
        self.assertEqual(profiles['mine']['zentao_name'], 'Product A')
        self.assertEqual(profiles['mynode']['project'], '我的节点')
        # The new execution still lands under the user's own product.
        sprint = next(p for p in profiles.values() if p.get('zentao_id') == '900')
        self.assertEqual(sprint['parent_id'], 'mine')

    def test_create_false_only_reports(self):
        profiles = {}
        self.assertEqual(merge_work_into_profiles(profiles, self.GROUPS, self.serial, create=False),
                         ([], [], ['task:18', 'bug:18', 'bug:21', 'task:19', 'task:20']))
        # Order is not part of the contract; what matters is that every unplaceable key is reported.
        self.assertEqual(profiles, {})

    def test_shared_project_does_not_move_or_duplicate_manual_and_automatic_nodes(self):
        for auto in (False, True):
            with self.subTest(auto=auto):
                profiles = {'p': dict(id='p', product_id=59),
                            'n': dict(id='n', parent_id='p', zentao_id=831, project='Local name',
                                      auto=auto, zentao_name='Former name', local_path='/local')}
                groups = [dict(id=pid, projects=[dict(id=831, name='Remote name', item_keys=[key])])
                          for pid, key in [(60, 'task:1'), (59, 'task:2')]]
                created, nodes, skipped = merge_work_into_profiles(profiles, groups, self.serial)
                self.assertEqual((len(created), len(nodes), skipped), (1, 1, []))
                self.assertEqual(merge_work_into_profiles(profiles, groups[::-1], self.serial), ([], [], []))
                _, bindings = profile_bindings(profiles)
                self.assertEqual(bindings['59', '831']['id'], 'n')
                self.assertEqual(bindings['60', '831']['parent_id'], created[0])
                self.assertEqual(profiles['n']['project'], 'Local name')
                self.assertEqual(profiles['n']['local_path'], '/local')
                self.assertEqual(profiles['n']['zentao_name'], 'Remote name')

    def test_archived_or_ambiguous_bindings_are_reserved(self):
        for extra in (dict(id='archived', product_id=59, status='archived'),
                      dict(id='n', parent_id='p', execution_id=831, archived=True),
                      dict(id='duplicate', parent_id='p', zentao_id=831)):
            with self.subTest(extra=extra):
                profiles = {'p': dict(id='p', product_id=59),
                            'n': dict(id='n', parent_id='p', execution_id=831)}
                profiles[extra['id']] = extra
                _, bindings = profile_bindings(profiles)
                self.assertIsNone(bindings['59', '831'])
                groups = [dict(id=59, projects=[dict(id=831, name='Remote', item_keys=['task:2'])])]
                self.assertEqual(merge_work_into_profiles(profiles, groups, self.serial), ([], [], ['task:2']))

    def test_legacy_unscoped_node_cannot_claim_a_product_binding(self):
        profiles = {'p': dict(id='p', zentao_id=831), 'n': dict(parent_id='p', zentao_id=900)}
        products, nodes = profile_bindings(profiles)
        self.assertEqual(products, {})
        self.assertEqual(nodes, {('', '831'): profiles['p'], ('', '900'): profiles['n']})
        merge_work_into_profiles(profiles, self.GROUPS[:1], self.serial)
        _, nodes = profile_bindings(profiles)
        self.assertIs(nodes['', '831'], profiles['p'])
        self.assertIsNot(nodes['59', '831'], profiles['p'])
        self.assertIsNot(nodes['59', '900'], profiles['n'])
        profiles['p']['archived'] = True
        _, nodes = profile_bindings(profiles)
        self.assertIsNone(nodes['', '831'])
        self.assertIsNone(nodes['', '900'])
