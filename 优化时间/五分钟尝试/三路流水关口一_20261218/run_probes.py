"""Run isolated gate-one correctness probes and retain reproducible evidence."""
from pathlib import Path
from contextlib import redirect_stdout,redirect_stderr
import ast,hashlib,json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];OUT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT))
from experiments.pipeline_gate1 import replay_events
from tests.test_pipeline_gate1 import ARTIFACTS

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    production=[p for folder in ('workflow_tools','task_flow','fdna','design','adapters','excel_entry') for p in (ROOT/folder).glob('*') if p.suffix in ('.py','.json')]
    before={p.relative_to(ROOT).as_posix():sha(p) for p in production}
    ARTIFACTS.mkdir(parents=True,exist_ok=True);old=set(ARTIFACTS.iterdir())
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(n) for n in (
        'tests.test_pipeline_gate1','tests.test_formation_parallel',
        'tests.test_formation_controller.RuntimeTests','tests.test_formation_pre_run.ActualProcessBoundaryTests'))
    with (OUT/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        result=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
    journals=[];replay_failures=[]
    for directory in sorted(set(ARTIFACTS.iterdir())-old):
        for path in sorted(directory.rglob('probe_events-*.json')):
            value=json.loads(path.read_text(encoding='utf-8'));events=value['events']
            try:
                replay=replay_events(events)
                journals.append(dict(path=path.relative_to(ROOT).as_posix(),sha256=sha(path),events=len(events),replay='passed',
                    admitted=replay['admissions'],committed=len(replay['committed']),counts=replay['counts'],lock_acquired=value['lock_acquired']))
            except Exception as exc:replay_failures.append(dict(path=str(path),error=str(exc)))
    imports=[]
    for path in production:
        if path.suffix!='.py':continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            if isinstance(node,ast.ImportFrom) and node.module=='experiments.pipeline_gate1':imports.append(str(path))
            if isinstance(node,ast.Import) and any(a.name=='experiments.pipeline_gate1' for a in node.names):imports.append(str(path))
    unchanged=all(sha(ROOT/p)==h for p,h in before.items())
    outcome=dict(status='passed' if result.wasSuccessful() and not replay_failures and unchanged and not imports else 'failed',
        tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),gate1_probe_tests=29,
        event_journals=len(journals),events_replayed=sum(j['events'] for j in journals),replay_failures=replay_failures,
        production_files_unchanged=unchanged,production_imports_of_probe=imports,real_process_probe_tests=4,
        formal_case_run=False,performance_measured=False,scope='synthetic state machine plus controlled subprocess boundaries',
        code={p:sha(ROOT/p) for p in ('experiments/pipeline_gate1.py','tests/test_pipeline_gate1.py')},production_before=before,
        journals=journals)
    (OUT/'验收结果.json').write_text(json.dumps(outcome,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in outcome.items() if k not in ('journals','production_before')},ensure_ascii=False,indent=2))
    return 0 if outcome['status']=='passed' else 1
if __name__=='__main__':raise SystemExit(main())
