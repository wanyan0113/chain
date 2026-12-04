"""Read-only, scalar verification of saved controlled-study inputs, predictions and RMSE."""
from pathlib import Path
import argparse,csv,hashlib,json,math

def main():
 p=argparse.ArgumentParser();p.add_argument('--report-dir',type=Path,required=True);args=p.parse_args();folder=args.report_dir
 report=json.loads((folder/'report.json').read_text(encoding='utf8'))
 metrics=list(csv.DictReader((folder/'metrics.csv').open(encoding='utf-8-sig')))
 manifest=json.loads((folder/'manifest.json').read_text(encoding='utf8'))
 for name,sha in manifest.items():
  if name!='source_file_sha256':assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==sha,name
 maxdiff=0.;checked=0;lookup={}
 for j in report['jobs']:
  n=report['protocol']['train_count'];h=report['protocol']['test_count'];key=j['mechanism'],j['design'],j['noise_sd'],j['repetition']
  for i,(inputs,y) in enumerate(zip(j['inputs'],j['clean'])):
   x1,x2=inputs
   expected=(10+.4*x1+.4*x2 if j['mechanism']=='linear_control' else min(x1,x2) if j['mechanism']=='minimum_bottleneck' else min(40+.35*x1+.25*x2,x1+12,x2+18)-3)
   assert abs(expected-y)<1e-10
   if j['mechanism']=='fdna_piecewise' and j['design']=='high_only' and i<n+h:
    assert 40+.35*x1+.25*x2<min(x1+12,x2+18),'single-branch control violated'
  for method,pred in j['predictions'].items():
   for x,yhat in zip(j['inputs'],pred):
    if method=='training_mean':expected=math.fsum(j['observed'][:n])/n
    elif method=='ols_intercept':expected=math.fsum([j['ols_coefficients'][0],j['ols_coefficients'][1]*x[0],j['ols_coefficients'][2]*x[1]])
    else:
     f=j['fits'][method]['receivers'][0];terms=[v+par['beta'] for v,par in zip(x,f['parameters'])]
     sod=math.fsum(100-par['alpha']*(100-v) for v,par in zip(x,f['parameters']))/2
     expected=min([sod]+terms)+(f['delta'] or 0)
    diff=abs(yhat-expected);assert diff<1e-9;maxdiff=max(maxdiff,diff);checked+=1
   for split,sl in [('train',slice(0,n)),('matched_holdout',slice(n,n+h)),('broad_probe',slice(n+h,None))]:
    for target in ['clean','observed']:
     actual=j[target][sl];pp=pred[sl]
     lookup[key+(method,split,target)]=math.sqrt(math.fsum((a-b)**2 for a,b in zip(actual,pp))/len(actual))
 for row in metrics:
  key=(row['mechanism'],row['design'],int(row['noise_sd']),int(row['repetition']),row['method'],row['split'],row['target'])
  assert abs(lookup[key]-float(row['rmse']))<1e-10
 print(json.dumps(dict(status='passed',jobs=len(report['jobs']),prediction_values_checked=checked,metric_rows_checked=len(metrics),
  single_branch_control_verified=True,manifest_verified=True,maximum_prediction_difference=maxdiff)))

if __name__=='__main__':main()
