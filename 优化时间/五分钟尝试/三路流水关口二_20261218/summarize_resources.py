"""Observed samples and controller intervals, never theoretical savings."""
from pathlib import Path
import json
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def main():
    rows=[]
    for label in ('fifteen-batch-v2','fifteen-pipeline-v2'):
        spec=read(OUT/label/'experiment.json');root=Path(spec['run']);commit=read(root/'commit.json')
        final=read(root/commit['final']['path']);stages=final['timing']['stages']
        samples=read(OUT/label/'controller-resources.json');assert samples['samples'] and not samples['errors']
        observed=samples['samples'];writes=read(root/'authority-write-timing.json')['rows']
        action=[s for s in stages if s['stage'].startswith('task/')]
        row=dict(label=label,continuous_seconds=read(OUT/label/'timing.json')['continuous_wall_seconds'],
            task_action_worker_seconds=sum(s.get('action_wall_seconds',0) for s in action),
            task_stage_span_seconds=max(s['end_offset_seconds'] for s in action)-min(s['start_offset_seconds'] for s in action),
            authority_write_call_seconds=sum(s['seconds'] for s in writes),
            min_available_physical_gib=min(s['available_physical_bytes'] for s in observed)/1024**3,
            max_sampled_tree_working_set_mib=max(s['sampled_tree_working_set_bytes'] for s in observed)/1024**2,
            max_sampled_tree_private_commit_mib=max(s['sampled_tree_private_commit_bytes'] for s in observed)/1024**2,
            sample_count=len(observed),stages={s['stage']:s['wall_seconds'] for s in stages if not s['stage'].startswith('task/')})
        if 'pipeline' in label:
            summary=read(next(root.glob('pipeline-summary-*.json')))
            events=[json.loads(s) for s in (root/summary['events_file']).read_text(encoding='utf-8').splitlines()]
            starts={e['stage']:e['offset_seconds'] for e in events if e['event']=='accepting'}
            returned={e['stage']:e['offset_seconds'] for e in events if e['event']=='returned_quiescent'}
            ends={e['stage']:e['offset_seconds'] for e in events if e['event']=='authority_commit_confirmed'}
            row.update(event_io_seconds=summary['event_io_seconds'],max_executing=max(e['executing'] for e in events),
                max_buffered=max(e['buffered'] for e in events),
                acceptance_and_commit_seconds=sum(ends[k]-v for k,v in starts.items()),
                returned_to_accepting_task_seconds=sum(v-returned[k] for k,v in starts.items()),
                denied_memory_samples=sum(e['event']=='memory_sample' and e.get('admission_decision')!='allow' for e in events))
        rows.append(row)
    result=dict(rows=rows,limits='Worker/task interval sums are not wall time. Sampled maxima may miss short-lived processes. Authority writes are only commit-record calls, not all acceptance cost. Memory gates are not reservations. IO counters include cache, not physical disk wait.')
    (OUT/'resource-summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
