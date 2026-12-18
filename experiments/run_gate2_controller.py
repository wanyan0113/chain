"""Marked-workspace CLI wrapper; no default production registration."""
from pathlib import Path
import json,sys
from experiments.gate2_metrics import authority_observer
from workflow_tools.run_formation_analysis import main,ROOT

def run():
    marker=ROOT/'experiments/pipeline_gate2_context.json'
    if not marker.is_file():raise ValueError('gate-two frozen workspace required')
    if '--config' not in sys.argv:raise ValueError('explicit gate-two config required')
    config=Path(sys.argv[sys.argv.index('--config')+1]);settings=json.loads(config.read_text(encoding='utf-8-sig'))
    run=Path(settings['run_directory']).resolve()
    context=json.loads(marker.read_text(encoding='utf-8'))
    if '--gate2-inject-once' in sys.argv:
        index=sys.argv.index('--gate2-inject-once');stage=sys.argv[index+1]
        del sys.argv[index:index+2]
        if context['mode']!='pipeline':raise ValueError('fault injection only supported in isolated pipeline mode')
        import experiments.pipeline_gate2 as candidate
        candidate.REQUESTED_FAULT_STAGE=stage
    if not run.is_relative_to(Path(context['allowed_run_parent']).resolve()):raise ValueError('run outside gate-two output namespace')
    with authority_observer(run) as rows:
        try:return main()
        finally:
            if run.is_dir():(run/'authority-write-timing.json').write_text(json.dumps(dict(scope='gate2_observation_only',rows=rows),ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__':raise SystemExit(run())
