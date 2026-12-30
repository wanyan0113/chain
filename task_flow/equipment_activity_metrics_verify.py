"""Independent allocation checks; never call the production metric allocator."""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from design.sequences import ACTIVITY_ROLES
from fdna.structure import digest
from .contracts import require


def verify_projection(result, document, *, equipment_ids, members, task_ids, cost_unit, task_contexts=None):
    # Shared format/schema validation is not shared allocation computation.
    from .equipment_activity_metrics import validate_inputs
    validate_inputs(document, equipment_ids, members, task_ids, cost_unit)
    require(isinstance(result, dict) and result.get('result_sha256') == digest({k:v for k,v in result.items() if k != 'result_sha256'}), 'metric projection digest mismatch')
    require(result.get('format_version') == 'equipment-activity-metric-projection-1.0'
            and result.get('rule') == 'direct_activity_task_selector_v1', 'metric projection version mismatch')
    expected_binding = dict(input_sha256=digest(document), equipment_sha256=digest(equipment_ids),
        members_sha256=digest(members), task_ids=task_ids, cost_unit=cost_unit)
    if any('distance_model' in r for r in document['member_metrics']):
        expected_binding['contexts_sha256']=digest(task_contexts if isinstance(task_contexts,list) else
            [[a,b,v] for (a,b),v in sorted((task_contexts or {}).items())])
    require(result['binding'] == expected_binding, 'metric projection input binding mismatch')
    require(set(result) == {'format_version','rule','binding','tasks','assignments','not_applicable','source_refs','coverage','derivation','result_sha256'}, 'unexpected metric projection fields')
    expected_tasks, expected_trace, expected_excluded = [], [], []
    rows = document['member_metrics']
    # Deliberately scan source declarations and bindings, rather than use the
    # generator's selector set, by-role dictionary or prepared output.
    for task in task_ids:
        output = []
        for index, row in enumerate(rows):
            if 'task_id' in row and row['task_id'] != task: continue
            if 'task_id' not in row:
                exact_scope = any(other.get('task_id') == task and other['artifact'] == row['artifact']
                    and other['activity'] == row['activity']
                    and ('capabilities' in other) == ('capabilities' in row)
                    and ('capabilities' not in row or set(other['capabilities']) == set(row['capabilities'])) for other in rows)
                if exact_scope:
                    expected_excluded.append(dict(task_id=task, input_index=index, reason='task_specific_same_selector'))
                    continue
            choices = [name for name,binding in members.items() if binding['physical_id'] == row['artifact']
                and binding['role'] == ACTIVITY_ROLES[row['activity']]]
            require(len(choices) <= 1, 'ambiguous independent member match')
            if not choices:
                expected_excluded.append(dict(task_id=task, input_index=index, reason='no_proven_member_for_activity'))
                continue
            assigned = {k:deepcopy(v) for k,v in row.items() if k not in ('task_id','distance_model')}
            if 'distance_model' in row:
                role = ACTIVITY_ROLES[row['activity']]
                model = row['distance_model']
                base = model.get('base',row)
                if isinstance(task_contexts,dict):
                    matching = [task_contexts[task,row['artifact']]] if (task,row['artifact']) in task_contexts else []
                else:
                    matching = [c for c in task_contexts or [] if c['task']==task and c['artifact'] in (
                        row['artifact'],{'physical_id':row['artifact']},{'physical_id':row['artifact'],'scope':role})]
                require(len(matching)==1,'expected one independent distance context')
                dist = matching[0]['attributes'].get('target_distance')
                require(isinstance(dist,dict) and type(dist.get('value')) in (int,float)
                        and dist.get('unit')==model['distance_unit'] and dist['value']>=0,'invalid independent distance')
                n = Decimal(str(dist['value']))
                seconds = Decimal(str(base['duration_s'])) + n*Decimal(str(model['time_per_distance_s']))
                assigned['duration_s'] = int((seconds*1000).to_integral_value(rounding=ROUND_HALF_UP))/1000
                loss = n*Decimal(str(model['accuracy_loss_per_distance']))
                assigned['accuracy'] = float(max(Decimal(0),Decimal(str(base['accuracy']))-loss))
                money = Decimal(str(base['cost']['value'])) + n*Decimal(str(model['cost_per_distance']))
                assigned['cost'] = dict(unit=cost_unit,value=float(money))
            assigned['artifact'] = choices[0]
            expected_trace.append(dict(task_id=task, input_index=index, output_index=len(output),
                physical_id=row['artifact'], member_id=choices[0], activity=row['activity'],
                scope='task' if 'task_id' in row else 'global', source_refs=row['source_refs'], rule='direct_activity_task_selector_v1'))
            if 'distance_model' in row:
                expected_trace[-1].update(role=role,target_distance=deepcopy(dist),rule='declared_distance_model_v1')
            output.append(assigned)
        expected_tasks.append(dict(task_id=task,member_metrics=output))
    require(result['tasks'] == expected_tasks, 'member activity metric allocation mismatch')
    require(result['assignments'] == expected_trace and result['not_applicable'] == expected_excluded, 'metric allocation provenance mismatch')
    require(result['source_refs'] == document['source_refs']
        and result['coverage'] == 'only declared rows; required-stage completeness remains a downstream check'
        and result['derivation'] == ('declared_distance_model_v1' if any('distance_model' in row for row in rows)
                                     else 'direct_values_only; no numerical formula or missing-value estimation'), 'metric allocation scope mismatch')
    return dict(status='passed', task_count=len(task_ids), assignments=len(expected_trace),
        method='independent source-row and member scan; no allocator invocation', result_sha256=result['result_sha256'])


