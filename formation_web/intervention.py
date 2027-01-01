"""Single-target, fixed-plan sensitivity. Relays are scenario inputs, not new fitted nodes."""
import math
from fdna.interactive_propagation import InteractivePropagation
from workflow_tools.formation_interactive_stage import validate_query
from pathlib import Path
import tempfile
import json

ORDER=('insight','coordination','manifestation')


def compute(root,stage,prepare,chains,body,*,snapshot=None):
    name=body['task']
    if name not in chains:raise ValueError('任务不存在')
    kind=body['kind']
    index=body['index']
    loss=body['loss']
    if type(index)!=int or type(loss) not in (float,int) or not math.isfinite(loss) or not 0<=loss<=100:
        raise ValueError('干预程度须在 0 到 100 之间')
    units=sorted(chains[name]['members'],key=lambda n:ORDER.index(n['role']))
    if kind=='member' and index in range(len(units)):
        uid=units[index]['uid']
    elif kind=='relay' and index in range(len(chains[name]['relays'])) and body['uid'] in chains[name]['relays'][index]:
        uid=body['uid']
    else:
        raise ValueError('干预对象与选中链不匹配')
    if body['uid']!=uid:raise ValueError('装备编号不匹配')
    scope=body['scope']
    if scope not in ('single','shared'):raise ValueError('无效的干预范围')
    query=dict(task=name,model=body['model'],group=body['group'],role=ORDER[index],
               se=100.,basis='Fixed-network sensitivity reference')
    validate_query(query)
    if snapshot is not None:
        engine=InteractivePropagation(snapshot,root.name)
    else:
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)/'query'
            prepare(stage(root,'fit_and_publish'),stage(root,'task_output_structure'),
                    stage(root,'se_generation')/'samples.json',query,root.name,directory)
            engine=InteractivePropagation(json.loads((directory/'interactive-model.json').read_bytes()),root.name)
    job=engine.jobs[body['model'],body['group']]
    evaluator,ranges,roots,base=job
    rows=[]
    for task,c in chains.items():
        if scope=='single' and task!=name:continue
        members=sorted(c['members'],key=lambda n:ORDER.index(n['role']))
        selected={i for i,n in enumerate(members) if kind=='member' and n['uid']==uid and (scope=='shared' or index==i)}
        affected_edges={i for i,v in enumerate(c['relays']) if kind=='relay' and uid in v and (scope=='shared' or index==i)}
        if not selected and not affected_edges:continue
        for i,n in enumerate(members):
            key=n['id']
            expected=set() if i==0 else {members[i-1]['id']}
            if {e['feeder'] for e in evaluator.incoming.get(key,[])}!=expected:
                raise ValueError('当前预演只支持任务内串联模型')
        current=base.copy()
        issues=[]
        for i,n in enumerate(members):
            key=n['id']
            if i in selected:
                current[key]=base[key]*(1-loss/100)
                continue
            if not i:continue
            parent=members[i-1]['id']
            delivered=current[parent]*(1-loss/100 if i-1 in affected_edges else 1)
            lo,hi=ranges[key][parent]
            if not lo<=delivered<=hi:issues.append(i)
            # Clamp the input for this receiver only. Never alter the sender's displayed value.
            current[key]=evaluator.compute(roots,{parent:delivered})[key]
        rows.append(dict(task=task,edges=sorted(affected_edges),supported=not issues,
            nodes=[dict(role=n['role'],uid=n['uid'],baseline=base[n['id']],current=current[n['id']],
                        delta=current[n['id']]-base[n['id']],direct=i in selected,extrapolated=i in issues)
                   for i,n in enumerate(members)]))
    return dict(kind=kind,uid=uid,loss=loss,scope=scope,tasks=rows)
