"""Export independently checked task configs for existing native consumers.

Serialization only: no allocation, renaming, scoring or planner policy changes.
The complete source report remains byte-bound inside the exported input tree.
"""
import argparse
from pathlib import Path
import re
from fdna.workflow_common import dumps,write_bundle
from fdna.formation_source import file_hash
from .contracts import require,read_report_json
from .planning_input import verify


def export_native(result,output):
    return _export_native(result,output)


def _export_native(result,output,*,capability_check=None,compilation_check=None):
    output=Path(output)
    require(not output.exists(),'native export needs a fresh directory')
    require(result.get('engine_report',{}).get('format_version')=='flat-native-task-report-1.0',
            'native task export requires a task-scoped entry report')
    if capability_check is None:audit=verify(result)
    else:
        from .planning_input import _verify
        audit=_verify(result,capability_check=capability_check,compilation_check=compilation_check)
    records=result['engine_report']['compiled_tasks'];targets=[];files={}
    for record in records:
        native=record['compiled_input'];tasks=native['scene']['tasks'];jobs=native['jobs']
        require(len(tasks)==len(jobs)==1 and tasks[0]['id']==jobs[0]['task_id'],'native export requires one job per task')
        target=tasks[0]['target']
        require(isinstance(target,str) and re.fullmatch(r'[A-Za-z0-9_-]+',target)
                and target.casefold() not in {t.casefold() for t in targets},'unsafe or duplicate native task directory')
        targets.append(target)
        for key in ('scene','mapping','config'):files[target+'/'+key+'.json']=dumps(native[key])
        files[target+'/catalog.json']=dumps(jobs[0]['catalog'])
        files[target+'/request.json']=dumps(jobs[0]['request'])
        files[target+'/jobs.json']=dumps(dict(format_version='task-flow-design-jobs-1.0',jobs=[dict(
            task_id=jobs[0]['task_id'],catalog_file='catalog.json',request_file='request.json')]))
    files['intake/report.json']=dumps(result)
    files['intake/verification.json']=dumps(audit)
    files['intake/binding.json']=dumps(dict(format_version='native-task-export-1.0',targets=targets,
        source_result_sha256=result['result_sha256'],source_input_sha256=result['input_sha256'],
        scope='checked native task input serialization; no joint feasibility claim'))
    write_bundle(output,files)
    return dict(status='passed',tasks=targets,source_result_sha256=result['result_sha256'],
                report_file_sha256=file_hash(output/'intake/report.json'))


def prepare_native(payload,output,*,parallel_reasoning=False):
    """Single synchronous entry/export; no reusable serialized passed flag."""
    from .planning_input import run as compute,verify as check
    scoped=(isinstance(payload,dict) and payload.get('input_mode')=='equipment_only' and payload.get('operation')=='preview'
            and isinstance(payload.get('data'),dict) and payload['data'].get('format_version')=='flat-native-task-input-1.2')
    if not scoped:
        result=compute(payload);audit=check(result)
        return result,audit,export_native(result,output)
    from .planning_input import _run,_verify
    from .intake_replay import _CapabilityReplay
    from contextlib import ExitStack
    with ExitStack() as stack:
        replay=stack.enter_context(_CapabilityReplay())
        if parallel_reasoning:
            import multiprocessing
            from concurrent.futures import ProcessPoolExecutor
            from .planning_input import validate_request
            from .task_scoped_input import validate
            validate_request(payload)
            raw=validate(payload['data'])
            pool=stack.enter_context(ProcessPoolExecutor(max_workers=1,mp_context=multiprocessing.get_context('spawn')))
            replay.start_reasoning(pool,raw)
        result=_run(payload,capability_check=replay.check,compilation_check=replay.compilation)
        audit=_verify(result,capability_check=replay.check,compilation_check=replay.compilation)
        exported=_export_native(result,output,capability_check=replay.check,compilation_check=replay.compilation)
        return result,audit,exported


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True);parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();print(dumps(export_native(read_report_json(args.report),args.output_dir)))


if __name__=='__main__':main()
