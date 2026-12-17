"""Development-only scoring/schema/copy observations; not production acceptance.

Fixture mode deliberately bypasses native-source verification, while retaining
actual scoring, independent arithmetic, export and I/O. Fresh mode runs the
normal native verifiers. No observed object or frame is retained in telemetry.
"""
import argparse
import ast
from collections import defaultdict
from contextlib import ExitStack, contextmanager
import hashlib
import inspect
import json
from pathlib import Path
import subprocess
import statistics
import sys
import textwrap
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


class ScoringObserver:
    def __init__(self):
        self.phase='setup';self.rows={};self.schemas=[];self.boundaries=[]
        self.active_schema=None;self.result_summary=None

    @contextmanager
    def phase_as(self,name):
        old=self.phase;self.phase=name
        try:yield
        finally:self.phase=old

    @contextmanager
    def measure(self,label):
        row=self.rows.setdefault(self.phase+'/'+label,dict(calls=0,seconds=0.,raised=0))
        start=perf_counter()
        try:yield
        except BaseException:
            row['raised']+=1;raise
        finally:row['calls']+=1;row['seconds']+=perf_counter()-start

    def wrap_copy(self,fn,module):
        def copied(value,*args,**kwargs):
            frame=sys._getframe(1)
            caller=frame.f_code.co_name
            del frame
            kind=type(value).__name__
            if type(value) is dict:
                kind=('source' if 'candidates' in value and 'input_snapshot' in value else
                      'registry' if 'records' in value else 'chain' if 'candidate_id' in value else
                      'scene' if 'artifacts' in value and 'policies' in value else
                      'scored' if 'normalized' in value else 'metrics' if 'cost_unit' in value else 'dict')
            with self.measure('copy:'+module+'.'+caller+':'+kind):return fn(value,*args,**kwargs)
        return copied

    def schema_factory(self,original):
        observer=self
        class Proxy:
            def __init__(self,schema,*args,**kwargs):
                with observer.measure('schema.validator_construction'):
                    self.validator=original(schema,*args,**kwargs)
                definitions=schema.get('$defs',{}) if isinstance(schema,dict) else {}
                record=definitions.get('record',{})
                members=record.get('properties',{}).get('member_metrics',{}).get('additionalProperties')
                items=schema.get('properties',{}).get('records',{}).get('items') if isinstance(schema,dict) else None
                self.row=dict(phase=observer.phase,record_item_id=id(items) if items is not None else None,
                    member_item_id=id(members) if members is not None else None,
                    actual_records=0,actual_members=0,errors=0,iterator_seconds=0.,status='prepared')
                observer.schemas.append(self.row)  # Scalars only, never the schema/validator.

            def iter_errors(self,instance,*args,**kwargs):
                old=observer.active_schema;observer.active_schema=self.row
                self.row['status']='iterating'
                try:
                    iterator=self.validator.iter_errors(instance,*args,**kwargs)
                    while True:
                        start=perf_counter()
                        try:error=next(iterator)
                        except StopIteration:break
                        finally:self.row['iterator_seconds']+=perf_counter()-start
                        self.row['errors']+=1
                        yield error
                    self.row['status']='complete'
                except BaseException as exc:
                    self.row.update(status='raised',error_type=type(exc).__name__,error=str(exc));raise
                finally:
                    observer.active_schema=old
        return Proxy

    def read_schema(self,path,*args,**kwargs):
        with self.measure('schema.read_text'):text=path.read_text(*args,**kwargs)
        self.boundaries.append(dict(event='schema_file',phase=self.phase,path=str(path),characters=len(text),
                                    text_sha256=hashlib.sha256(text.encode('utf-8')).hexdigest()))
        return text

    def parse_schema(self,text,*args,**kwargs):
        with self.measure('schema.json_parse'):return json.loads(text,*args,**kwargs)

    def registry_function(self,fn,factory):
        tree=ast.parse(textwrap.dedent(inspect.getsource(fn)))
        function=tree.body[0];function.decorator_list=[]
        class Visit(ast.NodeTransformer):
            def visit_Call(self,node):
                node=self.generic_visit(node)
                if isinstance(node.func,ast.Attribute) and node.func.attr=='read_text':
                    node=ast.Call(ast.Name('_score_diag_read',ast.Load()),[node.func.value,*node.args],node.keywords)
                return node
            def visit_Assign(self,node):
                node=self.generic_visit(node)
                if any(isinstance(t,ast.Name) and t.id=='errors' for t in node.targets):
                    return ast.With([ast.withitem(ast.Call(ast.Name('_score_diag_measure',ast.Load()),[ast.Constant('schema.traverse_collect')],[]))],[node])
                return node
            def visit_Expr(self,node):
                node=self.generic_visit(node)
                if isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id=='require' and 'invalid explicit team metrics' in ast.unparse(node):
                    return ast.With([ast.withitem(ast.Call(ast.Name('_score_diag_measure',ast.Load()),[ast.Constant('schema.error_gate')],[]))],[node])
                return node
        tree=ast.fix_missing_locations(Visit().visit(tree))
        namespace=dict(fn.__globals__,json=SimpleNamespace(loads=self.parse_schema),Draft202012Validator=factory,
                       _score_diag_read=self.read_schema,_score_diag_measure=self.measure)
        exec(compile(tree,'<scoring-schema-observation>','exec'),namespace)
        observed=namespace[function.name]
        def invoke(*args,**kwargs):
            with self.measure('validate_registry'):return observed(*args,**kwargs)
        return invoke

    def install(self,stack):
        from jsonschema import Draft202012Validator
        from task_flow import team_evaluation as evaluation,team_optimization as optimization
        from task_flow import team_optimization_verify as verification,primary_standby,team_execution
        scaffold_name='_scaffold' if hasattr(evaluation,'_scaffold') else 'scaffold'
        original_scaffold=getattr(evaluation,scaffold_name)
        def scaffold(*args,**kwargs):
            with self.measure('scaffold'):return original_scaffold(*args,**kwargs)
        stack.enter_context(patch.object(evaluation,scaffold_name,scaffold))
        if scaffold_name=='scaffold':
            stack.enter_context(patch.object(optimization,'scaffold',scaffold))
        # The audit imports deepcopy locally. Clone only that import binding;
        # never patch copy.deepcopy globally (its recursive calls would distort counts).
        tree=ast.parse(textwrap.dedent(inspect.getsource(verification._verify)))
        class AuditCopy(ast.NodeTransformer):
            def visit_ImportFrom(self,node):
                if node.module=='copy' and len(node.names)==1 and node.names[0].name=='deepcopy':
                    return ast.Assign([ast.Name('deepcopy',ast.Store())],ast.Name('_diagnostic_copy',ast.Load()))
                return node
        namespace=dict(verification._verify.__globals__)
        from copy import deepcopy
        namespace['_diagnostic_copy']=self.wrap_copy(deepcopy,verification.__name__)
        exec(compile(ast.fix_missing_locations(AuditCopy().visit(tree)),'<audit-copy-observation>','exec'),namespace)
        stack.enter_context(patch.object(verification,'_verify',namespace['_verify']))
        for module in (evaluation,optimization,verification,primary_standby,team_execution):
            if hasattr(module,'deepcopy'):
                stack.enter_context(patch.object(module,'deepcopy',self.wrap_copy(module.deepcopy,module.__name__)))
        original_descend=Draft202012Validator.descend
        def descend(validator,instance,schema,*args,**kwargs):
            row=self.active_schema
            if row is not None:
                if id(schema)==row['record_item_id']:row['actual_records']+=1
                if id(schema)==row['member_item_id']:row['actual_members']+=1
            yield from original_descend(validator,instance,schema,*args,**kwargs)
        stack.enter_context(patch.object(Draft202012Validator,'descend',descend))
        factory=self.schema_factory(Draft202012Validator)
        registry_name='_validate_registry' if hasattr(evaluation,'_validate_registry') else 'validate_registry'
        observed=self.registry_function(getattr(evaluation,registry_name),factory)
        namespace[registry_name]=observed
        stack.enter_context(patch.object(evaluation,registry_name,observed))
        stack.enter_context(patch.object(verification,registry_name,observed))
        original_optimize=optimization.optimize
        def optimize(groups,*args,**kwargs):
            self.boundaries.append(dict(event='search_entry',views=sum(len(g) for g in groups),
                distinct_view_dicts=len({id(c) for g in groups for c in g}),phase=self.phase))
            with self.measure('search'):return original_optimize(groups,*args,**kwargs)
        stack.enter_context(patch.object(optimization,'optimize',optimize))

    def install_phases(self,stack,observed):
        from task_flow import team_optimization as optimization,team_optimization_verify as verification
        for module,name,phase in [(optimization,'run_team_optimization','score'),(verification,'verify_team_optimization','audit')]:
            original=getattr(module,name)
            def invoke(*args,_fn=original,_phase=phase,**kwargs):
                with self.phase_as(_phase),self.measure('stage'):
                    result=_fn(*args,**kwargs)
                if _phase=='score':
                    # Small scalar/result metadata only. Do not keep result or
                    # its source/registry/view graph alive after the call.
                    self.result_summary=json.dumps({k:result[k] for k in
                        ('status','network','network_search','selected_candidate_ids','optimality','primary_standby') if k in result},sort_keys=True)
                return result
            stack.enter_context(patch.object(module,name,invoke))
        if observed:
            original=optimization.execution_view
            def view(*args,**kwargs):
                phase=self.phase if self.phase in ('score','audit') else 'export'
                with self.phase_as(phase),self.measure('execution_view'):return original(*args,**kwargs)
            stack.enter_context(patch.object(optimization,'execution_view',view))


