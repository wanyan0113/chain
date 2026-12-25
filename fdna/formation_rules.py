"""Instantiate previously approved, narrowly scoped semantics on checked facts.

No approval creation API. Policies are supplied by the caller; provenance records
are local declarations, not cryptographic authentication of an approver.
"""
from copy import deepcopy

from .formation_source import POLICY, require
from .structure import digest

VERSION = 'formation-task-output-rule-review-2.0'


def instantiate(projection, rule):
    from .formation_task_outputs import draft, METRICS
    version = rule.get('format_version')
    require(version in ('formation-output-rules-1.0', 'formation-output-rules-1.1'), 'unsupported approved rules')
    require(set(rule) == {'format_version','id','version','approval','scope','roles','supply','relay_policy',
                          'node_semantics','capacity_effect'}, 'rule fields differ')
    approval = rule['approval']
    require(set(approval) == {'status','reviewed_by','date','basis','source_refs'} and
            approval['status'] == 'approved_assumption' and all(approval[k] for k in approval if k != 'status'),
            'rules require prior explicit approval')
    require(rule['node_semantics'] == 'task_conditioned_outputs' and rule['relay_policy'] == POLICY and
            rule['capacity_effect'] == 'unchanged_within_all_capacity_constraints', 'unapproved output semantics')
    require(rule['supply'] == [['insight','coordination'],['coordination','manifestation']], 'unapproved supply semantics')
    review = draft(projection)
    require(projection['capacity_binding']['independent_recheck'] == 'passed', 'current capacity facts unverified')
    scope = rule['scope']
    require(set(scope) == {'scenario','tasks','input_scope'} and projection['scenario'] == scope['scenario'], 'rule scenario differs')
    require(isinstance(scope['input_scope'],str) and scope['input_scope'].strip()
        and projection.get('input_scope')==scope['input_scope'],'source input scope does not match prior approval')
    require(set(n['task_id'] for n in review['nodes']) == set(scope['tasks']), 'rule task coverage differs')
    require(set(rule['roles']) == set(METRICS), 'rule role coverage differs')
    scoped = version == 'formation-output-rules-1.1'
    uri_field = 'capability_by_task' if scoped else 'capability_uri'
    for role, spec in rule['roles'].items():
        require(set(spec) == {'activity',uri_field,'metric_definition'} and spec['metric_definition'] == METRICS[role],
                'unapproved metric semantics')
        if scoped:
            bindings = spec[uri_field]
            require(isinstance(bindings,dict) and set(bindings)==set(scope['tasks']) and
                    all(isinstance(uri,str) and uri.strip() for uri in bindings.values()),
                    'each role needs an exact capability binding per task')
    by_id = {n['id']: n for n in review['nodes']}
    for task in scope['tasks']:
        own = [n for n in review['nodes'] if n['task_id'] == task]
        require(len(own) == 3 and {n['role'] for n in own} == set(METRICS), 'requires one R/D/A per task')
        require(len({n['chain_id'] for n in own}) == 1, 'multiple selected chains for one task')
    for n in review['nodes']:
        spec = rule['roles'][n['role']]
        uri = spec[uri_field][n['task_id']] if scoped else spec[uri_field]
        require((n['activity_id'], n['capability_uri']) == (spec['activity'], uri), 'new capability/activity needs approval')
        n.update(review_status='approved_assumption', review_note=approval['basis'])
        n['metric'].update(status='approved_assumption', note=approval['basis'])
    pairs = set()
    for e in review['edges']:
        a,b = by_id[e['feeder']],by_id[e['receiver']]
        require(a['task_id'] == b['task_id'] and a['chain_id'] == b['chain_id'] == e['chain_id'], 'cross-task supply not approved')
        pair = [a['role'], b['role']]
        require(pair in rule['supply'], 'new dependency semantics need approval')
        require((e['task_id'], *pair) not in pairs, 'duplicate task supply')
        pairs.add((e['task_id'], *pair))
        e.update(review_status='approved_assumption', review_note=approval['basis'])
    require(len(pairs) == 2 * len(scope['tasks']), 'missing approved task supply facts')
    review['review_gate'] = dict(status='approved_assumption', reviewed_by=approval['reviewed_by'], note=approval['basis'])
    return dict(format_version=VERSION, rule=deepcopy(rule), rule_content_sha256=digest(rule),
        fact_verification=dict(status='passed', projection_content_sha256=digest(projection),
            source_capacity_binding_sha256=digest(projection['capacity_binding']),
            scope='current source-checked R/D/A identities, task-local paths and scoped rule matching'), instance_review=review)


def checked_instance(projection, envelope):
    require(envelope == instantiate(projection, envelope['rule']), 'rule instance or current facts changed')
    return envelope['instance_review']
