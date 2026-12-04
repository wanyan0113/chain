"""Controlled two-feeder study using existing FDNA fits, with explicit mechanism controls."""
from pathlib import Path
import argparse,csv,hashlib,json,math,sys,time
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from fdna.workflow_common import make_model,settings,predict_receiver
from fdna.fitting import fit_parameters
from fdna.structure import digest

PROTOCOL=dict(version='two-feeder-switch-v2',seed=20261202,repetitions=3,
 train_count=180,test_count=300,probe_count=300,noise_sd=[0,2],
 noise_distribution='uniform(-sqrt(3)*sd,+sqrt(3)*sd); no clipping',
 mechanisms=['linear_control','minimum_bottleneck','fdna_piecewise'],
 designs={'broad':[5,95],'high_only':[85,95]},probe_range=[5,95],
 pilot_revision='v1 high range [75,95] had 14/180 non-SOD training rows in the first piecewise repetition; narrowed to [85,95] to guarantee SOD, before rerun; pilot retained, not a new independent confirmation',
 methods=['training_mean','ols_intercept','fdna_base','fdna_free_delta'],
 solver='L-BFGS-B',starts=6,max_nfev=1500,delta_bounds=[-10,10],
 selection='training loss only; fixed seeds; all repetitions retained; no holdout selection',
 scope='controlled mechanism check; FDNA-generating case is an in-family self-check, not general superiority evidence')

def truth(x,mechanism):
 if mechanism=='linear_control':return 10+.4*x[:,0]+.4*x[:,1]
 if mechanism=='minimum_bottleneck':return np.minimum(x[:,0],x[:,1])
 return np.minimum.reduce([40+.35*x[:,0]+.25*x[:,1],x[:,0]+12,x[:,1]+18])-3

def branch(x,mechanism):
 if mechanism=='linear_control':return np.zeros(len(x),dtype=int)
 if mechanism=='minimum_bottleneck':return np.argmin(x,axis=1)+1
 return np.argmin(np.column_stack([40+.35*x[:,0]+.25*x[:,1],x[:,0]+12,x[:,1]+18]),axis=1)

def scalar_truth(row,mechanism):
 a,b=map(float,row)
 if mechanism=='linear_control':return 10+.4*a+.4*b
 if mechanism=='minimum_bottleneck':return min(a,b)
 return min(40+.35*a+.25*b,a+12,b+18)-3

