(function(){
'use strict';
const $=id=>document.getElementById(id),frame=$('analysis');
const chapters=[
 {id:'nodes',title:'关键节点识别',tag:'节点退化实验',question:'逐个降低能力节点的状态，按目标能力的加权效能损失比较影响。',hint:'点击节点名称查看逐基准响应；切换保留比例比较不同退化程度。'},
 {id:'edges',title:'瓶颈边识别',tag:'依赖边退化实验',question:'降低指定接收端的供给质量，保持网络和参数不变，重算下游状态。',hint:'点击依赖边查看受损前后效能与实际起作用的限制分支。'},
 {id:'paths',title:'脆弱路径分析',tag:'局部敏感性 / 联合响应',question:'在相同受损边数下比较路径边集合的联合损失，同时查看局部传播增益。',hint:'选择受损边数，点击路径查看局部证据与完整网络重算响应。'},
 {id:'shared',title:'共享决策能力',tag:'分叉汇合 / 跨任务传播',question:'三个任务共同引用同一个决策能力状态，观察退化对多个任务下游的影响。',hint:'使用共享决策能力案例；点击 C_shared 查看响应与三个任务引用。'},
 {id:'structure',title:'结构指标与功能对照',tag:'有向无权图',question:'分别比较结构位置与FDNA退化影响：每条边距离为1，各类排名独立解释。',hint:'切换度、介数或接近中心性；结构名次与功能名次不合成总分。'},
 {id:'audit',title:'独立核验与结果导出',tag:'数值核验 / 可追溯报告',question:'用独立递推和距离算法检查结果，保留计算条件、响应记录及报告。',hint:'查看本次核验计数、误差与实际配置；可下载JSON和完整ZIP报告。'}
];
let step='nodes',activeCase='selected',changing=false,caseReady=true,lastJob=null,allowedJob=null,lastSignature='',timer,frameObserver,frameResizeObserver;
const jobs={};const params=new URLSearchParams(location.search);
const overviewInputs={};let diagramSignature='';
async function loadOverviewInputs(){
 const names=['selected','capabilities'];
 const outcomes=await Promise.allSettled(names.map(async name=>{
  const response=await fetch('/experiment-lab/edge-analysis/examples/'+name);if(!response.ok)throw Error('网络图加载失败');
  const example=await response.json();overviewInputs[name]={model:example.request.input.model,weights:example.request.config.targets};
 }));
 outcomes.forEach((outcome,i)=>{if(outcome.status==='rejected')overviewInputs[names[i]]={error:true};});
}
function drawOverview(api,state,usable){
 const input=overviewInputs[activeCase],model=usable?state.current.models[0]:input?.model;
 if(!model){if(input?.error)$('case-network').textContent='网络图暂时加载失败，请刷新页面重试。';return;}
 const signature=activeCase+'|'+(usable?state.current.job_id:'preview');if(signature===diagramSignature)return;
 $('case-network').innerHTML=api.network(model,usable?model.weights:input.weights);
 $('case-network-title').textContent=activeCase==='selected'?'十五实体 · 三任务能力网':'共享决策能力 · 分叉汇合网';
 $('case-network-size').textContent=model.nodes.length+' 个能力节点 · '+model.edges.length+' 条依赖边';
 $('case-network-description').textContent=activeCase==='selected'?'三个任务各自形成一条能力链，当前方案没有跨任务共用能力节点。':'三个任务共用 C_shared 的同一项决策能力，形成三路汇入、三路分出的依赖结构。';
 diagramSignature=signature;
}
for(const name of ['selected','capabilities']){const id=params.get(name);if(/^[0-9a-f]{32}$/.test(id||''))jobs[name]=id;}
function ui(){try{return frame.contentWindow.EdgeAnalysisUI;}catch{return null;}}
function updateURL(){const query=new URLSearchParams();query.set('step',step);query.set('case',activeCase);for(const [key,id] of Object.entries(jobs))query.set(key,id);history.replaceState(null,'','?'+query);}
function resize(){if(frame.hidden)return;const doc=frame.contentDocument;if(doc)frame.style.height=Math.max(320,doc.body.scrollHeight+24)+'px';}
function setChapter(id){
 const entry=chapters.find(c=>c.id===id);if(!entry)return;step=id;lastSignature='';
 const index=chapters.indexOf(entry);$('chapter-number').textContent=String(index+1).padStart(2,'0')+' / '+(index<3?'核心分析':'补充分析');
 $('chapter-title').textContent=entry.title;$('chapter-tag').textContent=entry.tag;$('chapter-question').textContent=entry.question;$('interaction-hint').textContent=entry.hint;
 document.querySelectorAll('[data-step]').forEach(b=>{b.classList.toggle('active',b.dataset.step===id);if(b.dataset.step===id)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current');});
 $('previous').disabled=index===0;$('next').disabled=index===chapters.length-1;$('next').textContent=index<chapters.length-1?'下一节：'+chapters[index+1].title+' →':'已到最后一节';$('page-count').textContent=String(index+1).padStart(2,'0')+' / 06';
 ui()?.presentationTab(id==='shared'?'nodes':id,id==='shared');updateURL();resize();
 if(id==='shared'&&activeCase!=='capabilities')changeCase('capabilities');
 tick();
}
async function changeCase(name){
 if(changing||ui()?.presentationState().busy)return;
 changing=true;caseReady=false;lastJob=ui()?.presentationState().current?.job_id;allowedJob=null;lastSignature='';activeCase=name;$('case').value=name;
 diagramSignature='';$('case-network').textContent='正在切换网络图…';
 frame.hidden=true;$('empty-result').hidden=false;$('live-conclusion').textContent='正在加载当前案例；结果将在运行完成后显示。';$('calculate').disabled=true;
 $('case-description').textContent=name==='selected'?'9个能力节点、6条边；三个独立任务，同条件下可能并列。':'7个能力节点、6条边；共享决策能力连接三个任务。';
 updateURL();
 if(jobs[name]){frame.src='/experiment-lab/edge-analysis?report=1&job='+jobs[name];return;}
 try{const ok=await ui()?.presentationLoad(name);if(!ok)throw Error('案例加载失败，请重试或刷新页面。');caseReady=true;}
 catch(e){$('run-status').textContent=e.message;$('run-status').className='run-status error';}
 finally{changing=false;}
}
function summary(state){
 const model=state.current.models[0],label=id=>ui().presentationLabel(id);
 if(step==='audit'){const v=state.current.verification;return '独立核验'+(v.status==='passed'?'通过':'未通过')+'；边/路径重算 '+v.scalar_state_checks+' 个状态，最大误差 '+v.max_scalar_error.toExponential(2)+'。完整配置与报告见下方。';}
 if(step==='structure')return model.nodes.length+' 个能力节点、'+model.edges.length+' 条有向无权边；按所选结构指标与FDNA排名分别比较。';
 if(step==='paths')return '当前已枚举 '+model.paths.length+' 条路径（含不同长度）；按相同边数比较，联合损失由完整网络重算，不能直接相加。';
 if(step==='edges'){const doc=frame.contentDocument,f=Number(doc.getElementById('view-fraction').value),covered=doc.getElementById('covered-only').checked;
   const rows=(covered?model.covered_rankings:model.rankings).filter(r=>r.fraction===f),r=rows[0];if(!r)return '当前范围没有可比较排名。';
   return '供给保留 '+f*100+'%：'+rows.filter(x=>x.rank===r.rank).length+' 条边并列首位；'+label(r.feeder)+' → '+label(r.receiver)+'，平均损失 '+Number(covered?r.covered_mean_loss:r.mean_loss).toFixed(6)+'。';}
 const doc=frame.contentDocument,f=Number(doc.getElementById('node-fraction').value),population=doc.getElementById('node-population').value;
 const rows=(model.nodes_analysis?.[population]||[]).filter(r=>r.fraction===f),r=rows[0];if(!r)return '当前范围没有可比较排名。';
 if(step==='shared')return '共享节点仅有一个能力SE，三个任务共同引用；当前输出保留 '+f*100+'%。可在下方选择共享决策能力查看各下游损失，不表示整个成员失效。';
 return '节点输出保留 '+f*100+'%：'+rows.filter(x=>x.rank===r.rank).length+' 个能力并列首位；'+label(r.id)+'，平均整体损失 '+r.mean_loss.toFixed(6)+'。末端目标也参与直接退化排名。';
}
function tick(){
 const api=ui();if(!api)return;const state=api.presentationState();
 if(changing&&state.error){changing=false;caseReady=false;delete jobs[activeCase];updateURL();}
 if(changing&&state.ready&&!state.busy&&state.current?.job_id===jobs[activeCase]){changing=false;caseReady=true;allowedJob=state.current.job_id;}
 $('calculate').disabled=changing||!caseReady||state.busy||!state.ready;$('case').disabled=changing||state.busy;
 document.querySelectorAll('[data-step="shared"]').forEach(b=>b.disabled=state.busy||changing);
 $('calculate').textContent=changing?'正在加载案例…':state.busy?'正在分析与核验…':state.current?.job_id===allowedJob?'重新运行当前案例':'运行当前案例分析';
 if(!changing){$('run-status').textContent=state.status;$('run-status').className='run-status'+(state.error?' error':'');}
 const fresh=caseReady&&state.current&&!state.dirty&&!state.busy&&state.current.job_id!==lastJob;
 if(fresh){allowedJob=state.current.job_id;if(jobs[activeCase]!==allowedJob){jobs[activeCase]=allowedJob;updateURL();}}
 const usable=caseReady&&!changing&&!state.busy&&!state.dirty&&allowedJob===state.current?.job_id;
 drawOverview(api,state,usable);
 frame.hidden=!usable;$('empty-result').hidden=!!usable;
 if(usable){const signature=[allowedJob,step,frame.contentDocument.getElementById('node-fraction').value,frame.contentDocument.getElementById('node-population').value,frame.contentDocument.getElementById('view-fraction').value,frame.contentDocument.getElementById('covered-only').checked].join('|');
   if(signature!==lastSignature){api.presentationTab(step==='shared'?'nodes':step,step==='shared');$('live-conclusion').textContent=summary(state);lastSignature=signature;}
   resize();
 }else if(state.busy)$('live-conclusion').textContent='正在计算当前案例并进行独立核验，完成后显示结果。';
}
document.querySelectorAll('[data-step]').forEach(b=>b.onclick=()=>setChapter(b.dataset.step));
$('previous').onclick=()=>setChapter(chapters[Math.max(0,chapters.findIndex(c=>c.id===step)-1)].id);
$('next').onclick=()=>setChapter(chapters[Math.min(chapters.length-1,chapters.findIndex(c=>c.id===step)+1)].id);
$('case').onchange=()=>{const name=$('case').value;if(step==='shared'&&name==='selected')setChapter('nodes');changeCase(name);};
$('calculate').onclick=()=>{allowedJob=null;lastSignature='';ui()?.presentationRun();};
frame.addEventListener('load',()=>{
 ui()?.presentationTab(step==='shared'?'nodes':step,step==='shared');
 frameObserver?.disconnect();frameResizeObserver?.disconnect();
 const body=frame.contentDocument?.body;if(!body)return;
 frameObserver=new MutationObserver(()=>requestAnimationFrame(resize));frameObserver.observe(body,{childList:true,subtree:true,attributes:true,characterData:true});
 frameResizeObserver=new ResizeObserver(()=>requestAnimationFrame(resize));frameResizeObserver.observe(body);
});
window.addEventListener('resize',resize);
if(params.get('case')==='capabilities')activeCase='capabilities';
if(params.get('step')==='shared')activeCase='capabilities';
$('case').value=activeCase;
if(jobs[activeCase]){changing=true;frame.src='/experiment-lab/edge-analysis?report=1&job='+jobs[activeCase];}
else if(activeCase==='capabilities')frame.src='/experiment-lab/edge-analysis?report=1&example=capabilities';
if(activeCase==='capabilities')$('case-description').textContent='7个能力节点、6条边；共享决策能力连接三个任务。';
setChapter(chapters.some(c=>c.id===params.get('step'))?params.get('step'):'nodes');
loadOverviewInputs();
timer=setInterval(tick,350);window.addEventListener('pagehide',()=>{clearInterval(timer);frameObserver?.disconnect();frameResizeObserver?.disconnect();});
})();
