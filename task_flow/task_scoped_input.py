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
REPORT='flat-native-task-report-1.0'


def validate(data):
    fields={'format_version','physical_input','attribute_projections','scene','jobs','mapping','config',
        'task_starts','max_network_nodes','max_reference_combinations','metrics','activity_metrics'}
    require(isinstance(data,dict) and set(data)==fields and data['format_version']==VERSION,'invalid task-scoped equipment input')
    digest(data)
    raw=validate_input(data['physical_input'])
    require(isinstance(data['config'],dict) and isinstance(data['config'].get('execution'),dict)
        and 'member_metrics' not in data['config']['execution'],'task-scoped config must omit generated member_metrics')
    ids=[t['id'] for t in raw['tasks']]
    require(isinstance(data['jobs'],list) and len(data['jobs'])==len(ids)
        and {j.get('task_id') for j in data['jobs']}==set(ids),'each task requires exactly one native job')
    require(set(data['task_starts'])==set(ids),'task start identities mismatch')
    require(data['metrics'] is None,'task-scoped metric registry/scoring integration is not enabled')
    return raw


def _legacy(data, metrics, members):
    legacy={k:deepcopy(v) for k,v in data.items() if k!='activity_metrics'}
    legacy['format_version']='flat-native-input-1.0'
    # Only bridge already allocated rows into the unchanged flat scene compiler.
    # Actual assignment was performed by the shared allocation core above.
    rows=deepcopy(metrics)
    for row in rows:row['artifact']=members[row['artifact']]['physical_id']
    legacy['config']['execution']['member_metrics']=rows
    return legacy


def compile_tasks(data,evidence):
    raw=validate(data)
    require(evidence['input_snapshot']==raw,'task input capability evidence mismatch')
    verify_candidates(evidence)
    members={candidate_id(unit['id'],role):dict(physical_id=unit['id'],role=role)
        for unit,role,caps in inferred_role_views(raw,evidence)}
    context=dict(equipment_ids=[e['id'] for e in raw['equipment']],members=members,
        task_ids=[t['id'] for t in raw['tasks']],cost_unit=data['scene']['policies']['cost_unit'])
    projection=allocation.prepare(data['activity_metrics'],**context)
    # First task supplies a real, declared metric set for the legacy validator;
    # no dummy values or preassigned members are inserted into user input.
    legacy=_legacy(data,projection['tasks'][0]['member_metrics'],members)
    base,bindings=compile_flat(legacy,evidence)
    require(bindings==members,'task-scoped member bindings mismatch')
    configs=[]
    for task in projection['tasks']:
        tid=task['task_id'];compiled=deepcopy(base)
        compiled['jobs']=[deepcopy(j) for j in data['jobs'] if j['task_id']==tid]
        compiled['scene']['tasks']=[t for t in compiled['scene']['tasks'] if t['id']==tid]
        compiled['scene']['contexts']=[c for c in compiled['scene'].get('contexts',[]) if c['task']==tid]
        compiled['config']['execution']['member_metrics']=deepcopy(task['member_metrics'])
        prepare(compiled['mapping'],compiled['config'])
        validate_document(compiled['scene']);prepare_execution(compiled['scene'],compiled['config'])
        configs.append(dict(task_id=tid,compiled_input=compiled))
    return configs,projection,members


