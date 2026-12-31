"""ZenTao boundary for team requirements. No HTTP requests or login are used."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from ai_work_tasks.application import requirement_zentao as service
from ai_work_tasks.integrations.zentao_tasks import ZenTao, ZenTaoError


class Fixture(ZenTao):
    def __init__(self):
        self.account = 'engineer'
        self.base = 'https://zentao.example.test'
        self.view = Mock()
        self.request = Mock(side_effect=AssertionError('Unexpected HTTP request'))


class RequirementZenTaoTests(unittest.TestCase):
    def test_custom_story_field_alias_reuses_the_document_schema(self):
        class ExtendedSite(Fixture):
            STORY_DOCUMENT_FIELDS = {**Fixture.STORY_DOCUMENT_FIELDS, 'goal': ('businessGoal',)}

        client = ExtendedSite()
        client.view.return_value = dict(story=dict(id=42, product=59, title='新需求', businessGoal='<p>目标</p>',
                                                   verify='验收', customUnmapped='忽略'))
        self.assertEqual(client.story('42')['doc'], {'goal': '目标', 'acceptance': '验收'})

    def setUp(self):
        self.profiles = {
            'p': dict(product_id='59'),
            's': dict(parent_id='p', zentao_id='831'),
            'x': dict(product_id='62', archived=True),
        }
        self.req = dict(id='r', product_id='p', project_id='s', priority=2, story_id='55', stage='handoff')
        self.task = dict(id='t', title='列表', req_id='r', owner='engineer', kind='frontend', estimate=4,
                         start='2026-12-20', end='2026-12-29', note='字段 <x>', acceptance='可筛选')
        self.client = Fixture()

    def test_bound_and_assigned_only_paginated_explicit_ids_and_doc(self):
        self.client.assigned = Mock(return_value=[
            dict(id='7', name='关联', assignee_account='engineer', story_id='55', execution_id='831', status='doing'),
            dict(id='8', name='我的指派', assignee_account='engineer', story_id='12', product_id='53'),
            dict(id='9', name='他人', assignee_account='other', story_id='21', product_id='54')])
        self.client.view.side_effect = [
            dict(project=dict(id=831), stories={
                '55': dict(id=55, project=831, product='59', title='<p>列表</p>', assignedTo='pm', pri='1', status='active',
                           verify='验收', spec='<div>功能</div>', goal='目标', doc={'rules': '规则', 'password': 'ignore'})},
                pager=dict(pageID=1, recTotal=2, recPerPage=1)),
            dict(project=dict(id=831), stories=[dict(id=56, product=59, project=831, title='列表')],
                 pager=dict(pageID=2, pageTotal=2, recTotal=2, recPerPage=1)),
            dict(story=dict(id=12, product=53, title='项目'))]
        data = dict(requirements=[self.req], tasks=[dict(self.task, remote_id='7')])
        original = deepcopy(data)
        result = service.pull(self.client, self.profiles, data)
        self.assertEqual(data, original)
        self.assertEqual(result['warnings'], [])
        stories = {s['id']: s for s in result['stories']}
        self.assertEqual(set(stories), {'55', '56', '12'})
        self.assertEqual(stories['55'], dict(id='55', title='列表', project_id='831', product_id='59',
                                             owner='pm', status='active', priority=1,
                                             url=self.client.base + '/story-view-55.html',
                                             doc=dict(features='功能', acceptance='验收', goal='目标', rules='规则')))
        self.assertEqual(stories['56']['project_id'], '831')
        self.assertEqual([t['id'] for t in result['tasks']], ['7', '8'])
        self.assertEqual(result['tasks'][0]['status'], 'doing')
        self.assertEqual(self.client.view.call_count, 3)
        first, second, detail = [call.args[0] for call in self.client.view.call_args_list]
        self.assertEqual(first, '/project-story-831.json')
        self.assertTrue(second.startswith('/project-story-831-'))
        self.assertEqual(detail, '/story-view-12.json')
        self.client.assigned.assert_called_once_with(reuse=True)

    def test_page_failure_preserves_valid_pages_and_sanitizes_errors(self):
        self.client.assigned = Mock(side_effect=ZenTaoError('SECRET'))
        self.client.view.side_effect = [
            dict(project=dict(id=831), stories=[dict(id=42, project=831, product=59, title='保留')],
                 pager=dict(pageID=1, recTotal=2, recPerPage=1)),
            dict(project=dict(id=831), stories=[dict(id=45, project=831, product=59, title='误页')],
                 pager=dict(pageID=1, recTotal=2, recPerPage=1))]
        result = service.pull(self.client, self.profiles, {})
        self.assertEqual(len(result['warnings']), 2)
        self.assertNotIn('SECRET', str(result))
        self.assertEqual([s['id'] for s in result['stories']], ['42'])
        self.assertEqual(self.client.view.call_count, 2)

    def test_no_global_reads_bounded_linked_status_without_local_transitions(self):
        self.client.assigned = Mock(return_value=[])
        self.client.details = Mock(return_value=dict(id='4', name='已交付', status='done', assignee_account='other'))
        data = dict(requirements=[self.req], tasks=[dict(self.task, remote_id=k) for k in ('4', '4', '12')])
        with patch.object(service, 'MAX_TASK_READS', 1):
            result = service.pull(self.client, {}, data)
        self.client.details.assert_called_once_with('4')
        self.client.view.assert_not_called()
        self.assertEqual(result['tasks'][0]['status'], 'done')
        self.assertEqual(self.req['stage'], 'handoff')
        self.assertEqual(len(result['warnings']), 1)

    def test_assigned_story_missing_product_recovers_only_explicit_ids_once_and_is_bounded(self):
        self.client.assigned = Mock(return_value=[
            dict(id=1, story_id=55, project_id=831, assignee_account='engineer'),
            dict(id=2, story_id=55, project_id=831, assignee_account='engineer'),
            dict(id=3, story_id=56, project_id=831, assignee_account='other'),
            dict(id=4, story_id=57, project_id=831, assignee_account='engineer')])
        self.client.view.return_value = dict(story=dict(id=55, product=59, title='列表'))
        with patch.object(service, 'MAX_STORY_READS', 1):
            result = service.pull(self.client, {}, {})
        self.client.view.assert_called_once_with('/story-view-55.json')
        self.assertEqual([s['id'] for s in result['stories']], ['55'])
        self.assertEqual(result['stories'][0]['project_id'], '831')
        self.assertEqual([t['product_id'] for t in result['tasks']], ['59', '59', ''])
        self.assertEqual(len(result['warnings']), 1)

    def test_task_story_numbers_and_execution_recovered_from_detail(self):
        self.client.view.return_value = dict(task=dict(id=10, project=777, assignedTo='engineer'),
                                             story=dict(id=55, title='清单'), execution=dict(id=831))
        row = self.client.details('10')
        self.assertEqual((row['story_id'], row['execution_id']), ('55', '831'))
        self.assertEqual(self.client.task_fields(dict(id=9, story=12), {}, {})['story_id'], '12')

    def test_legacy_story_aliases_keep_explicit_document_fields_only(self):
        self.client.view.return_value = dict(productID=59, story=dict(
            storyID=55, projectID=831, storyTitle='筛选', storySpec='<p>列表</p>',
            storyVerify='可以筛选', attachments=['ignore'], doc={'goal': '减少手工操作', 'other': 'ignore'}))
        story = self.client.story('55')
        self.assertEqual((story['product_id'], story['project_id'], story['title']), ('59', '831', '筛选'))
        self.assertEqual(story['doc'], dict(features='列表', acceptance='可以筛选', goal='减少手工操作'))

    def test_no_cross_product_or_ambiguous_project_guess(self):
        self.client.assigned = Mock(return_value=[
            dict(id=n, name='相同标题', product_id=product, story_id=55, execution_id=execution, assignee_account='engineer')
            for n, product, execution in ((1, 59, 831), (2, 59, 832), (3, 11, 833))])
        self.client.view.return_value = dict(project=dict(id=831),
                                             stories=[dict(id=55, project=831, product=59, title='列表', spec='正文')])
        result = service.pull(self.client, self.profiles, {})
        self.assertEqual(result['stories'][0]['project_id'], '')
        self.assertEqual(result['tasks'][-1]['story_id'], '')
        self.assertTrue(result['warnings'])

    def test_preview_and_ownership_then_one_post(self):
        plan = service.task_plan(self.req, self.task, self.profiles)
        self.assertEqual(plan, dict(product='59', project='831', row=dict(
            name='列表', type='devel', pri=2, story='55', module='0', assignedTo='engineer', estimate=4,
            estStarted='2026-12-20', deadline='2026-12-29', desc='字段 <x>\n\n验收条件\n可筛选')))
        self.client.view.side_effect = [dict(project=dict(id=831), products=[dict(id=59)]),
                                        dict(story=dict(id=55, product=59))]
        self.client.request.side_effect = ["<form id='dataform'><input name='name' /></form>",
                                           '{"result":"success","locate":"/task-view-42.html"}']
        service.verify_plan(self.client, plan)
        self.client.request.assert_not_called()
        self.assertEqual(service.create_task(self.client, plan, verified=True), '42')
        self.assertEqual(self.client.view.call_count, 2)
        self.assertEqual(self.client.request.call_count, 2)
        sent = self.client.request.call_args.args[1]
        self.assertEqual(sent['assignedTo[]'], 'engineer')
        self.assertEqual(sent['project'], '831')
        self.assertEqual(sent['story'], '55')
        self.assertEqual(sent['desc'], '字段 &lt;x&gt;<br><br>验收条件<br>可筛选')
        self.assertIn('<x>', plan['row']['desc'])

    def test_local_or_remote_mismatch_rejected_before_post(self):
        for req, task in ((dict(self.req, remote_product_id='15'), self.task),
                          (dict(self.req, story_id=''), self.task),
                          (dict(self.req, project_id='other'), self.task),
                          (self.req, dict(self.task, req_id='wrong')),
                          (self.req, dict(self.task, remote_id='15')),
                          (self.req, dict(self.task, owner='姓名')),
                          (self.req, dict(self.task, end='2026-12-01'))):
            with self.assertRaises(ValueError):
                service.task_plan(req, task, self.profiles)
        remote = dict(self.req, product_id='', project_id='', remote_product_id='59', remote_project_id='831')
        plan = service.task_plan(remote, self.task, self.profiles)
        with self.assertRaises(ValueError):
            service.task_plan(remote, self.task, {**self.profiles, 's2': self.profiles['s']})
        for membership, product in (('15', '59'), ('59', '10')):
            self.client.view.side_effect = [dict(project=dict(id=831), products=[dict(id=membership)]),
                                            dict(story=dict(id=55, product=product))]
            with self.assertRaises(ValueError):
                service.create_task(self.client, plan)
        self.client.request.assert_not_called()

    def test_unknown_write_reconciles_explicit_id_and_all_relations(self):
        plan = service.task_plan(self.req, self.task, self.profiles)
        self.client.project_relation = Mock(return_value=dict(id='831', products=[dict(id='59')]))
        self.client.story = Mock(return_value=dict(id='55', product_id='59'))
        details = dict(id='42', project_id='831', product_id='59', story_id='55',
                       name='列表', status='doing', assignee_account='engineer')
        self.client.details = Mock(return_value=details)
        self.assertEqual(service.verify_created(self.client, plan, '42'), 'doing')
        for key in ('project_id', 'product_id', 'story_id', 'id', 'name', 'assignee_account'):
            self.client.details.return_value = dict(details, **{key: '123'})
            with self.assertRaises(ValueError):
                service.verify_created(self.client, plan, '42')
        self.client.request.assert_not_called()
