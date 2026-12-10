"""Check actual Matplotlib artists against verified reports for all weekly cases."""
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import json
import math

from matplotlib.figure import Figure
from excel_entry.edge_analysis_lab import example
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs, figures, figure_labels
from fdna.edge_analysis_verify import verify
from fdna.graph_analysis_io import outputs as structure_outputs
from fdna.graph_analysis_verify import verify as verify_structure


def close(actual, expected):
    assert len(actual) == len(expected), (actual, expected)
    assert all(math.isclose(float(a), float(b), abs_tol=1e-10) for a,b in zip(actual,expected)), (actual,expected)


def main():
    root=Path(__file__).resolve().parents[1]
    out=root/'generated'/('weekly-figure-audit-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    out.mkdir(parents=True)
    summary={}
    original=Figure.savefig
    for name in ('selected','differentiated','capabilities','route_validation'):
        request=example(name)['request']
        report=analyze(direct_jobs(request['input']),request['config'])
        audit=verify(report)
        assert audit['status']=='passed'
        job=report['jobs'][0];captured=[]
        def save(fig,*args,**kwargs):
            captured.append(fig)
            return original(fig,*args,**kwargs)
        with patch.object(Figure,'savefig',save):
            images=figures(report)
            structural=structure_outputs(job['structure'],verify_structure(job['structure']))
        images['structure.png']=structural['结构排名.png']
        assert len(captured)==6
        primary=request['config']['primary_fraction'];labels=figure_labels(job)
        edge=[r for r in job['edges']['rankings'] if r['fraction']==primary][:20]
        node=[r for r in job['nodes_analysis']['rankings'] if r['fraction']==primary][:20]
        for index,rows in ((0,edge),(1,node)):
            ax=captured[index].axes[0]
            close([p.get_width() for p in ax.patches],[r['mean_loss'] for r in rows])
            assert len(ax.get_yticklabels())==len(rows)
        assert [t.get_text() for t in captured[1].axes[0].get_yticklabels()]==[labels[r['id']] for r in node]
        groups={}
        for e in edge[:8]:
            own=sorted((r for r in job['edges']['rankings'] if (r['feeder'],r['receiver'])==(e['feeder'],e['receiver'])),key=lambda r:r['fraction'])
            groups.setdefault(tuple((r['fraction'],r['mean_loss']) for r in own),[]).append(e)
        lines=captured[2].axes[0].lines
        assert len(lines)==len(groups)
        for line,points in zip(lines,groups):
            close(line.get_xdata(),[p[0] for p in points]);close(line.get_ydata(),[p[1] for p in points])
        curves=job['combinations']['curves']
        methods=[m for m in curves['orders'] if not m.startswith('random_') or m=='random_1']
        assert len(captured[3].axes[0].lines)==len(methods)
        for line,method in zip(captured[3].axes[0].lines,methods):
            rows=sorted((r for r in curves['summaries'] if r['id'].rsplit('@',1)[0]==method),key=lambda r:int(r['id'].rsplit('@',1)[1]))
            close(line.get_xdata(),[int(r['id'].rsplit('@',1)[1]) for r in rows]);close(line.get_ydata(),[r['mean_loss'] for r in rows])
        ranked=job['paths']['local_rankings'];longest=max((r['budget'] for r in ranked),default=None)
        selected=next((r for r in ranked if r['budget']==longest),None)
        path_id=selected['id'] if selected else (job['paths']['paths'][0]['id'] if job['paths']['paths'] else None)
        path=next((p for p in job['paths']['paths'] if p['id']==path_id),None)
        texts=[t.get_text() for t in captured[4].axes[0].texts if t.get_text()]
        if path:assert texts[:len(path['nodes'])]==[labels[n].replace(' · ','\n') for n in path['nodes']]
        metrics=('out_degree_normalized','betweenness_normalized','closeness_out','closeness_in')
        for ax,metric in zip(captured[5].axes,metrics):
            close([p.get_width() for p in ax.patches],[r['value'] for r in job['structure']['rankings'][metric][:12]])
        folder=out/name;folder.mkdir()
        for filename,data in images.items():
            if filename.endswith('.png'):(folder/filename).write_bytes(data)
        summary[name]=dict(status='passed',figures=6,node_bars=len(node),edge_bars=len(edge),response_curves=len(groups),illustrated_path=path_id,illustrated_budget=path['budget'] if path else None,independent_numerical_audit=audit['status'])
    (out/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(dict(status='passed',output=str(out),cases=summary),ensure_ascii=False))


if __name__=='__main__':main()
