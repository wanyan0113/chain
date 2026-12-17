"""Development-only integration replay with private frozen knowledge.

Calls the public entry without mocking inference, allocation or verification.
Reference member names are read only after compilation for semantic comparison.
"""
import argparse
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
import json
from .prepare_resource_integration_case import read
from fdna.workflow_common import write_bundle,dumps
from task_flow.planning_input import run,verify,outputs


def check(case,payload,output,chain_tasks=()):
    case=Path(case);payload=read(payload);output=Path(output)
    if output.exists():raise ValueError('Use a fresh output directory')
    with ExitStack() as stack:
        stack.enter_context(patch('design.knowledge.ROOT',case.resolve()))
        stack.enter_context(patch('design.knowledge.KNOWLEDGE_ROOT',(case/'knowledge').resolve()))
        result=run(payload);audit=verify(result);engine=result['engine_report']
        if (case/'input/planning_request.json').exists():
            baseline=read(case/'generated/compiled_member_input.json')
            comparisons=[]
            for row in engine['compiled_tasks']:
                native=row['compiled_input'];tid=row['task_id']
                assert native['config']==baseline['config']
                assert native['scene']['resource_groups']==baseline['scene']['resource_groups']
                assert native['scene']['contexts']==[c for c in baseline['scene']['contexts'] if c['task']==tid]
                comparisons.append(dict(task_id=tid,same_config=True,same_resource_groups=True,same_contexts=True))
        else:
            originals={read(p/'scene.json')['tasks'][0]['id']:p for p in (case/'reference-only/original-inputs').iterdir() if p.is_dir()}
            old={}
            for item in read(case/'reference-only/expected_members.json'):
                scope={'R':'insight','D':'coordination','A':'manifestation','C':'forwarding'}[item['source_kind']]
                old[item['physical_id'],scope]=item['original_member']
            bindings={n:dict(physical_id=b['physical_id'],scope=b['role']) for n,b in engine['member_bindings'].items()}
            bindings.update(engine['communication']['transport_bindings'])
            names={n:old[b['physical_id'],b['scope']] for n,b in bindings.items()}
            def restore(v):
                if isinstance(v,str):return names.get(v,v)
                if isinstance(v,list):return [restore(x) for x in v]
                if isinstance(v,dict):return {names.get(k,k):restore(x) for k,x in v.items()}
                return v
            comparisons=[]
            for row in engine['compiled_tasks']:
                tid=row['task_id'];path=originals[tid];native=row['compiled_input'];scene=restore(native['scene'])
                original=read(path/'scene.json')
                assert restore(native['config'])==read(path/'config.json'),('config',tid)
                expected_policies=dict(original['policies'],physical_resource_mode='shared_equipment_v1',
                                       role_capability_projection='physical_evidence_v1',reuse_identity_scope='component')
                assert scene['policies']==expected_policies,('policies',tid)
                for key in ('contexts','resource_groups','links','tasks','task_rules','artifact_rules','dependencies','weights'):
                    assert scene[key]==original[key],(key,tid)
                by_id={a['id']:a for a in scene['artifacts']}
                for old_a in original['artifacts']:
                    current=by_id[old_a['id']]
                    for key in ('available','capacity','inventory','consumable','cooldown_s','metrics','role'):
                        assert current[key]==old_a[key],('artifact',tid,old_a['id'],key)
                    for key,value in old_a['attributes'].items():
                        if key!='source_role':assert current['attributes'][key]==value,('attribute',tid,old_a['id'],key)
                active_catalogs={j['catalog']['catalog_id'] for j in native['jobs']}
                assert [e for e in native['mapping']['entries'] if e['catalog_id'] in active_catalogs]==read(path/'mapping.json')['entries']
                comparisons.append(dict(task_id=tid,same_config=True,same_resources=True,same_contexts=True,same_communication=True,same_active_mapping=True,members=len(by_id)))
        selected=[]
        from task_flow.team_feasibility import run_teams
        from task_flow.team_verify import verify_teams
        assert set(chain_tasks)<={r['task_id'] for r in engine['compiled_tasks']}
        for row in engine['compiled_tasks']:
            if row['task_id'] not in chain_tasks:continue
            print('Native chain integration '+row['task_id'],flush=True)
            report=run_teams(**row['compiled_input'])
            checked=verify_teams(report);assert checked['status']=='passed'
            assert report['candidates'],('native integration produced no candidates',row['task_id'])
            selected.append(dict(task_id=row['task_id'],candidates=len(report['candidates']),verification=checked['status'],
                                 capacity_ledgers=sum('capacity_ledger' in c['execution'] for c in report['candidates'].values())))
        summary=dict(status='passed',tasks=len(comparisons),members=len(engine['role_entries']),comparisons=comparisons,selected_native_chains=selected,
                     scope='development integration with synthetic supplemental facts; no joint selection or formal full pipeline')
        files=outputs(result,audit);files['comparison.json']=dumps(summary);write_bundle(output,files)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case',type=Path,required=True);p.add_argument('--input',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--chain-task',action='append',default=[])
    a=p.parse_args();print(dumps(check(a.case,a.input,a.output_dir,a.chain_task)))


if __name__=='__main__':main()
