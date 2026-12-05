"""Fresh OWL -> selected three-task branched/merged product DAG -> all analyses."""
import argparse
from contextlib import redirect_stdout
import io
import itertools
import json
import math
from pathlib import Path

from design.__main__ import main as design_cli
from fdna.bridge_intake import draft_bundle, compile_bundle, inspect_mapping
from fdna.equipment_bridge import bridge
from fdna.edge_analysis import analyze, reachable
from fdna.edge_analysis_io import direct_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.workflow_common import dumps, write_bundle
from fdna.structure import digest
from workflow_tools.confluence_case import product_mapping, fdna_input

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'data/fdna/three_task_confluence/source_document.json'


def require(ok,message):
    if not ok:raise ValueError(message)


def verify_selection(document,report):
    """Independent small-network enumeration and metric arithmetic."""
    require(report['owl_reasoning']['status']=='passed','OWL reasoning failed')
    require(report['rdf_validation']['ERROR']==report['rdf_validation']['WARN']==0,'canonical RDF validation failed')
    require(len(report['tasks'])==3 and all(len(t['chains'])==2 for t in report['tasks']),'expected two generated chains per task')
    artifacts={a['id']:a for a in document['artifacts']};tasks={t['id']:t for t in document['tasks']};scored={}
    for task in report['tasks']:
        require(all(task['required_capabilities'][role] for role in ('insight','coordination','manifestation')),'OWL requirements missing')
        for chain in task['chains']:
            metrics=[artifacts[a]['metrics'] for a in chain['artifacts'].values()]
            expected=dict(time=sum(m['duration_s'] for m in metrics),accuracy=math.prod(m['accuracy'] for m in metrics),cost=sum(m['cost']['value'] for m in metrics))
            for key,value in expected.items():require(abs(value-chain['metrics'][key])<1e-12,'chain metric mismatch')
            require(chain['start_s']==tasks[task['task']]['start_s'] and chain['end_s']==chain['start_s']+expected['time'],'execution interval mismatch')
            require(all(artifacts[a]['attributes']['phase']==tasks[task['task']]['attributes']['phase'] for a in chain['artifacts'].values()),'member phase rule mismatch')
            score=0.
            for metric,weight in document['weights'].items():
                values=[c['metrics'][metric] for c in task['chains']];low,high=min(values),max(values)
                normalized=.5 if high==low else (expected[metric]-low)/(high-low)
                if metric in ('time','cost') and high!=low:normalized=1-normalized
                score+=weight*normalized
            require(abs(score-chain['score'])<1e-12,'chain score mismatch');scored[chain['id']]=score
    feasible=[]
    for chosen in itertools.product(*(t['chains'] for t in report['tasks'])):
        selected={c['task']:c for c in chosen}
        if any(selected[d['after']]['start_s']<selected[d['before']]['end_s']+d['gap_s'] for d in document['dependencies']):continue
        resource_ok=True
        for member,artifact in artifacts.items():
            uses=[c for c in chosen if member in c['artifacts'].values()]
            events=sorted([(c['start_s'],1) for c in uses]+[(c['end_s']+artifact['cooldown_s'],-1) for c in uses])
            active=0
            for _,delta in events:
                active+=delta
                if active>artifact['capacity']:resource_ok=False
            if artifact['consumable'] and len(uses)>artifact['inventory']:resource_ok=False
        if not resource_ok:continue
        feasible.append((sum(scored[c['id']] for c in chosen)/3,tuple(c['id'] for c in chosen)))
    best=sorted(feasible,key=lambda item:(-item[0],item[1]))[0]
    require(best[1]==tuple(report['network']['chains']),'selected network differs from independent optimum')
    require(len(feasible)==report['network_search']['feasible']==8,'independent network count mismatch')
    return dict(status='passed',candidate_counts={t['task']:len(t['chains']) for t in report['tasks']},reference_combinations=8,reference_feasible=len(feasible),reference_best_score=best[0])


