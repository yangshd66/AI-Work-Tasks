"""Role guidance in temporary workspaces. No external model, user data or network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ai_work_tasks.application import requirement_team
from ai_work_tasks.integrations import workspace_skills
from ai_work_tasks.runtime import atomic, json_text
from ai_work_tasks.workbench.workspace import Workspace


class RequirementAssistTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.site = 'https://zentao.example.test'
        self.ws = Workspace(self.root, Mock(), requirement_adapter=Mock())
        self.ws._assist_model = Mock(return_value='model-test')
        self.runner = Mock(return_value='待核实的提交说明')
        self.ws._summary_runner = Mock(return_value=self.runner)
        atomic(self.root / 'local.json', json_text(dict(
            zentao_account='worker', zentao_url=self.site, zentao_keyring=True,
            gitlab_account='worker', gitlab_url='https://gitlab.example.test', gitlab_keyring=True)))
        self.req = dict(id='r', code='R-1', title='告警过滤', owner='pm', product_id='p', stage='draft',
                        updated_at='t1', doc=dict(features='按级别筛选', acceptance='仅展示选中级别'))
        self.task = dict(id='dev', req_id='r', status='doing', kind='frontend', owner='worker', title='Vue 列表')
        self.data = dict(requirements=[self.req], tasks=[self.task], cases=[], bugs=[])
        self.save()

    def save(self, role='product', stage='draft', **defaults):
        self.role = role
        self.req['stage'] = stage
        atomic(self.ws.path, json_text(dict(self.ws.read(), role=role,
                                            profiles={'p': dict(product_id='59')}, defaults=defaults)))
        atomic(self.ws.requirements_path, json_text(self.data))

    def call(self, action='plan', **fields):
        body = dict(role=self.role, id='r', expected_updated_at='t1')
        if action == 'run':
            body.update(step='clarify', selected=[], input='核对验收项')
        return self.ws.action('requirements-assist-' + action, dict(body, **fields))

    def test_manual_templates_are_scoped_by_role_stage_and_actual_progress(self):
        self.ws._assist_model.return_value = ''
        for role, stage, required in [
            ('product', 'draft', 'clarify'), ('product', 'review', 'review'), ('product', 'handoff', 'split'),
            ('ui', 'ui', 'design'), ('dev', 'dev', 'submit'), ('qa', 'qa', 'coverage'),
            ('product', 'acceptance', 'accept'), ('product', 'release', 'release'),
        ]:
            with self.subTest(stage=stage):
                self.save(role, stage)
                before = self.ws.requirements_path.read_bytes()
                plan = self.call()
                self.assertEqual(plan['model'], '')
                self.assertIn(required, [s['id'] for s in plan['steps']])
                self.assertTrue(2 <= len(plan['steps']) <= 4)
                self.assertTrue(all('仅展示选中级别' in s['draft'] for s in plan['steps']))
                self.assertTrue(all(set(s) == {'id', 'name', 'description'} for s in plan['skills']))
                self.assertEqual(before, self.ws.requirements_path.read_bytes())
        with self.assertRaisesRegex(ValueError, '模型'):
            self.call('run', step='release')
        self.ws._summary_runner.assert_not_called()

    def test_handoff_rejection_and_failure_trigger_specific_steps(self):
        self.req.update(rejected=True, test_round=2, logs=[
            dict(time='now', role='qa', **{'from': 'qa', 'to': 'dev'}, brief='复测手机端', note='列表白屏'),
            dict(time='old', role='dev', **{'from': 'dev', 'to': 'qa'}, brief='初次交付', note='验证筛选')])
        self.data['bugs'] = [dict(req_id='r', task_id='dev', title='渲染异常', status='active')]
        self.data['tasks'].append(dict(self.task, id='be', title='同事的接口', owner='colleague'))
        self.save('dev', 'dev')
        plan = self.call()
        fix = next(s for s in plan['steps'] if s['id'] == 'fix')
        for expected in ('复测手机端', '列表白屏', '渲染异常', 'Vue 列表'):
            self.assertIn(expected, fix['draft'])
        self.assertEqual(fix['selected'], ['vue'])
        self.assertNotIn('同事的接口', str(plan))
        self.assertNotIn('初次交付', str(plan))
        self.data['cases'] = [dict(req_id='r', status='fail', actual='500', title='跨页查询')]
        self.save('qa', 'qa')
        reject = next(s for s in self.call()['steps'] if s['id'] == 'return')
        for expected in ('第 2 轮', '跨页查询', '500'):
            self.assertIn(expected, reject['draft'])

    def test_model_gets_only_edited_input_and_ordered_selected_role_skills(self):
        self.save('dev', 'dev', skills={'dev': ['python', 'vue']})
        self.assertEqual(self.call()['steps'][0]['selected'], ['python', 'vue'])
        self.ws._summary_runner.assert_not_called()
        before = self.ws.requirements_path.read_bytes()
        result = self.call('run', input='保留上步人工确认的记录', step='align', selected=['java', 'vue'],
                           model='forged', content='恶意伪造的技能')
        self.assertEqual(result, {'text': '待核实的提交说明'})
        self.ws._summary_runner.assert_called_once_with({'use_cli_default': True})
        _, prompt = self.runner.call_args.args
        payload = json.loads(prompt.split('\n', 1)[1])
        self.assertEqual(payload['input'], '保留上步人工确认的记录')
        self.assertEqual([s['name'] for s in payload['skills']], ['Java 接口设计', 'Vue 页面开发'])
        for hidden in ('告警过滤', '按级别筛选', '恶意伪造的技能', 'Python 开发规范', 'Vue 列表'):
            self.assertNotIn(hidden, prompt)
        self.assertEqual(self.ws.requirements_path.read_bytes(), before)
        self.ws.requirement_adapter.connect.assert_not_called()

    def test_personal_opt_out_and_unreachable_skills_do_not_block_manual_work(self):
        self.save(skills={'product': []})
        self.assertEqual(self.call()['steps'][0]['selected'], [])
        with patch('ai_work_tasks.integrations.workspace_skills.skills_state', side_effect=OSError('private')):
            plan = self.call()
            self.assertEqual(plan['skills'], [])
            self.assertTrue(plan['steps'])
            self.assertNotIn('private', str(plan))
            self.assertTrue(plan['warning'])
            self.call('run', selected=[])
            with self.assertRaisesRegex(ValueError, '仓库'):
                self.call('run', selected=['requirements'])
        self.runner.assert_called_once()

    def test_local_specialist_is_only_suggested_for_the_relevant_step_and_deletion_stops_reuse(self):
        workspace_skills.action(self.root, 'skill-save', dict(
            role='product', name='接口需求 · 澄清需求', description='梳理接口', content='列出请求参数'))
        plan = self.call()
        clarify, review, _ = plan['steps']
        self.assertEqual(review['selected'], ['requirements'])
        self.assertEqual(len(clarify['selected']), 2)
        selected = clarify['selected']
        current = next(s for s in workspace_skills.skills_state(self.root, 'product')['skills']
                       if s['id'] == selected[1])
        workspace_skills.action(self.root, 'skill-delete', dict(
            role='product', id=current['id'], version=current['version']))
        with self.assertRaisesRegex(ValueError, '移除'):
            self.call('run', selected=selected)
        self.runner.assert_not_called()

    def test_reject_invalid_steps_unavailable_skills_and_invalid_input(self):
        for fields in (dict(selected=['vue']), dict(selected=['unknown']), dict(selected='requirements'),
                       dict(selected=['requirements'] * 9), dict(step='fix'), dict(input=' '),
                       dict(input='a' * 12001), dict(input=['a']), dict(input='x\0y')):
            with self.assertRaises(ValueError):
                self.call('run', **fields)
        self.runner.assert_not_called()

    def test_wrong_role_archived_out_of_scope_and_stale_records(self):
        for changes in (dict(role='ui'), dict(expected_updated_at=''), dict(expected_updated_at='old')):
            with self.assertRaises(FileExistsError):
                self.call('run', **changes)
        self.save('dev', 'qa')
        with self.assertRaises(ValueError):
            self.call('run')
        self.task['owner'] = 'colleague'
        self.save('dev', 'dev')
        with self.assertRaises(FileNotFoundError):
            self.call()
        self.req['archived'] = True
        self.save()
        with self.assertRaises(ValueError):
            self.call()
        self.runner.assert_not_called()

    def test_role_or_requirement_change_during_inference_discards_result(self):
        def change(*_):
            self.req['updated_at'] = 't2'
            self.save()
            return '旧回复'
        self.runner.side_effect = change
        with self.assertRaises(FileExistsError):
            self.call('run')
        self.req['updated_at'] = 't1'
        self.save()
        self.runner.side_effect = lambda *_: self.save('ui', 'ui') or '角色已变'
        with self.assertRaises(FileExistsError):
            self.call('run')

    def test_team_rechecks_assignee_and_live_revision(self):
        folder = self.root / 'share'
        folder.mkdir()
        self.task.update(kind='test', owner='another')
        self.save('qa', 'qa')
        config = requirement_team.configure(str(folder), self.site)
        team = requirement_team.Team(config, self.site, self.ws.read()['profiles'])
        item = dict(requirement=self.req, tasks=[self.task], cases=[], bugs=[])
        revision, _ = team.push(item)
        self.req.update(team_id=config['team_id'], team_revision=revision)
        state = dict(online=True, team=config)
        self.data['sync_states'] = {self.site + '|worker': state}
        self.save('qa', 'qa')
        with self.assertRaisesRegex(ValueError, '分工'):
            self.call()
        self.task.update(owner='worker')
        self.req['team_revision'], _ = team.push(item, revision)
        self.save('qa', 'qa')
        self.assertTrue(self.call()['steps'])
        state['online'] = False
        self.save('qa', 'qa')
        with self.assertRaisesRegex(FileExistsError, '离线'):
            self.call()
        state['online'] = True
        self.save('qa', 'qa')
        self.runner.side_effect = lambda *_: team.push(item, self.req['team_revision']) and '过期草稿'
        self.req['title'] = '其他成员已更新共享记录'
        with self.assertRaisesRegex(FileExistsError, '同步'):
            self.call('run', step='coverage')

    def workflow(self, previous, **fields):
        body = dict(id='r', role=self.role, expected_updated_at='t1', revision=previous['revision'])
        return self.ws.action('requirements-workflow-save', dict(body, **fields))

    def test_workflow_preference_is_independent_of_team_and_current_requirement(self):
        plan = self.call()
        cfg = plan['workflow']
        original = self.data['requirements'][0].copy()
        clarify, review, split = cfg['steps']
        new = self.workflow(cfg, steps=[dict(split, mode='fixed', skills=['archify', 'requirements']),
                                       dict(review, enabled=False), dict(clarify, mode='fixed')])
        self.assertTrue(new['custom'])
        self.assertEqual(self.ws.requirements_read()['requirements'][0], original)
        result = self.call()
        self.assertEqual([s['id'] for s in result['steps']], ['split', 'clarify'])
        self.assertEqual([s['selected'] for s in result['steps']], [['archify', 'requirements'], []])
        # No out-of-date settings save, even if the previous save was a reset.
        with self.assertRaises(FileExistsError):
            self.workflow(cfg, reset=True)
        reset = self.workflow(new, reset=True)
        self.assertFalse(reset['custom'])
        self.assertNotEqual(reset['revision'], cfg['revision'])
        self.assertEqual(self.call()['steps'], plan['steps'])
        self.ws._summary_runner.assert_not_called()

    def test_workflow_isolated_by_actor_role_stage_and_revision(self):
        cfg = self.call()['workflow']
        self.workflow(cfg, steps=list(reversed(cfg['steps'])))
        data = self.ws.requirements_read()
        self.req.update(stage='handoff')
        atomic(self.ws.requirements_path, json_text(dict(data, requirements=[self.req])))
        self.assertFalse(self.call()['workflow']['custom'])
        self.req.update(stage='draft')
        atomic(self.ws.requirements_path, json_text(dict(data, requirements=[self.req])))
        self.assertTrue(self.call()['workflow']['custom'])
        path = self.root / 'local.json'
        atomic(path, json_text(dict(json.loads(path.read_text()), zentao_account='another')))
        other = self.call()['workflow']
        self.assertFalse(other['custom'])
        with self.assertRaises(FileExistsError):
            self.workflow(cfg, steps=cfg['steps'])
        self.assertNotEqual(other['revision'], cfg['revision'])

    def test_conditional_steps_obey_eligibility_after_reordering(self):
        self.save('qa', 'qa')
        plan = self.call()
        cfg = plan['workflow']
        coverage, regress, reject, report = cfg['steps']
        self.assertTrue(reject['condition'])
        self.assertNotIn('return', [s['id'] for s in plan['steps']])
        self.workflow(cfg, steps=[reject, coverage, report, regress])
        data = self.ws.requirements_read()
        data['cases'] = [dict(req_id='r', status='fail', actual='500', title='分页')]
        atomic(self.ws.requirements_path, json_text(data))
        self.assertEqual([s['id'] for s in self.call()['steps']], ['return', 'coverage', 'regress'])

    def test_workflow_requires_authorized_unique_steps_and_role_skills(self):
        self.save('dev', 'dev')
        cfg = self.call()['workflow']
        a, b, c, d = cfg['steps']
        for change in [[b], [a, a, c, d], [a, b, c, dict(d, id='report')],
                       [dict(s, enabled=s is b) for s in cfg['steps']],
                       [a, b, c, dict(d, mode='fixed', skills=['figma'])],
                       [a, b, c, dict(d, mode='fixed', skills=['vue', 'vue'])],
                       [a, b, c, dict(d, skills=['java'])]]:
            with self.assertRaises(ValueError):
                self.workflow(cfg, steps=change)
        with self.assertRaises(FileExistsError):
            self.workflow(cfg, steps=cfg['steps'], expected_updated_at='old')
        self.assertFalse(self.call()['workflow']['custom'])

    def test_smart_matching_uses_visible_tasks_step_and_issue_signals_and_skips_removed_skill(self):
        self.req.update(rejected=True)
        self.save('dev', 'dev')
        workspace_skills.action(self.root, 'skill-save', dict(
            role='dev', name='故障排查指南', description='根据日志定位故障', content='梳理复现过程'))
        plan = self.call()
        align, fix, check, submit = plan['steps']
        self.assertEqual(align['selected'], ['vue'])
        self.assertIn('排查', fix['reason'])
        self.assertEqual(len(fix['selected']), 2)
        self.assertEqual(submit['selected'], ['vue'])
        cfg = plan['workflow']
        cfg['steps'][1].update(mode='fixed', skills=fix['selected'])
        self.workflow(cfg, steps=cfg['steps'])
        key = fix['selected'][1]
        skill = workspace_skills.selected_skills(self.root, 'dev', [key])[0]
        workspace_skills.action(self.root, 'skill-delete', dict(role='dev', id=key, version=skill['version']))
        current = self.call()['steps'][1]
        self.assertEqual(current['selected'], ['vue'])
        self.assertIn('不可用', current['reason'])
