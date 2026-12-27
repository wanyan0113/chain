from pathlib import Path
import subprocess,sys,json,os,time,hashlib,zipfile,shutil
base=Path(__file__).resolve().parent
archive=Path('D:/formation-runs/relay-a3-control-20261226')
work=archive.parent/'relay-a5-15-01'
work.mkdir()
src=work/'src'
with zipfile.ZipFile(archive/'clean.zip') as z:
    z.extractall(src)
cfg=json.loads((base/'control.json').read_bytes())
shutil.copytree(archive/'src'/cfg['inputs'],src/cfg['inputs'])
for name in ['arcane_ontology.ttl','knowledge/formation-moonwell-v1.ttl']:
    shutil.copyfile(archive/'src'/name,src/name)
def patch(name,old,new):
    path=src/name
    data=path.read_bytes()
    if data.count(old.encode())!=1:
        raise ValueError(old)
    path.write_bytes(data.replace(old.encode(),new.encode()))
tools='workflow_tools/run_formation_analysis.py'
patch(tools,'    timing=runtime.timing_summary()',"""    from fdna import relay_pair
    if relay_pair.policy.exists():
        paired=parse((fit.parent/'planning.json').read_bytes())
        text.extend(['','## 固定规划中继仿真','',
            '人工分时曲线仅用于规划仿真，不代表真实通信可靠性。原拟合和扫描表仍作为无退化对照。以下为正常条件固定模型配对输出。',
            '曲线摘要 '+paired['plan_sha256'],'','|任务|节点|生成器|FDNA|','|---|---|---:|---:|'])
        for n in side['outputs']:
            k=n['id']
            text.append(f"|{n['task_id']}|{k}|{paired['generator'][k]:.8f}|{paired['fdna'][k]:.8f}|")
        atomic_json(directory/'relay_pair.json',paired)
    timing=runtime.timing_summary()""")
patch(tools,"            return [log,'sample_audit.json',","""            from fdna import relay_pair
            extra=[]
            if relay_pair.policy.exists():
                atomic_json(r/'planning.json',relay_pair.generate(structure,cfg))
                extra.append('planning.json')
            return [log,*extra,'sample_audit.json',""")
patch(tools,"            return [log,'payload/publication_manifest.json',*('payload/'+n for n in manifest['files'])],warnings","""            from fdna import relay_pair
            extra=[]
            if relay_pair.policy.exists():
                atomic_json(r/'planning.json',relay_pair.propagate(se,r/'payload'))
                extra.append('planning.json')
            return [log,*extra,'payload/publication_manifest.json',*('payload/'+n for n in manifest['files'])],warnings""")
patch(tools,"    required=[log,'payload/", "    required=[log,*(['payload/relay_pair.json'] if relay_pair.policy.exists() else []),'payload/")
shutil.copyfile(base/'relay_pair.py' ,src/'fdna/relay_pair.py')
shutil.copyfile(base/'A4/fdna/generation_network.py',src/'fdna/generation_network.py')
audit=json.loads((base/'audit.json').read_bytes())
evidence=json.loads((base/'A4/acceptance.json').read_bytes())
plan=dict(rows=audit['rows'],curves=evidence['curves'],expected={k:evidence[k] for k in ['generator','fdna']})
env={k:v for k,v in os.environ.items() if not k.startswith('OWL_JVM_01_')}
env['PYTHONUTF8']='1'
for mode in ['off','on']:
    if mode=='on':
        (src/'fdna/relay_plan.json').write_bytes(json.dumps(plan,sort_keys=True).encode())
    out=work.parent/('relay-a5-15-01-'+mode)
    cfg.update(experiment_id=out.name,run_directory=out.as_posix())
    config=work/(mode+'.json')
    config.write_bytes(json.dumps(cfg,indent=2).encode())
    cmd=[sys.executable,'-B','-m','workflow_tools.run_formation_analysis','--config',str(config)]
    check=subprocess.run(cmd+['--check'],cwd=src,env=env,capture_output=True)
    (work/(mode+'-check.json')).write_bytes(check.stdout)
    if check.returncode:
        raise ValueError(check.stdout[-500:],check.stderr[-400:])
    current=json.loads(check.stdout)
    old=json.loads((base/'check.json').read_bytes())
    for k in ['status','tasks','input_files','input_snapshot_sha256','environment']:
        if current[k]!=old[k]:
            raise ValueError(k)
    with (work/(mode+'.log')).open('xb') as f:
        start=time.perf_counter()
        proc=subprocess.run(cmd,cwd=src,env=env,stdout=f,stderr=subprocess.STDOUT)
        elapsed=time.perf_counter()-start
    (work/(mode+'-exit.json')).write_text(json.dumps(dict(seconds=elapsed,code=proc.returncode)))
    print(mode,proc.returncode,elapsed,flush=True)
    if proc.returncode:
        sys.exit(proc.returncode)
