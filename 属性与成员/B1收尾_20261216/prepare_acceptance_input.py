"""Copy frozen equipment input into the new public protocol, outside runtime."""
from pathlib import Path
import json
from copy import deepcopy
ROOT=Path(__file__).resolve().parents[2]
out=Path(__file__).resolve().parent
source=ROOT/'属性与成员/案例准备_20261216/三任务十五装备/input/planning_request.json'
p=json.loads(source.read_text(encoding='utf-8'))
p['operation']='chains';data=p['data'];data['format_version']='flat-native-task-input-1.0'
rows=data['config']['execution'].pop('member_metrics')
data['activity_metrics']=dict(format_version='equipment-activity-metrics-1.0',member_metrics=rows,
    source_refs=sorted({r for row in rows for r in row['source_refs']}))
target=out/'统一入口_三任务输入.json'
if target.exists():raise ValueError('Do not overwrite prepared input')
target.write_text(json.dumps(p,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(target)
