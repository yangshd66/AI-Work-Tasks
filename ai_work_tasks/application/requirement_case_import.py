"""Add one verified ZenTao case version to the current AI Work regression round."""
from ai_work_tasks.application import requirement_quality, requirements
from ai_work_tasks.domain import requirement_handoff, requirements as rules
from ai_work_tasks.runtime import now


def _check(item, service, case_id, version):
    req = item['requirement']
    rules.require_stage(req, service.role, 'qa')
    requirement_handoff.check_actor(req, item['tasks'], service.role, service.actor)
    if req.get('archived') or any(t.get('publish_id') for t in item['tasks']):
        raise ValueError('需求已归档或有待核验的任务，请先刷新。')
    if any(c.get('remote_case_id') == case_id and c.get('remote_case_version') == version
           for c in item['cases']):
        raise FileExistsError('该版本已加入回归用例，请在测试验收中查看。')
    return tuple(req.get(k) for k in ('team_id', 'team_revision', 'story_id', 'product_id', 'project_id',
                                      'remote_product_id', 'remote_project_id', 'test_round'))


def _lines(steps, key):
    return '\n'.join(f'{i}. {step[key]}' for i, step in enumerate(steps, 1) if step.get(key))


def action(service, body):
    if service.role != 'qa' or not body.get('id'):
        raise ValueError('仅测试人员可从当前需求加入回归用例。')
    if not body.get('expected_updated_at'):
        raise FileExistsError('缺少需求版本，请刷新后重试。')
    case_id, version = str(body.get('case_id')), str(body.get('version'))
    data, _, config = service.read()
    before = _check(service.checked(data, config, body), service, case_id, version)
    # The server re-reads the execution, checks the project, story, version and task, and
    # ignores any caller-provided title, steps or result. No remote reads under the write lock.
    detail = requirement_quality.action(service, 'requirements-quality-case', body)
    fields = dict(id=body['id'], expected_updated_at=body['expected_updated_at'],
                  title=detail['title'] or f'禅道用例 #{case_id}', status='pending', actual='',
                  precondition=detail['precondition'], steps=_lines(detail['steps'], 'desc'),
                  expected=_lines(detail['steps'], 'expect'))

    def apply(data, state, item):
        if _check(item, service, case_id, version) != before:
            raise FileExistsError('需求关联或测试轮次已变化，请刷新后重试。')
        # A ZenTao test task ID and an AI Work test split ID are different namespaces.
        tests = [t['id'] for t in item['tasks'] if t['kind'] == 'test' and t.get('owner') == service.actor]
        fields['task_id'] = tests[0] if len(tests) == 1 else ''
        item.update(requirements.mutate(data, 'requirements-case', fields, {'role': service.role},
                                        service.actor, now().isoformat(timespec='microseconds')))
        req = item['requirement']
        case = item['cases'][0]
        case.update(remote_test_task_id=str(body['test_task_id']), remote_run_id=detail['run_id'],
                    remote_case_id=detail['id'], remote_case_version=detail['version'])
        req['logs'][0]['note'] = f'加入回归用例 #{case_id} v{version} · {case["title"]}'

    service.change(body, apply)
    return service.listing('requirements-get', body)
