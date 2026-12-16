"""Prepare the frozen direct case for protocol 1.1; not a runtime dependency."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
payload=read(ROOT/'属性与成员/B1收尾_20261216/统一入口_三任务输入.json')
payload['operation']='chains';data=payload['data'];data['format_version']='flat-native-task-input-1.1'
for key in ('routing','relay_metrics','local_handoffs','declared_routes_only'):data['config']['execution'].pop(key,None)
data['scene']['links']=[]
data['communication']=read(OUT/'三任务通信对照/equipment_communication.json')
data['transport_service_rules']=[]
p=OUT/'统一入口_三任务通信输入.json'
if p.exists():raise ValueError('Do not overwrite a prepared input')
p.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(p)
