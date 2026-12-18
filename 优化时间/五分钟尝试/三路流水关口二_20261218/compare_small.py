"""Post-clock equivalence and durable-event checks, no formation recomputation."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[3];OUT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT))
from experiments.pipeline_gate1 import replay_events
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def evidence(label):
    spec=read(OUT/label/'experiment.json');root=Path(spec['run']);commit=read(root/'commit.json');final=read(root/commit['final']['path'])
    assert len(final['stages'])==8 and final['execution_integrity']['evidence_verified'] and not final['execution_integrity']['blockers']
    assert final['research_conclusion']['requested_scope']=='through_joint_network'
    def payload(stage,name):return read(root/commit['stages'][stage]['revision']/'payload'/name)
    return root,commit,final,payload
def main():
    first,second='small-batch-v2','small-pipeline-v2';a,b=evidence(first),evidence(second);counts={}
    assert read(OUT/first/'native-inputs.json')==read(OUT/second/'native-inputs.json')
    for task in a[1]['experiment_definition']['tasks']:
        native=[e[3](f'task/{task}/native','team_report.json') for e in (a,b)]
        assert native[0]['input_snapshot']==native[1]['input_snapshot']
        assert list(native[0]['candidates'])==list(native[1]['candidates']) and native[0]['candidates']==native[1]['candidates']
        counts[task]=len(native[0]['candidates'])
        for name in ('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json'):
            assert a[3](f'task/{task}/score',name)==b[3](f'task/{task}/score',name)
        for _,commit,final,payload in (a,b):
            assert all(r['mode']=='executed' for r in final['timing']['stages'])
            handoff=payload(f'task/{task}/score','source_binding.json')['native_verification_handoff']
            assert handoff and all(h['mode']=='reused_committed_native_verification' and h['run_id']==commit['run_id'] for h in handoff)
    assert counts=={'T14':56,'T32':60,'T36':28}
    for name in ('selected_network.json','selected_chains.json','resource_scene.json','search_config.json','capacity_audit.json','index.json','verification.json'):
        assert a[3]('joint_network',name)==b[3]('joint_network',name)
    assert b[3]('joint_network','capacity_audit.json')['resource_model']=='existing_reservations'
    summaries=list(b[0].glob('pipeline-summary-*.json'));assert len(summaries)==1;summary=read(summaries[0]);assert summary['event_replay']=='passed'
    events=[json.loads(line) for line in (b[0]/summary['events_file']).read_text(encoding='utf-8').splitlines()]
    replay_events(events)
    resources=[]
    for label in (first,second):
        observation=read(OUT/label/'controller-resources.json');samples=observation['samples'];assert samples and not observation['errors']
        resources.append(dict(label=label,samples=len(samples),minimum_available_physical_gib=min(r['available_physical_bytes'] for r in samples)/1024**3,
            maximum_sampled_tree_working_set_mib=max(r['sampled_tree_working_set_bytes'] for r in samples)/1024**2,
            maximum_sampled_tree_private_commit_mib=max(r['sampled_tree_private_commit_bytes'] for r in samples)/1024**2,
            sampled_process_names=sorted({p['name'] for r in samples for p in r['processes']})))
    result=dict(status='passed',tasks=counts,candidates=144,ordinary_batch_pipeline_business_equal=True,all_handoffs_current_run=True,
        input_bytes_equal=True,stages=8,old_timing=read(OUT/first/'timing.json'),pipeline_timing=read(OUT/second/'timing.json'),
        resource_observations=resources,events=len(events),event_io_seconds=summary['event_io_seconds'],event_replay='passed',
        limits='One ordinary pair for functional acceptance, not stability evidence or fifteen-task speedup.')
    (OUT/'small-comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