def verify_flat_business_data(data, candidate_report, compiled, bindings, *, derived_role_labels=False):
    """Verify current flat attribute/metric allocation from verified OWL facts.

Caller independently verifies candidate_report before this check. This function
does not call flat_native_input.compile_input or the new prepare allocator.
Routes/resources retain the existing verifier; this is B1 allocation only.
"""
    from design.knowledge import knowledge_context
    from design.capability_identity import capability_binding, load_capability_ontology
    from design.vocabulary import KW, CAPABILITY_TYPES, ARTIFACT_TYPES
    from design.owl_scene import scene_uri
    from .physical_candidates import candidate_id, physical_scene
    raw=data['physical_input'];facts=candidate_report['owl_reasoning']['facts']
    expected={};expected_attributes={};expected_enabled={}
    with knowledge_context(physical_scene(raw)):
        ontology=load_capability_ontology()
        for unit in raw['equipment']:
            proven={o for s,p,o in facts if s==str(scene_uri('artifact',unit['id'])) and p==str(KW.hasCapability)}
            roles={}
            for cap in proven:
                role=[r for r in CAPABILITY_TYPES if capability_binding(r,cap,ontology=ontology)['status']=='mapped']
                require(len(role)==1,'independent capability role is ambiguous')
                roles.setdefault(role[0],[]).append(cap)
            for role, caps in roles.items():
                cid=candidate_id(unit['id'],role)
                expected[cid]=dict(physical_id=unit['id'],role=role)
                attrs=deepcopy(unit['attributes'])
                rule=data['attribute_projections'][role]
                for target,source in rule['fields'].items():attrs[target]=deepcopy(unit['attributes'][source])
                attrs.update(physical_id=unit['id'],source_component_id=cid,physical_proven_capabilities=sorted(caps))
                if derived_role_labels and any(c['field']=='artifact.source_role' or c.get('ref')=='artifact.source_role'
                        for rule in data['scene']['artifact_rules'] for c in rule['when']):
                    attrs['source_role']={'insight':'R','coordination':'D','manifestation':'A'}[role]
                expected_attributes[cid]=attrs
                expected_enabled[cid]=unit['available'] and unit['attributes'][rule['enabled_field']]
    require(bindings==expected,'independent member identity allocation mismatch')
    artifacts=compiled['scene']['artifacts']
    require(len(artifacts)==len(expected) and {a['id'] for a in artifacts}==set(expected),'independent member set mismatch')
    for artifact in artifacts:
        cid=artifact['id']
        require(artifact['role']==expected[cid]['role'] and artifact['attributes']==expected_attributes[cid]
            and artifact['available']==expected_enabled[cid], 'independent attribute allocation mismatch')
        unit=next(u for u in raw['equipment'] if u['id']==expected[cid]['physical_id'])
        whole=deepcopy(unit)
        whole.update(id=cid,role=expected[cid]['role'],ontology_types=[str(ARTIFACT_TYPES[expected[cid]['role']])],
            attributes=expected_attributes[cid],metrics=None,available=expected_enabled[cid])
        require(artifact==whole,'independent member resource or source declaration mismatch')
    metrics=[]
    for row in data['config']['execution']['member_metrics']:
        for member in artifacts:
            if member['attributes']['physical_id']==row['artifact'] and member['role']==ACTIVITY_ROLES[row['activity']]:
                converted=deepcopy(row);converted['artifact']=member['id'];metrics.append(converted)
    require(compiled['config']['execution']['member_metrics']==metrics,'independent activity metric allocation mismatch')
    return dict(status='passed', members=len(expected), metrics=len(metrics),method='OWL facts and raw input scan; no production compiler')
