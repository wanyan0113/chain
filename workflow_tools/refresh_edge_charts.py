"""Refresh presentation artifacts of completed capability-state web jobs only."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from fdna.edge_analysis_io import figures
from fdna.edge_analysis_verify import verify
from fdna.structure import digest


def refresh(root):
    read=lambda p:json.loads(p.read_text(encoding='utf8'))
    changed=[];cache={}
    for directory in sorted(Path(root).iterdir()):
        if not (directory/'report.json').exists() or not (directory/'artifacts/manifest.json').exists():continue
        report=read(directory/'report.json')
        if not report.get('jobs') or any(j.get('model_snapshot',{}).get('mapping',{}).get('sidecar',{}).get('policies',{}).get('node_identity')!='scenario_member_capability' for j in report['jobs']):continue
        if read(directory/'status.json')['status']!='completed':continue
        verify(report)
        key=digest([report['config_snapshot'],[{k:v for k,v in j.items() if k in ('model_snapshot','nodes_analysis','edges','paths','combinations')} for j in report['jobs']]])
        if key not in cache:
            cache[key]=figures(report)
            from fdna.graph_analysis_io import outputs as structure_outputs
            from fdna.graph_analysis_verify import verify as verify_structure
            for i,job in enumerate(report['jobs'],1):
                if 'structure' in job:
                    png=structure_outputs(job['structure'],verify_structure(job['structure']))['结构排名.png']
                    cache[key][f'job-{i}/结构分析/结构排名.png']=png
        artifacts=directory/'artifacts';manifest=read(artifacts/'manifest.json')
        content=dict(cache[key]);content['chart_presentation.json']=json.dumps(dict(version='readable-capability-charts-1',numerical_report_sha256=digest(report),calculation_changed=False),indent=2).encode()
        for name,data in content.items():
            (artifacts/name).write_bytes(data);manifest[name]=hashlib.sha256(data).hexdigest()
        (artifacts/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
        temporary=directory/'analysis.rendering.zip'
        with ZipFile(temporary,'w',ZIP_DEFLATED) as archive:
            for file in sorted(artifacts.rglob('*')):
                if file.is_file():archive.write(file,file.relative_to(artifacts).as_posix())
        temporary.replace(directory/'analysis.zip');changed.append(directory.name)
    return changed


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--store',type=Path,required=True)
    print(json.dumps(dict(refreshed_jobs=refresh(parser.parse_args().store))))