def bindings(native):
    from workflow_tools.diagnose_capacity_preparation import bindings as capacity_bindings
    from fdna.formation_source import file_hash
    result=capacity_bindings(native)
    for name in ('workflow_tools/diagnose_scoring_costs.py','workflow_tools/formation_native.py',
                 'workflow_tools/formation_timing.py','fdna/workflow_common.py'):
        p=ROOT/name;result['files'][str(p.resolve())]=file_hash(p)
    return result


def worker(native,output,observed,source_mode,export_baseline=False):
    from workflow_tools import formation_native
    from workflow_tools.benchmark_formation_native import digest,peak_memory
    before=bindings(native);observer=ScoringObserver()
    try:
        with ExitStack() as stack:
            if export_baseline:
                from task_flow.team_optimization import execution_view
                stack.enter_context(patch.object(formation_native,'_export_execution_view',execution_view))
            observer.install_phases(stack,observed)
            if observed:observer.install(stack)
            if source_mode=='fixture-only':
                def fixture(verifier,source):
                    verifier.records.append(dict(mode='diagnostic_fixture_only',scope='not native-source acceptance'))
                    return dict(source['independent_verification'])
                stack.enter_context(patch.object(formation_native.PublishedNativeVerifier,'__call__',fixture))
            start=perf_counter()
            formation_native.score(native,output/'payload',reuse_native_verification=source_mode=='fixture-only')
            elapsed=perf_counter()-start
        peak=peak_memory()  # Before post-run payload parsing/hash observations.
        if before!=bindings(native):raise ValueError('source/schema/input/environment changed')
        payloads={p.name:json.loads(p.read_text(encoding='utf-8')) for p in (output/'payload').glob('*.json') if p.name!='manifest.json'}
        result=dict(observed=observed,source_mode=source_mode,export_baseline=export_baseline,total_seconds=elapsed,rows=observer.rows,
                    schemas=observer.schemas,boundaries=observer.boundaries,peak_memory=peak,bindings=before,
                    candidates=len(payloads['candidates.json']),result_summary=json.loads(observer.result_summary),
                    payload_digests={k:digest(v) for k,v in payloads.items()},
                    interpretation='fixture-only excludes native source acceptance; observed times include instrumentation overhead')
        (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(observed=observed,source_mode=source_mode,seconds=elapsed,candidates=result['candidates'])),flush=True)
    except BaseException as exc:
        (output/'failure.json').write_text(json.dumps(dict(error_type=type(exc).__name__,error=str(exc))),encoding='utf-8')
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--native',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--worker',action='store_true');p.add_argument('--observed',action='store_true')
    p.add_argument('--export-baseline',action='store_true',help='development comparison: retain old deep-copy export')
    p.add_argument('--benchmark-export',type=int,default=0,help='serial alternating old/new export pairs, without detailed observation')
    p.add_argument('--source-mode',choices=['fixture-only','fresh'],default='fixture-only')
    a=p.parse_args();native=a.native.resolve();output=a.output.resolve()
    if a.worker:return worker(native,output,a.observed,a.source_mode,a.export_baseline)
    if output.exists() or output.is_relative_to(native) or native.is_relative_to(output):raise ValueError('new separate output required')
    output.mkdir(parents=True);initial=bindings(native);attempts=[];rows=[]
    schedule=([(False,old,i) for i in range(a.benchmark_export) for old in ((True,False) if i%2==0 else (False,True))]
              if a.benchmark_export else [(False,a.export_baseline,0),(True,a.export_baseline,0)])
    for observed,old,index in schedule:
        label=(str(index+1)+'-'+('old' if old else 'new')) if a.benchmark_export else ('observed' if observed else 'baseline')
        dest=output/label;dest.mkdir()
        entry=dict(directory=dest.name,status='starting');attempts.append(entry)
        def save():(output/'attempts.json').write_text(json.dumps(attempts,indent=2))
        save()
        if initial!=bindings(native):entry['status']='prelaunch_binding_mismatch';save();raise ValueError(entry)
        command=[sys.executable,'-B',str(Path(__file__).resolve()),'--worker','--native',str(native),'--output',str(dest),'--source-mode',a.source_mode]
        if observed:command.append('--observed')
        if old:command.append('--export-baseline')
        try:
            with (dest/'stdout.log').open('w',encoding='utf-8') as out,(dest/'stderr.log').open('w',encoding='utf-8') as err:
                code=subprocess.call(command,cwd=ROOT,stdout=out,stderr=err)
        except BaseException as exc:
            entry.update(status='launch_exception',error_type=type(exc).__name__,error=str(exc));save();raise
        entry.update(status='returned' if code==0 else 'failed',exit_code=code);save()
        if code:raise RuntimeError('worker failed: '+str(dest))
        result=json.loads((dest/'result.json').read_text(encoding='utf-8'))
        if result['bindings']!=initial or bindings(native)!=initial:entry['status']='post_binding_mismatch';save();raise ValueError(entry)
        if rows and any(result[k]!=rows[0][k] for k in ('payload_digests','result_summary')):
            entry['status']='observation_equivalence_failed';save();raise ValueError(entry)
        rows.append(result);print(dest.name,result['total_seconds'],'seconds; passed',flush=True)
    summary=dict(status='passed',scope='scoring arithmetic and complete export; not full run',equivalent=True,source_mode=a.source_mode)
    if a.benchmark_export:
        for old,label in ((True,'old'),(False,'new')):
            values=[r['total_seconds'] for r in rows if r['export_baseline']==old]
            summary[label]=dict(values=values,median=statistics.median(values),minimum=min(values),maximum=max(values))
    else:summary.update(baseline=rows[0]['total_seconds'],observed=rows[1]['total_seconds'])
    (output/'summary.json').write_text(json.dumps(summary,indent=2))


if __name__=='__main__':main()
