"""Fresh shared-member design -> reviewed member/capability graph -> all analysis."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path

from design.__main__ import main as design_cli
from fdna.capability_state_bridge import draft,model_template,node_id
from fdna.bridge_intake import compile_bundle,inspect_mapping
from fdna.equipment_bridge import bridge
from fdna.edge_analysis import analyze,default_config
from fdna.edge_analysis_io import direct_jobs,outputs,source_provenance
from fdna.edge_analysis_verify import verify
from fdna.structure import digest
from fdna.workflow_common import dumps,write_bundle
from workflow_tools.verify_shared_coordinator import source_document


def require(ok,message):
    if not ok:raise ValueError(message)


def run(out):
    out=Path(out);require(not out.exists() or not any(out.iterdir()),'new or empty output directory required')
    doc=source_document();write_bundle(out/'source',{'source_document.json':dumps(doc)})
    with redirect_stdout(io.StringIO()):code=design_cli(['run',str(out/'source/source_document.json'),'--output-dir',str(out/'design'),'--require-canonical'])
    require(code==0,'fresh design CLI failed')
    report=json.loads((out/'design/design_report.json').read_text(encoding='utf8'))
    require(report['owl_reasoning']['status']=='passed' and report['rdf_validation']['ERROR']==report['rdf_validation']['WARN']==0,'OWL/RDF verification failed')
    selected=[c for t in report['tasks'] for c in t['chains'] if c['id'] in report['network']['chains']]
    require(len(selected)==3 and all(c['artifacts']['coordination']=='C_shared' for c in selected),'selected network not actually shared')
    mapping=draft(report,'shared-coordinator-same-scene')
    write_bundle(out/'draft',{'mapping_draft.json':dumps(mapping),'preflight.json':dumps(inspect_mapping(report,mapping))})
    mapping['review_gate'].update(status='approved_assumption',reviewed_by='synthetic capability-state fixture author',
        note='One SE per scenario/member/canonical ability. Approved unique feeder union jointly determines the shared capability; no task multiplicity weights, no whole-member failure.')
    for state in mapping['states']:
        state.update(review_status='approved_assumption',review_note='explicit synthetic ability state, shared across task references',
                     metric=dict(definition='simulated degree of capability realization in this analysis scene, not task product quality or resource capacity',raw_range=[0,1],direction='higher_is_better',normalization='100*x'))
    for rule in mapping['reviews']:rule.update(status='approved_assumption',rationale='explicit synthetic capability support; observations jointly support one coordination capability and that state supports three manifestation capabilities')
    compile_bundle(report,mapping,out/'compiled')
    network,side=bridge(report,mapping);model=model_template(network,side)
    # Only the experiment fixture supplies numeric parameters; the compiler does not.
    require(all(e['alpha'] is None and e['beta'] is None for e in model['edges']),'compiler invented parameters')
    for e in model['edges']:e.update(alpha=.6,beta=80.)
    roots=sorted(set(network['nodes'])-{e['receiver'] for e in network['edges']})
    targets={n:1. for n,state in side['capability_instances'].items() if state['role']=='manifestation'}
    bundle=dict(id='shared_member_capability_state',model=model,mapping=side,data_kind='simulated',basis='explicit simulated parameters alpha=.6 beta=80; one shared ability state, no use of chain score as SE',
                scenarios=[dict(id='baseline-'+str(i),basis='explicit simulated root ability SE',node_values={n:v for n in roots}) for i,v in enumerate((30.,70.))],
                training_ranges={n:{e['feeder']:[0.,100.] for e in model['edges'] if e['receiver']==n} for n in {e['receiver'] for e in model['edges']}})
    cfg=default_config(targets,roots);cfg.update(weight_basis='explicit equal priorities for the three final manifestation capability states',random_repetitions=3)
    result=analyze(direct_jobs(bundle),cfg,dict(**source_provenance(),source_document_sha256=digest(doc),source_report_sha256=digest(report)))
    audit=verify(result);job=result['jobs'][0];structure=job['structure']
    shared=next(n for n,s in side['capability_instances'].items() if s['subject']=='C_shared')
    require(len(network['nodes'])==7 and len(network['edges'])==6 and len(structure['graph_summary']['weak_components'])==1,'capability conversion did not merge shared ability correctly')
    require(len(side['capability_instances'][shared]['task_references'])==3,'task references lost')
    values=next(n for n in structure['nodes'] if n['id']==shared)
    for k,v in dict(in_degree=3,out_degree=3,betweenness=9,betweenness_normalized=.3,closeness_in=.5,closeness_out=.5).items():require(abs(values[k]-v)<1e-10,'hand centrality mismatch '+k)
    responses=[r for r in job['nodes_analysis']['records'] if r['id']==shared and r['fraction']==0]
    require(len(responses)==2 and all(r['valid'] and all(r['per_node_loss'][n]>0 for n in targets) for r in responses),'shared ability degradation does not affect all dependent tasks')
    write_bundle(out/'inputs',{'input.json':dumps(bundle),'config.json':dumps(cfg),'mapping.json':dumps(mapping)})
    write_bundle(out/'analysis',outputs(result,audit))
    summary=dict(status='passed',node_identity='scenario_member_capability',scenario=mapping['scenario'],source_report_sha256=digest(report),source_document_sha256=digest(doc),
                 owl=report['owl_reasoning']['status'],rdf=report['rdf_validation'],nodes=7,edges=6,components=1,shared_node=side['capability_instances'][shared],
                 shared_structural_values=values,task_references=side['task_references'],audit=audit,
                 shared_degradation=[dict(sample=r['sample'],loss=r['loss'],downstream_SE_loss={n:r['per_node_loss'][n] for n in targets}) for r in responses],
                 limits='Explicit shared-ability dependency and unique-feeder aggregation assumptions; synthetic parameters/SE. No entire-member failure or simultaneous multiple-member stage.')
    write_bundle(out/'summary',{'verification.json':dumps(summary)})
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output-dir',type=Path,required=True);args=p.parse_args();print(dumps(run(args.output_dir)))
