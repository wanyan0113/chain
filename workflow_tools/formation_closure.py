"""Independent scope and release review. This module never schedules or publishes."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from .formation_runtime import parse, require, file_hash, within
from . import formation_delivery as delivery
from . import run_formation_analysis as controller


def obligations(config, endpoint, audited):
    """Derive the direct edges from the request, without reading a Run or its plan."""
    tasks = config['tasks']
    require(tasks and len({t.casefold() for t in tasks}) == len(tasks), 'invalid task obligations')
    require(endpoint in ('joint_network','full') and 'interactive_query' not in config,
            'only planning and full scan are in this review')
    parents = {'input_preflight': set()}
    scores = set()
    for task in tasks:
        native, score = f'task/{task}/native', f'task/{task}/score'
        parents[native] = set()
        parents[score] = {native}
        scores.add(score)
    if audited:
        parents['score_audit'] = set(parents) - {'input_preflight'}
    parents['joint_network'] = scores | ({'score_audit'} if audited else set())
    if endpoint == 'joint_network':
        return parents
    parents['source_package'] = scores | {'joint_network'}
    parents['capability_facts'] = {'source_package'}
    parents['task_output_structure'] = {'capability_facts'}
    parents['se_generation'] = {'task_output_structure'}
    parents['fit_inputs'] = {'task_output_structure', 'se_generation'}
    parents['fit_and_publish'] = parents['fit_inputs'] | {'fit_inputs', 'capability_facts', 'source_package'}
    parents['dependency_scan'] = {'fit_and_publish', 'task_output_structure', 'se_generation'}
    parents['final_report'] = {'dependency_scan', 'fit_and_publish', 'task_output_structure'}
    return parents


def check_edges(expected, rows, plan):
    require(set(expected)==set(rows), 'stage coverage differs; missing='+str(sorted(expected.keys()-rows.keys()))
            +' extra='+str(sorted(rows.keys()-expected.keys())))
    visited=set()
    require(len({r['revision'] for r in rows.values()})==len(expected),'revision reused across stages')
    for item in plan:
        name=item['stage']
        require(name in expected and name not in visited, 'unexpected or duplicate stage: '+name)
        parents=expected[name]
        require(parents <= visited and set(item['parents'])==parents and
                len(item['parents'])==len(parents),'wrong dependencies or order: '+name)
        signed=rows[name]['signature']['parents']
        require(signed=={p:delivery.pointer(rows[p]) for p in parents},'parent binding differs: '+name)
        visited.add(name)
    require(visited==set(expected),'incomplete manifest plan')


def report_chain(root, commit, report):
    rows=commit['stages']
    require(report['research_conclusion'].get('requested_scope') is None and
            'sweep_audit.json' in rows['dependency_scan']['required'] and
            'sample_audit.json' in rows['se_generation']['required'] and
            {'payload/source_verification_layers.json','payload/stage_evidence.json',
             'payload/figure_index.json'} <= set(rows['final_report']['required']),
            'full endpoint lacks required evidence')
    payload=within(root,rows['final_report']['revision'])/'payload'
    layers=controller.source_verification_layers(SimpleNamespace(root=root,used=rows))
    require(parse((payload/'source_verification_layers.json').read_bytes())==layers,
            'source acceptance chain differs')
    sweep=parse((within(root,rows['dependency_scan']['revision'])/'sweep_audit.json').read_bytes())
    require(sweep['negative_points_inside_marked_support']==0,'invalid scan support')
    evidence=parse((payload/'stage_evidence.json').read_bytes())
    require(evidence['run_id']==commit['run_id'] and evidence['source_verification_layers']==layers and
            evidence['sweep_audit']==sweep and
            evidence['stages']=={k:v for k,v in rows.items() if k!='final_report'},
            'report cites stale or incomplete upstream publications')
    figures=parse((payload/'figure_index.json').read_bytes())
    require(figures and all('payload/'+name in rows['final_report']['required'] and
            file_hash(within(payload,name))==digest for name,digest in figures.items()),
            'report figure binding differs')


def code_inventory(stage):
    """Check the entire declared area, including files omitted from a signature."""
    native='workflow_tools/formation_native.py'
    intake=('task_flow','design','adapters')
    analysis=('fdna','task_flow')
    if stage.endswith('/native'):
        areas=intake
    elif stage.endswith('/score'):
        areas=(*intake,native)
    else:
        areas={
            'input_preflight':(*intake,native,'workflow_tools/formation_readiness.py'),
            'joint_network':('task_flow','design',native),
            'source_package':(*intake,'fdna/formation_source.py',native,'workflow_tools/formation_archive_inputs.py'),
            'capability_facts':analysis,
            'task_output_structure':analysis,
            'se_generation':analysis,
            'fit_inputs':('fdna',),
            'fit_and_publish':(*analysis,'workflow_tools/run_formation_fdna_fits.py'),
            'dependency_scan':('fdna',),
            'final_report':('workflow_tools/render_formation_dependency_examples.py',),
        }[stage]
    return controller.code(*areas,'workflow_tools/formation_pipeline.py',
                           'workflow_tools/formation_pipeline_state.py','workflow_tools/formation_process.py')


def check_inputs(config, checked, rows):
    files=dict(checked['input_hashes'])
    rules=checked['rules'].relative_to(controller.ROOT).as_posix()
    files[rules]=checked['rule_sha256']
    known={}
    for name,row in rows.items():
        if name=='score_audit':
            continue  # Ledger, source and score snapshots are verified by delivery.
        inputs=row['signature']['inputs']
        require(inputs['effective_config']==controller.configuration_binding(config,name),
                'effective config differs: '+name)
        business=inputs.get('business',inputs)
        category=name.split('/')[-1] if name.startswith('task/') else name
        if category not in known:
            known[category]=code_inventory(name)
        require(business['environment']==checked['environment'] and business['code']==known[category],
                'environment or code binding missing: '+name)
        paths={}
        if name in ('input_preflight','source_package'):
            paths=dict(files)
            if name=='source_package':
                paths.pop(rules)
        elif name=='task_output_structure':
            paths={rules:files[rules]}
        elif name.endswith('/native'):
            paths=controller.hashes([*checked['per_task'][name.split('/')[1]],*checked['knowledge']])
        require(business['files']==paths and business['digest_representation']=='sha256/raw-file-bytes-v1',
                'input inventory differs: '+name)
        if name=='final_report':
            font=next((p for p in (Path('C:/Windows/Fonts/msyh.ttc'),Path('C:/Windows/Fonts/simhei.ttf'))
                       if p.is_file()),None)
            require(font and inputs['font_sha256']==file_hash(font),'report font identity differs')


def inspect(root, config, endpoint, audited):
    """Caller supplies the external approved configuration, not a stage listing."""
    expected=obligations(config,endpoint,audited)
    checked=controller.preflight(config)
    root=Path(root).resolve()
    require(checked['run'].resolve()==root,'different Run directory')
    authority=root/'commit.json'
    blob=authority.read_bytes()
    commit=parse(blob)
    require(commit['experiment_id']==config['experiment_id'] and
            ('score_audit' in commit)==audited,'experiment or audit request differs')
    require(commit['experiment_definition'].get('until')==('joint_network' if endpoint=='joint_network' else None),
            'requested endpoint does not match the Run binding')
    if endpoint=='full':
        require(checked['downstream_capacity_supported'],'unsupported downstream protocol')
    row=delivery.summary(root)
    require(row['endpoint']==endpoint and row['published'] and row['final_valid'] and
            row['business']=='passed' and row['audit']==('passed' if audited else 'not_requested'),
            'delivery gate not satisfied: '+str(row['blockers']))
    final=commit['final']
    path=within(root,final['path'])
    require(file_hash(path)==final['sha256'],'final authority digest differs')
    report=parse(path.read_bytes())
    require(report['stages']==commit['stages'] and report['run_id']==commit['run_id'],'authority differs')
    check_edges(expected,commit['stages'],report['plan'])
    check_inputs(config,checked,commit['stages'])
    if endpoint=='full':
        report_chain(root,commit,report)
    require(authority.read_bytes()==blob and file_hash(path)==final['sha256'],'authority changed')
    return dict(endpoint=endpoint,audit=row['audit'],run_id=commit['run_id'],stage_count=len(expected),
                parent_count=sum(map(len,expected.values())),final_sha256=final['sha256'])


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--config',type=Path,required=True)
    cli.add_argument('--endpoint',choices=['joint_network','full'],required=True)
    cli.add_argument('--audit',action='store_true')
    cli.add_argument('--plan',action='store_true',help='Only build obligations, without opening a Run')
    args=cli.parse_args()
    config=parse(args.config.read_bytes())
    if args.plan:
        graph=obligations(config,args.endpoint,args.audit)
        print(json.dumps({k:sorted(v) for k,v in graph.items()},indent=2))
        return 0
    print(json.dumps(inspect(config['run_directory'],config,args.endpoint,args.audit),indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
