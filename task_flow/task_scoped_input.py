"""Unified equipment entry to separate native task configs; no joint conclusion.

This protocol consumes declared scoped activity metrics directly. It does not
depend on experiment preparation tools or invent routes/resources/metric values.
"""
from copy import deepcopy
from fdna.structure import digest
from .contracts import require
from .physical_candidates import infer, verify as verify_candidates, validate_input, candidate_id
from . import equipment_activity_metrics as allocation
from .equipment_activity_metrics_verify import verify_projection, verify_flat_business_data
from .flat_native_input import compile_input as compile_flat, inferred_role_views
from .team_contracts import prepare
from .team_execution import prepare_execution
from design.engine import validate_document

VERSION='flat-native-task-input-1.0'
COMM_VERSION='flat-native-task-input-1.1'
RESOURCE_VERSION='flat-native-task-input-1.2'
COMM_VERSIONS=(COMM_VERSION,RESOURCE_VERSION)
REPORT='flat-native-task-report-1.0'


def validate(data):
    fields={'format_version','physical_input','attribute_projections','scene','jobs','mapping','config',
        'task_starts','max_network_nodes','max_reference_combinations','metrics','activity_metrics'}
    communication=isinstance(data,dict) and data.get('format_version') in COMM_VERSIONS
    if communication:fields|={'communication','transport_service_rules'}
    require(isinstance(data,dict) and set(data)==fields and data['format_version'] in (VERSION,*COMM_VERSIONS),'invalid task-scoped equipment input')
    digest(data)
    raw=validate_input(data['physical_input'])
    require(isinstance(data['config'],dict) and isinstance(data['config'].get('execution'),dict)
        and 'member_metrics' not in data['config']['execution'],'task-scoped config must omit generated member_metrics')
    ids=[t['id'] for t in raw['tasks']]
    require(isinstance(data['jobs'],list) and len(data['jobs'])==len(ids)
        and {j.get('task_id') for j in data['jobs']}==set(ids),'each task requires exactly one native job')
    require(set(data['task_starts'])==set(ids),'task start identities mismatch')
    require(data['metrics'] is None,'task-scoped metric registry/scoring integration is not enabled')
    if communication:
        require(not {'routing','relay_metrics','local_handoffs','declared_routes_only'}.intersection(data['config']['execution']),
            'communication config must omit generated routing/relay/local fields')
        require(data['scene'].get('links')==[],'communication input must not duplicate scene links')
        require(data['format_version']==RESOURCE_VERSION or 'multi_role_capacity' not in data['scene']['policies'],
            'multi-role resource member-reference integration requires phase C; communication projection remains separately usable')
    if data['format_version']==RESOURCE_VERSION:
        from .equipment_resources import validate_groups
        require(all('source_role' not in u['attributes'] for u in raw['equipment'])
            and all('source_role' not in p['fields'] for p in data['attribute_projections'].values()),
            'source_role is a derived legacy business field, not an equipment input fact')
        devices={u['id'] for u in raw['equipment']}
        validate_groups(data['scene']['resource_groups'], devices)
        require(isinstance(data['scene'].get('contexts'),list),'task contexts must be a list')
        for row in data['scene']['contexts']:
            require(isinstance(row,dict) and row.get('task') in ids,'context references unknown task')
            selector=row.get('artifact')
            require(isinstance(selector,dict) and {'physical_id'}<=set(selector)<={'physical_id','scope'}
                and selector['physical_id'] in devices,'context requires known equipment selector')
            require('scope' not in selector or isinstance(selector['scope'],str) and selector['scope'].strip(),
                'invalid task context scope')
    return raw


