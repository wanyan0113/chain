"""Generate one complementary-support case and compare four predictors."""
from pathlib import Path
from copy import deepcopy
import csv, hashlib, json, math, sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fdna.generation_network import NetworkGenerator
from fdna.workflow_common import make_model,settings,predict_receiver,parameter_flags
from fdna.fitting import fit_parameters
from fdna.structure import digest

def main():
    source=ROOT/'generated/关于两篇连接/06_完整场景全流程运行/03_事件与SE/主体状态与划分.json'
    preset=ROOT/'data/fdna/generation_network_nodes.json'
    out=ROOT/'generated/关于优化/23_原生成器补充支持120样本'
    if out.exists() and any(out.iterdir()):raise RuntimeError('拒绝覆盖已有结果')
    original=json.loads(source.read_text(encoding='utf-8-sig'))
    config=deepcopy(json.loads(preset.read_text(encoding='utf-8-sig'))['nodes']['T'])
    config.update(node_id='Y',parent_nodes=['U1','U2'],support_coefficients={'U1':.9,'U2':.78})
    config['condition_function']['values']['E']=0
    network=dict(format_version='1.0',id='complementary120',basis='已有补充支持机制；复用原输入与划分',nodes=['U1','U2','Y'],edges=[dict(feeder=n,receiver='Y') for n in ['U1','U2']])
    configs=dict(format_version='1.0',id='complementary120',basis='复用T节点配置，仅改节点编号和E=0',nodes={'Y':config})
    generator=NetworkGenerator(network,configs)
    records=[];maxdiff=0
    for row in original:
        roots={'U1':100*row['states']['R1'],'U2':100*row['states']['R2']}
        values=generator.evaluate(roots)['node_values_clean']
        reference=100*.8*(.82+.18*.7)*(1-(1-.9*roots['U1']/100)*(1-.78*roots['U2']/100))
        maxdiff=max(maxdiff,abs(reference-values['Y']))
        records.append(dict(id=row['base_case_id'],split=row['split'],node_values=values))
    assert len(records)==120 and maxdiff<1e-10
    records.sort(key=lambda r:(r['split']!='train',r['id']))
    mask=np.array([r['split']=='train' for r in records]);assert mask.sum()==90
    x=np.array([[r['node_values'][n] for n in ['U1','U2']] for r in records]);y=np.array([r['node_values']['Y'] for r in records])
    out.mkdir(parents=True,exist_ok=True)
    def save(name,value):(out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    protocol=dict(seed=20261202,starts=6,max_nfev=1500,delta_bounds=[-10,10],train_count=90,holdout_count=30,process_noise=0,observation_noise=0,selection='只按训练损失选择起点，不按留出表现调整配置',source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),preset_sha256=hashlib.sha256(preset.read_bytes()).hexdigest())
    save('protocol.json',protocol);save('network.json',network);save('generation_nodes.json',configs);save('生成数据.json',records)
    model=make_model({k:network[k] for k in ['id','nodes','edges']})
    samples=dict(format_version='1.0',id='complementary120',data_kind='method_check',basis='固定90/30划分，补充支持型无噪声模拟',case_sha256=digest(model),records=records)
    design=np.column_stack([np.ones(len(x)),x]);coef=np.linalg.lstsq(design[mask],y[mask],rcond=None)[0]
    predictions={'训练均值':np.full(len(y),y[mask].mean()),'线性回归':design@coef};fits={};forwarddiff=0
    for mode,label in [('base','基础FDNA'),('free_delta','自由δ FDNA')]:
        fit=fit_parameters(model,samples,settings(mode,['Y'],seed=20261202,starts=6,max_nfev=1500,delta_bounds=(-10,10)))
        receiver=fit['receivers'][0];assert receiver['status']=='fitted'
        predictions[label]=np.array([predict_receiver(receiver,r['node_values']) for r in records])
        saved=np.array([r['predicted'] for s in ['train','holdout'] for r in receiver['metrics'][s]['rows']])
        forwarddiff=max(forwarddiff,float(np.max(abs(predictions[label]-saved))))
        fits[label]=dict(fit=fit,flags=parameter_flags(receiver));print(label+'已完成',flush=True)
    assert forwarddiff<1e-10
    metrics=[]
    for label,pred in predictions.items():
        assert np.isfinite(pred).all()
        for split,sel in [('train',mask),('holdout',~mask)]:
            errors=pred[sel]-y[sel]
            metrics.append(dict(method=label,split=split,rmse=float(np.sqrt(np.mean(errors**2))),mae=float(np.mean(abs(errors)))))
    save('完整拟合结果.json',dict(fdna=fits,ols_coefficients=coef.tolist(),training_mean=float(y[mask].mean())))
    save('评价指标.json',metrics)
    save('核验.json',dict(passed=True,samples=120,train_count=90,holdout_count=30,formula_max_error=maxdiff,saved_forward_max_error=forwarddiff))
    with (out/'逐样本预测.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['id','split','U1','U2','Y']+list(predictions));writer.writeheader()
        for i,r in enumerate(records):writer.writerow(dict(id=r['id'],split=r['split'],**r['node_values'],**{k:float(v[i]) for k,v in predictions.items()}))
    lines=['# 补充支持型120组预测比较','','调用项目已有NetworkGenerator，复用现有T节点的complementary机制。两个上游支持系数为0.90和0.78，C=0.8、M=0.7、E=0。',
           '生成公式：Y=100×0.7568×[1−(1−0.90U1/100)(1−0.78U2/100)]。',
           '复用原120组R1/R2状态及90/30划分；过程及观测噪声均为0。与几何融合试验采用相同输入、划分和拟合设置，但复用的是各自既有机制参数，因此不把两次误差绝对大小当作纯机制效应。',
           'FDNA使用6个固定种子起点，仅按训练损失选择；自由δ范围[-10,10]；未按留出表现调整配置。','','| 方法 | 训练RMSE | 留出RMSE |','| --- | ---: | ---: |']
    for label in predictions:
        a=next(r['rmse'] for r in metrics if r['method']==label and r['split']=='train');b=next(r['rmse'] for r in metrics if r['method']==label and r['split']=='holdout')
        lines.append(f'| {label} | {a:.4f} | {b:.4f} |')
    winner=min([m for m in metrics if m['split']=='holdout'],key=lambda m:m['rmse'])
    lines+=['',f"本次固定划分下留出RMSE最低：{winner['method']}。单位为SE点。",'仅为这一补充支持配置的一次无噪声比较，不证明该类型所有参数下的优劣，不据此挑选有利机制。完整拟合诊断见JSON，逐样本预测见CSV。未修改生成器核心代码、原数据或Word。']
    (out/'结果说明.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    save('manifest.json',{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir() if p.is_file()})
    print(json.dumps(metrics,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
