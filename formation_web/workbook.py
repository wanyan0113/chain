"""Excel adapter for the existing fixed equipment scenario. Do not execute spreadsheet formulas."""
import io
import json
import math
import re
from copy import deepcopy
from xml.etree import ElementTree as ET
from zipfile import ZipFile,BadZipFile
from formation_web.template import build

HEADERS=[
 ('任务目标','任务编号|任务名称|目标编号|目标类型|开始秒|模拟距离'),
 ('装备清单','装备编号|可用|并发容量|冷却秒'),
 ('角色距离参数','装备编号|活动|基础时长 s|基础精度|基础成本 元|每距离增加秒|每距离精度损失|每距离增加元'),
 ('任务装备条件','任务编号|装备编号|类别|质量|最低质量|最长秒数|能耗 kJ|来源关系|来源边界通过'),
 ('能力属性','装备编号|属性|数值|单位')]
INFO=[
 ['用途','十五任务 v2 编辑表。上传后先核对预览，再提交运行。','保留本案例的本体、通信、中继、活动目录和资源规则。'],
 ['任务目标','名称可改，编号作关联键。当前完整实验须保留原有任务、目标及装备编号。','距离填模拟值；起始秒和距离均不得小于零。'],
 ['装备清单','可用填是或否，并发容量填正整数。冷却填秒。','容量与共享资源组同步。'],
 ['角色距离参数','每个装备和活动一行。时长与成本随距离增加，精度按距离扣减。','精度在 0 到 1 之间。活动编码沿用样例。'],
 ['任务装备条件','填写每个任务的装备条件，距离由任务目标页同一任务统一提供。','是和否表示布尔值。质量与最低质量均为 0 到 1。'],
 ['能力属性','仅修改已有属性的数值。类别、目标类型与单位沿用案例。','能力推理结果以装备推理阶段为准。'],
 ['运行设置','环境、主备数量与流水路数在网页上选择。','请另存为 .xlsx，不使用公式。']]


def display(v):
    if isinstance(v,bool):return '是' if v else '否'
    if isinstance(v,float):return format(v,'.16g')
    return str(v)


def rows(d):
    tasks,units,models,conditions,attrs=[[] for _ in HEADERS]
    physical=d['physical_input']
    dist={c['task']:c['attributes']['target_distance']['value'] for c in d['scene']['contexts']}
    for t in physical['tasks']:
        k=t['id']
        tasks.append([k,t.get('name') or t['target'],t['target'],t['attributes']['target_type'],d['task_starts'][k],dist[k]])
    for u in physical['equipment']:
        units.append([u['id'],u['available'],u['capacity'],u['cooldown_s']])
        for name,v in u['attributes'].items():
            if isinstance(v,dict):attrs.append([u['id'],name,v['value'],v['unit']])
    for m in d['activity_metrics']['member_metrics']:
        a=m['distance_model']
        b=a['base']
        models.append([m['artifact'],m['activity'],b['duration_s'],b['accuracy'],b['cost']['value'],
            a['time_per_distance_s'],a['accuracy_loss_per_distance'],a['cost_per_distance']])
    for c in d['scene']['contexts']:
        a=c['attributes']
        conditions.append([c['task'],c['artifact']['physical_id'],c['artifact']['scope'],
            *[a[k]['value'] for k in ('quality','minimum_quality','max_duration','energy')],
            a['source_relation'],a['source_bound_passed']])
    return [tasks,units,models,conditions,attrs]


def export(payload):
    out=io.BytesIO()
    build(out,HEADERS,INFO,[[[display(x) for x in r] for r in page] for page in rows(payload['data'])])
    return out.getvalue()


