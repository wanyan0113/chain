"""Rebuild real selected-chain bridges and synthetic FDNA edge/path acceptance."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from design.engine import design
from fdna.bridge_intake import draft_mapping, compile_bundle
from fdna.equipment_bridge import bridge
from fdna.edge_analysis import analyze, default_config
from fdna.edge_analysis_io import direct_jobs, fitted_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.network_workflow import fit_network
from fdna.structure import digest
from fdna.workflow_common import dumps, make_model, settings, write_bundle


ROOT=Path(__file__).resolve().parents[1]


def register_simulated_mapping(report):
    mapping=draft_mapping(report)
    mapping['review_gate'].update(status='approved_assumption',reviewed_by='synthetic acceptance fixture generator',
                                 note='Explicit synthetic product assumptions for interface validation, not expert or empirical approval')
    for a in mapping['activities']:
        a.update(context='synthetic task-conditioned execution product',state_identity_reason='one product per task and execution step',
                 review_status='approved_assumption',review_note='Synthetic technical acceptance assumption')
        a['metric']['definition']='explicit simulated product quality in [0,1], unrelated to chain selection score'
    for s in mapping['state_sharing']:
        s.update(rationale='separate task/step output products',coupling='shared roots use same prescribed baseline; internal conditions and parameters fixed',
                 resource_scope='no resource competition or recovery simulation',review_status='approved_assumption',review_note='synthetic state contract')
    for r in mapping['reviews']:
        r.update(status='approved_assumption',rationale='explicit synthetic consumption of previous execution product; physical links remain checked')
    return mapping


def bundle_for_network(network, mapping=None):
    model=make_model(network)
    if mapping is not None:
        for node in model['nodes']:
            instance=mapping['capability_instances'][node['id']]
            node['label']=instance['label']+' / '+instance['subject']
    for e in model['edges']:e.update(alpha=.6,beta=80.)
    roots=sorted(set(network['nodes'])-{e['receiver'] for e in network['edges']})
    targets=sorted(set(network['nodes'])-{e['feeder'] for e in network['edges']})
    bundle=dict(id=network['id'],model=model,basis='Synthetic acceptance parameters alpha=.6 beta=80; fixed local conditions, not fitted real dependencies',
                data_kind='simulated',scenarios=[dict(id=f's{i}',basis='prespecified common root quality baseline',node_values={n:v for n in roots}) for i,v in enumerate((30.,70.))],
                training_ranges={n:{e['feeder']:[0.,100.] for e in network['edges'] if e['receiver']==n} for n in {e['receiver'] for e in network['edges']}})
    if mapping is not None:bundle['mapping']=mapping
    cfg=default_config({n:1. for n in targets},roots)
    cfg.update(weight_basis='explicit equal weights for demo task output products, selected graph terminal nodes',random_repetitions=3)
    return bundle,cfg


def run(output_dir):
    output_dir=Path(output_dir)
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError('验收目录须不存在或为空')
    results=[]
    provenance=source_provenance()
    for name,example in [('three_role','knowledge_driven_demo.json'),('ordered_steps','rift_multistep_demo.json')]:
        source=design(json.loads((ROOT/'design/examples'/example).read_text(encoding='utf8')))
        if source['status']!='complete':raise ValueError('上游成网未完成')
        approved=register_simulated_mapping(source)
        network,side=bridge(source,approved)
        case_dir=output_dir/name
        write_bundle(case_dir/'bridge_inputs',{'source_report.json':dumps(source),'mapping_draft.json':dumps(draft_mapping(source)),
                                             'mapping_approved_synthetic.json':dumps(approved)})
        compile_bundle(source,approved,case_dir/'compiled')
        bundle,config=bundle_for_network(network,side)
        report=analyze(direct_jobs(bundle),config,dict(**provenance,source_report_sha256=digest(source),integration_case=name))
        audit=verify(report)
        if name=='ordered_steps':
            selected=set(source['network']['chains'])
            lengths=[len(c['plan']['steps']) for t in source['tasks'] for c in t['chains'] if c['id'] in selected]
            if 4 not in lengths:raise ValueError('多环节案例未包含四环节链')
        else:lengths=[3]*len(source['network']['chains'])
        write_bundle(case_dir/'inputs',{'input.json':dumps(bundle),'config.json':dumps(config)})
        write_bundle(case_dir/'analysis',outputs(report,audit))
        results.append(dict(case=name,status=report['status'],nodes=len(network['nodes']),edges=len(network['edges']),
                            chain_lengths=lengths,audit=audit,linked_to_source=True))
    network=dict(id='multi_root_diamond',nodes=['A','X','B','C','T','U'],
                 edges=[dict(feeder=a,receiver=b) for a,b in [('A','B'),('X','B'),('A','C'),('B','T'),('C','T'),('B','U')]])
    bundle,config=bundle_for_network(network)
    report=analyze(direct_jobs(bundle),config,dict(**provenance,integration_case='generic_dag'))
    audit=verify(report)
    write_bundle(output_dir/'generic_dag/inputs',{'input.json':dumps(bundle),'config.json':dumps(config)})
    write_bundle(output_dir/'generic_dag/analysis',outputs(report,audit))
    results.append(dict(case='generic_dag',status=report['status'],nodes=6,edges=6,audit=audit,linked_to_source=False))
    # Freeze all three existing fitted model variants, then use the public report adapter.
    rows=[]
    for i in range(36):
        a=10+80*(i%9)/8;x=15+70*(i//9)/3
        b=40+.3*(a+x);c=40+.6*a;t=40+.3*(b+c);u=40+.6*b
        rows.append(dict(sample_id=f's{i:02}',base_case_id=f'b{i}',scenario_id='synthetic_fixed',fit_group='g',
                         split='holdout' if i%6==5 else 'train',node_values=dict(A=a,X=x,B=b,C=c,T=t,U=u)))
    fit_config=dict(input_role='observed',pool_scenarios=False,data_kind='simulated',
                    models={mode:settings(mode,['B','C','T','U'],starts=2,max_nfev=300,delta=0.) for mode in ('base','fixed_delta','free_delta')})
    fitted=fit_network(network,rows,fit_config)
    config.update(baseline_policy='evenly_spaced_holdout',baseline_count=2)
    report=analyze(fitted_jobs(fitted,rows),config,dict(**provenance,integration_case='frozen_fits'))
    audit=verify(report)
    write_bundle(output_dir/'frozen_fits/inputs',{'report.json':dumps(fitted),'samples.json':dumps(rows),'config.json':dumps(config)})
    write_bundle(output_dir/'frozen_fits/analysis',outputs(report,audit))
    results.append(dict(case='frozen_fits',status=report['status'],models=len(report['jobs']),audit=audit,linked_to_source=False))
    if any(r['status']!='complete' for r in results):raise ValueError('存在不能正式排名的验收案例，查看逐条结果')
    final=dict(status='passed',cases=results,data_kind='simulated',real_dependencies_verified=False)
    (output_dir/'验收汇总.json').write_text(dumps(final),encoding='utf8')
    return final


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir',type=Path,required=True)
    args=p.parse_args(argv)
    result=run(args.output_dir)
    print(dumps(result))
    return 0


if __name__=='__main__':raise SystemExit(main())
