"""Test actual shared-member selection separately from capability-state identity."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import io
import itertools
import json
from pathlib import Path

from design.__main__ import main as design_cli
from fdna.bridge_intake import compile_bundle
from fdna.equipment_bridge import bridge
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.graph_analysis import analyze as graph_analyze, VERSION
from fdna.graph_analysis_verify import verify as graph_verify
from fdna.graph_analysis_io import outputs as graph_outputs
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from workflow_tools.confluence_case import case_document, CAPS
from workflow_tools.verify_edge_path_analysis import register_simulated_mapping, bundle_for_network

ROOT=Path(__file__).resolve().parents[1]


def require(ok,message):
    if not ok:raise ValueError(message)


def source_document():
    doc=case_document();doc['scope']='共享协调成员三任务案例：共用成员不自动合并任务产品状态。'
    doc['dependencies']=[]
    for task in doc['tasks']:task['start_s']=0
    doc['artifacts']=[a for a in doc['artifacts'] if ':CoordinatorUnit' not in a['ontology_types'][0]]
    refs=['synthetic_shared_coordinator_v1']
    for name,slow in [('C_shared',False),('C_alt',True)]:
        doc['artifacts'].append(dict(id=name,ontology_types=['urn:arcane-knowledge:confluence:CoordinatorUnit'],available=True,
            attributes=dict(phases=['calibrate','stabilize','seal'],target_types=['共振裂隙']),
            metrics=dict(duration_s=2 if slow else 1,accuracy=.85 if slow else .96,cost=dict(value=2 if slow else 1,unit='demo-credit/use')),
            capacity=3,consumable=False,inventory=0,cooldown_s=0,source_refs=refs,blocking_issue_ids=[]))
    for rule in doc['artifact_rules']:
        if rule['role']=='coordination':rule['when'][0]=dict(field='artifact.phases',op='contains',ref='task.phase')
    doc['links']=[]
    for i in range(1,4):
        for c in ('C_shared','C_alt'):
            for a,b,control in [(f'O{i}',c,False),(c,f'F{i}',True)]:
                doc['links'].append(dict(**{'from':a,'to':b},communicates=True,controls=control,
                    distance=dict(value=2,unit='nmi'),max_distance=dict(value=20,unit='nmi'),source_refs=refs,blocking_issue_ids=[]))
    return doc


def member_graph(report):
    selected=[c for t in report['tasks'] for c in t['chains'] if c['id'] in report['network']['chains']]
    edges={(c['artifacts'][a],c['artifacts'][b]) for c in selected for a,b in [('insight','coordination'),('coordination','manifestation')]}
    nodes=sorted({n for pair in edges for n in pair})
    return dict(format_version=VERSION,id='shared_member_structure_only',nodes=nodes,
                edges=[dict(feeder=a,receiver=b) for a,b in sorted(edges)],
                source=dict(kind='physical_member_projection_not_capability_state_graph',source_report_sha256=digest(report)))


def check_hand_values(member,product,condition):
    checks=[]
    def close(actual,expected,label):
        require(abs(actual-expected)<1e-10,label+' differs from hand value')
        checks.append(dict(check=label,actual=actual,expected=expected))
    m={n['id']:n for n in member['nodes']};c=m['C_shared']
    for key,value in dict(in_degree=3,out_degree=3,betweenness=9,betweenness_normalized=.3,closeness_in=.5,closeness_out=.5,harmonic_in=.5,harmonic_out=.5).items():close(c[key],value,'member C_shared '+key)
    close(m['O1']['closeness_out'],8/21,'member O1 downstream closeness')
    for n in product['nodes']:
        if (n.get('mapping') or {}).get('subject')=='C_shared':
            for key,value in dict(in_degree=1,out_degree=1,betweenness=1,betweenness_normalized=1/56,closeness_in=1/8,closeness_out=1/8).items():close(n[key],value,'task product '+n['id']+' '+key)
    s={n['id']:n for n in condition['nodes']}['S_shared']
    for key,value in dict(in_degree=0,out_degree=3,betweenness=0,closeness_out=4/9,harmonic_out=.5).items():close(s[key],value,'declared shared condition '+key)
    return checks


def condition_bundle(bundle):
    """Explicit extra capability-model fixture, NOT an automatic bridge output."""
    result=deepcopy(bundle);result['id']='explicit_shared_readiness_condition'
    from fdna.workflow_common import make_model
    nodes=[n['id'] for n in result['model']['nodes']];coordinators=[n for n,a in result['mapping']['capability_instances'].items() if a['role']=='coordination']
    network=dict(id=result['id'],nodes=nodes+['S_shared'],edges=[dict(feeder=e['feeder'],receiver=e['receiver']) for e in result['model']['edges']]+[dict(feeder='S_shared',receiver=c) for c in coordinators])
    oldlabels={n['id']:n['label'] for n in result['model']['nodes']};model=make_model(network)
    for n in model['nodes']:n['label']=oldlabels.get(n['id'],'C_shared共同可用条件（独立声明）')
    for e in model['edges']:e.update(alpha=.8 if e['feeder']=='S_shared' else .6,beta=10. if e['feeder']=='S_shared' else 80.)
    result['model']=model;result['basis']='Explicit common readiness root, not merged task products and not automatic converter output'
    result['mapping']['capability_instances']['S_shared']=dict(id='S_shared',subject='C_shared',role='coordination',label='共享成员共同可用条件',
        kind='explicit_shared_condition_fixture',chain_id=None,definition='synthetic common readiness SE; fixed task product definitions, no inferred coupling')
    result['mapping']['policies']['explicit_condition_fixture_not_automatic_bridge_output']=True
    for policy in result['mapping']['state_sharing']:policy.update(coupling='explicit S_shared root supplies a common readiness condition; task products remain distinct',condition_node='S_shared')
    for c in coordinators:result['mapping']['candidates'].append(dict(id='shared_'+c,feeder='S_shared',receiver=c,exported=True,status='approved_assumption',rationale='explicit synthetic common readiness condition, not a physical communication edge'))
    for row in result['scenarios']:row['node_values']['S_shared']=100.
    result['training_ranges']={n:{e['feeder']:[0.,100.] for e in model['edges'] if e['receiver']==n} for n in {e['receiver'] for e in model['edges']}}
    return result


def run(out):
    out=Path(out);require(not out.exists() or not any(out.iterdir()),'new/empty output directory required')
    doc=source_document();write_bundle(out/'source',{'source_document.json':dumps(doc)})
    captured=io.StringIO()
    with redirect_stdout(captured):code=design_cli(['run',str(out/'source/source_document.json'),'--output-dir',str(out/'design'),'--require-canonical'])
    require(code==0,'actual design/OWL run failed: '+captured.getvalue()[-2000:])
    report=json.loads((out/'design/design_report.json').read_text(encoding='utf8'))
    require(report['owl_reasoning']['status']=='passed' and report['rdf_validation']['ERROR']==report['rdf_validation']['WARN']==0,'OWL/RDF checks failed')
    chosen=[c for t in report['tasks'] for c in t['chains'] if c['id'] in report['network']['chains']]
    require(len(chosen)==3 and all(c['artifacts']['coordination']=='C_shared' for c in chosen),'selected plans do not actually share a coordinator')
    require(any(r['kind']=='resource_sharing' and 'C_shared' in r['artifacts'] for r in report['network']['relations']),'sharing not present in generated network')
    require(all(len(t['chains'])==2 for t in report['tasks']) and report['network_search']['feasible']==8,'expected 8 candidate networks')
    artifacts={a['id']:a for a in doc['artifacts']}
    for task in report['tasks']:
        for chain in task['chains']:
            metrics=[artifacts[a]['metrics'] for a in chain['artifacts'].values()]
            import math
            expected=dict(time=sum(m['duration_s'] for m in metrics),accuracy=math.prod(m['accuracy'] for m in metrics),cost=sum(m['cost']['value'] for m in metrics))
            require(all(abs(chain['metrics'][k]-v)<1e-12 for k,v in expected.items()),'independent metric mismatch')
            require(abs(chain['score']-(1. if chain['artifacts']['coordination']=='C_shared' else 0.))<1e-12,'independent two-candidate dominance score mismatch')
    # Independently check simultaneous capacity for every combination, not just the selected tuple.
    feasible=[]
    for combination in itertools.product(*(t['chains'] for t in report['tasks'])):
        counts={c:sum(x['artifacts']['coordination']==c for x in combination) for c in ('C_shared','C_alt')}
        if all(v<=3 for v in counts.values()):feasible.append(combination)
    require(len(feasible)==8,'independent capacity enumeration mismatch')
    best=sorted(feasible,key=lambda cs:(-sum(c['score'] for c in cs)/3,tuple(c['id'] for c in cs)))[0]
    require([c['id'] for c in best]==report['network']['chains'],'independent selection mismatch')
    mapping=register_simulated_mapping(report)
    for p in mapping['state_sharing']:p.update(coupling='same member, distinct task products; common availability held fixed in this converted model',resource_scope='three simultaneous reservations within declared capacity=3; no joint degradation implied')
    compile_bundle(report,mapping,out/'compiled')
    network,side=bridge(report,mapping);require(len(network['nodes'])==9 and len(network['edges'])==6,'unexpected automatic state merging or extra dependency')
    bundle,cfg=bundle_for_network(network,side);cfg.update(retained_fractions=[1.,.5,0.])
    base=analyze(direct_jobs(bundle),cfg,source_provenance());audit=verify(base)
    member=graph_analyze(member_graph(report));member_audit=graph_verify(member)
    conditioned=condition_bundle(bundle);newcfg=deepcopy(cfg);newcfg['path_sources'].append('S_shared')
    extra=analyze(direct_jobs(conditioned),newcfg,source_provenance());extra_audit=verify(extra)
    checks=check_hand_values(member,base['jobs'][0]['structure'],extra['jobs'][0]['structure'])
    require(len(base['jobs'][0]['structure']['graph_summary']['weak_components'])==3,'task products unexpectedly merged')
    require(len(extra['jobs'][0]['structure']['graph_summary']['weak_components'])==1,'explicit common condition not connected')
    responses=[r for r in extra['jobs'][0]['nodes_analysis']['records'] if r['id']=='S_shared' and r['fraction']==0]
    require(all(all(r['per_node_loss'][target]>0 for target in newcfg['targets']) for r in responses),'shared condition does not affect all tasks')
    capacity_probe=deepcopy(doc)
    next(a for a in capacity_probe['artifacts'] if a['id']=='C_shared')['capacity']=2
    write_bundle(out/'capacity_probe_source',{'source_document.json':dumps(capacity_probe)})
    with redirect_stdout(io.StringIO()):probe_code=design_cli(['run',str(out/'capacity_probe_source/source_document.json'),'--output-dir',str(out/'capacity_probe'),'--require-canonical'])
    require(probe_code==0,'capacity probe failed')
    probe=json.loads((out/'capacity_probe/design_report.json').read_text(encoding='utf8'))
    probe_chosen=[c for t in probe['tasks'] for c in t['chains'] if c['id'] in probe['network']['chains']]
    require(sum(c['artifacts']['coordination']=='C_shared' for c in probe_chosen)==2,'capacity=2 did not restrict sharing')
    write_bundle(out/'product_analysis',outputs(base,audit));write_bundle(out/'condition_analysis',outputs(extra,extra_audit))
    write_bundle(out/'member_structure',graph_outputs(member,member_audit))
    write_bundle(out/'inputs',{'product_input.json':dumps(bundle),'product_config.json':dumps(cfg),'condition_input.json':dumps(conditioned),'condition_config.json':dumps(newcfg)})
    summary=dict(status='passed',owl=report['owl_reasoning']['status'],rdf=report['rdf_validation'],source_sha256=digest(doc),
        selected=[dict(task=c['task'],members=c['artifacts']) for c in chosen],independent_feasible_combinations=8,
        member_graph=dict(nodes=7,edges=6,components=1,audit=member_audit),
        converted_capability_graph=dict(nodes=9,edges=6,components=3,shared_policies=side['state_sharing'],audit=audit),
        explicit_condition_fixture=dict(nodes=10,edges=9,components=1,automatic_bridge_output=False,audit=extra_audit),
        hand_checks=checks,shared_condition_responses=[dict(sample=r['sample'],loss=r['loss'],target_losses={t:r['per_node_loss'][t] for t in newcfg['targets']}) for r in responses],
        capacity2_selected=[dict(task=c['task'],coordinator=c['artifacts']['coordination']) for c in probe_chosen],
        finding='Member sharing is preserved as three distinct product states; common-condition capability modeling is explicit, not automatic merging.',
        limits='Synthetic fixture. No generic shared-condition compiler or joint physical-member degradation added; no empirical validity claim.')
    write_bundle(out/'summary',{'verification.json':dumps(summary)})
    return summary


def main():
    p=argparse.ArgumentParser();p.add_argument('--output-dir',type=Path,required=True);args=p.parse_args();print(dumps(run(args.output_dir)))


if __name__=='__main__':main()
