"""One configured formation study, starting at existing formal inputs.

Use --check for read-only preflight. Actual runs require a new configured run
directory; --resume reuses only same-run, accepted, byte-matching revisions.
"""
import argparse
from copy import deepcopy
import hashlib
from importlib import metadata, util
from pathlib import Path
import platform
import re
import shutil
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from fdna.formation_source import parse,file_hash,require,within
from fdna.formation_publication import verify,read_manifest
from fdna.workflow_common import dumps,write_bundle
from workflow_tools.formation_pipeline_state import DEFAULT_PIPELINE_WORKERS, PIPELINE_WIDTHS
from workflow_tools.formation_runtime import Runtime,run_lock,atomic_json,BlockedError

WARNINGS={'SEARCH_BOUNDED','BASE_EXPRESSION_ERROR','PARAMETERS_NOT_IDENTIFIED','LOCAL_RANK_DEFICIENT',
    'INACTIVE_PARAMETERS','EDGE_PARAMETER_AT_BOUNDARY','DELTA_AT_BOUNDARY','MULTISTART_PARAMETER_SPREAD',
    'PREDICTOR_COVERAGE_EXTRAPOLATION','PREDICTION_OUTSIDE_SE_RANGE','NEGATIVE_EXTRAPOLATION'}

DEFAULT_PIPELINE_MEMORY_FLOOR = 3 * 1024**3


def source_listing_mode(config):
    mode=config.get('source_package_listing','original_report')
    require(isinstance(mode,str) and mode in ('original_report','committed_manifest'),'unsupported source package listing mode')
    return mode


def task_scheduler(config):
    if 'task_parallelism' not in config:return 'pipeline_v1'
    parallel=config['task_parallelism']
    require(isinstance(parallel,dict),'invalid task parallelism policy')
    mode=parallel.get('scheduler','pipeline_v1')
    require(isinstance(mode,str) and mode in ('batch_v1','pipeline_v1'),'unsupported task scheduler')
    allowed=PIPELINE_WIDTHS if mode=='pipeline_v1' else (1,2,3)
    require(type(parallel.get('workers')) is int and parallel['workers'] in allowed,
            f'{mode} workers must be one of {allowed}')
    return mode


def select_pipeline_workers(config, workers):
    """Resolve the optional CLI choice before preflight and configuration binding."""
    if workers is None:return config
    require(type(workers) is int and workers in PIPELINE_WIDTHS,'invalid pipeline width')
    if 'task_parallelism' in config:
        require(task_scheduler(config)=='pipeline_v1','--workers only applies to pipeline_v1')
        require(config['task_parallelism']['workers']==workers,
                '--workers conflicts with task_parallelism.workers; choose one width')
        return config
    if workers==DEFAULT_PIPELINE_WORKERS:return config
    return dict(config,task_parallelism=dict(scheduler='pipeline_v1',workers=workers,
        min_available_memory_bytes=DEFAULT_PIPELINE_MEMORY_FLOOR,basis='Explicit --workers; default admission floor'))


def effective_stage_config(config,stage):
    """Only configuration actually read by this stage or its acceptance gate.

    Native job/mapping/capacity files are separately byte-bound, not omitted by
    this configuration projection. Fixed first-version scope is validated first.
    """
    if stage=='input_preflight':values=deepcopy(config)
    elif stage.startswith('task/') and stage.endswith('/native'):
        values=dict(target=stage.split('/')[1],inputs=config['inputs'],candidate_cap=config.get('candidate_cap'))
        if config.get('mode')=='production_fast':
            values['mode']='production_fast'
    elif stage.startswith('task/') and stage.endswith('/score'):
        values={key:config[key] for key in ('mode',) if key in config}
    elif stage=='joint_network':values=dict(tasks=config['tasks'],joint_budget=config['joint_budget'],
        joint_resource_check=config.get('joint_resource_check','stateless'))
    elif stage=='source_package':
        values=dict(tasks=config['tasks'],input_scope=config['input_scope'])
        if 'source_package_listing' in config:values['source_package_listing']=source_listing_mode(config)
    elif stage=='capability_facts':values=dict(scenario=config['scenario'])
    elif stage=='task_output_structure':values=dict(rules=config['rules'])
    elif stage=='node_centrality':values={}
    elif stage=='se_generation':values=dict(simulation=config['simulation'])
    elif stage=='fit_inputs':values=dict(fit=config['fit'])
    elif stage=='final_report':
        values=dict(report=config.get('report',{}))
        if 'interactive_query' in config:values['interactive_query']=config['interactive_query']
    elif stage=='interactive_point':values=dict(interactive_query=config['interactive_query'])
    elif stage in ('fit_and_publish','dependency_scan'):values={}
    else:raise ValueError('undeclared configuration consumer: '+stage)
    if config.get('mode')=='production_fast' and stage in (
            'source_package','capability_facts','task_output_structure','node_centrality','se_generation','fit_and_publish','dependency_scan','interactive_point','final_report'):
        values['mode']='production_fast'
        if stage in ('fit_and_publish','final_report'):
            values['prediction_replay']='skipped'
    if stage.endswith('/native') or stage.endswith('/score'):
        if 'task_parallelism' in config:
            values['task_parallelism']=deepcopy(config['task_parallelism'])
        else:
            values['task_parallelism']=dict(workers=DEFAULT_PIPELINE_WORKERS, scheduler='pipeline_v1',
                                            min_available_memory_bytes=DEFAULT_PIPELINE_MEMORY_FLOOR)
    if (stage.endswith('/native') or stage.endswith('/score')) and 'compact_business_json' in config:
        values['compact_business_json']=config['compact_business_json']
    codes=({'SEARCH_BOUNDED'} if stage.endswith('/native') or stage=='joint_network' else
           WARNINGS-{'SEARCH_BOUNDED','NEGATIVE_EXTRAPOLATION'} if stage=='fit_and_publish' else
           {'NEGATIVE_EXTRAPOLATION'} if stage in ('dependency_scan','interactive_point') else set())
    if codes:
        values['warning_policy']=dict(id=config['experiment_id'],version='1.0',
            allowed=sorted(codes & set(config['allowed_warnings'])))
    return deepcopy(values)


def configuration_binding(config,stage):
    values=effective_stage_config(config,stage)
    # This hash names our exact serialization, not a generic logical canonicalizer.
    return dict(values=values,algorithm='sha256',representation_version='formation-config-json-utf8-v1',
        object_scope='stage-effective-config',digest=hashlib.sha256(dumps(values).encode('utf-8')).hexdigest())


