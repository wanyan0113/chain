"""Development-only fresh-process joint search experiment, never formal acceptance.

The no-statistics variant is an AST clone of the current resource state. It is
installed only in this worker process; production source is never rewritten.
"""
import argparse
import ast
from contextlib import ExitStack
import ctypes
from ctypes import wintypes as w
import hashlib
import inspect
import json
from pathlib import Path
import statistics
import subprocess
import sys
import textwrap
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def without_statistics():
    from task_flow import incremental_resources as module
    original=inspect.getsource(module.PrefixResourceState)
    tree=ast.parse(textwrap.dedent(original));removed=[]
    def discard(node):
        removed.append(dict(line=node.lineno,statement=ast.unparse(node)))
        return None
    class Strip(ast.NodeTransformer):
        def visit_FunctionDef(self,node):
            if node.name=='_observe':return discard(node)
            if node.name=='diagnostics':
                node.body=ast.parse("return dict(mode='statistics_removed_development_only',final_depth=self.depth,final_mark_depth=self.mark_depth)").body
                return node
            return self.generic_visit(node)
        def visit_Assign(self,node):
            targets=[ast.unparse(t) for t in node.targets]
            if any(t in ('start','previous_metrics','metrics','before','undone','self.__metrics','counts') or t.startswith(('metrics[','self.__metrics[')) for t in targets):
                return discard(node)
            return self.generic_visit(node)
        def visit_AugAssign(self,node):
            target=ast.unparse(node.target)
            if target.startswith('self.__metrics[') or target=='undone':return discard(node)
            return self.generic_visit(node)
        def visit_Expr(self,node):
            if isinstance(node.value,ast.Call) and ast.unparse(node.value.func)=='self._observe':return discard(node)
            return self.generic_visit(node)
        def visit_If(self,node):
            if any(isinstance(n,ast.Name) and n.id=='metrics' for n in ast.walk(node.test)):return discard(node)
            return self.generic_visit(node)
        def visit_For(self,node):
            if ast.unparse(node.target)=='(kind, _)':return discard(node)
            return self.generic_visit(node)
        def visit_Try(self,node):
            node=self.generic_visit(node)
            if not node.handlers and not node.finalbody:return node.body
            return node
    tree=ast.fix_missing_locations(Strip().visit(tree))
    source=ast.unparse(tree)
    if any(token in source for token in ('__metrics','previous_metrics','self._observe','perf_counter')):
        raise ValueError('incomplete statistics removal: '+str([line for line in source.splitlines() if any(t in line for t in ('__metrics','previous_metrics','self._observe','perf_counter'))]))
    namespace=dict(module.__dict__)
    exec(compile(tree,'<development-no-resource-statistics>','exec'),namespace)
    return namespace['PrefixResourceState'],original,source,removed


def process_io():
    """OS operation/request-byte counters, not physical disk traffic."""
    if sys.platform!='win32':return {'available':False}
    class Counters(ctypes.Structure):
        _fields_=[(name,ctypes.c_ulonglong) for name in
            ('read_operations','write_operations','other_operations','read_bytes','write_bytes','other_bytes')]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype=w.HANDLE
    kernel.GetProcessIoCounters.argtypes=[w.HANDLE,ctypes.POINTER(Counters)]
    value=Counters()
    if not kernel.GetProcessIoCounters(kernel.GetCurrentProcess(),ctypes.byref(value)):return {'available':False}
    return dict(available=True,**{name:getattr(value,name) for name,_ in value._fields_})


def environment_record():
    import os
    from workflow_tools.run_formation_analysis import environment
    return dict(environment=environment(),variables={k:os.environ.get(k) for k in
        ('PYTHONHASHSEED','OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS')})


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def binding(run):
    from fdna.formation_source import file_hash
    c=read(run/'commit.json');joint=run/c['stages']['joint_network']['revision']/'payload'
    cfg=read(joint/'search_config.json');tasks=c['experiment_definition']['tasks']
    mapping=ROOT/c['experiment_definition']['inputs']/tasks[0]/'mapping.json'
    paths=[run/'commit.json',joint/'resource_scene.json',joint/'selected_network.json',joint/'search_config.json',mapping]
    paths.extend(run/c['stages']['task/'+t+'/score']['revision']/'payload/candidates.json' for t in tasks)
    for directory in ('task_flow','design','adapters','fdna'):
        paths.extend((ROOT/directory).glob('*.py'));paths.extend((ROOT/directory).glob('*.json'))
    paths.append(Path(__file__))
    files={str(p.resolve()):file_hash(p) for p in paths}
    return dict(files=files,**environment_record())


