"""Independent step-3 fixture: individual best chains compete for equipment."""
from copy import deepcopy
import json
from pathlib import Path

from .physical_chains_demo import inputs as chain_inputs
from task_flow.contracts import canonical_sha256

ROOT=Path(__file__).resolve().parents[1]


def inputs():
    chain=chain_inputs();source=['physical-optimization-step3-explicit-simulation']
    devices=chain['physical_input']['equipment']
    for p in ('equipment-multi','equipment-act'):
        backup=deepcopy(next(e for e in devices if e['id']==p));backup['id']=p+'-backup';backup['source_refs']=source;devices.append(backup)
    metrics=chain['config']['execution']['member_metrics']
    for metric in metrics:metric['accuracy']=.95
    for metric in list(metrics):
        backup=deepcopy(metric);backup.update(artifact=metric['artifact']+'-backup',duration_s=1.5,accuracy=.85,source_refs=source)
        backup['cost']['value']=2;metrics.append(backup)
    physical=['equipment-multi','equipment-multi-backup','equipment-act','equipment-act-backup'];links=[]
    for a in physical:
        for b in physical:
            links.append(dict(**{'from':a,'to':b},communicates=True,controls=True,
                distance=dict(value=0 if a==b else 1,unit='sim-distance'),max_distance=dict(value=10,unit='sim-distance'),
                latency_s=.2 if a==b else .1,source_refs=source,blocking_issue_ids=[]))
    chain['physical_links']=links;chain['task_starts']={t:0. for t in chain['task_starts']}
    # Each logical request uses its own declared object population. No unrelated
    # target's absent initial facts need to be guessed for this comparison.
    targets={t['id']:t['target'] for t in chain['physical_input']['tasks']}
    for job in chain['jobs']:
        job['catalog']['objects']['rift']=[targets[job['task_id']]]
        job['request']['catalog_sha256']=canonical_sha256(job['catalog'])
    policy=dict(mode='single_member_activity_accuracy',semantics='quality_score',
        definition='Use declared single-member activity accuracy as normalized stage output quality; fusion has no separate quality factor in this simulation.',
        evaluation_method='explicit-synthetic-single-activity-rubric-v1',population='two identical simulated task families in the source snapshot',
        comparison_scale_id='physical-step3-normalized-quality-v1',execution_conditions_description='Source-bound equipment and task facts; explicit serial member timing and declared transfers; no real device execution.',
        assumption='Designer-declared simulated quality scores. Serial multiplication is a comparison index, not an actual success probability.',
        origin='synthetic_assumption',source_refs=source,profiles=[])
    return dict(format_version='physical-optimization-input-1.0',chain_input=chain,quality_policy=policy,
        weights=dict(time=.3,accuracy=.4,cost=.3),max_network_nodes=10000,max_reference_combinations=1000)


if __name__=='__main__':
    path=ROOT/'data/physical_candidates/step3/input.json'
    if path.exists():raise ValueError('refusing to overwrite an existing case')
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(inputs(),ensure_ascii=False,indent=2)+'\n',encoding='utf8')
