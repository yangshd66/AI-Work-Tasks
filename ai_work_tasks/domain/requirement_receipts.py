"""Optional handoff receipts, derived from the team's newest-first workflow history."""
from ai_work_tasks.domain import requirements as rules


def describe(req, tasks):
    """Only named recipients in the current shared handoff can acknowledge it."""
    stage = req.get('stage')
    if not req.get('team_id') or not req.get('team_revision') or req.get('archived') or stage == 'done':
        return None
    sent = rules.latest_transfer(req)
    role = rules.OWNER.get(stage)
    if not sent or sent.get('to') != stage or not role or sent.get('role') == role:
        return None
    owners = ([req.get('owner')] if role == 'product' else
              [t.get('owner') for t in tasks if t.get('kind') in rules.STAGE_TASKS[stage]])
    people = {name: None for name in owners if name and name.strip()}
    for event in rules.responses(req, sent):
        actor = event.get('actor')
        if actor in people and people[actor] is None:
            people[actor] = event['time'] if event['note'] == rules.ACCEPT_HANDOFF else ''
    count = sum(bool(at) for at in people.values())
    if count:
        status = 'partial' if count < len(people) else 'accepted'
    else:
        status = 'pending' if people else 'unassigned'
    return dict(status=status, sent_at=sent['time'], sender=sent.get('actor', ''), origin=sent['from'], role=role,
                people=[dict(actor=name, accepted_at=at or '') for name, at in people.items()])


def personal(req, tasks, role, actor):
    result = describe(req, tasks)
    if not result:
        return None
    people = result.pop('people')
    mine = next((p for p in people if p['actor'] == actor and role == result['role']), None)
    at = mine['accepted_at'] if mine else ''
    return dict(result, total=len(people), accepted=sum(bool(p['accepted_at']) for p in people),
                mine=('accepted' if at else 'pending') if mine else '', accepted_at=at)


def latest_response(req):
    return next(rules.responses(req, rules.latest_transfer(req)), None)


def record(item, role, actor, accepted, stamp):
    req = item['requirement']
    receipt = personal(req, item['tasks'], role, actor)
    if not receipt or not receipt['mine']:
        raise rules.Rejected('仅本轮交接中明确指定的接收人可以确认或撤销接手。')
    if (receipt['mine'] == 'accepted') == accepted:
        return False
    stage = req['stage']
    event = {'role': role, 'actor': actor, 'time': stamp, 'from': stage, 'to': stage,
             'note': rules.ACCEPT_HANDOFF if accepted else rules.REVOKE_HANDOFF, 'deliverable': ''}
    req['logs'] = rules.prepend_event(req, event)
    return True