def verify_compilation(data,evidence,configs,projection,members):
    """Independently match emitted task configs to source and allocation evidence."""
    raw=validate(data)
    require(evidence['input_snapshot']==raw,'task evidence input mismatch')
    verify_candidates(evidence)
    ctx=dict(equipment_ids=[e['id'] for e in raw['equipment']],members=members,
        task_ids=[t['id'] for t in raw['tasks']],cost_unit=data['scene']['policies']['cost_unit'])
    metric_check=verify_projection(projection,data['activity_metrics'],**ctx)
    require([t['task_id'] for t in configs]==ctx['task_ids'],'emitted native task order mismatch')
    for record, task_metrics in zip(configs,projection['tasks']):
        tid=record['task_id'];compiled=record['compiled_input']
        require(set(record)=={'task_id','compiled_input'} and set(compiled)=={'jobs','scene','mapping','config'},'invalid native task output fields')
        expected_config=deepcopy(data['config'])
        expected_config['execution']['member_metrics']=task_metrics['member_metrics']
        require(compiled['config']==expected_config,'native task config differs from declared template or scoped metrics')
        require(compiled['jobs']==[j for j in data['jobs'] if j['task_id']==tid]
            and compiled['mapping']==data['mapping'],'native task job/mapping mismatch')
        tasks=[dict(deepcopy(t),start_s=data['task_starts'][tid]) for t in raw['tasks'] if t['id']==tid]
        require(compiled['scene']['tasks']==tasks,'native task scene scope mismatch')
        expected_context=[]
        for row in data['scene'].get('contexts',[]):
            if row['task']==tid:
                for name,binding in members.items():
                    if binding['physical_id']==row['artifact']:expected_context.append(dict(deepcopy(row),artifact=name))
        require(compiled['scene'].get('contexts',[])==expected_context,'native task context scope mismatch')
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
        require(scene['links']==links,'native task link facts changed')
        groups=[]
        for group in source_scene['resource_groups']:
            names=[name for pid in group['artifacts'] for name,b in members.items() if b['physical_id']==pid]
            if names:groups.append(dict(deepcopy(group),artifacts=names))
        require(scene['resource_groups']==groups,'native task resource group changed')
        relations=[]
        for a in scene['artifacts']:
            for cap in a['attributes']['physical_proven_capabilities']:
                relations.append(dict(subject=dict(kind='artifact',id=a['id']),predicate='http://example.org/arcaneweb#hasCapability',
                    object=dict(kind='capability',id=cap),source_refs=['flat-equipment-HermiT:'+evidence['result_sha256']],blocking_issue_ids=[]))
        require(scene['ontology_relations']==relations,'native task capability evidence changed')
        legacy=_legacy(data,task_metrics['member_metrics'],members)
        verify_flat_business_data(legacy,evidence,compiled,members)
        prepare(compiled['mapping'],compiled['config']);validate_document(compiled['scene']);prepare_execution(compiled['scene'],compiled['config'])
    return dict(status='passed',tasks=len(configs),assignments=len(projection['assignments']),allocation=metric_check,
        scope='native task configs; no cross-task feasibility or joint optimum')


def run(data,operation):
    require(operation in ('preview','chains'),'task-scoped joint optimization is not enabled')
    evidence=infer(validate(data))
    configs,projection,members=compile_tasks(data,evidence)
    audit=verify_compilation(data,evidence,configs,projection,members)
    reports=[]
    if operation=='chains':
        from .team_feasibility import run_teams
        from .team_verify import verify_teams
        from .physical_scoped_migration import retain_rejection_sample
        for task in configs:
            report=run_teams(**task['compiled_input']);retain_rejection_sample(report)
            require(verify_teams(report)['status']=='passed','task-scoped native chain verification failed')
            reports.append(dict(task_id=task['task_id'],team_report=report))
    rows=[dict(id=name,physical_id=b['physical_id'],role=b['role'],available=next(a['available'] for a in configs[0]['compiled_input']['scene']['artifacts'] if a['id']==name)) for name,b in members.items()]
    result=dict(format_version=REPORT,input_snapshot=deepcopy(data),operation=operation,candidate_report=evidence,
        compiled_tasks=configs,metric_projection=projection,member_bindings=members,role_entries=rows,task_reports=reports,
        status='compiled_native_task_configs' if operation=='preview' else 'task_chains_generated_not_joint_network',
        verification=audit,optimality='not_run',cross_task_resource_feasibility='not_checked')
    result['result_sha256']=digest(result)
    return result


def verify(result):
    require(result.get('format_version')==REPORT and result.get('result_sha256')==digest({k:v for k,v in result.items() if k!='result_sha256'}),'invalid task-scoped report')
    audit=verify_compilation(result['input_snapshot'],result['candidate_report'],result['compiled_tasks'],result['metric_projection'],result['member_bindings'])
    artifacts=result['compiled_tasks'][0]['compiled_input']['scene']['artifacts']
    expected=[dict(id=name,physical_id=b['physical_id'],role=b['role'],available=next(a['available'] for a in artifacts if a['id']==name)) for name,b in result['member_bindings'].items()]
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
