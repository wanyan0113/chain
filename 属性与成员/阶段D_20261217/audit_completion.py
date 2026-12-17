"""Read-only post-run acceptance summary; no planner/model implementation."""
from pathlib import Path
import hashlib,json
from collections import Counter

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    configuration=read(ROOT/'generated/equipment-intake-D-20261217/controller.json')
    run=Path(configuration['run_directory']);commit=read(run/'commit.json')
    manifest=run/commit['final']['path'];assert sha(manifest)==commit['final']['sha256']
    final=read(manifest);integrity=final['execution_integrity']
    assert integrity['required_stages_complete'] and integrity['evidence_verified'] and not integrity['blockers']
    expected={'input_preflight','joint_network','source_package','capability_facts','task_output_structure',
              'se_generation','fit_inputs','fit_and_publish','dependency_scan','final_report'}
    expected|={'task/'+t+'/'+kind for t in configuration['tasks'] for kind in ('native','score')}
    assert set(final['stages'])==expected
    def payload(name):return run/commit['stages'][name]['revision']/'payload'
    structure=read(payload('task_output_structure')/'sidecar.json')
    qualitative=read(payload('final_report')/'qualitative_dependencies.json')
    comparison=read(OUT/'新旧原生与评分对照.json');assert comparison['status']=='passed'
    intake=read(ROOT/'generated/equipment-intake-D-20261217/native-inputs/intake/report.json')
    public=intake['engine_report'];assert public['verification']['status']=='passed'
    emitted={r['task_id']:r['compiled_input'] for r in public['compiled_tasks']}
    for task in configuration['tasks']:
        source=ROOT/configuration['inputs']/task
        scene=read(source/'scene.json');original=emitted[scene['tasks'][0]['id']]
        for key in ('scene','mapping','config'):assert read(source/(key+'.json'))==original[key]
        assert read(source/'catalog.json')==original['jobs'][0]['catalog']
        assert read(source/'request.json')==original['jobs'][0]['request']
    base=ROOT/'属性与成员/案例准备_20261216';frozen=read(base/'file_hashes.json')
    assert all(sha(base/name)==value for name,value in frozen.items())
    originals=0
    for case in base.iterdir():
        if not case.is_dir():continue
        source=read(case/'reference-only/original_hashes.json')
        for name,value in source['files'].items():assert sha(ROOT/source['root']/name)==value;originals+=1
    summary=dict(status='passed',run_directory=str(run),run_id=commit['run_id'],stages=len(expected),
        execution_integrity=integrity,final_manifest=str(manifest),timing=final['timing'],
        total_candidates=comparison['new_total'],same_all_semantic_candidates=True,same_all_scores=True,
        same_selected_network=comparison['same_selected_network'],
        physical_equipment=len(public['input_snapshot']['physical_input']['equipment']),
        activity_members=len(public['member_bindings']),transport_services=len(public['communication']['transport_bindings']),
        output_states=len(structure['outputs']),capability_identities=len({n['shared_capability_candidate_id'] for n in structure['outputs']}),
        direct_dependencies=len(qualitative['direct']),indirect_paths=len(qualitative['indirect']),cross_task_supply_edges=qualitative['cross_task_supply_edges'],
        stage_warning_counts=dict(Counter(w['warning_code'] for w in integrity['warnings'])),
        frozen_files_unchanged=len(frozen),original_input_files_unchanged=originals,
        report=str(payload('final_report')/'能力依赖分析报告.md'),
        scope='existing synthetic equipment case and native protocol; software acceptance, not empirical validation or performance A/B')
    (OUT/'D验收结果.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('execution_integrity','timing')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
