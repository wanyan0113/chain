"""Independent activity/message-to-work conversion for capacity verification."""
from decimal import Decimal

from .capacity_ledger import check, identity


def reconstruct_works(task_id, steps, execution, scene):
    """Called only after native verifier rebuilds timing and validates the route."""
    artifacts = {a['id']: a for a in scene['artifacts']}
    roles = scene['policies']['multi_role_capacity']['role_codes']
    def ms(value):
        n = Decimal(str(value)) * 1000
        check(n.is_finite() and n >= 0 and n == int(n), 'invalid native execution time')
        return int(n)
    scope = identity(task_id, steps, execution['chosen_routes'], execution['schedule'])
    result = []
    for step_index in range(len(steps)):
        step, time = steps[step_index], execution['schedule'][step_index]
        action = 'activity:' + step['step_instance_id']
        start, end = ms(time['start_s']), ms(time['end_s'])
        participants = []
        for alias in step['members']:
            participants.append(dict(participant_id=identity(action, alias),
                uid=artifacts[alias]['attributes']['physical_id'], artifact_id=alias,
                role=roles[alias], function='execute', start_ms=start, end_ms=end,
                source=task_id + '/' + action + '/' + alias))
        result.append(dict(scope_id=scope, task_id=task_id, action_id=action,
            work_id=identity(task_id, action), work_type='activity', start_ms=start, end_ms=end,
            source=task_id + '/' + action, participants=participants))
    for message_index in range(len(execution['messages'])):
        message = execution['messages'][message_index]
        action = 'message:' + str(message_index)
        start, end = ms(message['start_s']), ms(message['end_s'])
        aliases = [message['from_member']] + message['route']['via'] + [message['to_member']]
        participants = []
        for position, alias in enumerate(aliases):
            function = 'send' if position == 0 else 'receive' if position == len(aliases) - 1 else 'relay'
            participants.append(dict(participant_id=identity(action, position, alias, function),
                uid=artifacts[alias]['attributes']['physical_id'], artifact_id=alias,
                role=roles[alias], function=function, start_ms=start, end_ms=end,
                source=task_id + '/' + action + '/' + str(position)))
        kind = 'relayed_message'
        if not message['route']['via']:
            kind = ('internal_handoff' if len({p['uid'] for p in participants}) == 1 else 'direct_message')
        result.append(dict(scope_id=scope, task_id=task_id, action_id=action,
            work_id=identity(task_id, action), work_type=kind, start_ms=start, end_ms=end,
            source=task_id + '/' + action, participants=participants))
    return result