def write(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
def rmse(a,b):return math.sqrt(math.fsum((float(x)-float(y))**2 for x,y in zip(a,b))/len(a))
def main():
 parser=argparse.ArgumentParser();parser.add_argument('--output-dir',type=Path,required=True);args=parser.parse_args()
 out=args.output_dir
 if out.exists() and any(out.iterdir()):raise RuntimeError('Refusing nonempty output directory')
 out.mkdir(parents=True,exist_ok=True);write(out/'protocol.json',PROTOCOL)
 model=make_model(dict(id='two_feeder_switch',nodes=['X1','X2','Y'],edges=[dict(feeder='X1',receiver='Y'),dict(feeder='X2',receiver='Y')]))
 rows=[];jobs=[];examples={};verified=0;maxdiff=0.;started=time.perf_counter()
 labels={'linear_control':'线性对照','minimum_bottleneck':'较低上游瓶颈','fdna_piecewise':'FDNA分段机制'}
 for rep in range(PROTOCOL['repetitions']):
  for di,(design,interval) in enumerate(PROTOCOL['designs'].items()):
   rng=np.random.default_rng(np.random.SeedSequence([PROTOCOL['seed'],rep,di]))
   train=rng.uniform(*interval,(PROTOCOL['train_count'],2));test=rng.uniform(*interval,(PROTOCOL['test_count'],2))
   probe=np.random.default_rng(np.random.SeedSequence([PROTOCOL['seed'],rep,99])).uniform(5,95,(PROTOCOL['probe_count'],2))
   x=np.concatenate([train,test,probe]);z=rng.uniform(-math.sqrt(3),math.sqrt(3),len(x))
   for mechanism in PROTOCOL['mechanisms']:
    clean=truth(x,mechanism);codes=branch(x,mechanism)
    reference=np.array([scalar_truth(v,mechanism) for v in x])
    assert np.allclose(reference,clean,rtol=0,atol=1e-12)
    for sd in PROTOCOL['noise_sd']:
     observed=clean+sd*z
     records=[dict(id=f'row-{i}',split='train' if i<len(train) else 'holdout',node_values={'X1':float(v[0]),'X2':float(v[1]),'Y':float(y)}) for i,(v,y) in enumerate(zip(x,observed))]
     samples=dict(format_version='1.0',id=f'{mechanism}-{design}-{sd}-{rep}',data_kind='method_check',basis='controlled independent scalar mechanism; truth not supplied to fit or initialization',case_sha256=digest(model),records=records)
     coefficients=np.linalg.lstsq(np.column_stack([np.ones(len(train)),train]),observed[:len(train)],rcond=None)[0]
     predictions={'training_mean':np.full(len(x),float(np.mean(observed[:len(train)]))),
       'ols_intercept':np.column_stack([np.ones(len(x)),x])@coefficients}
     fits={};statuses={'training_mean':'fitted','ols_intercept':'fitted'}
     for mode in ['base','free_delta']:
      st=settings(mode,['Y'],seed=PROTOCOL['seed']+rep,starts=6,max_nfev=1500,delta_bounds=(-10,10))
      fitted=fit_parameters(model,samples,st);receiver=fitted['receivers'][0];method='fdna_'+mode
      statuses[method]=receiver['status'];fits[method]=fitted
      if receiver['status']!='fitted':continue
      # Independent scalar forward, checked against production fit's saved predictions.
      pred=np.array([predict_receiver(receiver,{'X1':float(v[0]),'X2':float(v[1])}) for v in x])
      saved=[r['predicted'] for split in ['train','holdout'] for r in receiver['metrics'][split]['rows']]
      diff=float(np.max(np.abs(pred-np.asarray(saved))))
      assert diff<1e-10,(method,diff)
      maxdiff=max(maxdiff,diff);verified+=len(x);predictions[method]=pred
     slices={'train':slice(0,len(train)),'matched_holdout':slice(len(train),len(train)+len(test)),
       'broad_probe':slice(len(train)+len(test),len(x))}
     coverage={split:{str(c):int(np.sum(codes[sl]==c)) for c in sorted(set(codes[sl]))} for split,sl in slices.items()}
     for method,pred in predictions.items():
      for split,sl in slices.items():
       for target,y in [('clean',clean),('observed',observed)]:
        rows.append(dict(mechanism=mechanism,design=design,noise_sd=sd,repetition=rep+1,method=method,split=split,target=target,
          n=len(y[sl]),rmse=rmse(y[sl],pred[sl]),output_outside=int(np.sum((pred[sl]<0)|(pred[sl]>100)))))
     job=dict(id=samples['id'],mechanism=mechanism,design=design,noise_sd=sd,repetition=rep+1,coverage=coverage,statuses=statuses,
       ols_coefficients=coefficients.tolist(),mean=float(np.mean(observed[:len(train)])),fits=fits,
       inputs=x.tolist(),clean=clean.tolist(),observed=observed.tolist(),predictions={k:v.tolist() for k,v in predictions.items()})
     jobs.append(job)
     if rep==0 and sd==0:examples[mechanism,design]=job
     print(json.dumps(dict(job=len(jobs),mechanism=mechanism,design=design,noise_sd=sd,statuses=statuses)),flush=True)
 write(out/'report.json',dict(protocol=PROTOCOL,jobs=jobs,elapsed_s=time.perf_counter()-started))
 with (out/'metrics.csv').open('w',encoding='utf-8-sig',newline='') as f:
  writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
 summary=[]
 keys=['mechanism','design','noise_sd','method','split','target']
 for key in sorted({tuple(row[k] for k in keys) for row in rows}):
  selected=[r['rmse'] for r in rows if tuple(r[k] for k in keys)==key]
  summary.append(dict(zip(keys,key),repetitions=len(selected),mean_rmse=float(np.mean(selected)),min_rmse=min(selected),max_rmse=max(selected)))
 write(out/'summary.json',summary)
 write(out/'verification.json',dict(status='passed',truth_scalar_crosscheck=True,fdna_saved_predictions_checked=verified,
  maximum_forward_difference=maxdiff,all_fdna_fits_succeeded=all(all(s=='fitted' for s in j['statuses'].values()) for j in jobs),
  note='Arithmetic checks do not establish statistical superiority or physical validity'))
 import matplotlib
 matplotlib.use('Agg')
 import matplotlib.pyplot as plt
 plt.rcParams['font.sans-serif']=['Microsoft YaHei'];plt.rcParams['axes.unicode_minus']=False
 grid=np.column_stack([np.linspace(5,95,361),np.full(361,50.)])
 fig,axs=plt.subplots(1,3,figsize=(14,4.2),constrained_layout=True)
 for ax,mechanism in zip(axs,PROTOCOL['mechanisms']):
  j=examples[mechanism,'broad'];ax.plot(grid[:,0],truth(grid,mechanism),'k',lw=3,label='生成机制')
  ax.plot(grid[:,0],np.column_stack([np.ones(len(grid)),grid])@j['ols_coefficients'],'--',label='线性回归')
  for method in ['fdna_base','fdna_free_delta']:
   fit=j['fits'][method]['receivers'][0]
   if fit['status']=='fitted':ax.plot(grid[:,0],[predict_receiver(fit,dict(zip(['X1','X2'],v))) for v in grid],label=method.replace('fdna_','FDNA '),alpha=.8)
  ax.set(title=labels[mechanism],xlabel='上游X1（X2固定为50）',ylabel='下游Y');ax.grid(alpha=.2)
 axs[0].legend(fontsize=8);fig.suptitle('无噪声固定剖面：直线与瓶颈切换；仅展示预先指定的第1次重复')
 fig.savefig(out/'01_固定剖面.png',dpi=180);plt.close(fig)
 fig,axs=plt.subplots(1,2,figsize=(13,4.4),constrained_layout=True)
 methods=PROTOCOL['methods']
 for ax,design in zip(axs,PROTOCOL['designs']):
  for mi,method in enumerate(methods):
   selected=[next(r for r in summary if all(r[k]==v for k,v in dict(mechanism=m,design=design,noise_sd=2,method=method,split='matched_holdout',target='observed').items())) for m in PROTOCOL['mechanisms']]
   ax.bar(np.arange(3)+(mi-1.5)*.19,[r['mean_rmse'] for r in selected],width=.18,label=method)
  ax.set_xticks(np.arange(3),[labels[m] for m in PROTOCOL['mechanisms']]);ax.set(ylabel='留出观测RMSE（SE点）',title='覆盖全区间' if design=='broad' else '只覆盖高状态区间');ax.grid(axis='y',alpha=.2)
 axs[0].legend(fontsize=8);fig.suptitle('噪声标准差2：3次重复的平均留出误差；非置信区间')
 fig.savefig(out/'02_匹配留出误差.png',dpi=180);plt.close(fig)
 title={'training_mean':'训练均值','ols_intercept':'线性回归','fdna_base':'基础FDNA','fdna_free_delta':'自由δ FDNA'}
 lines=['# 双上游瓶颈切换对照','',
 '本次为独立的受控模拟试验，不改上周案例、主程序或汇报文档。目标是区分上游数量、分支覆盖和生成机制，不预设FDNA必须优于线性回归。',
 '固定方案在拟合前写入protocol.json；使用已有FDNA通用拟合接口。三次重复全部保留，同一设置的四方法共用输入、噪声和划分；不按留出结果挑起点。',
 '', '## 生成机制与输入',
 '- 线性对照：Y=10+0.4X1+0.4X2。',
 '- 较低上游瓶颈：Y=min(X1,X2)。机制中没有读取拟合参数；它也属于FDNA可表达的特殊情况，不能据此声称一般优越。',
 '- FDNA分段机制：Y=min(40+0.35X1+0.25X2, X1+12, X2+18)-3。此组明确为模型族内自检。',
 '- 广区间训练／匹配留出：两个输入独立均匀分布于[5,95]；高状态组均为[85,95]，该范围内FDNA分段机制仅启用SOD。另统一保留[5,95]探查集，高状态模型的该集主要用于外推诊断。',
 '- 试跑修订：原[75,95]区间仍有少量切换，并非严格单分支；保留原试跑文件，公式核查后将本组范围收窄为[85,95]。不是新的独立确认性实验，不按模型胜负挑选结果。',
 '- 每次180条训练、300条匹配留出、300条广区间探查；噪声标准差0或2，使用有界均匀输出噪声，不裁剪观测或预测。',
 '', '## 匹配留出结果',
 '以下为三次重复的平均RMSE，对有噪观测评价；括号内为最小—最大值，不是置信区间。',
 '| 生成机制 | 训练范围 | 噪声标准差 | 训练均值 | 线性回归 | 基础FDNA | 自由δ FDNA |',
 '| --- | --- | ---: | ---: | ---: | ---: | ---: |']
 for mechanism in PROTOCOL['mechanisms']:
  for design in PROTOCOL['designs']:
   for sd in PROTOCOL['noise_sd']:
    cells=[]
    for method in methods:
     row=next(r for r in summary if all(r[k]==v for k,v in dict(mechanism=mechanism,design=design,noise_sd=sd,method=method,split='matched_holdout',target='observed').items()))
     cells.append(f"{row['mean_rmse']:.4f} ({row['min_rmse']:.4f}—{row['max_rmse']:.4f})")
    lines.append(f"| {labels[mechanism]} | {design} | {sd} | "+' | '.join(cells)+' |')
 lines+=['','## 分支覆盖（第1次重复，无噪声）','| 机制 | 设计 | 训练分支计数 | 匹配留出分支计数 |','| --- | --- | --- | --- |']
 for (mechanism,design),j in examples.items():lines.append(f"| {labels[mechanism]} | {design} | {j['coverage']['train']} | {j['coverage']['matched_holdout']} |")
 lines+=['','线性对照的0是未使用分支；较低上游瓶颈的1/2分别代表X1/X2限制；FDNA分段机制的0/1/2分别代表SOD、X1+12、X2+18限制。',
 '', '## 解释边界',
 '比较对象是单个双上游接受节点，不是已完成的大规模装备网实验。全区间覆盖分支切换；高状态FDNA分段机制仅使用SOD分支。较低上游瓶颈机制即使在高状态区间也仍可能切换，不得将其称为单分支控制。',
 '若FDNA在瓶颈机制中更好，只说明其分段形式适合这些明确设定的机制，不证明上游更多时必胜，更不证明真实任务有效。线性对照用于检查相反情形。',
 '训练范围外探查与同分布留出必须分开解释。拟合成功、局部秩和低预测误差不证明参数唯一；完整参数、起点与拟合状态见report.json。',
 '本次不更改当前汇报结论，需审阅结果后再决定是否纳入。',
 '', '## 图与复现',
 '![固定剖面](01_固定剖面.png)','![匹配留出误差](02_匹配留出误差.png)',
 '运行：`.\\.venv\\Scripts\\python.exe -B workflow_tools/bottleneck_switch_study.py --output-dir <新的空目录>`。']
 (out/'结果说明.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
 manifest={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir() if p.is_file()}
 manifest['source_file_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();write(out/'manifest.json',manifest)
 print(json.dumps(dict(status='complete',jobs=len(jobs),metrics=len(rows),elapsed_s=time.perf_counter()-started)),flush=True)

if __name__=='__main__':main()
