"""Three fixed, serial, interleaved pairs; no choosing fastest attempts."""
from pathlib import Path
from datetime import datetime
import json,shutil,statistics,subprocess,sys,traceback
from archive_verified import archive_run
HERE=Path(__file__).resolve().parent;GATE2=HERE.parent/'三路流水关口二_20261218'
ROOT=HERE.parents[2]
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def main():
    assert not (HERE/'status.json').exists(), 'do not overwrite an experiment'
    for name in ('frozen.json','batch-files.json','pipeline-files.json'):shutil.copy2(GATE2/name,HERE/name)
    state=dict(started=datetime.now().astimezone().isoformat(),status='running',completed=[],pairs=[])
    def update():save(HERE/'status.json',state)
    update()
    try:
        for pair,order in enumerate((('batch','pipeline'),('pipeline','batch'),('batch','pipeline')),1):
            labels={mode:f'gate3-p{pair}-{mode}' for mode in ('batch','pipeline')}
            for mode in order:
                label=labels[mode];state['current']=label;update()
                assert shutil.disk_usage('D:/').free>8*1024**3, 'preserve existing eight-GiB preflight reserve'
                print('START '+label,flush=True)
                status=subprocess.call([sys.executable,'-B',str(HERE/'run_case.py'),'fifteen',mode,'--label',label],cwd=ROOT)
                assert status==0, f'{label} failed: {status}'
                timing=read(HERE/label/'timing.json')
                assert timing['status']=='completed' and timing['frozen_files_unchanged'] and timing['production_unchanged']
                state['completed'].append(dict(label=label,mode=mode,pair=pair,timing=timing));update()
            source=(GATE2/'compare_fifteen.py').read_text(encoding='utf-8')
            for mode in labels:source=source.replace('fifteen-'+mode+'-v2',labels[mode])
            comparison=f'pair-{pair}-comparison.json'
            source=source.replace('fifteen-comparison.json',comparison)
            script=HERE/f'compare_pair_{pair}.py';script.write_text(source,encoding='utf-8')
            assert subprocess.call([sys.executable,'-B',str(script)],cwd=ROOT)==0,'business difference'
            assert read(HERE/comparison)['status']=='passed'
            source=(GATE2/'summarize_resources.py').read_text(encoding='utf-8')
            for mode in labels:source=source.replace('fifteen-'+mode+'-v2',labels[mode])
            source=source.replace('resource-summary.json',f'pair-{pair}-resources.json')
            script=HERE/f'metrics_pair_{pair}.py';script.write_text(source,encoding='utf-8')
            assert subprocess.call([sys.executable,'-B',str(script)],cwd=ROOT)==0,'resource summary failure'
            times={mode:read(HERE/label/'timing.json')['continuous_wall_seconds'] for mode,label in labels.items()}
            state['pairs'].append(dict(pair=pair,order=order,batch=times['batch'],pipeline=times['pipeline'],saved=times['batch']-times['pipeline'],comparison=comparison));update()
            for label in labels.values():
                record=archive_run(read(HERE/label/'experiment.json')['run'])
                save(HERE/label/'archive.json',record)
        batch=[p['batch'] for p in state['pairs']];pipeline=[p['pipeline'] for p in state['pairs']]
        state.update(status='completed',current=None,finished=datetime.now().astimezone().isoformat(),
            batch_median=statistics.median(batch),pipeline_median=statistics.median(pipeline),
            batch_range=[min(batch),max(batch)],pipeline_range=[min(pipeline),max(pipeline)],
            paired_median_saved=statistics.median(p['saved'] for p in state['pairs']),
            all_pairs_faster=all(p['saved']>0 for p in state['pairs']),
            all_pipeline_under_300=all(t<=300 for t in pipeline),production_promoted=False)
        update();print(json.dumps(state,ensure_ascii=False,indent=2),flush=True)
    except BaseException as error:
        state.update(status='blocked',error_type=type(error).__name__,error=str(error),traceback=traceback.format_exc());update();raise
if __name__=='__main__':main()