def _legacy(data, metrics, members):
    legacy={k:deepcopy(v) for k,v in data.items() if k not in ('activity_metrics','communication','transport_service_rules')}
    legacy['format_version']='flat-native-input-1.0'
    # Only bridge already allocated rows into the unchanged flat scene compiler.
    # Actual assignment was performed by the shared allocation core above.
    rows=deepcopy(metrics)
    for row in rows:row['artifact']=members[row['artifact']]['physical_id']
    legacy['config']['execution']['member_metrics']=rows
    if data['format_version'] in COMM_VERSIONS:
        # Private scene-only scaffolding. Full original declarations are applied
        # and independently checked before any native planning consumes config.
        first=data['communication']['tasks'][0]
        legacy['config']['execution']['routing']=dict(deepcopy(first['routing']),routes=[])
        legacy['config']['execution']['relay_metrics']=[]
        if 'declared_routes_only' in first:legacy['config']['execution']['declared_routes_only']=first['declared_routes_only']
    if data['format_version']==RESOURCE_VERSION:
        # Private activity-only scaffold, never executed or returned. Apply and
        # validate the full declared resource policy after transport is present.
        legacy['scene']['policies'].pop('multi_role_capacity',None)
        legacy['scene']['resource_groups']=[]
        legacy['scene']['contexts']=[]
    return legacy


def _timed_scene(data, projection, members):
    """Materialize each simulated duration before applying the existing time gate."""
    rows = data['activity_metrics']['member_metrics']
    if not any('distance_model' in row for row in rows):
        return data['scene']
    scene = deepcopy(data['scene'])
    metrics = {r['task_id']:r['member_metrics'] for r in projection['tasks']}
    for record in projection['assignments']:
        if 'distance_model' not in rows[record['input_index']]:
            continue
        binding = members[record['member_id']]
        value = metrics[record['task_id']][record['output_index']]['duration_s']
        for row in scene['contexts']:
            if row['task'] != record['task_id']:
                continue
            selector = row['artifact']
            if isinstance(selector,dict):
                if selector != {'physical_id':binding['physical_id'],'scope':binding['role']}:
                    continue
            elif selector != binding['physical_id']:
                continue
            row['attributes']['duration'] = dict(value=value,unit='s')
    return scene


def compile_tasks(data,evidence,*,return_communication=False):
    return _compile_tasks(data,evidence,return_communication=return_communication)


