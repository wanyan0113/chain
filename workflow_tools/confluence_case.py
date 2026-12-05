"""Reproducible three-task source data and explicit product delivery contracts."""
from copy import deepcopy

from fdna.bridge_intake import draft_mapping
from fdna.structure import digest
from fdna.workflow_common import make_model
from fdna.edge_analysis import default_config

TASKS=[('T1','calibrate',0),('T2','stabilize',6),('T3','seal',12)]
CAPS=dict(insight='AirInsightCapability',coordination='RapidResponseCoordinationCapability',manifestation='ShortRangeManifestationCapability')


def case_document():
    refs=['synthetic_three_task_confluence_v1']
    doc=dict(format_version='1.0',scope='合成案例：三个任务的标定产品分叉复用，封缄协调汇聚标定及调校产品；每环节一个成员。',
             policies=dict(equal_metric_score=.5,cost_unit='demo-credit/use',max_chain_combinations=1000,max_network_combinations=1000),
             weights=dict(time=.3,accuracy=.4,cost=.3),tasks=[],artifacts=[],contexts=[],links=[],dependencies=[],resource_groups=[],task_rules=[],artifact_rules=[],
             knowledge=dict(ontology_files=['three-task-confluence.ttl'],source_refs=refs))
    def link(a,b,control=False):
        return dict(**{'from':a,'to':b},communicates=True,controls=control,distance=dict(value=2,unit='nmi'),max_distance=dict(value=20,unit='nmi'),source_refs=refs,blocking_issue_ids=[])
    for i,(task,phase,start) in enumerate(TASKS,1):
        doc['tasks'].append(dict(id=task,target='rift-sector-'+str(i),start_s=start,attributes=dict(target_type='共振裂隙',phase=phase),source_refs=refs,blocking_issue_ids=[]))
        for identifier,role,cls,slow in [(f'O{i}','insight','SurveyUnit',False),(f'C{i}','coordination','CoordinatorUnit',False),(f'C{i}b','coordination','CoordinatorUnit',True),(f'F{i}','manifestation','EffectUnit',False)]:
            doc['artifacts'].append(dict(id=identifier,ontology_types=['urn:arcane-knowledge:confluence:'+cls],available=True,
                attributes=dict(phase=phase,target_types=['共振裂隙']),
                metrics=dict(duration_s=2 if slow else 1,accuracy=.85 if slow else .96,cost=dict(value=2 if slow else 1,unit='demo-credit/use')),
                capacity=1,consumable=False,inventory=0,cooldown_s=0,source_refs=refs,blocking_issue_ids=[]))
        for coordinator in (f'C{i}',f'C{i}b'):
            doc['links'] += [link(f'O{i}',coordinator),link(coordinator,f'F{i}',True)]
    for before,after in [('T1','T2'),('T1','T3'),('T2','T3')]:
        doc['dependencies'].append(dict(before=before,after=after,gap_s=1))
        for suffix in ('','b'):doc['links'].append(link('F'+before[1:],'C'+after[1:]+suffix))
    for role,cap in CAPS.items():
        doc['artifact_rules'].append(dict(id='phase-and-inferred-'+role,role=role,capability='http://example.org/arcaneweb#'+cap,
            when=[dict(field='artifact.phase',op='eq',ref='task.phase'),dict(field='artifact.ontology_capabilities',op='contains',value='http://example.org/arcaneweb#'+cap)],
            source_refs=refs,blocking_issue_ids=[]))
    return doc


def product_mapping(report, document):
    mapping=draft_mapping(report)
    mapping['review_gate'].update(status='approved_assumption',reviewed_by='synthetic confluence fixture author',
        note='Explicit simulated product consumption and delivery contracts; not empirical/expert approval')
    chain_tasks={c['id']:t['task'] for t in report['tasks'] for c in t['chains'] if c['id'] in report['network']['chains']}
    by_slot={}
    for activity in mapping['activities']:
        task=chain_tasks[activity['chain_id']];role=activity['role'];by_slot[task,role]=activity
        activity.update(task=task,context='synthetic '+task+' execution product; persistent until downstream task starts',
                        state_identity_reason='one distinct task/role product; no shared member merging',
                        review_status='approved_assumption',review_note='Synthetic declared product state and direction')
        activity['metric']['definition']='explicit simulated product quality [0,1]; normalized to SE=100*x; not member score or chain accuracy'
    for policy in mapping['state_sharing']:
        policy.update(review_status='approved_assumption',review_note='synthetic explicit shared-state contract',
                      rationale='distinct task products',coupling='fixed conditions only',resource_scope='upstream resource feasibility, no recovery')
    for rule in mapping['reviews']:rule.update(status='approved_assumption',rationale='explicit synthetic sequential consumption within a selected task chain')
    for before,after in [('T1','T2'),('T1','T3'),('T2','T3')]:
        producer=by_slot[before,'manifestation'];consumer=by_slot[after,'coordination']
        token=before+':completed_product'
        if token not in producer['outputs']:producer['outputs'].append(token)
        consumer['inputs'].append(token)
        mapping['reviews'].append(dict(id='deliver_'+before+'_'+after,feeder=producer['id'],receiver=consumer['id'],product=token,
            status='approved_assumption',origin='explicit_cross_task_product_contract',
            rationale='Synthetic '+after+' coordination consumes the completed '+before+' product through declared direct communication',
            cross_chain=dict(before_task=before,after_task=after,source_input_sha256=digest(document),
                             availability_basis='producer task completes before consumer task begins; stored quality fixed, gap permits delivery, no decay assumed')))
    return mapping,by_slot


def fdna_input(network, sidecar):
    model=make_model(network)
    cross={(c['feeder'],c['receiver']) for c in sidecar['candidates'] if c.get('cross_chain_evidence') and c['exported']}
    for node in model['nodes']:
        instance=sidecar['capability_instances'][node['id']]
        node['label']=instance['label']+' / '+instance['subject']
    for edge in model['edges']:
        edge.update(alpha=.45 if (edge['feeder'],edge['receiver']) in cross else .65,
                    beta=12. if (edge['feeder'],edge['receiver']) in cross else 18.)
    nodes=sidecar['capability_instances'];roots=sorted(n for n in nodes if not any(e['receiver']==n for e in model['edges']))
    root_by_subject={nodes[n]['subject']:n for n in roots}
    rows=[dict(id='baseline-'+str(i),basis='prespecified synthetic independent survey product qualities',
               node_values={root_by_subject['O'+str(k+1)]:float(v) for k,v in enumerate(values)})
          for i,values in enumerate([(30,70,50),(60,40,80),(85,65,35)])]
    bundle=dict(id='three_task_confluence',model=model,basis='explicit synthetic FDNA parameters; no refit, chain score is not SE',data_kind='simulated',
                scenarios=rows,mapping=deepcopy(sidecar),training_ranges={n:{e['feeder']:[0.,100.] for e in model['edges'] if e['receiver']==n} for n in {e['receiver'] for e in model['edges']}})
    targets={n:dict(T1=.2,T2=.3,T3=.5)[nodes[n]['task']] for n in nodes if nodes[n]['role']=='manifestation'}
    cfg=default_config(targets,roots);cfg.update(weight_basis='explicit simulated task output priorities T1=.2 T2=.3 T3=.5',random_repetitions=3)
    return bundle,cfg
