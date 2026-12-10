"""Exercise the running 8878 API and verify the exact PNG bytes it serves."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import time
from urllib.request import Request,urlopen

from fdna.edge_analysis_verify import verify
from excel_entry.edge_analysis_lab import CHARTS


def main():
    base='http://127.0.0.1:8878';root=Path(__file__).resolve().parents[1]
    out=root/'generated'/('task-bound-http-'+datetime.now().strftime('%Y%m%d-%H%M%S'));out.mkdir(parents=True)
    def get(path):
        with urlopen(base+path,timeout=30) as stream:return stream.read()
    summary={}
    for name in ('selected','differentiated','capabilities','route_validation'):
        example=json.loads(get('/experiment-lab/edge-analysis/examples/'+name))
        payload=example['request'];payload['source_sha256']=example['preview']['source_sha256']
        request=Request(base+'/experiment-lab/edge-analysis/api/run',data=json.dumps(payload).encode(),headers={'Origin':base,'Content-Type':'application/json'})
        with urlopen(request,timeout=30) as response:identifier=json.load(response)['id']
        until=time.monotonic()+120
        while True:
            state=json.loads(get('/experiment-lab/api/jobs/'+identifier))
            if state['status']=='completed':break
            if state['status']=='failed':raise RuntimeError(state.get('message'))
            if time.monotonic()>until:raise TimeoutError(identifier)
            time.sleep(.2)
        report=json.loads(get('/experiment-lab/edge-analysis/jobs/'+identifier+'/report.json'))
        audit=verify(report);assert audit['status']=='passed'
        job=report['jobs'][0];route=job['route_criticality'];assert route['format_version']=='capability-route-criticality-1.1'
        if name in ('selected','differentiated','capabilities'):
            assert route['route_scope']=='task_bound' and len(route['routes'])==3
        if name=='capabilities':
            assert job['model_snapshot']['task_conditioning']['mode']=='independent_task_inputs'
            assert abs(route['node_rankings'][0]['score']-1)<1e-10
        hashes={}
        folder=out/name;folder.mkdir()
        for kind in (*CHARTS,'structure'):
            image=get(f'/experiment-lab/edge-analysis/jobs/{identifier}/charts/1/{kind}')
            assert image.startswith(b'\x89PNG\r\n\x1a\n')
            disk=root/'generated'/'experiment-lab'/identifier/'artifacts'
            disk=disk/'job-1'/'结构分析'/'结构排名.png' if kind=='structure' else disk/('job-1_'+CHARTS[kind]+'.png')
            assert image==disk.read_bytes()
            (folder/(kind+'.png')).write_bytes(image)
            hashes[kind]=hashlib.sha256(image).hexdigest()
        summary[name]=dict(status='passed',job_id=identifier,route_scope=route['route_scope'],routes=len(route['routes']),served_images=hashes)
        print(name+' passed '+identifier,flush=True)
    (out/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(dict(status='passed',output=str(out),jobs={n:r['job_id'] for n,r in summary.items()}),ensure_ascii=False))


if __name__=='__main__':main()