def worker(run,output,mode):
    from task_flow import incremental_resources
    from task_flow.joint_network import optimize,network
    from design.engine import network_conflicts
    from task_flow.capacity_execution import reference_attachment
    from task_flow.capacity_ledger import derive_demands,evaluate
    from task_flow.capacity_reference import reconstruct,reference_evaluate
    from workflow_tools.benchmark_formation_native import digest,peak_memory
    before=binding(run);c=read(run/'commit.json')
    load_start=time.perf_counter();load_cpu=time.process_time();load_io=process_io()
    joint=run/c['stages']['joint_network']['revision']/'payload'
    config=read(joint/'search_config.json');scene=read(joint/'resource_scene.json')
    scene['policies']['max_network_search_nodes']=config['max_network_search_nodes']
    tasks=c['experiment_definition']['tasks']
    mapping=read(ROOT/c['experiment_definition']['inputs']/tasks[0]/'mapping.json')
    groups=[read(run/c['stages']['task/'+t+'/score']['revision']/'payload/candidates.json') for t in tasks]
    loading=dict(wall_seconds=time.perf_counter()-load_start,cpu_seconds=time.process_time()-load_cpu,
                 io_before=load_io,io_after=process_io())
    with ExitStack() as stack:
        if mode=='off':
            cls,original,clone,removed=without_statistics()
            (output/'original_state.py').write_text(original,encoding='utf-8')
            (output/'no_statistics_state.py').write_text(clone,encoding='utf-8')
            (output/'removed_statements.json').write_text(json.dumps(removed,indent=2),encoding='utf-8')
            stack.enter_context(patch.object(incremental_resources,'PrefixResourceState',cls))
        sink={};io_before=process_io();cpu=time.process_time();wall=time.perf_counter()
        best,stats=optimize(groups,scene,mapping,resource_check=config['resource_check'],resource_diagnostics=sink)
        search=dict(wall_seconds=time.perf_counter()-wall,cpu_seconds=time.process_time()-cpu,
                    io_before=io_before,io_after=process_io(),memory=peak_memory())
    if best is None:raise ValueError('no selected network')
    # Same independent selected-network capacity checks as the production joint
    # adapter, outside the search window and without the no-statistics patch.
    start=time.perf_counter();chosen=best[1]
    if network_conflicts(chosen,scene):raise ValueError('selected network conflicts')
    works=[]
    for candidate in chosen:
        expected=reference_attachment(candidate['task'],candidate['plan']['steps'],candidate['execution'],scene)
        if expected!=candidate['execution']['capacity_ledger']:raise ValueError('capacity attachment changed')
        works.extend(expected['works'])
    capacity=scene['policies']['multi_role_capacity']
    audit=evaluate(capacity['resources'],works,derive_demands(capacity['resources'],works,capacity['rules']))
    reference=reference_evaluate(capacity['resources'],works,reconstruct(capacity['resources'],works,capacity['rules']))
    if audit!=reference or not audit['feasible']:raise ValueError('independent capacity check failed')
    selected=dict(network=network(chosen,best[2],scene),network_search=stats)
    historical=read(joint/'selected_network.json')
    if any(selected[k]!=historical[k] for k in selected):raise ValueError('historical search result differs')
    verification_seconds=time.perf_counter()-start
    if before!=binding(run):raise ValueError('input/code/environment changed')
    result=dict(mode=mode,loading=loading,search=search,independent_verification_seconds=verification_seconds,
                candidate_counts=list(map(len,groups)),semantic_digest=digest(selected),bindings=before,
                diagnostics=sink,status='passed',scope='joint search experiment; not fresh native generation or a formal run')
    (output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(dict(mode=mode,search=search,status='passed')),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--rounds',type=int,default=3);parser.add_argument('--worker',choices=['on','off'])
    args=parser.parse_args();run=args.run.resolve();output=args.output.resolve()
    if args.worker:return worker(run,output,args.worker)
    if output.exists() or output.is_relative_to(run) or run.is_relative_to(output):raise ValueError('new separate output required')
    if not 1<=args.rounds<=10:raise ValueError('rounds outside diagnostic range')
    output.mkdir(parents=True);initial=binding(run);attempts=[];rows=[]
    for i in range(args.rounds):
        for mode in (('on','off') if i%2==0 else ('off','on')):
            dest=output/(str(i+1)+'-'+mode);dest.mkdir()
            entry=dict(round=i+1,mode=mode,status='starting');attempts.append(entry)
            def save():(output/'attempts.json').write_text(json.dumps(attempts,indent=2),encoding='utf-8')
            save()
            if initial!=binding(run):raise ValueError('prelaunch binding changed')
            command=[sys.executable,'-B',str(Path(__file__).resolve()),'--run',str(run),'--output',str(dest),'--worker',mode]
            try:
                with (dest/'stdout.log').open('w',encoding='utf-8') as stdout,(dest/'stderr.log').open('w',encoding='utf-8') as stderr:
                    code=subprocess.call(command,cwd=ROOT,stdout=stdout,stderr=stderr)
            except BaseException as exc:
                entry.update(status='launch_exception',error=str(exc));save();raise
            entry.update(status='returned' if code==0 else 'failed',exit_code=code);save()
            if code:raise RuntimeError('worker failed: '+str(dest))
            result=read(dest/'result.json')
            if result['bindings']!=initial or initial!=binding(run):raise ValueError('post-run binding changed')
            if rows and rows[0]['semantic_digest']!=result['semantic_digest']:raise ValueError('search equivalence failed')
            rows.append(result);print(dest.name,round(result['search']['wall_seconds'],3),'seconds; passed',flush=True)
    summary=dict(status='passed',scope='three-pair diagnostic, not full-run acceptance',equivalent=True)
    for mode in ('on','off'):
        values=[r['search']['wall_seconds'] for r in rows if r['mode']==mode]
        cpus=[r['search']['cpu_seconds'] for r in rows if r['mode']==mode]
        summary[mode]=dict(wall_values=values,wall_median=statistics.median(values),wall_min=min(values),wall_max=max(values),cpu_values=cpus,cpu_median=statistics.median(cpus))
    (output/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')


if __name__=='__main__':main()