def bind_run_definition(runtime,config,*,until=None):
    """Different cases use new runs; resume does not mix task/data identities."""
    definition={key:deepcopy(config[key]) for key in ('inputs','input_scope','analysis_adapter','tasks')}
    definition['task_scheduler']=task_scheduler(config)
    if definition['task_scheduler']=='pipeline_v1':
        definition['pipeline_workers']=config.get('task_parallelism',{}).get('workers',DEFAULT_PIPELINE_WORKERS)
    if until is not None:definition['until']=until
    if 'interactive_query' in config:definition['interactive_query']=deepcopy(config['interactive_query'])
    previous=runtime.commit.get('experiment_definition')
    if previous is None:
        if runtime.commit['stages']:raise BlockedError('Existing run lacks definition binding; start a new run for configuration 1.1')
        runtime.commit['experiment_definition']=definition
        atomic_json(runtime.authority,runtime.commit)
    else:
        # Runs created before width selection supported only three pipeline workers.
        bound=dict(previous,task_scheduler=previous.get('task_scheduler','pipeline_v1'))
        if bound['task_scheduler']=='pipeline_v1':
            bound.setdefault('pipeline_workers',DEFAULT_PIPELINE_WORKERS)
        if bound!=definition:
            raise BlockedError('Run definition or pipeline width changed; use a new run directory')


def environment():
    packages={p:metadata.version(p) for p in ('jsonschema','rdflib','owlready2','numpy','scipy','matplotlib')}
    java=shutil.which('java');require(java is not None,'Java required for real HermiT')
    return dict(python=sys.version,executable=sys.executable,platform=platform.platform(),packages=packages,
        java=dict(path=java,sha256=file_hash(java)),
        hermit_jars={str(p):file_hash(p) for p in Path(util.find_spec('owlready2').origin).parent.glob('hermit/*.jar')})


def hashes(paths):
    return {str(Path(p).resolve().relative_to(ROOT).as_posix()):file_hash(p) for p in sorted(set(map(Path,paths)))}


def code(*areas):
    paths=[Path(__file__),Path(__file__).with_name('formation_runtime.py'),Path(__file__).with_name('formation_timing.py')]
    for area in areas:
        p=ROOT/area
        if p.is_file():paths.append(p)
        else:paths.extend(x for x in p.iterdir() if x.suffix in ('.py','.json'))
    return hashes(paths)


def resolve_run_directory(value, *, root=ROOT):
    """Relative outputs stay in generated/; absolute outputs may use another disk."""
    require(isinstance(value,str) and bool(value.strip()),'run directory required')
    root=Path(root).resolve();requested=Path(value)
    run=(requested if requested.is_absolute() else root/requested).resolve()
    generated=root/'generated'
    require(run!=Path(run.anchor),'run directory cannot be a filesystem root')
    require(not root.is_relative_to(run),'run directory cannot contain the workspace')
    if not requested.is_absolute() or run.is_relative_to(root):
        require(run.is_relative_to(generated) and run!=generated,
            'workspace/relative run directory must be a child of generated/')
    return run