def _compile_tasks(data,evidence,*,return_communication=False,capability_check=None):
    raw=validate(data)
    require(evidence['input_snapshot']==raw,'task input capability evidence mismatch')
    (verify_candidates if capability_check is None else capability_check)(evidence)
    members={candidate_id(unit['id'],role):dict(physical_id=unit['id'],role=role)
        for unit,role,caps in inferred_role_views(raw,evidence)}
    task_contexts=data['scene'].get('contexts', [])
    context=dict(equipment_ids=[e['id'] for e in raw['equipment']],members=members,
        task_ids=[t['id'] for t in raw['tasks']],cost_unit=data['scene']['policies']['cost_unit'],
        task_contexts=task_contexts)
    projection=allocation.prepare(data['activity_metrics'],**context)
    if projection['derivation']==allocation.DISTANCE_RULE:
        data=dict(data,scene=_timed_scene(data,projection,members))
    communication=None
    all_members={name:dict(physical_id=b['physical_id'],scope=b['role']) for name,b in members.items()}
    if data['format_version'] in COMM_VERSIONS:
        from .transport_services import generate
        from .equipment_communication import prepare as prepare_communication
        services,service_bindings,service_trace=generate(raw,evidence,data['transport_service_rules'])
        all_members.update(service_bindings)
        communication=dict(transport_artifacts=services,transport_bindings=service_bindings,transport_trace=service_trace,
            communication_projection=prepare_communication(data['communication'],equipment_ids=context['equipment_ids'],
                members=all_members,relay_members=list(service_bindings),task_ids=context['task_ids'],cost_unit=context['cost_unit']))
        require(not any('resource_id' in i for i in data['communication'].get('interfaces',[])),
            'interface-specific accounting is unsupported by this native resource protocol; no interface quota is silently ignored')
    # First task supplies a real, declared metric set for the legacy validator;
    # no dummy values or preassigned members are inserted into user input.
    legacy=_legacy(data,projection['tasks'][0]['member_metrics'],members)
    if capability_check is None:base,bindings=compile_flat(legacy,evidence)
    else:
        from .flat_native_input import _compile_input
        base,bindings=_compile_input(legacy,evidence,capability_check=capability_check)
    require(bindings==members,'task-scoped member bindings mismatch')
    if data['format_version']==RESOURCE_VERSION and any(
            c['field']=='artifact.source_role' or c.get('ref')=='artifact.source_role'
            for rule in data['scene']['artifact_rules'] for c in rule['when']):
        # Historical business rules may read this field. Materialize it only
        # AFTER OWL evidence and role generation; it never grants a capability.
        for artifact in base['scene']['artifacts']:
            artifact['attributes']['source_role']={'insight':'R','coordination':'D','manifestation':'A'}[bindings[artifact['id']]['role']]
    resource_data=None
    if data['format_version']==RESOURCE_VERSION:
        from .equipment_resources import prepare as prepare_resources
        resource_data=prepare_resources(data['scene'],all_members,set(communication['transport_bindings']))
    configs=[]
    for task in projection['tasks']:
        tid=task['task_id'];compiled=deepcopy(base)
        compiled['jobs']=[deepcopy(j) for j in data['jobs'] if j['task_id']==tid]
        compiled['scene']['tasks']=[t for t in compiled['scene']['tasks'] if t['id']==tid]
        compiled['scene']['contexts']=[c for c in compiled['scene'].get('contexts',[]) if c['task']==tid]
        compiled['config']['execution']['member_metrics']=deepcopy(task['member_metrics'])
        if communication is not None:
            compiled['scene']['artifacts'].extend(deepcopy(communication['transport_artifacts']))
            row=communication['communication_projection']['tasks'][len(configs)]
            compiled['scene']['links']=deepcopy(row['links'])
            for key in ('routing','relay_metrics','local_handoffs','declared_routes_only'):
                compiled['config']['execution'].pop(key,None)
                if key in row:compiled['config']['execution'][key]=deepcopy(row[key])
            compiled['scene']['resource_groups']=[]
            for group in ([] if data['format_version']==RESOURCE_VERSION else data['scene']['resource_groups']):
                ids=[name for pid in group['artifacts'] for name,b in all_members.items() if b['physical_id']==pid]
                if ids:compiled['scene']['resource_groups'].append(dict(deepcopy(group),artifacts=ids))
            compiled['scene']['contexts']=[dict(deepcopy(c),artifact=name) for c in data['scene'].get('contexts',[]) if c['task']==tid
                for name,b in all_members.items() if b['physical_id']==c['artifact']]
        if resource_data is not None:
            compiled['scene']['contexts']=[deepcopy(c) for c in resource_data[2] if c['task']==tid]
            compiled['scene']['resource_groups']=deepcopy(resource_data[0])
            compiled['scene']['policies']=dict(deepcopy(resource_data[1]),physical_resource_mode='shared_equipment_v1',
                role_capability_projection='physical_evidence_v1',reuse_identity_scope='component')
        prepare(compiled['mapping'],compiled['config'])
        validate_document(compiled['scene']);prepare_execution(compiled['scene'],compiled['config'])
        if data['format_version']==RESOURCE_VERSION:
            from .primary_standby import validate_scene
            validate_scene(compiled['scene'],compiled['config'])
        configs.append(dict(task_id=tid,compiled_input=compiled))
    result=(configs,projection,members)
    return (*result,communication) if return_communication else result


def verify_compilation(data,evidence,configs,projection,members,communication=None):
    return _verify_compilation(data,evidence,configs,projection,members,communication)


