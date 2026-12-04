"""Replay generated design cases and the archived fifteen-entity selected plan."""
import argparse
import hashlib
import json
from pathlib import Path

from fdna.bridge_intake import compile_bundle
from fdna.equipment_bridge import bridge
from fdna.team_selected_bridge import selected_team_report
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from workflow_tools.verify_edge_path_analysis import run, register_simulated_mapping, bundle_for_network, ROOT


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--team-report',type=Path,required=True)
    args=parser.parse_args(argv)
    # Re-executes ontology reasoning and generation for three-role and ordered
    # examples, then independent scalar checks for generic and fitted models.
    integration=run(args.output_dir)
    raw=args.team_report.read_bytes();original=json.loads(raw)
    selected=selected_team_report(original)
    mapping=register_simulated_mapping(selected)
    mapping['review_gate']['note']='Explicit synthetic product-consumption assumptions on an actual generated selected plan; not expert or empirical approval'
    network,sidecar=bridge(selected,mapping)
    directory=args.output_dir/'selected_fifteen_entity_case'
    compile_bundle(selected,mapping,directory/'compiled')
    bundle,config=bundle_for_network(network,sidecar)
    report=analyze(direct_jobs(bundle),config,dict(**source_provenance(),source_team_file_sha256=hashlib.sha256(raw).hexdigest(),source_team_report_sha256=digest(original)))
    audit=verify(report)
    if report['status']!='complete':raise ValueError('实际已选计划分析没有共同有效基准')
    write_bundle(directory/'inputs',{'input.json':dumps(bundle),'config.json':dumps(config),
                                   'selected_plan.json':dumps(selected),'mapping_synthetic.json':dumps(mapping)})
    write_bundle(directory/'analysis',outputs(report,audit))
    data=report['jobs'][0]['nodes_analysis']
    selected_stages=[dict(task=t['task'],chain=c['id'],steps=c['plan']['steps']) for t in selected['tasks'] for c in t['chains']]
    summary=dict(status='passed',source_report=str(args.team_report),source_file_sha256=hashlib.sha256(raw).hexdigest(),
                 upstream_verification=selected['provenance']['source_verification'],knowledge_engine=selected['provenance']['knowledge_engine'],
                 upstream_mode='archived_generated_report_independently_reverified; not a fresh full optimization run',
                 selected_stages=selected_stages,nodes=len(network['nodes']),edges=len(network['edges']),audit=audit,
                 node_ranking=[r for r in data['rankings'] if r['fraction']==config['primary_fraction']],
                 common_baselines=data['common_baselines'],node_edge_common_baselines=data['node_edge_common_baselines'],
                 other_cases=integration,data_kind='simulated',
                 limitation='Actual repository-generated member plan and original ontology evidence; product mappings, FDNA coefficients and SE baselines are explicit synthetic assumptions, not measured business validation.')
    write_bundle(args.output_dir/'summary',{'节点与业务案例验收.json':dumps(summary)})
    print(dumps(summary))
    return 0


if __name__=='__main__':raise SystemExit(main())