def run(output_dir):
    output_dir=Path(output_dir)
    require(not output_dir.exists() or not any(output_dir.iterdir()),'output directory must be new or empty')
    document=json.loads(FIXTURE.read_text(encoding='utf8'))
    capture=io.StringIO()
    with redirect_stdout(capture):code=design_cli(['run',str(FIXTURE),'--output-dir',str(output_dir/'design'),'--require-canonical'])
    require(code==0,'design CLI failed: '+capture.getvalue()[-3000:])
    report=json.loads((output_dir/'design/design_report.json').read_text(encoding='utf8'))
    selection=verify_selection(document,report)
    draft_bundle(report,output_dir/'mapping_draft')
    mapping,slots=product_mapping(report,document)
    blocked=inspect_mapping(report,mapping)
    require(blocked['status']=='blocked','cross-chain mapping unexpectedly accepted without source contract input')
    compile_bundle(report,mapping,output_dir/'compiled',source_document=document)
    network,side=bridge(report,mapping,source_document=document)
    bundle,config=fdna_input(network,side)
    result=analyze(direct_jobs(bundle),config,dict(**source_provenance(),source_document_sha256=digest(document),source_design_report_sha256=digest(report)))
    audit=verify(result);job=result['jobs'][0];structure=job['structure']
    require(result['status']=='complete' and result['path_status']=='complete','analysis incomplete')
    require(len(network['nodes'])==9 and len(network['edges'])==9,'expected 9 nodes and 9 edges')
    require(len(structure['graph_summary']['weak_components'])==1,'capability graph is still disconnected')
    branch=slots['T1','manifestation']['id'];merge=slots['T3','coordination']['id']
    require(sum(e['feeder']==branch for e in network['edges'])==2,'expected genuine branch at completed T1 product')
    require(sum(e['receiver']==merge for e in network['edges'])==3,'expected convergence of own observation plus T1 and T2 products')
    require(slots['T3','manifestation']['id'] in reachable(job['model_snapshot']['model'],branch),'cross-task propagation unreachable')
    task2=slots['T2','manifestation']['id'];task3=slots['T3','manifestation']['id']
    branch_responses=[r for r in job['nodes_analysis']['records'] if r['id']==branch and r['fraction']==0]
    require(len(branch_responses)==3 and all(r['valid'] and r['per_node_loss'][task2]>0 and r['per_node_loss'][task3]>0 for r in branch_responses),
            'branch degradation did not actually affect both downstream task products')
    direct_responses=[r for r in job['edges']['records'] if r['changes']==[[branch,merge,0.]]]
    require(len(direct_responses)==3 and all(r['valid'] and r['per_target'][task3]['loss']>0 for r in direct_responses),
            'declared cross-task delivery edge has no verified finite response')
    write_bundle(output_dir/'inputs',{'input.json':dumps(bundle),'config.json':dumps(config),'source_document.json':dumps(document),'mapping.json':dumps(mapping)})
    write_bundle(output_dir/'analysis',outputs(result,audit))
    primary=[r for r in job['nodes_analysis']['rankings'] if r['fraction']==0]
    summary=dict(status='passed',data_kind='simulated',source_document_sha256=digest(document),source_report_sha256=digest(report),
                 owl=dict(engine=report['owl_reasoning']['engine'],status=report['owl_reasoning']['status']),rdf_validation=report['rdf_validation'],selection=selection,
                 inferred_requirements={t['task']:t['required_capabilities'] for t in report['tasks']},
                 network_relations=report['network']['relations'],selected=[dict(task=t['task'],chain=c['id'],members=c['artifacts']) for t in report['tasks'] for c in t['chains'] if c['id'] in report['network']['chains']],
                 capability_graph=dict(nodes=9,edges=9,weak_components=1,branch_node=branch,merge_node=merge,
                                       cross_chain_edges=[c for c in side['candidates'] if c.get('cross_chain_evidence')]),
                 audit=audit,computation=result['computation'],path_count=len(job['paths']['paths']),
                 branch_propagation=[dict(sample=r['sample'],whole_network_loss=r['loss'],task2_SE_loss=r['per_node_loss'][task2],task3_SE_loss=r['per_node_loss'][task3]) for r in branch_responses],
                 direct_cross_edge_responses=direct_responses,
                 node_primary_ranking=primary,edge_primary_ranking=[r for r in job['edges']['rankings'] if r['fraction']==0],
                 mandatory_source_contract_without_document=blocked,
                 limitation='Fresh actual OWL and generated optimization; product delivery, FDNA coefficients and SE are explicitly simulated, not empirical causality.')
    write_bundle(output_dir/'summary',{'verification.json':dumps(summary)})
    return summary


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',type=Path,required=True);args=p.parse_args(argv)
    print(dumps(run(args.output_dir)))
    return 0


if __name__=='__main__':raise SystemExit(main())