def _verify_compilation(data,evidence,configs,projection,members,communication=None,*,capability_check=None):
    """Independently match emitted task configs to source and allocation evidence."""
    raw=validate(data)
    require(evidence['input_snapshot']==raw,'task evidence input mismatch')
    (verify_candidates if capability_check is None else capability_check)(evidence)
    ctx=dict(equipment_ids=[e['id'] for e in raw['equipment']],members=members,
        task_ids=[t['id'] for t in raw['tasks']],cost_unit=data['scene']['policies']['cost_unit'],
        task_contexts=data['scene'].get('contexts', []))
    metric_check=verify_projection(projection,data['activity_metrics'],**ctx)
    if projection['derivation']==allocation.DISTANCE_RULE:
        # Reconstruct screening times from the independently checked rows.
        scene=deepcopy(data['scene'])
        for c in scene['contexts']:
            selector=c['artifact']
            if isinstance(selector,dict):
                require('scope' in selector or 'target_distance' not in c['attributes'],
                        'model context must specify role scope')
                pid,role=selector['physical_id'],selector.get('scope')
            else:
                pid,role=selector,None
            matches=[entry for entry in projection['assignments'] if 'target_distance' in entry and
                entry['task_id']==c['task'] and entry['physical_id']==pid and role in (None,entry['role'])]
            if matches:
                task=next(t for t in projection['tasks'] if t['task_id']==c['task'])
                times={task['member_metrics'][r['output_index']]['duration_s'] for r in matches}
                require(len(times)==1, 'ambiguous role screening time')
                c['attributes']['duration']=dict(value=times.pop(),unit='s')
        data=dict(data,scene=scene)
    all_members={name:dict(physical_id=b['physical_id'],scope=b['role']) for name,b in members.items()}
    communication_check=None
    if data['format_version'] in COMM_VERSIONS:
        from .transport_services import verify as verify_services
        from .equipment_communication_verify import verify as verify_communication
        require(isinstance(communication,dict) and set(communication)=={'transport_artifacts','transport_bindings','transport_trace','communication_projection'},'communication compilation data missing')
        verify_services(raw,evidence,data['transport_service_rules'],communication['transport_artifacts'],communication['transport_bindings'],communication['transport_trace'])
        require(not set(members)&set(communication['transport_bindings']),'activity and transport identities collide')
        all_members.update(communication['transport_bindings'])
        communication_check=verify_communication(communication['communication_projection'],data['communication'],
            equipment_ids=ctx['equipment_ids'],members=all_members,relay_members=list(communication['transport_bindings']),
            task_ids=ctx['task_ids'],cost_unit=ctx['cost_unit'])
    else:require(communication is None,'old scoped protocol cannot contain communication output')
    require([t['task_id'] for t in configs]==ctx['task_ids'],'emitted native task order mismatch')
    resource_checks=[]
    for record, task_metrics in zip(configs,projection['tasks']):
        tid=record['task_id'];compiled=record['compiled_input']
        require(set(record)=={'task_id','compiled_input'} and set(compiled)=={'jobs','scene','mapping','config'},'invalid native task output fields')
        expected_config=deepcopy(data['config'])
        expected_config['execution']['member_metrics']=task_metrics['member_metrics']
        comm_row=None
        if communication is not None:
            comm_row=next(r for r in communication['communication_projection']['tasks'] if r['task_id']==tid)
            for key in ('routing','relay_metrics','local_handoffs','declared_routes_only'):
                if key in comm_row:expected_config['execution'][key]=comm_row[key]
        require(compiled['config']==expected_config,'native task config differs from declared template or scoped metrics')
        require(compiled['jobs']==[j for j in data['jobs'] if j['task_id']==tid]
            and compiled['mapping']==data['mapping'],'native task job/mapping mismatch')
        tasks=[dict(deepcopy(t),start_s=data['task_starts'][tid]) for t in raw['tasks'] if t['id']==tid]
        require(compiled['scene']['tasks']==tasks,'native task scene scope mismatch')
        expected_context=[]
        for row in data['scene'].get('contexts',[]):
            if row['task']==tid:
                for name,binding in all_members.items():
                    if binding['physical_id']==row['artifact']:expected_context.append(dict(deepcopy(row),artifact=name))
        if data['format_version']!=RESOURCE_VERSION:
            require(compiled['scene'].get('contexts',[])==expected_context,'native task context scope mismatch')
        if data['format_version']!=RESOURCE_VERSION:
            require(compiled['scene']['policies']==dict(data['scene']['policies'],physical_resource_mode='shared_equipment_v1',
                role_capability_projection='physical_evidence_v1',reuse_identity_scope='component'),'native task resource policy changed')
        require(compiled['scene']['knowledge']==raw['knowledge'],'native task knowledge changed')
        source_scene=data['scene'];scene=compiled['scene']
        managed={'artifacts','tasks','knowledge','ontology_relations','links','contexts','resource_groups','policies'}
        require({k:v for k,v in scene.items() if k not in managed}=={k:v for k,v in source_scene.items() if k not in managed},'native scene template changed')
        links=[]
        for row in source_scene['links']:
            left=[name for name,b in members.items() if b['physical_id']==row['from'] and b['role']==row['from_role']]
            right=[name for name,b in members.items() if b['physical_id']==row['to'] and b['role']==row['to_role']]
            if left and right:
                link={k:deepcopy(v) for k,v in row.items() if k not in ('from_role','to_role')}
                link.update({'from':left[0],'to':right[0]});links.append(link)
        require(scene['links']==(comm_row['links'] if comm_row is not None else links),'native task link facts changed')
        groups=[]
        for group in ([] if data['format_version']==RESOURCE_VERSION else source_scene['resource_groups']):
            names=[name for pid in group['artifacts'] for name,b in all_members.items() if b['physical_id']==pid]
            if names:groups.append(dict(deepcopy(group),artifacts=names))
        if data['format_version']==RESOURCE_VERSION:
            from .equipment_resources import verify as verify_resources
            resource_checks.append(dict(task_id=tid,**verify_resources(source_scene,scene,all_members,set(communication['transport_bindings']))))
        else:require(scene['resource_groups']==groups,'native task resource group changed')
        relations=[]
        for a in scene['artifacts']:
            for cap in a['attributes']['physical_proven_capabilities']:
                relations.append(dict(subject=dict(kind='artifact',id=a['id']),predicate='http://example.org/arcaneweb#hasCapability',
                    object=dict(kind='capability',id=cap),source_refs=['flat-equipment-HermiT:'+evidence['result_sha256']],blocking_issue_ids=[]))
        require(scene['ontology_relations']==relations,'native task capability evidence changed')
        legacy=_legacy(data,task_metrics['member_metrics'],members)
        business=compiled
        if communication is not None:
            business=deepcopy(compiled)
            service_ids=set(communication['transport_bindings'])
            require([a for a in scene['artifacts'] if a['id'] in service_ids]==communication['transport_artifacts'],'native transport artifacts changed')
            business['scene']['artifacts']=[a for a in scene['artifacts'] if a['id'] not in service_ids]
        verify_flat_business_data(legacy,evidence,business,members,derived_role_labels=data['format_version']==RESOURCE_VERSION)
        prepare(compiled['mapping'],compiled['config']);validate_document(compiled['scene']);prepare_execution(compiled['scene'],compiled['config'])
        if data['format_version']==RESOURCE_VERSION:
            from .primary_standby import validate_scene
            validate_scene(compiled['scene'],compiled['config'])
    audit=dict(status='passed',tasks=len(configs),assignments=len(projection['assignments']),allocation=metric_check,
        scope='native task configs; no cross-task feasibility or joint optimum')
    if communication_check is not None:audit['communication']=communication_check
    if resource_checks:audit['resources']=resource_checks
    return audit


