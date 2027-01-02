"""Run the declared base-then-delta comparison on immutable formation samples.

Uses the existing fitting/workflow/analysis functions unchanged. Full reports
and point tables are losslessly archived; small diagnostic/model outputs stay
ordinary JSON. No generated mechanism coefficients initialize fitted parameters.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import math
from pathlib import Path
import sys
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from fdna.formation_source import parse,file_hash,require,within
from fdna.formation_task_outputs import load_checked_projection,compile_review
from fdna.network_workflow import fit_network,analyze_dependencies,export_outputs
from fdna.structure import digest
from fdna.workflow_common import dumps,write_bundle
from fdna.engine import evaluate
from fdna.additive import evaluate_additive,ADDITIVE_MODEL
from fdna.formation_publication import publish, inspect_archive, write_manifest


def finalize_publication(output, protocol, *, production_fast=False):
    """Accept both complete models and every declared environment before release."""
    output=Path(output)
    require(protocol['order']==['base','free_delta'],'requires base then separate delta model')
    required=['comparison.json']
    comparison=parse((output/'comparison.json').read_bytes())
    require([b['model'] for b in comparison['input_bindings']]==protocol['order'],'missing comparison models')
    for mode in protocol['order']:
        directory=output/mode
        review=parse((directory/'review.json').read_bytes())
        audit=review['independent_prediction_audit']
        require(review['native_computation_status']=='complete','incomplete fit: '+mode)
        if production_fast:
            require(audit['status']=='skipped' and audit.get('metrics_source')=='native_points'
                    and 'max_prediction_difference' in audit and audit['max_prediction_difference'] is None,
                    'fast fit must disclose skipped prediction replay')
        else:
            require(audit['status']=='passed', 'incomplete or unaudited fit: '+mode)
            require(audit['max_prediction_difference']<=1e-8,'prediction audit tolerance exceeded')
        rows=audit['node_results']
        groups=protocol.get('expected_groups',sorted({r['group'] for r in rows}))
        receivers=protocol.get('expected_receivers',sorted({r['node'] for r in rows}))
        require(groups and receivers and len(rows)==len(groups)*len(receivers),'fit coverage incomplete')
        require({(r['group'],r['node']) for r in rows}=={(g,n) for g in groups for n in receivers}
                and all(r['status']=='fitted' and r['model']==mode for r in rows),'missing fitted receiver/environment')
        logical=parse((directory/'manifest.json').read_bytes())
        storage=parse((directory/'storage_manifest.json').read_bytes())
        entries=storage['entries']
        if not production_fast:
            inspected=inspect_archive(directory/'evidence.zip')
            require(file_hash(directory/'evidence.zip')==storage['sha256'],'native archive binding differs')
            for name, expected in entries.items():
                actual=inspected.get(name,{})
                require(actual.get('sha256')==expected['sha256']==logical.get(name)
                        and actual.get('bytes')==expected['uncompressed_bytes']
                        and actual.get('crc32')==expected['crc32'],'native archived logical output differs')
            require(set(inspected)==set(entries),'native archive coverage differs')
            for name,value in logical.items():
                if name not in entries:
                    require(file_hash(within(directory.resolve(),name))==value,'logical fit output differs: '+name)
        require('workflow_report.json' in entries,'missing archived fit report')
        names=['manifest.json','storage_manifest.json','evidence.zip',*sorted(set(logical)-set(entries))]
        for group in groups:
            for prefix in ('fitted_models','nominal_evaluations'):
                require(prefix+'/'+group+'.json' in logical,'missing environment export')
            if mode=='free_delta':require('extensions/'+group+'.json' in logical,'missing delta extension')
        required.extend(mode+'/'+n for n in names)
    if production_fast:
        # Use the writer's logical digests and ZIP metadata. The outer stage
        # still publishes its own run-bound evidence for resume and consumers.
        files={}
        for name in required:
            path=within(output.resolve(),name)
            if name.endswith('/evidence.zip'):
                storage=parse((path.parent/'storage_manifest.json').read_bytes())
                entries={key:dict(sha256=v['sha256'],bytes=v['uncompressed_bytes'],crc32=v['crc32'])
                         for key,v in storage['entries'].items()}
                files[name]=dict(sha256=storage['sha256'],bytes=path.stat().st_size,entries=entries)
            else:
                files[name]=dict(sha256=file_hash(path),bytes=path.stat().st_size)
        write_manifest(output,required,files)
    else:
        publish(output,required)
    return required


def stats(target,prediction):
    require(len(target)==len(prediction) and bool(target),'empty/mismatched prediction vectors')
    errors=[p-y for p,y in zip(prediction,target)]
    return dict(count=len(errors),rmse=math.sqrt(math.fsum(x*x for x in errors)/len(errors)),
                mae=math.fsum(abs(x) for x in errors)/len(errors),max_absolute_error=max(map(abs,errors)))


def scalar(parameters,inputs,delta=0.):
    return min(math.fsum(p['alpha']*x+100*(1-p['alpha']) for p,x in zip(parameters,inputs))/len(parameters),
               min(x+p['beta'] for p,x in zip(parameters,inputs)))+delta


def equivalent_parameters(local):
    if local['status']!='fitted':return dict(status='not_assessed',reason=local['status'])
    row=local['fit']['receivers'][0]
    records=local['fit']['samples_snapshot']['records'];names=row['feeders']
    original=[row['parameters'][0]['alpha'],row['parameters'][0]['beta']]+([row['delta']] if row['delta_bounds'] else [])
    require(len(names)==1,'this comparison witness expects one parent')
    base_delta=row['delta'] or 0.
    def prediction(values,r):
        return scalar([dict(alpha=values[0],beta=values[1])],[r['node_values'][names[0]]],values[2] if len(values)==3 else base_delta)
    candidates=[]
    for a in (0.,.25,.5,.75,1.):
        v=list(original);v[0]=a;candidates.append(v)
    for b in (0.,25.,50.,75.,100.):
        v=list(original);v[1]=b;candidates.append(v)
    diagnostic=local.get('diagnostic') or {}
    probe=diagnostic.get('null_probe') or {}
    if probe.get('feasible'):candidates.append(probe['parameters_after'])
    candidates.extend(a['parameters'] for a in diagnostic.get('near_starts',[]))
    witnesses=[]
    for values in candidates:
        significant=(abs(values[0]-original[0])>.001 or any(abs(a-b)>.1 for a,b in zip(values[1:],original[1:])))
        if not significant:continue
        differences={split:max((abs(prediction(values,r)-prediction(original,r)) for r in records if r['split']==split),default=0.)
                     for split in ('train','holdout')}
        if differences['train']<=1e-6:
            witnesses.append(dict(parameters=values,max_train_prediction_change=differences['train'],
                                   max_holdout_prediction_change=differences['holdout']))
    exact=[w for w in witnesses if w['max_holdout_prediction_change']<=1e-6]
    sensitivity=row['sensitivity']
    status=('not_identified_on_sampled_inputs' if exact else
            'weakly_identified' if sensitivity['local_jacobian_rank']<sensitivity['parameter_count'] or witnesses else
            'no_issue_detected_under_tested_conditions')
    return dict(status=status,selected_parameters=original,parameter_order=['alpha','beta']+(['delta'] if row['delta_bounds'] else []),
        local_rank=sensitivity['local_jacobian_rank'],parameter_count=sensitivity['parameter_count'],
        inactive_parameters=sensitivity['inactive_parameters'],
        sod_active_rows=sensitivity['sod_active_rows'],cod_active_rows=sensitivity['cod_active_rows'],
        excluded_tie_rows=sensitivity['excluded_tie_rows'],equivalent_witnesses=witnesses,
        near_optimal_multistart_ranges=({name:[min(v['parameters'][i] for v in diagnostic['near_starts']),
                                                   max(v['parameters'][i] for v in diagnostic['near_starts'])]
                                       for i,name in enumerate(diagnostic['parameter_names'])} if diagnostic.get('near_starts') else {}),
        interval_interpretation='Observed near-optimal start ranges only; not confidence intervals.',
        global_uniqueness_established=False)


def audit_and_summarize(report,rows,*,production_fast=False):
    """Summarize predictions, independently recomputing them unless explicitly skipped."""
    network=report['network_snapshot'];summary=[];node_records=[];maximum=0.
    incoming=defaultdict(list)
    for e in network['edges']:incoming[e['receiver']].append(e['feeder'])
    for job in report['jobs']:
        group=job['fit_group'];selected=[r for r in rows if r['fit_group']==group]
        local={l['node']:l['fit']['receivers'][0] for l in job['local_fits'] if l.get('fit')}
        points={(p['sample_id'],p['node']):p for p in job['points']}
        train_means={n:math.fsum(r['node_values'][n] for r in selected if r['split']=='train')/sum(r['split']=='train' for r in selected)
                     for n in report['topology']['receivers']}
        predictions=[]
        if production_fast:
            require(len(points)==len(job['points'])==len(selected)*len(report['topology']['receivers']),
                    'native prediction coverage differs')
        for r in selected:
            if production_fast:
                for n in report['topology']['receivers']:
                    point=points.get((r['sample_id'],n))
                    require(point and point['target']==r['node_values'][n] and point['split']==r['split'],
                            'native prediction sample or target differs')
                    predictions.append(dict(node=n,split=r['split'],target=point['target'],
                        local=point['local_prediction'],recursive=point['recursive_prediction'],
                        constant=train_means[n],base_deficit=point['base_local_deficit']))
                continue
            propagated={}
            for n in report['topology']['order']:
                if n not in incoming:propagated[n]=r['predictor_values'][n];continue
                fit=local.get(n)
                if not fit or fit['status']!='fitted' or any(propagated[p] is None for p in incoming[n]):
                    propagated[n]=None;continue
                parameters=sorted(fit['parameters'],key=lambda p:p['feeder'])
                propagated[n]=scalar(parameters,[propagated[p['feeder']] for p in parameters],fit['delta'] or 0.)
                lp=scalar(parameters,[r['predictor_values'][p['feeder']] for p in parameters],fit['delta'] or 0.)
                point=points[r['sample_id'],n]
                require(point['target']==r['node_values'][n],'target record changed')
                maximum=max(maximum,abs(lp-point['local_prediction']),abs(propagated[n]-point['recursive_prediction']))
                predictions.append(dict(node=n,split=r['split'],target=r['node_values'][n],local=lp,recursive=propagated[n],
                                        constant=train_means[n],base_deficit=max(0.,min(r['predictor_values'][p] for p in incoming[n])-r['node_values'][n])))
        if not production_fast:
            require(maximum<=1e-8,'independent scalar prediction differs from native workflow')
        for split in ('train','holdout'):
            own=[p for p in predictions if p['split']==split]
            if not own:continue
            for kind in ('local','recursive','constant'):
                st=stats([p['target'] for p in own],[p[kind] for p in own])
                summary.append(dict(group=group,model=job['model'],split=split,prediction=kind,
                    base_local_rmse_lower_bound=math.sqrt(math.fsum(p['base_deficit']**2 for p in own)/len(own)) if kind=='local' and job['model']=='base' else None,**st))
        for local_entry in job['local_fits']:
            fit=local_entry['fit']['receivers'][0] if local_entry.get('fit') else {}
            node_records.append(dict(group=group,model=job['model'],node=local_entry['node'],status=local_entry['status'],
                flags=local_entry['flags'],parameters=fit.get('parameters'),delta=fit.get('delta'),
                metrics=fit.get('metrics'),identifiability=equivalent_parameters(local_entry),
                independent_geometry=local_entry.get('diagnostic')))
    if production_fast:
        return dict(status='skipped',scope='production_fast: no independent local or recursive prediction replay',
                    metrics_source='native_points',max_prediction_difference=None,metrics=summary,node_results=node_records,
                    prediction_business_acceptance='not_assessed_no_confirmed_business_error_threshold')
    return dict(status='passed',scope='all available predictions independently recomputed; not business error acceptance',
                max_prediction_difference=maximum,metrics=summary,node_results=node_records,
                prediction_business_acceptance='not_assessed_no_confirmed_business_error_threshold')


def archive_native(directory, *, production_fast=False):
    """Archive our own full evidence losslessly before removing duplicate exports."""
    logical=parse((directory/'manifest.json').read_bytes())
    names=[n for n in ('workflow_report.json','逐条预测.csv','局部排除记录.csv') if (directory/n).exists()]
    archive=directory/'evidence.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name in names:z.write(directory/name,name)
    if not production_fast:
        verified=inspect_archive(archive)
        require(set(verified)==set(names),'archive entry coverage mismatch')
    entries={}
    with zipfile.ZipFile(archive) as z:
        for name in names:
            if not production_fast:
                actual=verified[name]
                require(actual['sha256']==logical[name]==file_hash(directory/name),'archive content mismatch')
            info=z.getinfo(name)
            entries[name]=dict(sha256=logical[name],uncompressed_bytes=info.file_size,compressed_bytes=info.compress_size,crc32=info.CRC)
    for name in names:(directory/name).unlink()
    (directory/'storage_manifest.json').write_text(dumps(dict(archive='evidence.zip',sha256=file_hash(archive),entries=entries,
        logical_manifest='manifest.json',note='Archived exports remain available as ZIP entries; small parameter/status/metric tables remain ordinary files.')),encoding='utf-8')


def fitted_exports(report,template,baseline,side):
    files={};roots=report['topology']['roots']
    scenario=dict(id='explicit_nominal_reference',basis='Noise-free nominal root SE fixed before fitting; not selected by fit quality.',node_values={n:baseline[n] for n in roots})
    for job in report['jobs']:
        if job['status']!='complete':continue
        lookup={l['node']:l['fit']['receivers'][0] for l in job['local_fits']}
        model=deepcopy(template)
        for edge in model['edges']:
            p=next(p for p in lookup[edge['receiver']]['parameters'] if p['feeder']==edge['feeder'])
            edge.update(alpha=p['alpha'],beta=p['beta'])
        model['scope']='Fitted simulation model; parameter non-uniqueness and extrapolation must be read with review.json.'
        extension=dict(model=ADDITIVE_MODEL,basis='Separate fitted bounded delta comparison; not base equations.',
            delta_values={n:lookup[n]['delta'] or 0. for n in lookup},output_policy='no_clipping')
        evaluation=evaluate_additive(model,scenario,extension) if job['model']=='free_delta' else evaluate(model,scenario)
        require(evaluation['status']=='complete','nominal fitted-model evaluation blocked')
        key=job['fit_group']
        files['fitted_models/'+key+'.json']=dumps(model)
        files['nominal_evaluations/'+key+'.json']=dumps(evaluation)
        if job['model']=='free_delta':files['extensions/'+key+'.json']=dumps(extension)
    files['nominal_root_scenario.json']=dumps(scenario)
    files['task_output_identity.json']=dumps(dict(node_semantics=side['node_semantics'],outputs=side['outputs'],shared_partners=side['shared_partners']))
    return files


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--projection',type=Path,required=True)
    p.add_argument('--structure',type=Path,required=True);p.add_argument('--samples',type=Path,required=True)
    p.add_argument('--configs',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--production-fast',action='store_true',help='Use native prediction points for metrics without independent sample replay')
    args=p.parse_args()
    output=args.output.resolve()
    require(not output.exists(),'output must be new')
    for protected in (args.source.resolve(),args.structure.resolve(),args.samples.resolve().parent,args.configs.resolve()):
        require(not output.is_relative_to(protected) and not protected.is_relative_to(output),'output overlaps inputs')
    source_checks=[]
    projection=load_checked_projection(args.projection,args.source,ROOT,
        verification_records=source_checks,consumer='fit_and_publish',production_fast=args.production_fast)
    network=parse((args.structure/'network.json').read_bytes());side=parse((args.structure/'sidecar.json').read_bytes())
    if args.production_fast:
        expected_template=parse((args.structure/'model_template.json').read_bytes())
    else:
        expected_network,expected_template,expected_side=compile_review(projection,parse((args.structure/'review.json').read_bytes()))
        require(network==expected_network and side==expected_side,'structure no longer matches approved source')
    for directory in (args.structure,args.samples.parent):
        for name,value in parse((directory/'manifest.json').read_bytes()).items():
            require(file_hash(within(directory.resolve(),name))==value,'input manifest changed: '+name)
    rows=parse(args.samples.read_bytes());protocol=parse((args.configs/'protocol.json').read_bytes())
    require(protocol['order']==['base','free_delta'],'requires base then separate delta model')
    protocol.setdefault('expected_groups',sorted({r['fit_group'] for r in rows}))
    protocol.setdefault('expected_receivers',sorted({e['receiver'] for e in network['edges']}))
    require(file_hash(args.samples)==protocol['samples_sha256'] and file_hash(args.structure/'network.json')==protocol['network_sha256'],'declared protocol input mismatch')
    baseline=parse((args.samples.parent/'baseline_se.json').read_bytes())['node_values']
    all_reviews=[];analysis_summaries=[];bindings=[];detailed_timing=[]
    # Limit parallelism to the independent fit groups. Never overlap model modes.
    with ProcessPoolExecutor(max_workers=3, mp_context=multiprocessing.get_context('spawn')) as executor:
        for mode in protocol['order']:
            conf=parse((args.configs/(mode+'_config.json')).read_bytes())
            require(list(conf['models'])==[mode],'model order/configuration mismatch')
            setting=conf['models'][mode]
            require(all(setting[k]==protocol[k] for k in ('seed','starts','max_nfev','solver')),'fit settings differ from predeclared protocol')
            if mode=='free_delta':require(all(v==protocol['extension_delta_bounds'] for v in setting['delta_bounds'].values()),'delta bounds differ from protocol')
            print('Fitting '+mode,flush=True);started=time.perf_counter();row_timing={'model':mode}
            point=time.perf_counter()
            report=fit_network(network,rows,conf,group_pool=executor,progress=lambda r:print(dumps(r).strip(),flush=True))
            row_timing['fit_network_seconds']=time.perf_counter()-point
            require(report['status']=='complete','required fits incomplete: '+mode)
            point=time.perf_counter();audit=audit_and_summarize(report,rows,production_fast=args.production_fast)
            row_timing['audit_seconds']=time.perf_counter()-point
            print('Analyzing fitted-model clamps: '+mode,flush=True)
            point=time.perf_counter();analysis=analyze_dependencies(report,rows,conf['analysis'])
            row_timing['dependency_analysis_seconds']=time.perf_counter()-point
            review=dict(native_computation_status=report['status'],independent_prediction_audit=audit,
                identifiability_counts=dict(Counter(n['identifiability']['status'] for n in audit['node_results'])),
                warning_counts=dict(Counter(flag for n in audit['node_results'] for flag in n['flags'])),
                dependency_analysis_scope='Exploratory output-state clamps of selected fitted model; not physical-member failure or proven causal effects.',
                elapsed_seconds=time.perf_counter()-started)
            point=time.perf_counter();files=export_outputs(report,analysis,compact_report=True)
            files.update(fitted_exports(report,expected_template,baseline,side))
            row_timing['export_seconds']=time.perf_counter()-point
            files['review.json']=dumps(review)
            binding=dict(samples_sha256=file_hash(args.samples),network_sha256=file_hash(args.structure/'network.json'),
                sidecar_sha256=file_hash(args.structure/'sidecar.json'),config_sha256=file_hash(args.configs/(mode+'_config.json')),
                runner_sha256=file_hash(Path(__file__)),core_code_sha256={name:file_hash(ROOT/'fdna'/name) for name in
                    ['network_workflow.py','fitting.py','generation_delta_diagnostics.py','engine.py','additive.py']})
            files['input_binding.json']=dumps(binding)
            files['source_consumer_verification.json']=dumps(source_checks[0])
            directory=output/mode;point=time.perf_counter();write_bundle(directory,files);row_timing['write_bundle_seconds']=time.perf_counter()-point;del files
            point=time.perf_counter();archive_native(directory,production_fast=args.production_fast);row_timing['archive_seconds']=time.perf_counter()-point
            row_timing['total_seconds']=time.perf_counter()-started;detailed_timing.append(row_timing)
            all_reviews.extend(audit['metrics'])
            analysis_summaries.append(dict(model=mode,effect_rows=len(analysis['effects']),checks=len(analysis['checks']),
                paths=len(analysis['paths']),outside_effect_predictions=sum(r.get('outside',False) for r in analysis['effects']),
                extrapolated_effect_predictions=sum(bool(r.get('extrapolated_inputs')) for r in analysis['effects']),
                non_descendant_invariant=all(r.get('non_descendant_invariant',True) for r in analysis['checks']),
                core_max_difference=max((r.get('core_max_difference') or 0. for r in analysis['checks']),default=0.)))
            bindings.append(dict(model=mode,**binding))
            print('Completed '+mode,flush=True)
            del report,audit,analysis
    require(file_hash(args.samples)==protocol['samples_sha256'],'samples changed during comparison')
    (output/'fit_detailed_timing.json').write_text(dumps(dict(format_version='fit-publish-timing-1.0',models=detailed_timing)),encoding='utf8')
    (output/'comparison.json').write_text(dumps(dict(metrics=all_reviews,analysis=analysis_summaries,input_bindings=bindings,
        policy='Same frozen samples/splits; base first; separate delta model; no clipping; no parameter-truth claim.')),encoding='utf-8')
    finalize_publication(output,protocol,production_fast=args.production_fast)
    print('Finished: '+str(output),flush=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