def preflight(config):
    required={'format_version','experiment_id','inputs','input_scope','analysis_adapter','tasks','joint_budget',
        'rules','scenario','simulation','fit','resources','allowed_warnings','run_directory'}
    require(required<=set(config)<=required|{'candidate_cap','report','joint_resource_check','joint_search_strategy','joint_search_quantum','joint_search_time_budget_seconds','joint_search_priority','task_parallelism','interactive_query','compact_business_json','source_package_listing','mode'},'unknown/missing controller configuration fields')
    require(config.get('mode','development') in ('development','production','production_fast'),'unknown scoring mode')
    source_listing_mode(config)
    require('compact_business_json' not in config or type(config['compact_business_json']) is bool,'compact business JSON flag must be boolean')
    if 'interactive_query' in config:
        from workflow_tools.formation_interactive_stage import validate_query
        validate_query(config['interactive_query'])
    task_scheduler(config)
    parallel=config.get('task_parallelism')
    if parallel is not None:
        require(isinstance(parallel,dict) and {'workers','min_available_memory_bytes','basis'}<=set(parallel)
            <={'workers','min_available_memory_bytes','basis','scheduler'},'invalid task parallelism policy')
        require(type(parallel['min_available_memory_bytes']) is int and parallel['min_available_memory_bytes']>=0
                and (parallel['workers']==1 or parallel['min_available_memory_bytes']>0),'invalid task parallelism memory floor')
        require(isinstance(parallel['basis'],str) and parallel['basis'].strip(),'parallelism policy basis missing')
    require(config['format_version']=='formation-controller-1.1','requires controller configuration 1.1 with explicit input scope and resources')
    require(config['analysis_adapter']=='task_local_rda_primary_v1','unsupported analysis adapter; do not silently substitute R/D/A assumptions')
    require(isinstance(config['input_scope'],str) and config['input_scope'].strip(),'input scope identity is required')
    tasks=config['tasks']
    require(isinstance(tasks,list) and bool(tasks) and all(isinstance(t,str) and re.fullmatch(r'[A-Za-z0-9_-]+',t) for t in tasks)
        and len({t.casefold() for t in tasks})==len(tasks),'expected nonempty unique safe task-directory labels')
    if 'candidate_cap' in config:
        require(type(config['candidate_cap']) is int and 1<=config['candidate_cap']<=100000,'invalid candidate cap')
    require(type(config['joint_budget']) is int and 1<=config['joint_budget']<=1000000,'invalid joint search budget')
    require(config.get('joint_resource_check','stateless') in ('stateless','incremental_v1'),
        'unsupported joint resource checker')
    require(config.get('joint_search_strategy','depth_first') in ('depth_first','frontier_slices'),
        'unsupported joint search strategy')
    require(type(config.get('joint_search_quantum',15000)) is int and config.get('joint_search_quantum',15000)>0,
        'invalid joint search quantum')
    require(config.get('joint_search_priority','score') in ('score','conflict_first'),
            'unsupported joint search priority')
    require(config.get('joint_search_time_budget_seconds') is None or
            (isinstance(config['joint_search_time_budget_seconds'], (int,float)) and config['joint_search_time_budget_seconds']>0),
            'invalid joint search time budget')
    report=config.get('report',{})
    require(isinstance(report,dict) and set(report)<={'example_task'} and
        (report.get('example_task') is None or isinstance(report['example_task'],str)),'unsupported report settings')
    from workflow_tools.formation_readiness import validate_resources
    validate_resources(config['resources'])
    require(set(config['simulation']) in ({'seed','repetitions'},{'seed','repetitions','environment'}) and set(config['fit'])=={'seed','starts','max_nfev'},'unknown simulation/fit settings')
    if 'environment' in config['simulation']:
        from fdna.formation_simulation import environment_groups
        environment_groups(config['simulation']['environment'])
    require(set(config['allowed_warnings'])<=WARNINGS and len(config['allowed_warnings'])==len(set(config['allowed_warnings'])),'unknown/duplicate warning policy')
    inputs=within(ROOT,config['inputs']);rules=within(ROOT,config['rules']);run=resolve_run_directory(config['run_directory'])
    require(inputs.is_dir(),'input directory missing')
    require(not run.is_relative_to(inputs) and not inputs.is_relative_to(run),'run overlaps formal inputs')
    before_hashes=hashes(inputs.rglob('*.json'))
    before_rule_hash=file_hash(rules)
    env=environment();sources=[];per_task={};knowledge=set();scenes=[];mappings=[];task_ids={}
    from task_flow.contracts import prepare_problem
    from task_flow.team_contracts import prepare
    from task_flow.team_execution import prepare_execution
    from design.engine import validate_document
    from design.knowledge import knowledge_context
    require(type(config['simulation']['seed']) is int and 0<=config['simulation']['seed']<2**32,'invalid SE seed')
    require(type(config['simulation']['repetitions']) is int and 1<=config['simulation']['repetitions']<=20,'invalid repetitions')
    require(type(config['fit']['seed']) is int and 0<=config['fit']['seed']<2**32,'invalid fit seed')
    require(type(config['fit']['starts']) is int and 2<=config['fit']['starts']<=64,'invalid fit starts')
    require(type(config['fit']['max_nfev']) is int and 1<=config['fit']['max_nfev']<=10000,'invalid fit budget')
    for target in tasks:
        directory=inputs/target
        paths=[directory/(n+'.json') for n in ('jobs','scene','mapping','config')]
        jobs,scene,mapping,settings=[parse(p.read_bytes()) for p in paths]
        require(jobs['format_version']=='task-flow-design-jobs-1.0' and len(jobs['jobs'])==1,'one native job per target required')
        require(len(scene['tasks'])==1 and scene['tasks'][0]['id']==jobs['jobs'][0]['task_id']
            and scene['tasks'][0]['target']==target,'task/target mapping differs')
        task_ids[target]=jobs['jobs'][0]['task_id']
        job=jobs['jobs'][0]
        cat=within(directory,job['catalog_file']);req=within(directory,job['request_file']);paths.extend([cat,req])
        prepare_problem(parse(cat.read_bytes()),parse(req.read_bytes()))
        validate_document(scene);prepare(mapping,settings);prepare_execution(scene,settings)
        require(settings['organization_mode']=='primary_standby' and settings['max_members']==1,'unsupported scoring scope')
        if 'candidate_cap' in config:
            require(settings['budgets']['chains_per_task']==config['candidate_cap'],'candidate cap differs from bound input')
        require('knowledge' in scene and not any(k in scene['knowledge'] for k in ('sequences_inline','sequences_file')),
            'native adapter requires real knowledge and planned activity flows')
        with knowledge_context(scene) as (_,snapshot):
            for item in snapshot['files']:
                path=within(ROOT,item['path']);key=path.relative_to(ROOT).as_posix()
                require(key not in before_hashes or before_hashes[key]==item['sha256'],'knowledge changed between task snapshots')
                before_hashes[key]=item['sha256'];knowledge.add(path)
        per_task[target]=paths;sources.extend(paths)
        scenes.append(scene);mappings.append(mapping)
    from workflow_tools.formation_native import shared_scene
    shared_scene(scenes,mappings,config['joint_budget'])
    rule=parse(rules.read_bytes())
    require(len(set(task_ids.values()))==len(tasks),'duplicate native task identity')
    if 'interactive_query' in config:require(config['interactive_query']['task'] in task_ids.values(),'unknown interactive query task')
    require(set(rule['scope']['tasks'])==set(task_ids.values()) and rule['scope']['scenario']==config['scenario']
        and rule['scope']['input_scope']==config['input_scope'],'approved rule scope differs; new case needs its own approval')
    require(report.get('example_task') is None or report['example_task'] in task_ids.values(),'unknown report example task')
    # Input files stay external; byte bindings include base ontology and local knowledge.
    input_paths=sorted(set(sources)|knowledge)
    current_hashes=hashes(input_paths)
    require(all(before_hashes.get(k)==v for k,v in current_hashes.items()) and file_hash(rules)==before_rule_hash,
        'formal inputs or knowledge changed during preflight')
    return dict(inputs=inputs,rules=rules,run=run,per_task=per_task,knowledge=sorted(knowledge),
        input_paths=input_paths,input_hashes=current_hashes,rule_sha256=before_rule_hash,environment=env,rule=rule,task_ids=task_ids,
        downstream_capacity_supported='multi_role_capacity' in scenes[0]['policies'])


def command(revision,module,arguments):
    from workflow_tools.formation_process import run_supervised
    argv=[sys.executable,'-B','-m',module,*map(str,arguments)]
    log=revision/(module.rsplit('.',1)[-1]+'.log')
    result=run_supervised(argv,log,log.with_suffix('.process.json'),cwd=ROOT)
    require(result==0,'stage command failed; see '+str(log))
    return log.name


def warning(config,code,scope,evidence):
    if code not in WARNINGS or code not in config['allowed_warnings']:
        raise BlockedError('warning not allowed by configured policy: '+code)
    return dict(warning_code=code,severity='research_limitation' if code!='SEARCH_BOUNDED' else 'bounded_search',
        policy_id=config['experiment_id'],policy_version='1.0',affected_scope=scope,decision='allowed',evidence=evidence)


def bundle_files(directory,prefix):
    logical=parse((directory/'manifest.json').read_bytes())
    require(logical,'empty child manifest')
    for name,value in logical.items():require(file_hash(within(directory,name))==value,'child output manifest differs')
    return [prefix+'/manifest.json',*(prefix+'/'+n for n in logical)]