def read_excel(raw):
    ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    try:
        with ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist())>160 or sum(i.file_size for i in z.infolist())>16000000:
                raise ValueError('工作簿过大')
            def xml(path):
                blob=z.read(path)
                if b'<!DOCTYPE' in blob.upper():raise ValueError('请使用标准工作簿')
                return ET.fromstring(blob)
            shared=[]
            def inline(node):
                return ''.join(v.text or '' for v in node.iter(ns+'t'))
            if 'xl/sharedStrings.xml' in z.namelist():
                shared=[inline(v) for v in xml('xl/sharedStrings.xml')]
            names=[s.get('name') for s in xml('xl/workbook.xml').iter(ns+'sheet')]
            if names!=['填写指南',*[v[0] for v in HEADERS]]:
                raise ValueError('请使用首页下载的可编辑案例，保留工作表顺序和名称')
            result=[]
            for i,(name,cols) in enumerate(HEADERS,2):
                page=[]
                for r in xml(f'xl/worksheets/sheet{i}.xml').iter(ns+'row'):
                    record=['']*len(cols.split('|'))
                    for cell in r.findall(ns+'c'):
                        if cell.find(ns+'f') is not None:raise ValueError(name+' 不接受公式，请粘贴数值')
                        kind=cell.get('t')
                        value=inline(cell) if kind=='inlineStr' else cell.findtext(ns+'v','')
                        if not value:continue
                        if kind=='s':value=shared[int(value)]
                        letter=re.match('[A-Z]+',cell.get('r',''))
                        if not letter or len(letter[0])!=1 or ord(letter[0])-65>=len(record):
                            raise ValueError(name+' 多出未知列')
                        record[ord(letter[0])-65]=value.strip()
                    if any(record):page.append(record)
                if not page or page[0]!=cols.split('|'):raise ValueError(name+' 表头不符')
                result.append(page[1:])
            return result
    except (ET.ParseError,BadZipFile,KeyError,IndexError,RuntimeError) as exc:
        raise ValueError('工作簿损坏、加密或缺少必需内容') from exc


def apply_rows(source,values):
    payload=deepcopy(source)
    d=payload['data']
    original=rows(d)
    names={}
    fixed=True
    def number(x,maxval=1e10):
        v=float(x)
        if not math.isfinite(v) or not 0<=v<=maxval:raise ValueError('数值超范围：'+x)
        return v
    def flag(v):
        if v not in ('是','否'):raise ValueError('布尔值请填是或否')
        return v=='是'
    def keyed(i,n):
        mapping={tuple(a[:n]):a for a in values[i]}
        if len(mapping)!=len(values[i]):raise ValueError(HEADERS[i][0]+' 主键重复')
        if set(mapping)!={tuple(a[:n]) for a in original[i]}:
            raise ValueError(HEADERS[i][0]+' 编号与当前实验不符，请下载当前案例后编辑')
        return [mapping[tuple(a[:n])] for a in original[i]]
    tasks=values[0]
    if not tasks or len(tasks)>500 or len({v[0] for v in tasks})!=len(tasks):
        raise ValueError('任务编号需唯一，最多 500 条')
    distances={}
    for key,title,target,kind,start,distance in tasks:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',key) or not target or not kind or len(title)>100:
            raise ValueError('请检查任务编号、目标及名称长度')
        names[key]=title or target
        distances[key]=number(distance)
        number(start)
    fixed={(x[0],x[2],x[3]) for x in tasks}=={(x[0],x[2],x[3]) for x in original[0]}
    if not fixed:
        return None,names
    for k,_,_,_,start,_ in keyed(0,1):
        d['task_starts'][k]=number(start)
    groups={g['id']:g for g in d['scene']['resource_groups']}
    equipment=d['physical_input']['equipment']
    for u,(_,active,capacity,cool) in zip(equipment,keyed(1,1)):
        u['available']=flag(active)
        if not number(capacity,10000).is_integer() or float(capacity)<1:raise ValueError('容量须为正整数')
        u['capacity']=groups[u['id']]['capacity']=int(float(capacity))
        u['cooldown_s']=number(cool)
    for m,(_,_,duration,accuracy,cost,dt,da,dc) in zip(d['activity_metrics']['member_metrics'],keyed(2,2)):
        model=m['distance_model']
        b=model['base']
        b['duration_s']=number(duration)
        b['accuracy']=number(accuracy,1)
        b['cost']['value']=number(cost)
        model.update(time_per_distance_s=number(dt),accuracy_loss_per_distance=number(da),cost_per_distance=number(dc))
    for c,(_,_,_,q,mq,t,en,rel,passed) in zip(d['scene']['contexts'],keyed(3,3)):
        a=c['attributes']
        for k,v in zip(('quality','minimum_quality','max_duration','energy','target_distance'),
                       (number(q,1),number(mq,1),number(t),number(en),distances[c['task']])):
            a[k]['value']=v
        a.update(source_relation=flag(rel),source_bound_passed=flag(passed))
    by_id={u['id']:u for u in equipment}
    for uid,k,v,unit in keyed(4,2):
        a=by_id[uid]['attributes'][k]
        if unit!=a['unit']:raise ValueError(uid+' 单位不一致')
        if v!=display(a['value']):a['value']=number(v)
    return payload,names