def _rows(configs,members,communication):
    artifacts={a['id']:a for a in configs[0]['compiled_input']['scene']['artifacts']}
    rows=[dict(id=name,physical_id=b['physical_id'],role=b['role'],available=artifacts[name]['available']) for name,b in members.items()]
    if communication is not None:
        rows.extend(dict(id=name,physical_id=b['physical_id'],role='coordination',service_scope=b['scope'],available=artifacts[name]['available']) for name,b in communication['transport_bindings'].items())
    return rows


def run(data,operation):
    return _run(data,operation)


def _run(data,operation,*,capability_check=None,compilation_check=None):
    require(operation in ('preview','chains'),'task-scoped joint optimization is not enabled')
    evidence=infer(validate(data))
    if capability_check is None:
        configs,projection,members,communication=compile_tasks(data,evidence,return_communication=True)
        audit=verify_compilation(data,evidence,configs,projection,members,communication)
    else:
        configs,projection,members,communication=_compile_tasks(data,evidence,return_communication=True,capability_check=capability_check)
        args=(data,evidence,configs,projection,members,communication)
        audit=(_verify_compilation(*args,capability_check=capability_check) if compilation_check is None else compilation_check(*args))
    reports=[]
    if operation=='chains':
        from .team_feasibility import run_teams
        from .team_verify import verify_teams
        from .physical_scoped_migration import retain_rejection_sample
        for task in configs:
            report=run_teams(**task['compiled_input']);retain_rejection_sample(report)
            require(verify_teams(report)['status']=='passed','task-scoped native chain verification failed')
            reports.append(dict(task_id=task['task_id'],team_report=report))
    rows=_rows(configs,members,communication)
    result=dict(format_version=REPORT,input_snapshot=deepcopy(data),operation=operation,candidate_report=evidence,
        compiled_tasks=configs,metric_projection=projection,member_bindings=members,role_entries=rows,task_reports=reports,
        status='compiled_native_task_configs' if operation=='preview' else 'task_chains_generated_not_joint_network',
        verification=audit,optimality='not_run',cross_task_resource_feasibility='not_checked')
    if communication is not None:result['communication']=communication
    result['result_sha256']=digest(result)
    return result


