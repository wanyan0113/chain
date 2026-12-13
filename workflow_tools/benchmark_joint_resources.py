"""One independent-process frozen-pool search benchmark, never a formal run."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter

from fdna.formation_source import parse, require
from task_flow.joint_network import optimize
from design.engine import network_conflicts


def peak_memory():
    if os.name == 'nt':
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [('cb',wintypes.DWORD),('faults',wintypes.DWORD),
                        *[(n,ctypes.c_size_t) for n in ('peak_working_set','working_set','peak_paged',
                            'paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile')]]
        counters= Counters();counters.cb=ctypes.sizeof(counters)
        get_process=ctypes.windll.kernel32.GetCurrentProcess
        get_process.restype=wintypes.HANDLE
        read=ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        require(bool(read(get_process(),ctypes.byref(counters),counters.cb)),'peak memory query failed')
        return dict(bytes=counters.peak_working_set,scope='current process peak working set including input loading')
    import resource
    value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return dict(bytes=int(value if sys.platform=='darwin' else value*1024),scope='current process ru_maxrss including input loading')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene',required=True,type=Path)
    parser.add_argument('--pool',required=True,action='append',type=Path)
    parser.add_argument('--communication-model',required=True,choices=['directed','undirected'])
    parser.add_argument('--resource-check',choices=['stateless','incremental_v1'],default='stateless')
    parser.add_argument('--nodes',required=True,type=int)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args(argv)
    require(not args.output.exists(),'benchmark output must be new')
    require(1<=args.nodes<=1000000,'invalid node budget')
    hashes={}
    def read(path):
        raw=path.read_bytes();hashes[str(path.resolve())]=hashlib.sha256(raw).hexdigest()
        return parse(raw)
    started=perf_counter()
    scene=read(args.scene);groups=[read(p) for p in args.pool]
    scene['policies']['max_network_search_nodes']=args.nodes
    loaded=perf_counter()
    diagnostics={}
    best,stats=optimize(groups,scene,dict(communication_model=args.communication_model),
        resource_check=args.resource_check,resource_diagnostics=diagnostics)
    elapsed=perf_counter()-loaded
    if best is not None:
        require(not network_conflicts(best[1],scene),'selected network failed stateless check')
    projection=json.dumps(dict(best=best,stats=stats),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
    root=Path(__file__).resolve().parents[1]
    code_files=['design/search.py','design/plans.py','task_flow/joint_network.py',
                'task_flow/incremental_resources.py','task_flow/capacity_execution.py']
    result=dict(format_version='joint-resource-benchmark-1.0',resource_check=args.resource_check,
        node_budget=args.nodes,candidate_counts=list(map(len,groups)),input_hashes=hashes,
        implementation_hashes={n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in code_files},
        python=sys.version,platform=platform.platform(),loading_seconds=loaded-started,
        search_wall_seconds=elapsed,projection_sha256=hashlib.sha256(projection).hexdigest(),
        selected_ids=[c['id'] for c in best[1]] if best is not None else [],
        selected_score=best[2] if best is not None else None,stats=stats,resource_diagnostics=diagnostics,
        peak_memory=peak_memory(),scope='historical/frozen pool search only; not fresh native reasoning or full workflow',
        timing_scope='search call including state preparation, cleanup and aggregate diagnostics; excludes loading and final stateless check')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as stream:stream.write(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(output=str(args.output),mode=args.resource_check,seconds=elapsed,
        projection_sha256=result['projection_sha256'],peak_bytes=result['peak_memory']['bytes'])),flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
