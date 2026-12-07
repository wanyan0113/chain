"""Fresh fifteen-entity planning and reviewed capability-state analysis.

The resume flag only continues this script's fresh upstream checkpoints. It
never imports the archived November optimization as the current run.
"""
import argparse
from collections import Counter
from contextlib import redirect_stdout
import io
import json
from pathlib import Path

from task_flow.team_feasibility import main as feasibility_cli
from task_flow.team_optimization import main as optimization_cli
from fdna.team_selected_bridge import selected_team_report
from fdna.capability_state_bridge import draft, model_template
from fdna.bridge_intake import compile_bundle
from fdna.equipment_bridge import bridge
from fdna.edge_analysis import analyze, default_config
from fdna.edge_analysis_io import direct_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'formation_generator/selected_small_case/declared_work_inputs'


def require(ok,message):
    if not ok:raise ValueError(message)


def run(out, resume=False):
    out=Path(out)
    require(resume or not out.exists(),'choose a new output directory or explicitly resume fresh checkpoints')
    source_path=out/'feasibility/team_report.json'
    optimized_path=out/'optimization/team_optimization.json'
    if not (resume and source_path.exists()):
        args=[]
        for name in ('jobs','scene','mapping','config'):args+=['--'+name,str(BASE/(name+'.json'))]
        with redirect_stdout(io.StringIO()):
            require(feasibility_cli(args+['--output-dir',str(source_path.parent)])==0,'fresh feasibility failed')
    if not (resume and optimized_path.exists()):
        with redirect_stdout(io.StringIO()):
            require(optimization_cli(['--source-report',str(source_path),'--output-dir',str(optimized_path.parent)])==0,'fresh optimization failed')
    original=json.loads(optimized_path.read_text(encoding='utf8'))
    source=json.loads(source_path.read_text(encoding='utf8'))
    require(digest(original['source_report'])==digest(source),'upstream checkpoint binding changed')
    require(all(a['owl_reasoning']['status']=='passed' for a in source['analyses']),'OWL reasoning failed')
    report=selected_team_report(original,capability_evidence=True)
    mapping=draft(report,'fifteen-declared-work-scenario')
    write_bundle(out/'draft',{'mapping.json':dumps(mapping)})
    mapping['review_gate'].update(status='approved_assumption',reviewed_by='repository synthetic-case experiment',
        note='One ability state per scenario/member/canonical URI. Adjacent selected steps use explicit synthetic capability-support assumptions; no empirical approval claimed.')
    for n in mapping['states']:
        n.update(review_status='approved_assumption',review_note='Synthetic capability realization state; not task product quality or member capacity.',
                 metric=dict(definition='simulated capability realization in this scenario',raw_range=[0,1],direction='higher_is_better',normalization='100*x'))
    for e in mapping['reviews']:
        e.update(status='approved_assumption',rationale='Synthetic support dependency from preceding required capability to next required capability; selected direct communication is independently verified, causal strength is assumed.')
    compile_bundle(report,mapping,out/'compiled')
    network,side=bridge(report,mapping);model=model_template(network,side)
    require(all(e['alpha'] is None and e['beta'] is None for e in model['edges']),'compiler invented parameters')
    for e in model['edges']:e.update(alpha=.6,beta=80.)
    roots=sorted(set(network['nodes'])-{e['receiver'] for e in network['edges']})
    targets={n:1. for n,s in side['capability_instances'].items() if s['role']=='manifestation'}
    bundle=dict(id='fifteen_member_capabilities',model=model,mapping=side,data_kind='simulated',
                basis='Fresh OWL/planning/optimization; explicitly simulated alpha=.6 beta=80 and root SE30/70. Chain quality and score are not SE.',
                scenarios=[dict(id='baseline-'+str(v),basis='synthetic root capability SE',node_values={n:float(v) for n in roots}) for v in (30,70)],
                training_ranges={n:{e['feeder']:[0.,100.] for e in model['edges'] if e['receiver']==n} for n in {e['receiver'] for e in model['edges']}})
    cfg=default_config(targets,roots)
    result=analyze(direct_jobs(bundle),cfg,dict(**source_provenance(),source_team_report_sha256=digest(original)))
    audit=verify(result);require(result['status']=='complete','no common valid baseline')
    structure=result['jobs'][0]['structure']
    require((len(network['nodes']),len(network['edges']),len(structure['graph_summary']['weak_components']))==(9,6,3),'unexpected fifteen topology')
    for node in structure['nodes']:
        role=side['capability_instances'][node['id']]['role']
        expected={'insight':(0,1,0),'coordination':(1,1,1),'manifestation':(1,0,0)}[role]
        require((node['in_degree'],node['out_degree'],node['betweenness'])==expected,'hand-check centrality mismatch')
        ci,co={'insight':(0,1/6),'coordination':(1/8,1/8),'manifestation':(1/6,0)}[role]
        require(abs(node['closeness_in']-ci)<1e-10 and abs(node['closeness_out']-co)<1e-10,'hand-check closeness mismatch')
    archived=json.loads((ROOT/'formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json').read_text(encoding='utf8'))
    comparison=dict(selected_matches_archive=original['selected_candidate_ids']==archived['selected_candidate_ids'],
                    score_difference=original['network']['score']-archived['network']['score'])
    summary=dict(status='passed',upstream_mode='fresh_OWL_flow_search_member_selection_network_optimization',
                 candidate_counts=dict(Counter(c['task'] for c in source['candidates'].values())),
                 feasible_networks=len(source['feasible_networks']),ontology=[dict(task=a['task_id'],status=a['owl_reasoning']['status']) for a in source['analyses']],
                 upstream_verification=original['independent_verification'],network=original['network'],comparison=comparison,
                 source_team_report_sha256=digest(original),node_identity='scenario_member_capability',nodes=9,edges=6,components=3,
                 selected_stages=[dict(task=t['task'],steps=c['plan']['steps']) for t in report['tasks'] for c in t['chains']],
                 fdna_verification=audit,hand_structure_checks='all nine nodes: in/out degree, betweenness, upstream/downstream closeness',
                 limitations='Synthetic SE and dependency parameters; disconnected symmetric chains. No threshold cascade, duration critical path, actual success probability or empirical bottleneck confirmation.')
    write_bundle(out/'inputs',{'input.json':dumps(bundle),'config.json':dumps(cfg),'mapping.json':dumps(mapping),'selected_plan.json':dumps(report)})
    write_bundle(out/'analysis',outputs(result,audit))
    write_bundle(out/'summary',{'verification.json':dumps(summary)})
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--resume',action='store_true');a=p.parse_args();print(dumps(run(a.output_dir,a.resume)))