def verify(result):
    return _verify(result)


def _verify(result,*,capability_check=None,compilation_check=None):
    require(result.get('format_version')==REPORT and result.get('result_sha256')==digest({k:v for k,v in result.items() if k!='result_sha256'}),'invalid task-scoped report')
    communication=result.get('communication')
    args=(result['input_snapshot'],result['candidate_report'],result['compiled_tasks'],result['metric_projection'],result['member_bindings'],communication)
    if capability_check is None:audit=verify_compilation(*args)
    elif compilation_check is not None:audit=compilation_check(*args)
    else:audit=_verify_compilation(*args,capability_check=capability_check)
    expected=_rows(result['compiled_tasks'],result['member_bindings'],communication)
    require(result['role_entries']==expected and result['verification']==audit,'task-scoped identity or verification mismatch')
    require(result['optimality']=='not_run' and result['cross_task_resource_feasibility']=='not_checked','task-scoped output cannot claim joint feasibility')
    require(result['operation'] in ('preview','chains'),'invalid task-scoped operation')
    if result['operation']=='preview':
        require(not result['task_reports'] and result['status']=='compiled_native_task_configs','preview must not contain native execution')
    else:
        from .team_verify import verify_teams
        require([r['task_id'] for r in result['task_reports']]==[r['task_id'] for r in result['compiled_tasks']],'native task reports mismatch')
        for task,report in zip(result['compiled_tasks'],result['task_reports']):
            require(report['team_report']['input_snapshot']==task['compiled_input'],'native task did not consume emitted config')
            require(verify_teams(report['team_report'])['status']=='passed','native task chain audit failed')
        require(result['status']=='task_chains_generated_not_joint_network','invalid scoped chain status')
    return audit