def execute(config,checked,*,resume=False,invocation_started=None,preflight_seconds=0.0,until=None):
    require(until in (None,'joint_network'),'unsupported requested execution scope')
    require(until is None or 'interactive_query' not in config,'interactive initialization cannot stop at joint network')
    require(until=='joint_network' or checked.get('downstream_capacity_supported',True),
        'current source/FDNA adapter requires multi-role capacity; this resource protocol supports --until joint_network only')
    from workflow_tools import formation_native as native
    from fdna.formation_task_outputs import load_checked_projection,compile_review
    from fdna.formation_rules import instantiate
    from fdna.formation_acceptance import audit_samples,audit_sweep
    from fdna.formation_fit_inputs import prepare as prepare_fits
    from workflow_tools.formation_readiness import launch_readiness,enforce_disk_reserve
    readiness=launch_readiness(config,checked['run'],resume=resume)
    if readiness['blockers']:raise BlockedError(dumps(readiness))
    runtime=Runtime(checked['run'],config['experiment_id'],resume=resume)
    if invocation_started is not None:runtime.timing_started=invocation_started
    runtime.preflight_seconds=preflight_seconds
    env=checked['environment'];rules=checked['rule'];stage_names=[]
    frozen_code=code('task_flow','design','adapters','fdna','workflow_tools/formation_native.py','workflow_tools/formation_archive_inputs.py',
        'workflow_tools/formation_pipeline.py','workflow_tools/formation_pipeline_state.py',
        'workflow_tools/run_formation_fdna_fits.py','workflow_tools/render_formation_dependency_examples.py',
        'workflow_tools/formation_readiness.py','workflow_tools/formation_process.py','workflow_tools/formation_interactive_stage.py')
    def stage_spec(name,deps,input_fn,action):
        stage_names.append(name)
        def bound_inputs():
            declared=input_fn()
            declared['effective_config']=configuration_binding(config,name)
            return declared
        def guarded_action(revision):
            enforce_disk_reserve(revision,config['resources']['stage_min_free_bytes'])
            return action(revision)
        return name,deps,bound_inputs,guarded_action
    def stage(name,deps,input_fn,action):
        return runtime.stage(*stage_spec(name,deps,input_fn,action))
    def batch(specs):
        from workflow_tools.formation_process import available_physical_memory
        policy=config['task_parallelism']
        require(available_physical_memory()>=policy['min_available_memory_bytes'],'insufficient available memory for configured task batch')
        return runtime.stage_batch([stage_spec(*s) for s in specs],max_workers=policy['workers'])
    def inputs(areas,paths=()):
        current=code(*areas,'workflow_tools/formation_pipeline.py','workflow_tools/formation_pipeline_state.py')
        current.update(code('workflow_tools/formation_process.py'))
        require(all(frozen_code.get(k)==v for k,v in current.items()),'implementation changed during controller invocation')
        actual=hashes(paths)
        frozen_inputs=dict(checked['input_hashes'])
        frozen_inputs[checked['rules'].relative_to(ROOT).as_posix()]=checked['rule_sha256']
        require(all(actual[k]==frozen_inputs[k] for k in actual),'formal input or knowledge changed since preflight')
        return dict(code=current,files=actual,digest_representation='sha256/raw-file-bytes-v1',environment=env)
    with run_lock(runtime.root):
        # Read authority only while holding the writer lock (avoid a stale read
        # when another invocation finished between construction and locking).
        if runtime.authority.exists():runtime.commit=parse(runtime.authority.read_bytes())
        require(runtime.commit['experiment_id']==config['experiment_id'],'experiment identity differs')
        bind_run_definition(runtime,config,until=until)
        def check_action(r):
            fresh=preflight(config)
            write_bundle(r/'payload',{'effective_config.json':dumps(config),'input_hashes.json':dumps(hashes(fresh['input_paths'])),
                'environment.json':dumps(env),'launch_readiness.json':dumps(readiness),'preflight.json':dumps(dict(status='passed',tasks=config['tasks'],
                    scope='schema and declared input/knowledge contracts; real HermiT occurs in native stages'))})
            return bundle_files(r/'payload','payload'),[]
        stage('input_preflight',[],lambda:inputs(['task_flow','design','adapters','workflow_tools/formation_native.py',
            'workflow_tools/formation_readiness.py'],paths=[*checked['input_paths'],checked['rules']]),check_action)
        natives=[];scores=[];score_names=[]
        # Preflight is an always-checked gate; native signatures bind their actual files,
        # not unrelated fit/simulation options in the effective configuration snapshot.
        fast = config.get('mode') == 'production_fast'
        expected_status = 'skipped' if fast else 'passed'
        def native_spec(target):
            directory=checked['inputs']/target;name='task/'+target+'/native'
            def native_action(r,directory=directory):
                log=command(r,'task_flow.team_feasibility',[*[v for n in ('jobs','scene','mapping','config') for v in ('--'+n,directory/(n+'.json'))],
                    '--output-dir',r/'payload',*(['--compact-report'] if config.get('compact_business_json',False) else []),
                    *(['--skip-verification'] if config.get('mode')=='production_fast' else [])])
                raw=(r/'payload/team_report.json').read_bytes()
                report_sha256=hashlib.sha256(raw).hexdigest()
                report=parse(raw)
                del raw
                require(report['independent_verification']['status']==expected_status and report['candidates'],'native candidate acceptance failed')
                require(all(a['owl_reasoning']['status']=='passed' and a['owl_reasoning']['engine']=='HermiT' for a in report['analyses']),
                    'fresh HermiT evidence missing')
                required=['payload/team_report.json','payload/summary.md','payload/timing.json',log]
                index=dict(task=target,report_sha256=report_sha256,
                    input_snapshot={key:report['input_snapshot'][key] for key in ('scene','mapping')},
                    candidates=list(report['candidates']),candidate_search_complete=report['candidate_search_complete'])
                (r/'payload/joint_native_index.json').write_text(dumps(index,compact=True),encoding='utf-8')
                required.append('payload/joint_native_index.json')
                for i in range(1,len(report['analyses'])+1):
                    required.extend('payload/analysis-%03d-'%i+n for n in ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
                warnings=[] if report['candidate_search_complete'] else [warning(config,'SEARCH_BOUNDED',name,report['budget'])]
                return required,warnings
            return name,[],lambda:inputs(['task_flow','design','adapters'],
                paths=[*checked['per_task'][target],*checked['knowledge']]),native_action
        def score_spec(target,n):
            name='task/'+target+'/native'
            score_name='task/'+target+'/score';score_names.append(score_name)
            def score_action(r,n=n):
                log=command(r,'workflow_tools.formation_native',['score','--native',n/'payload','--output',r/'payload',
                    '--reuse-native-verification',*(['--mode',config['mode']] if 'mode' in config else []),
                    *(['--compact-json'] if config.get('compact_business_json',False) else [])])
                require(parse((r/'payload/verification.json').read_bytes())['status']==expected_status,'score audit failed')
                return [log,*bundle_files(r/'payload','payload')],[]
            return score_name,[name],lambda:inputs(['task_flow','design','adapters','workflow_tools/formation_native.py']),score_action
        workers=config.get('task_parallelism',{}).get('workers',DEFAULT_PIPELINE_WORKERS)
        pipeline_evidence=[]
        if task_scheduler(config)=='pipeline_v1':
            from workflow_tools.formation_pipeline import run_pipeline
            parallel=config.get('task_parallelism',{})
            pairs=run_pipeline(runtime,config['tasks'],native_spec,score_spec,stage_spec,
                workers=parallel.get('workers',DEFAULT_PIPELINE_WORKERS),
                memory_floor=parallel.get('min_available_memory_bytes',DEFAULT_PIPELINE_MEMORY_FLOOR),
                evidence_files=pipeline_evidence)
            natives.extend(n/'payload' for n,s in pairs)
            scores.extend(s/'payload' for n,s in pairs)
        elif workers==1:
            for target in config['tasks']:
                n=stage(*native_spec(target));natives.append(n/'payload')
                s=stage(*score_spec(target,n));scores.append(s/'payload')
        else:
            for offset in range(0,len(config['tasks']),workers):
                tasks=config['tasks'][offset:offset+workers]
                revisions=batch([native_spec(t) for t in tasks])
                natives.extend(n/'payload' for n in revisions)
                scored=batch([score_spec(t,n) for t,n in zip(tasks,revisions)])
                scores.extend(s/'payload' for s in scored)
        def joint_action(r):
            scheduler_outputs=[]
            for path,digest in pipeline_evidence:
                require(file_hash(path)==digest,'pipeline evidence changed before joint publication')
                target=r/'scheduler'/path.name;target.parent.mkdir(exist_ok=True)
                shutil.copyfile(path,target)
                require(file_hash(target)==digest,'pipeline evidence copy differs')
                scheduler_outputs.append('scheduler/'+path.name)
            strategy=config.get('joint_search_strategy', 'frontier_slices' if config.get('mode')=='production_fast' else 'depth_first')
            stats=native.joint(config['tasks'],natives,scores,r/'payload',config['joint_budget'],
                resource_check=config.get('joint_resource_check','stateless'),
                search_strategy=strategy, search_quantum=config.get('joint_search_quantum',15000),
                search_time_budget=config.get('joint_search_time_budget_seconds'),
                search_priority=config.get('joint_search_priority','score'),
                native_publications={task:runtime.used[f'task/{task}/native'] for task in config['tasks']})
            warnings=[] if stats['optimality']=='proven' else [warning(config,'SEARCH_BOUNDED','joint_network',stats)]
            return [*bundle_files(r/'payload','payload'),*scheduler_outputs],warnings
        j=stage('joint_network',score_names,lambda:inputs(['task_flow','design','workflow_tools/formation_native.py']),joint_action)
        if until=='joint_network':
            require(environment()==env,'execution environment changed during run')
            result=runtime.finish(stage_names,dict(requested_scope='through_joint_network',
                downstream_analysis='not_requested',global_optimality='see_joint_search_and_warnings',empirical_validation='not_claimed'))
            print(dumps(dict(execution_integrity=result['execution_integrity'],requested_scope='through_joint_network',
                selected_network=str(j/'payload/selected_network.json'),downstream_analysis='not_requested')))
            return result
        def package_action(r):
            listing_records=[]
            audit=native.package(config['tasks'],natives,scores,j/'payload',hashes(checked['input_paths']),
                code('task_flow','design','adapters','workflow_tools/formation_native.py'),r/'payload',ROOT,input_scope=config['input_scope'],
                native_run=runtime.root if source_listing_mode(config)=='committed_manifest' else None,listing_records=listing_records,production_fast=fast)
            atomic_json(r/'native_archive_listing.json',dict(scope='current_run_archive_input_listing_only',records=listing_records,
                independent_source_consumer_checks='reuse_accepted' if fast else 'unchanged'))
            atomic_json(r/'source_acceptance.json',audit)
            manifest=verify(r/'payload',['index.json','joint/selected_network.json'])
            return [*(['accepted_projection_input.json'] if fast else []),'source_acceptance.json','native_archive_listing.json','payload/publication_manifest.json',*('payload/'+n for n in manifest['files'])],[]
        source=stage('source_package',['joint_network',*score_names],lambda:inputs(
            ['task_flow','design','adapters','fdna/formation_source.py','workflow_tools/formation_native.py',
             'workflow_tools/formation_archive_inputs.py'],paths=checked['input_paths']),package_action)/'payload'
        def projection_action(r):
            log=command(r,'fdna.formation_source', [*(['--production-fast'] if fast else []),'--source',source,'--workspace',ROOT,'--scenario',config['scenario'],'--output',r/'payload'])
            projection=parse((r/'payload/projection.json').read_bytes())
            require(projection['status']=='candidate_graph_review_pending','capability projection blocked')
            return [log,'payload/projection.json','payload/independent_verification.json','payload/summary.md'],[]
        p=stage('capability_facts',['source_package'],lambda:inputs(['fdna','task_flow']),projection_action)/'payload/projection.json'
        def structure_action(r):
            source_checks=[]
            projection=load_checked_projection(p,source,ROOT,verification_records=source_checks,
                                               consumer='task_output_structure',production_fast=fast)
            require(parse(checked['rules'].read_bytes())==rules,'rules changed since preflight')
            try:review=instantiate(projection,rules)
            except ValueError as exc:raise BlockedError(str(exc)) from exc
            network,model,side=compile_review(projection,review)
            write_bundle(r/'payload',{'review.json':dumps(review),'network.json':dumps(network),
                'model_template.json':dumps(model),'sidecar.json':dumps(side),'fact_verification.json':dumps(review['fact_verification']),
                'source_consumer_verification.json':dumps(source_checks[0])})
            return bundle_files(r/'payload','payload'),[]
        structure=stage('task_output_structure',['capability_facts'],lambda:inputs(['fdna','task_flow'],paths=[checked['rules']]),structure_action)/'payload'
        from fdna.formation_centrality import publish as publish_nodes, include as include_nodes
        def centrality_action(r):
            publish_nodes(structure,r/'payload',fast=fast)
            return bundle_files(r/'payload','payload'),[]
        centrality=stage('node_centrality',['task_output_structure'],lambda:inputs(['fdna']),centrality_action)/'payload'
        def se_action(r):
            log=command(r,'fdna.formation_simulation',['--structure',structure,'--projection',p,'--source',source,'--workspace',ROOT,
                '--config-output',r/'config','--output',r/'payload','--seed',config['simulation']['seed'],'--repetitions',config['simulation']['repetitions'],
                *(['--environment',*config['simulation']['environment']] if 'environment' in config['simulation'] else []),
                *(['--production-fast'] if fast else [])])
            if fast:
                audit=dict(status='skipped',scope='production_fast: no deterministic sample replay or independent scalar SE audit')
            else:
                network=parse((structure/'network.json').read_bytes());side=parse((structure/'sidecar.json').read_bytes())
                cfg=parse((r/'config/simulation_config.json').read_bytes())
                generated=dict(rows=parse((r/'payload/samples.json').read_bytes()),base_cases=parse((r/'payload/base_cases.json').read_bytes()),
                    baseline=parse((r/'payload/baseline_se.json').read_bytes())['node_values'],report=parse((r/'payload/generation_report.json').read_bytes()))
                audit=audit_samples(network,side,cfg,generated)
            atomic_json(r/'sample_audit.json',audit)
            return [log,'sample_audit.json',*bundle_files(r/'config','config'),*bundle_files(r/'payload','payload')],[]
        se=stage('se_generation',['task_output_structure'],lambda:inputs(['fdna','task_flow']),se_action)
        samples=se/'payload/samples.json'
        def fit_input_action(r):
            prepare_fits(structure,samples,r/'payload',**config['fit'])
            return bundle_files(r/'payload','payload'),[]
        fit_inputs=stage('fit_inputs',['se_generation','task_output_structure'],lambda:inputs(['fdna']),fit_input_action)/'payload'
        def fit_action(r):
            log=command(r,'workflow_tools.run_formation_fdna_fits',['--source',source,'--projection',p,'--structure',structure,
                '--samples',samples,'--configs',fit_inputs,'--output',r/'payload',*(['--production-fast'] if fast else [])])
            manifest=(read_manifest if fast else verify)(r/'payload',['comparison.json']);warnings=[]
            for mode in ('base','free_delta'):
                review=parse((r/'payload'/mode/'review.json').read_bytes())
                require(review['independent_prediction_audit']['status']==expected_status,'unexpected prediction audit policy')
                for flag,count in review['warning_counts'].items():
                    warnings.append(warning(config,flag,'fit/'+mode,dict(count=count)))
                if any(k!='no_issue_detected_under_tested_conditions' and v for k,v in review['identifiability_counts'].items()):
                    warnings.append(warning(config,'PARAMETERS_NOT_IDENTIFIED','fit/'+mode,review['identifiability_counts']))
                if mode=='base' and any(m['rmse']>1e-8 for m in review['independent_prediction_audit']['metrics'] if m['prediction']=='local'):
                    warnings.append(warning(config,'BASE_EXPRESSION_ERROR','fit/base','Retained observed-target prediction errors; see review.json'))
            return [log,'payload/publication_manifest.json',*('payload/'+n for n in manifest['files'])],warnings
        fit=stage('fit_and_publish',['fit_inputs','se_generation','task_output_structure','capability_facts','source_package'],
            lambda:inputs(['fdna','task_flow','workflow_tools/run_formation_fdna_fits.py']),fit_action)/'payload'
        if 'interactive_query' in config:
            from workflow_tools.formation_interactive_stage import prepare as prepare_interactive,report as interactive_report
            def point_action(r):
                point=prepare_interactive(fit,structure,samples,config['interactive_query'],runtime.commit['run_id'],r/'payload',production_fast=fast)
                warnings=[]
                if any(n['current']<0 for n in point['nodes']):
                    require(not point['supported'],'negative interactive prediction inside marked training support')
                    warnings.append(warning(config,'NEGATIVE_EXTRAPOLATION','interactive_point',point))
                return bundle_files(r/'payload','payload'),warnings
            point=stage('interactive_point',['fit_and_publish','task_output_structure','se_generation'],
                lambda:inputs(['fdna','workflow_tools/formation_interactive_stage.py']),point_action)
            def point_report_action(r):
                required,warnings=interactive_report(r,point,runtime,source_verification_layers(runtime,production_fast=fast),production_fast=fast)
                return include_nodes(r,centrality,required),warnings
            report=stage('final_report',['interactive_point','fit_and_publish','task_output_structure','node_centrality'],
                lambda:inputs(['workflow_tools/formation_interactive_stage.py','fdna/formation_centrality.py']),point_report_action)
            require(environment()==env,'execution environment changed during run')
            result=runtime.finish(stage_names,dict(node_centrality_recheck='skipped' if fast else 'passed',task_replay=expected_status,prediction_replay=expected_status,
                sample_replay=expected_status,downstream_source_replay=expected_status,fit_publication_recheck=expected_status,
                grid_replay='not_requested',
                requested_scope='interactive_initialization_and_one_point',
                formal_full_analysis=False,full_scan_executed=False,parameter_identifiability='not_established',
                applicability='declared_synthetic_task_output_model',empirical_validation='not_claimed'))
            print(dumps(dict(execution_integrity=result['execution_integrity'],requested_scope='interactive_initialization_and_one_point',
                report=str(report/'payload/交互初始化与单点传播报告.md'))))
            return
        def scan_action(r):
            log=command(r,'fdna.formation_dependency_sweep',['--fit',fit,'--structure',structure,'--samples',samples,'--output',r/'payload',
                *(['--production-fast'] if fast else [])])
            if fast:
                counts=parse((r/'payload/verification.json').read_bytes())
                audit=dict(status='skipped',scope='production_fast: no independent grid replay',
                    points_checked=0,scan_points=counts['scan_points'],max_closed_form_difference=None,
                    negative_points=counts['negative_points'],
                    negative_points_inside_marked_support=counts['negative_points_inside_marked_support'])
            else:
                audit=audit_sweep(r/'payload',parse((structure/'network.json').read_bytes()),parse((structure/'sidecar.json').read_bytes()))
            atomic_json(r/'sweep_audit.json',audit)
            warnings=[]
            if audit['negative_points']:
                require(audit['negative_points_inside_marked_support']==0,'negative predictions inside marked training support')
                warnings.append(warning(config,'NEGATIVE_EXTRAPOLATION','dependency_scan',audit))
            figures=parse((r/'payload/figure_manifest.json').read_bytes())
            for name,value in figures.items():require(file_hash(within(r/'payload',name))==value,'scan figure changed')
            return [log,'sweep_audit.json','payload/figure_manifest.json',*('payload/'+n for n in figures),*bundle_files(r/'payload','payload')],warnings
        scan=stage('dependency_scan',['fit_and_publish','task_output_structure','se_generation'],lambda:inputs(['fdna']),scan_action)
        def report_action(r):
            # Copy the accepted scan for derived rendering: published scan is immutable.
            shutil.copytree(scan/'payload',r/'payload')
            arguments=['--directory',r/'payload','--structure',structure]
            if config.get('report',{}).get('example_task') is not None:
                arguments.extend(['--example-task',config['report']['example_task']])
            log=command(r,'workflow_tools.render_formation_dependency_examples',arguments)
            required,warnings=final_report(r,config,runtime,scan,structure,log)
            return include_nodes(r,centrality,required),warnings
        font=next((Path(p) for p in ['C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simhei.ttf'] if Path(p).is_file()),None)
        require(font is not None,'Chinese report font missing')
        report=stage('final_report',['dependency_scan','fit_and_publish','task_output_structure','node_centrality'],lambda:dict(
            **inputs(['workflow_tools/render_formation_dependency_examples.py','fdna/formation_centrality.py']),font_sha256=file_hash(font)),report_action)
        require(environment()==env,'execution environment changed during run')
        result=runtime.finish(stage_names,dict(node_centrality_recheck='skipped' if fast else 'passed',task_replay=expected_status,prediction_replay=expected_status,parameter_identifiability='not_established',
            sample_replay=expected_status,downstream_source_replay=expected_status,fit_publication_recheck=expected_status,
            grid_replay=expected_status,
            applicability='declared_synthetic_task_output_model',empirical_validation='not_claimed',
            business_error_acceptance='not_assessed',business_assumptions='approved_assumption',extrapolation='see_stage_warnings'))
        print(dumps(dict(execution_integrity=result['execution_integrity'],report=str(report/'payload/能力依赖分析报告.md'))))


def source_verification_layers(runtime,*,production_fast=False):
    """Read published evidence for three distinct claims; never infer from exit 0."""
    if 'source_package' not in runtime.used:
        return dict(status='not_assessed',reason='No source-package stage in supplied evidence; no source acceptance claimed')
    def location(stage,relative):
        pointer=runtime.used[stage]
        return runtime.root/pointer['revision']/relative
    source=location('source_package','payload')
    outer_path=location('source_package','source_acceptance.json')
    outer=parse(outer_path.read_bytes());internal=parse((source/'integrity_report.json').read_bytes())
    publication=file_hash(source/'publication_manifest.json')
    require(outer['status']=='passed' and outer['consumer']=='source_package_outer_acceptance'
        and outer['source_publication_sha256']==publication,'outer source acceptance is missing or differs')
    consumers=[]
    paths=[('capability_facts','payload/projection.json'),
           ('task_output_structure','payload/source_consumer_verification.json'),
           ('se_generation','payload/source_consumer_verification.json'),
           ('fit_and_publish','payload/base/source_consumer_verification.json')]
    for stage,relative in paths:
        path=location(stage,relative);record=parse(path.read_bytes())
        if stage=='capability_facts':record=record['source_consumer_verification']
        expected=('reused' if stage=='capability_facts' else 'skipped') if production_fast else 'passed'
        require(record['status']==expected and record['consumer']==stage and record['source_publication_sha256']==publication,
            'source consumer verification differs: '+stage)
        consumers.append(dict(stage=stage,evidence_path=str(path),evidence_file_sha256=file_hash(path),verification=record))
    return dict(status='separately_recorded',source_publication_sha256=publication,
        internal_or_historical_record=dict(evidence=internal,file_sha256=file_hash(source/'integrity_report.json'),
            interpretation='Original producer/historical record only; pending is not passed'),
        current_outer_acceptance=dict(evidence=outer,evidence_path=str(outer_path),file_sha256=file_hash(outer_path)),
        fdna_consumer_rechecks=consumers)


def final_report(revision,config,runtime,scan,structure,log):
    directory=revision/'payload';side=parse((structure/'sidecar.json').read_bytes())
    qualitative=parse((directory/'qualitative_dependencies.json').read_bytes())
    audit=parse((scan/'sweep_audit.json').read_bytes())
    fast=config.get('mode')=='production_fast'
    source_layers=source_verification_layers(runtime,production_fast=fast)
    identity_count=len({n['shared_capability_candidate_id'] for n in side['outputs']})
    text=['# 文献式模拟能力依赖分析报告','',
        f"实验：{config['experiment_id']}；Run：{runtime.commit['run_id']}。",'',
        f"本次结构含 {len(side['outputs'])} 个任务产出状态、{identity_count} 个能力身份；状态数量不是装备数量。",
        f"任务内直接依赖 {len(qualitative['direct'])} 条、间接路径 {len(qualitative['indirect'])} 条；跨任务供需边 {qualitative['cross_task_supply_edges']} 条。",'',
        (f"计算 {audit['scan_points']} 个扫描点，未执行独立全网格复算。"
         if fast else f"完成 {audit['points_checked']} 个扫描点的标量方程及覆盖标记核验；最大差 {audit['max_closed_form_difference']:.3g}。"),
        f"外推负值 {audit['negative_points']} 点；标记覆盖范围内负值 {audit['negative_points_inside_marked_support']} 点。",'',
        '基础FDNA与独立δ模型使用相同冻结样本及划分，保留误差、不可辨识及外推负值，不裁剪或反改样本。',
        'SE为固定协议的模拟能力产出，不是实测成功概率。通信中继只是条件；容量内不额外施加并发SE退化。',
        '响应增益描述所选拟合模型的任务内依赖，不证明因果关系、参数唯一性、整机重要度或现实可靠性。',
        '本轮不包含故障概率、维修或恢复调度。业务误差门槛未评估。', '',
        '运行完整性由根 commit.json 指向的最终 run_manifest 单独判定；本报告文件存在不代表完整运行成功。','',
        '详细数值见 sensitivity.csv、task_results.csv、curves.json；拟合误差与参数诊断见 fit_and_publish 的 comparison.json 及两模型 review.json。','',
        '## 模型误差与适用边界','',
        '以下为本次固定留出集误差，保留基础模型的表达限制。误差小不证明参数唯一；边际覆盖不证明联合适用域。','',
        '| 模型 | 环境 | 预测方式 | 留出RMSE | 留出MAE | 最大绝对误差 |',
        '| --- | --- | --- | ---: | ---: | ---: |']
    fit=runtime.root/runtime.used['fit_and_publish']['revision']/'payload'
    comparison=parse((fit/'comparison.json').read_bytes())
    for metric in comparison['metrics']:
        if metric['split']=='holdout' and metric['prediction'] in ('local','recursive'):
            text.append('| {model} | {group} | {prediction} | {rmse:.6g} | {mae:.6g} | {max_absolute_error:.6g} |'.format(**metric))
    text.extend(['','## 任务内直接与间接传播','',
        'R→D及D→A为批准的任务内直接供需关系；R经D影响A是间接路径。物理共享与通信中继均不自动构成跨任务供需。','',
        '| 任务 | R | D | A | 正常环境δ：R→A覆盖区间增益 | 正常环境δ：D→A覆盖区间增益 |',
        '| --- | --- | --- | --- | ---: | ---: |'])
    for row in parse((directory/'task_results.json').read_bytes()):
        def number(value):return '无足够覆盖点' if value is None else format(value,'.6g')
        text.append('| '+ ' | '.join([row['task_id'],row['R'],row['D'],row['A'],
            number(row['R_to_A_supported_gain']),number(row['D_to_A_supported_gain'])])+' |')
    text.extend(['','增益只比较受影响方程输入落在各自训练边际范围内的扫描点；终端自身指定是对照，不纳入依赖排名。各任务的有效区间见 task_results.csv。',
        '共享物理伙伴关联的任务产出仍单独计算；不把状态数解释为装备数量。','',
        '## 核验及来源','',
        ('**快速生产模式：跳过构链复核、场景二次推理、评分重算、逐样本预测复算、模拟样本回放、下游来源重建、拟合发布重复验包、独立投影、曲线核心抽查和全网格独立复算。误差取自拟合预测，负值按原曲线统计。**'
         if config.get('mode')=='production_fast' else '各阶段原生核验、独立容量重建、逐运行规则匹配、SE确定性回放、拟合标量预测核验和扫描全网格标量审计均由阶段 acceptance.json 及其发布清单绑定。'),
        '来源和核验代码与字节摘要见 stage_evidence.json；同一用户可信本机环境，不宣称数字签名或对抗同权限修改。','',
        '内部/历史来源记录、本次外层验收、后续FDNA消费者核验分别列于 source_verification_layers.json，不合并为单个来源通过声明。',''])
    if source_layers['status']=='separately_recorded':
        internal=source_layers['internal_or_historical_record']['evidence']
        text.extend(['| 核验层 | 本次记录 | 含义 |','| --- | --- | --- |',
            '| 来源包内部/历史记录 | '+internal.get('status','not_recorded')+' | 原记录保留；pending不表示已通过 |',
            '| 本次外层来源包验收 | passed | 实际load_bundle及独立容量重建 |'])
        for row in source_layers['fdna_consumer_rechecks']:
            record=row['verification']
            detail='复用已发布投影，未重新读取来源包或重建容量' if record['status']=='skipped' else '本次针对同一来源发布摘要重新核验'
            if record['status']=='reused':
                detail='复用同轮来源验收，跳过独立投影'
            text.append('| 后续FDNA消费者：'+row['stage']+' | '+record['status']+' | '+detail+' |')
    else:text.append('本报告辅助输入未包含来源包阶段证据：not_assessed，不声称来源验收通过。')
    timing=runtime.timing_summary()
    atomic_json(directory/'timing_before_report_completion.json',timing)
    text.extend(['','## 运行计时','',
        '以下仅为本次调用已完成阶段的墙钟时间；阶段复用只计完整性检查耗时，不冒称重新计算。最终完整计时见根Run发布清单的 timing；本报告生成自身尚未计完。',
        '输入到最后一个原生候选阶段的累计时间包括穿插的评分。并行任务区间可能重叠，不能直接相加替代总墙钟。','',
        '| 阶段组 | 累计执行区间/秒 | 去重执行墙钟/秒 | 复用检查/秒 | 失败尝试/秒 |','| --- | ---: | ---: | ---: | ---: |'])
    labels={'input_and_native_chains':'输入与原生候选链','scoring_and_joint_network':'评分与联合选网',
        'source_and_dependency_analysis':'来源准备与后续依赖分析'}
    for key,row in timing['groups'].items():
        text.append('| '+labels[key]+' | '+ ' | '.join(format(row[k],'.3f') for k in
            ('executed_seconds','executed_wall_seconds','reuse_check_seconds','failed_seconds'))+' |')
    text.extend(['','## 图件索引',''])
    atomic_json(directory/'source_verification_layers.json',source_layers)
    atomic_json(directory/'stage_evidence.json',dict(run_id=runtime.commit['run_id'],stages=runtime.used,
        sweep_audit=audit,source_verification_layers=source_layers,
        scope='stage publications before final report; final Run authority is root commit.json'))
    figures=parse((directory/'figure_manifest.json').read_bytes())
    examples=parse((directory/'example_figure_manifest.json').read_bytes())['files'];figures.update(examples)
    for name,value in figures.items():
        require(file_hash(within(directory,name))==value,'final figure mismatch')
        text.append('- ['+name+']('+name+')')
    atomic_json(directory/'figure_index.json',figures)
    (directory/'能力依赖分析报告.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    required=[log,'payload/能力依赖分析报告.md','payload/timing_before_report_completion.json','payload/stage_evidence.json','payload/source_verification_layers.json','payload/figure_index.json','payload/example_figure_manifest.json',
        'payload/identity_and_path_context.json','payload/sensitivity_rankings.json','payload/task_results.json','payload/task_results.csv',
        *('payload/'+n for n in figures),*bundle_files(directory,'payload'),'payload/figure_manifest.json']
    return sorted(set(required)),[]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True);parser.add_argument('--check',action='store_true')
    parser.add_argument('--workers',type=int,choices=PIPELINE_WIDTHS,
        help='Pipeline workers for native and score stages (default: 3). Must match any configured width.')
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--until',choices=['joint_network'],help='Publish the requested planning scope without running downstream FDNA')
    args=parser.parse_args()
    invocation_started=perf_counter()
    config=parse(args.config.read_bytes())
    try:config=select_pipeline_workers(config,args.workers)
    except ValueError as exc:parser.error(str(exc))
    checked=preflight(config)
    preflight_seconds=perf_counter()-invocation_started
    from workflow_tools.formation_readiness import launch_readiness
    readiness=launch_readiness(config,checked['run'],resume=args.resume)
    if args.check:
        print(dumps(dict(status='blocked' if readiness['blockers'] else 'preflight_passed',input_validation='passed',
            scheduler=task_scheduler(config),workers=config.get('task_parallelism',{}).get('workers',DEFAULT_PIPELINE_WORKERS),
            tasks=config['tasks'],input_files=len(checked['input_paths']),
            implementation_hashes=code('workflow_tools/formation_readiness.py','workflow_tools/formation_process.py'),
            environment=checked['environment'],
            input_snapshot_sha256=hashlib.sha256(dumps(checked['input_hashes']).encode('utf-8')).hexdigest(),
            input_snapshot_representation='UTF-8 dumps of raw-file-byte SHA-256 mapping; not logical content identity',
            run_directory=str(checked['run']),launch_readiness=readiness,fresh_owl=False,execution='not_run')))
        return 2 if readiness['blockers'] else 0
    if readiness['blockers']:
        print(dumps(dict(status='blocked',input_validation='passed',launch_readiness=readiness,execution='not_run')))
        return 2
    execute(config,checked,resume=args.resume,invocation_started=invocation_started,preflight_seconds=preflight_seconds,until=args.until);return 0


if __name__=='__main__':raise SystemExit(main())
