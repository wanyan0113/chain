"""Actual fifteen-task proof, export equivalence and tamper checks; not timing."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from fdna.structure import digest
from task_flow.contracts import ContractError
from task_flow.intake_replay import _CapabilityReplay
from task_flow import task_scoped_input,physical_candidates

OUT=ROOT/'tmp/intake-handoff-fdd0957-20261218'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def reject(fn):
    try:fn()
    except ContractError as exc:return str(exc)
    raise AssertionError('tampering accepted')

def main():
    comparisons=[]
    for trial in ('observed-0','ordinary-1','ordinary-2','ordinary-3'):
        trees=[]
        for version in ('old','new'):
            root=OUT/version/'generated/intake-trials'/trial/'native-inputs'
            trees.append({p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*.json')})
        assert len(trees[0])==94 and trees[0]==trees[1]
        comparisons.append(dict(trial=trial,files=94,byte_equal=True))
    report=read(OUT/'new/generated/intake-trials/observed-0/native-inputs/intake/report.json')['engine_report']
    args=(report['input_snapshot'],report['candidate_report'],report['compiled_tasks'],report['metric_projection'],report['member_bindings'],report['communication'])
    with patch('task_flow.physical_candidates.reason_scene',wraps=physical_candidates.reason_scene) as physical,patch('task_flow.task_scoped_input._verify_compilation',wraps=task_scoped_input._verify_compilation) as compile:
        with _CapabilityReplay() as replay:
            replay.compilation(*args);replay.compilation(*args)
            assert physical.call_count==compile.call_count==1
            changed=deepcopy(args);changed[2][0]['compiled_input']['config']['execution']['injected']='invalid'
            changed_error=reject(lambda:replay.compilation(*changed))
            assert compile.call_count==2
        # A public standalone call must independently replay again.
        task_scoped_input.verify(report)
        assert physical.call_count==2 and compile.call_count==3
        invalid=deepcopy(report);invalid['compiled_tasks'][0]['compiled_input']['config']['execution']['injected']='invalid'
        invalid['result_sha256']=digest({k:v for k,v in invalid.items() if k!='result_sha256'})
        standalone_error=reject(lambda:task_scoped_input.verify(invalid))
        assert standalone_error==changed_error
    result=dict(status='passed',exports=comparisons,physical_replay_per_owning_call=1,
        business_reconstruction_per_owning_call=1,standalone_replayed_independently=True,
        changed_compilation_rejected=True,ordinary_error_preserved=changed_error)
    (OUT/'correctness.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
