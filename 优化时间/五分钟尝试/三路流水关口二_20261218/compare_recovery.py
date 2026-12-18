"""Explicit resume evidence; its elapsed time is not fresh-run performance."""
from pathlib import Path
import json
from compare_small import evidence, read, OUT

def main():
    baseline=evidence('small-pipeline-v2')
    resumed=evidence('small-recovery-v2b')
    root,commit,final,payload=resumed
    failed=read(OUT/'small-recovery-v2b/timing.json')
    completed=read(OUT/'small-recovery-v2b/resume-timing.json')
    assert failed['status']=='failed' and completed['status']=='completed'
    assert failed['fault_stage']=='task/T32/score' and completed['resume_test']
    assert commit['stages']['task/T32/score']['revision'].endswith('/r0002')
    for task in commit['experiment_definition']['tasks']:
        assert commit['stages'][f'task/{task}/native']['revision'].endswith('/r0001')
        for name in ('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json'):
            assert baseline[3](f'task/{task}/score',name)==payload(f'task/{task}/score',name)
        handoffs=payload(f'task/{task}/score','source_binding.json')['native_verification_handoff']
        assert handoffs and all(h['run_id']==commit['run_id'] and h['mode']=='reused_committed_native_verification' for h in handoffs)
    for name in ('selected_network.json','selected_chains.json','resource_scene.json','search_config.json','capacity_audit.json','index.json','verification.json'):
        assert baseline[3]('joint_network',name)==payload('joint_network',name)
    journals=list((root/'stages').rglob('*.process.json'))
    assert journals
    for path in journals:
        row=read(path)
        assert row['state']=='quiescent' and row['active_processes']==0
    result=dict(status='passed',run_id=commit['run_id'],failed_stage_new_revision='r0002',
        native_revisions_preserved=True,business_equal=True,current_run_handoffs=True,
        quiescent_process_journals=len(journals),resume_not_fresh_timing=True)
    (OUT/'recovery-comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
