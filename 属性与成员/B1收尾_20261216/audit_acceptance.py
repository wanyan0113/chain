from pathlib import Path
import json,re,hashlib
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
run=OUT/'统一入口实际运行'
report=read(run/'report.json');audit=read(run/'verification.json');engine=report['engine_report']
assert audit['status']=='passed' and len(engine['compiled_tasks'])==3
assert engine['input_snapshot']['format_version']=='flat-native-task-input-1.0'
assert 'member_metrics' not in engine['input_snapshot']['config']['execution']
assert all(t['compiled_input']==r['team_report']['input_snapshot'] for t,r in zip(engine['compiled_tasks'],engine['task_reports']))
raw=(ROOT/'tmp/b1-integration-regression-20261216.log').read_bytes()
log=raw.decode('utf-16') if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else raw.decode('utf-8-sig')
match=re.search(r'Ran (\d+) tests in ([\d.]+)s',log)
assert match and int(match[1])==56 and re.search(r'\nOK\s*$',log)
base=ROOT/'属性与成员/案例准备_20261216';manifest=read(base/'file_hashes.json')
assert all(hashlib.sha256((base/name).read_bytes()).hexdigest()==h for name,h in manifest.items())
source_count=0
for case in base.iterdir():
    if not case.is_dir():continue
    ref=read(case/'reference-only/original_hashes.json')
    for name,h in ref['files'].items():
        assert hashlib.sha256((ROOT/ref['root']/name).read_bytes()).hexdigest()==h;source_count+=1
result=dict(date='2026-12-17',B1='frozen_with_declared_direct_protocol_scope',
    checks=dict(unified_entry_calls_new_API='passed; patched public allocator invocation test',
        native_task_config_consumption='passed; all 3 native reports bind exactly to emitted jobs/scene/mapping/config',
        shared_assignment_core='passed; legacy and scoped paths call the same _assign_row'),
    tests=dict(integration=7,integration_seconds=135.697,compatibility=56,compatibility_seconds=float(match[2]),total=63,
        status='OK',shell_note='PowerShell stderr redirection wrapper returned 1 for regression command; captured unittest summary shows all 56 tests OK, no failed tests; scoped integration command returned 0'),
    actual_CLI=dict(operation='chains',tasks=3,generated_members=len(engine['role_entries']),
        metric_assignments=len(engine['metric_projection']['assignments']),
        native_candidates=sum(len(r['team_report']['candidates']) for r in engine['task_reports']),
        status=engine['status'],joint_feasibility='not_checked'),
    frozen_case_files_unchanged=len(manifest),original_input_files_unchanged=source_count,
    formal_15_task_pipeline='not_run',B2='next: communication inventory and design')
(OUT/'验收结果.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))
