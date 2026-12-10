"""Reproducible literature-adaptation acceptance on actual UI example inputs."""
from datetime import datetime
from pathlib import Path
import json

from excel_entry.edge_analysis_lab import example
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs,outputs,source_provenance
from fdna.edge_analysis_verify import verify
from fdna.workflow_common import dumps,write_bundle


def main():
    root=Path(__file__).resolve().parents[1]
    directory=root/'generated'/('route-method-acceptance-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    summary={}
    for name in ('selected','differentiated','capabilities','route_validation'):
        request=example(name)['request'];report=analyze(direct_jobs(request['input']),request['config'],source_provenance());audit=verify(report)
        route=report['jobs'][0]['route_criticality']
        assert audit['status']=='passed' and audit['route_criticality'][0]['status']=='passed'
        if name in ('selected','differentiated'):
            assert all(abs(n['score']-1/3)<1e-12 for n in route['node_rankings'])
            assert all(abs(n['deletion_loss']-1/3)<1e-12 for n in route['node_rankings'])
        if name=='capabilities':
            node_labels={n['id']:n['label'] for n in request['input']['model']['nodes']}
            assert node_labels[route['node_rankings'][0]['id']].startswith('C_shared')
            assert route['route_scope']=='task_bound' and len(route['routes'])==3
            assert abs(route['node_rankings'][0]['score']-1)<1e-12
            assert all(abs(n['score']-1/3)<1e-12 and abs(n['deletion_loss']-1/3)<1e-12 for n in route['node_rankings'][1:])
        if name=='route_validation':
            assert route['node_rankings'][0]['id']=='C'
            assert abs(route['baseline_effectiveness']-.801792)<1e-12
        summary[name]=dict(mode=route['mode'],routes=len(route['routes']),baseline_reachability=route['baseline_effectiveness'],node_rankings=route['node_rankings'],audit=audit['route_criticality'][0])
        write_bundle(directory/name,outputs(report,audit))
    directory.joinpath('acceptance.json').write_text(dumps(summary),encoding='utf8')
    print(json.dumps(dict(status='passed',output=str(directory),cases=list(summary)),ensure_ascii=False))


if __name__=='__main__':main()
