"""Development-only old/new low-level behavior comparison."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from task_flow import team_evaluation as new
from tests.test_primary_standby import primary_source

old_file=ROOT/'tmp/step-identity-experiment-20261217/old/task_flow/team_evaluation.py'
spec=importlib.util.spec_from_file_location('task_flow._frozen_step_identity',old_file)
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
checks=[]


def outcome(module,api,*args):
    try:
        value=getattr(module,api)(*deepcopy(args))
        return dict(status='returned',value=value)
    except Exception as exc:
        return dict(status='raised',type=type(exc).__name__,message=str(exc))


def compare(label,api,*args):
    before=outcome(old,api,*args);after=outcome(new,api,*args)
    if before!=after:
        raise AssertionError((label,before,after))
    checks.append(dict(case=label,api=api,status='passed',outcome=before['status'],
                       error_type=before.get('type'),error_message=before.get('message')))


for fixed,routes in ((False,False),(False,True),(True,False)):
    source,_=primary_source(fixed=fixed,route_variants=routes)
    registry=old.scaffold(source)
    compare(str((fixed,routes))+' scaffold','scaffold',source)
    compare(str((fixed,routes))+' registry','validate_registry',source,registry)
    compare(str((fixed,routes))+' raw','raw_metrics',source,registry)
    for case in ('schema_and_plan','missing_execution','empty_steps','empty_candidates',
                 'duplicate_record','missing_record','bad_binding','nfc_collision','nonfinite'):
        s,r=deepcopy(source),deepcopy(registry)
        chain=next(iter(s['candidates'].values()))
        if case=='schema_and_plan':r['format_version']='bad';chain.pop('plan')
        elif case=='missing_execution':chain.pop('execution',None)
        elif case=='empty_steps':chain['plan']['steps']=[]
        elif case=='empty_candidates':s['candidates']={}
        elif case=='duplicate_record':r['records'].append(deepcopy(r['records'][0]))
        elif case=='missing_record':r['records'].pop()
        elif case=='bad_binding':r['binding']['source_input_hash']='bad'
        elif case=='nfc_collision':chain.setdefault('execution',{})['probe']={'é':1,'e\u0301':2}
        elif case=='nonfinite':chain.setdefault('execution',{})['probe']=float('inf')
        compare(str((fixed,routes))+' '+case,'validate_registry',s,r)
        compare(str((fixed,routes))+' '+case,'raw_metrics',s,r)
    for chain in source['candidates'].values():
        # Identity strings are compared as UTF-8, not merely numerical scoring.
        assert [k.encode('utf-8') for k in old.plan_keys(chain)]==[k.encode('utf-8') for k in new.plan_keys(chain)]

dest=ROOT/'tmp/step-identity-experiment-20261217/low-level-differential.json'
dest.write_text(json.dumps(dict(status='passed',checks=checks),ensure_ascii=False,indent=2),encoding='utf-8')
print(len(checks),'old/new checks passed')
