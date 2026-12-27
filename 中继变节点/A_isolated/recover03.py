from pathlib import Path
import json,sys,subprocess,os,hashlib
base=Path('D:/formation-runs/relay-a3-control-20261226')
src=base/'src'
config=json.loads((base/'resume.json').read_bytes())
root=Path('D:/formation-runs/relay-a3-recovery-03')
if root.exists():
    raise FileExistsError(root)
config.update(experiment_id=root.name,run_directory=root.as_posix())
cfg=base/'recovery03.json'
cfg.write_text(json.dumps(config))
env={k:v for k,v in os.environ.items() if not k.startswith('OWL_JVM_01_')}
env['PYTHONUTF8']='1'
hook="""import sys
from workflow_tools.formation_runtime import Runtime
from workflow_tools.run_formation_analysis import main
def stop(self,*args,**kwargs):
    raise RuntimeError('controlled publication pause')
Runtime.finish=stop
sys.exit(main())
"""
args=['--config',str(cfg),'--until','joint_network']
for label,cmd,expected in [('pause',['-c',hook,*args],1),('continue',['-m','workflow_tools.run_formation_analysis',*args,'--resume'],0)]:
    with (base/(label+'03.log')).open('xb') as f:
        code=subprocess.call([sys.executable,'-B',*cmd],cwd=src,env=env,stdout=f,stderr=subprocess.STDOUT)
    if code!=expected:
        raise RuntimeError((label,code))
    data=(root/'commit.json').read_bytes()
    (base/(label+'03.json')).write_bytes(data)
    current=json.loads(data)
    if label=='pause':
        if b'controlled publication pause' not in (base/'pause03.log').read_bytes(): raise ValueError('wrong stop')
        before=current
        if before.get('final') or 'joint_network' not in before['stages']:
            raise ValueError('unexpected publication')
    else:
        ref=current['final']
        raw=(root/ref['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ref['sha256'] or before['stages']!=current['stages'] or before['run_id']!=current['run_id']:
            raise ValueError('resume integrity')
        print(len(current['stages']),json.loads(raw)['execution_integrity']['status'])

