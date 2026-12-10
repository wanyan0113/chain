"""Single-parameter simulated control, preserving the original fifteen case."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile

from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.graph_analysis import analyze as graph, from_model
from fdna.workflow_common import dumps, write_bundle

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/fdna/fifteen_capability_states'
DEST=ROOT/'data/fdna/fifteen_differentiated'


def inputs():
    bundle=json.loads((BASE/'input.json').read_text(encoding='utf8'))
    config=json.loads((BASE/'config.json').read_text(encoding='utf8'))
    bundle=deepcopy(bundle)
    bundle['id']='fifteen_differentiated'
    bundle['basis']+='; single-parameter simulated control: D132 -> A134 alpha 0.6 -> 0.9; not an observed equipment difference'
    labels={n['id']:n['label'].split(' · ')[0] for n in bundle['model']['nodes']}
    changed=[e for e in bundle['model']['edges'] if labels[e['feeder']]=='D132' and labels[e['receiver']]=='A134']
    assert len(changed)==1 and changed[0]['alpha']==.6
    changed[0]['alpha']=.9
    return bundle,config


def run():
    original=(BASE/'input.json').read_bytes()
    bundle,config=inputs()
    DEST.mkdir(parents=True,exist_ok=True)
    for name,value in [('input.json',bundle),('config.json',config)]:
        target=DEST/name
        if target.exists():assert json.loads(target.read_text(encoding='utf8'))==value
        else:target.write_text(dumps(value),encoding='utf8')
    original_bundle=json.loads(original)
    original_jobs=direct_jobs(original_bundle)
    jobs=direct_jobs(bundle)
    result=analyze(jobs,config,source_provenance())
    audit=verify(result)
    assert audit['status']=='passed',audit
    new_graph=graph(from_model(jobs[0]['model']))
    old_graph=graph(from_model(original_jobs[0]['model']))
    assert new_graph['nodes']==old_graph['nodes']
    j=result['jobs'][0]
    nodes={n['id']:n['label'].split(' · ')[0] for n in bundle['model']['nodes']}
    rows=[dict(member=nodes[r['id']],mean_loss=r['mean_loss']) for r in j['nodes_analysis']['rankings'] if r['fraction']==0]
    expected={'D101':.14,'D33':.14,'D132':.21,'R95':.06,'R33':.06,'R87':.09,'A68':.82/3,'A112':.82/3,'A134':.73/3}
    for row in rows:assert abs(row['mean_loss']-expected[row['member']])<1e-10,row
    edges=[dict(feeder=nodes[r['feeder']],receiver=nodes[r['receiver']],mean_loss=r['mean_loss']) for r in j['edges']['rankings'] if r['fraction']==0]
    for row in edges:
        expected_loss=(.21 if row['feeder']=='D132' else .09 if row['feeder']=='R87' else .14 if row['feeder'].startswith('D') else .06)
        assert abs(row['mean_loss']-expected_loss)<1e-10,row
    summary=dict(status='passed',changed_edge='D132 -> A134',alpha_before=.6,alpha_after=.9,
                 original_input_sha256=hashlib.sha256(original).hexdigest(),graph_unchanged=True,
                 nodes=rows,edges=edges,verification=audit,
                 manual_check='D132=40+0.6*r; A134=10+0.9*D132=46+0.54*r; r=30/70; beta=80 never binds here')
    assert (BASE/'input.json').read_bytes()==original
    evidence=ROOT/'generated/fifteen_differentiated'
    evidence.mkdir(parents=True,exist_ok=True)
    analysis_dir=Path(tempfile.mkdtemp(prefix='analysis-',dir=evidence))
    write_bundle(analysis_dir,outputs(result,audit))
    summary['analysis_directory']=str(analysis_dir.relative_to(ROOT))
    (evidence/'verification.json').write_text(dumps(summary),encoding='utf8')
    print(dumps(summary))


if __name__=='__main__':run()
