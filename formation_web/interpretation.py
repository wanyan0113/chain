"""Published, data-bound report commentary. No external text generation or changes to evidence."""
from collections import Counter,defaultdict
import csv
import math
import statistics


def paragraphs(folder, tasks, checks, warnings, names, environment):
    def name(task):
        return str(names.get(task) or task.removeprefix('job-')).replace('\r',' ').replace('\n',' ')
    def valid(v):
        return isinstance(v,(int,float)) and math.isfinite(v)
    def gain(row,role):
        return row[role+'_to_A_supported_gain']
    def span(r,role):
        a,b=r[role+'_support']
        return f'{a}–{b}'
    sections=[]
    total=len(tasks)
    sections.append(('分析范围',f'本轮分析了 {total} 个任务，生成 {checks["series"]} 条曲线，共 {checks["scan_points"]:,} 个扫描点。'
        f'任务内有 {checks["direct_dependencies"]} 条直接依赖、{checks["indirect_paths"]} 条间接路径。'
        f'模型中登记了 {checks["cross_task_supply_edges"]} 条跨任务供需边。多条链使用同一装备时，资源占用仍由联合网单独检查。'))
    matched=[v for v in tasks if all(valid(gain(v,k)) and v.get(k+'_support') for k in ('R','D'))]
    if matched:
        high=sum(gain(x,'D')>gain(x,'R')+1e-9 for x in matched)
        low=sum(gain(x,'R')>gain(x,'D')+1e-9 for x in matched)
        sections.append(('哪一环的变化传递得更多？',
            f'正常环境下，自由 δ 模型中有 {len(matched)} 个任务的两条路径都可比较。'
            f'其中 {high} 个任务的决策增益更高，{low} 个任务的侦察增益更高，{len(matched)-high-low} 个任务基本相同。'
            '增益表示在各自训练支持区间内，输入每增加 1 点，执行端平均变化多少点。两条路径的支持区间可能不同。'))
        for role,title in [('D','决策'),('R','侦察')]:
            key=lambda x:gain(x,role)
            hi=max(matched,key=key)
            lo=min(matched,key=key)
            def describe(v):
                return f'{name(v["task_id"])}（{key(v):.3f}，输入区间 {span(v,role)}）'
            if key(hi)-key(lo)<1e-9:
                msg=f'这些任务的增益基本一致，约为 {key(hi):.3f}。'
            else:
                msg=f'较高的任务包括 {describe(hi)}，较低的包括 {describe(lo)}。'
            sections.append((title+'对执行的影响',msg+'这里比较的是固定网络的响应强度，不能据此直接判定装备故障概率。'))
    else:
        sections.append(('支持范围','两条路径都具有有效支持区间的任务不足，本轮不作配对比较。'))
    gains=defaultdict(dict)
    with (folder/'sensitivity.csv').open(encoding='utf-8-sig',newline='') as source:
        for v in csv.DictReader(source):
            if v['model']!='free_delta' or v['source_role']!='coordination' or v['rank_eligible'].lower()!='true':
                continue
            if v['supported_gain'] and math.isfinite(float(v['supported_gain'])):
                gains[v['task_id']][v['group']]=float(v['supported_gain'])
    groups=['normal','environment_mild','environment_hard']
    common=[g for g in gains.values() if all(k in g for k in groups)]
    if common:
        values=[statistics.median(g[k] for g in common) for k in groups]
        trend='上升' if values[2]>values[0]+1e-8 else '下降' if values[2]<values[0]-1e-8 else '基本持平'
        sections.append(('三种环境下的决策响应',
            f'对三个环境都能比较的 {len(common)} 个任务，环境强度分别为 '+ '、'.join(map(str,environment))+
            '，对应的决策到执行增益中位数依次为 '+'、'.join(f'{x:.3f}' for x in values)+
            f'。严苛环境相对正常环境的中位数{trend}。各环境独立拟合，支持范围可能变化。'))
    notes=[]
    if 'SEARCH_BOUNDED' in warnings:notes.append('搜索受预算限制，选中网络未证明全局最优。')
    if {'PARAMETERS_NOT_IDENTIFIED','LOCAL_RANK_DEFICIENT','MULTISTART_PARAMETER_SPREAD'}.intersection(warnings):
        notes.append('拟合存在参数不确定性，请优先比较响应曲线，避免把单个系数当成唯一解释。')
    neg=checks.get('negative_points')
    inside=checks.get('negative_points_inside_marked_support')
    if neg is not None and inside is not None:
        notes.append(f'{neg} 个扫描点出现负值，其中 {inside} 个处在标注支持区间内。')
    if checks.get('core_check_status')=='skipped':
        notes.append('快速模式保留扫描结果，跳过额外的核心抽查。')
    notes.append(f'共 {len(warnings)} 条运行警告。以上基于模拟数据及已发布网络，不含网页上临时设置的故障预演。')
    sections.append(('解读限制',''.join(notes)))
    return sections


def markdown(sections):
    return '## 本轮结果解读\n\n'+'\n\n'.join('### '+heading+'\n\n'+body.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
                                     for heading,body in sections)+'\n\n'
