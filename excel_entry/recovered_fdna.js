'use strict';
const $=id=>document.getElementById(id);
let sourceId=null,ledger=null,busy=false,version=0;
function status(text,error=false){$('status').textContent=text;$('status').className=error?'error':'';}
function invalidateResult(){ $('results').hidden=true;for(const id of ['report-download','review-download','source-download'])$(id).removeAttribute('href'); }
function reset(){version++;sourceId=null;ledger=null;$('context').hidden=true;$('review').value='';$('review-file').value='';$('synthetic-note').hidden=true;invalidateResult();}
function lock(value){busy=value;for(const id of ['source','import','review-file','evaluate','synthetic'])$(id).disabled=value; $('review').readOnly=value; if(!value)$('import').disabled=!$('source').files.length;}
function table(id,headers,rows){const t=document.createElement('table'),head=t.createTHead().insertRow();for(const h of headers){const c=document.createElement('th');c.textContent=h;head.append(c);}const body=t.createTBody();for(const row of rows){const tr=body.insertRow();for(const x of row)tr.insertCell().textContent=x??'—';}$(id).replaceChildren(t);}
function render(r){sourceId=r.source_id;ledger=r.ledger;$('context').hidden=false;$('results').hidden=false;
 $('review').value=JSON.stringify(r.review,null,2);
 $('summary').textContent=`方案 ${ledger.selected_plan_id}；故障时刻 ${ledger.event.observed_at_s} 秒；计划完成时刻 ${ledger.completion_time_s} 秒。`;
 const kinds={retained_completed_output:'已完成的保留输出',retained_in_progress_forecast:'健康执行中 · 预计完成输出',recovery_execution:'恢复后重新执行'};
 table('nodes',['任务','环节','成员','物理装备','输出类型','本次输入方式'],ledger.nodes.map(n=>[n.task,n.stage_index+1,n.member,n.physical_id,kinds[n.kind]||n.kind,n.root?'显式边界输入':'经审查依赖计算']));
 $('score').textContent=r.status==='complete'?`加权末端状态：${r.weighted_effectiveness.toFixed(6)}`:`尚未完成审查：${r.pending.length} 项待补充，不输出效能分数。`;
 table('targets',['任务','权重','末端状态（0–100）'],(r.targets||[]).map(n=>[n.task,n.weight,n.state]));
 $('audit').textContent=JSON.stringify(r.verification||{status:r.status,pending:r.pending},null,2);
 for(const [id,key] of [['report-download','download_url'],['review-download','review_url'],['source-download','source_url']])$(id).href=r[key];
 const reference=ledger.nodes.length===9&&ledger.edges.length===2&&r.review.roots.length===7&&ledger.nodes.every(n=>n.stage_index>=0&&n.stage_index<=2);
 $('synthetic').hidden=!reference;
}
async function request(path,body){const response=await fetch('/recovery-fdna/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body});const result=await response.json();if(!response.ok)throw Error(result.error||response.statusText);return result;}
$('source').addEventListener('change',()=>{reset();$('import').disabled=!$('source').files.length;status('报告已选择，请导入。');});
$('import').addEventListener('click',async()=>{if(busy)return;const file=$('source').files[0];reset();const current=version;lock(true);status('正在核验恢复计划并生成审查记录，请稍候…');try{if(!file||file.size>96*1024*1024)throw Error('请选择不超过96 MiB的恢复报告');const r=await request('import',await file.text());if(current===version){render(r);status('恢复计划核验通过，待审记录已生成。');}}catch(e){status(e.message,true);}finally{lock(false);}});
$('review').addEventListener('input',()=>{invalidateResult();$('synthetic-note').hidden=true;});
$('review-file').addEventListener('change',async()=>{const file=$('review-file').files[0];if(!file)return;const current=++version;invalidateResult();$('synthetic-note').hidden=true;lock(true);try{if(file.size>2*1024*1024)throw Error('审查文件不得超过2 MiB');const text=await file.text();if(current===version)$('review').value=text;}catch(e){status(e.message,true);}finally{lock(false);}});
$('evaluate').addEventListener('click',async()=>{if(busy||!sourceId)return;invalidateResult();lock(true);status('正在重核恢复计划并计算审查后的状态…');try{const review=JSON.parse($('review').value);const r=await request('evaluate',JSON.stringify({source_id:sourceId,review}));render(r);status(r.status==='complete'?'评价完成，独立标量递推核验通过。':'仍有待审项目，请补齐后重新计算。');}catch(e){status(e.message,true);}finally{lock(false);}});
$('synthetic').addEventListener('click',()=>{if(busy||!ledger)return;try{const review=JSON.parse($('review').value);if(ledger.nodes.length!==9||ledger.edges.length!==2||review.roots.length!==7)return;
 for(const row of [review.decision,review.metric,...review.nodes,...review.roots,...review.edges])Object.assign(row,{status:'approved_assumption',basis:'明确的模拟核验假设，不是实际数据审查结论',source_refs:['synthetic-browser:declared-values-v1']});
 review.metric.definition='模拟任务输出能力状态，0至100，不表示成功概率';const nodes=new Map(ledger.nodes.map(n=>[n.id,n]));
 for(const row of review.roots)row.value=[30,58,74.8][nodes.get(row.node).stage_index];
 for(const row of review.edges)Object.assign(row,{alpha:.7,beta:75});for(const row of review.targets)row.weight=1/review.targets.length;
 Object.assign(review.aggregation,{basis:'模拟等权任务汇总',source_refs:['synthetic-browser:equal-weights']});
 $('review').value=JSON.stringify(review,null,2);invalidateResult();$('synthetic-note').hidden=false;status('已填入模拟核验参数，尚未计算。');
 }catch(e){status('审查记录格式有误：'+e.message,true);}
});
