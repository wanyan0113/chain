"""Freeze final tested observation/adapter files before any real run starts."""
from pathlib import Path
import hashlib,json,shutil
ROOT=Path(__file__).resolve().parents[3];OUT=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    frozen=json.loads((OUT/'frozen.json').read_text(encoding='utf-8'));manifests={}
    for mode,folder in frozen['workspaces'].items():
        dest=Path(folder)
        assert not (dest/'generated').exists(),'cannot refresh after real preparation starts'
        for name in ('experiments/pipeline_gate2.py','experiments/gate2_metrics.py','experiments/run_gate2_controller.py','tests/test_pipeline_gate2.py'):
            target=dest/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,target)
        controller=dest/'workflow_tools/run_formation_analysis.py';text=controller.read_text(encoding='utf-8')
        text=text.replace("'experiments/pipeline_gate2_context.json')","'experiments/pipeline_gate2_context.json','experiments/gate2_metrics.py','experiments/run_gate2_controller.py')")
        compile(text,str(controller),'exec');controller.write_text(text,encoding='utf-8')
        manifests[mode]={p.relative_to(dest).as_posix():sha(p) for p in dest.rglob('*') if p.is_file()}
        (OUT/(mode+'-files.json')).write_text(json.dumps(manifests[mode],ensure_ascii=False,indent=2),encoding='utf-8')
    different=[n for n,v in manifests['batch'].items() if manifests['pipeline'][n]!=v]
    assert set(different)==set(frozen['different_files'])
    print('Final isolated adapter frozen; only controller and context differ across modes')
if __name__=='__main__':main()
