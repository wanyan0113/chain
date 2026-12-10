(function(){
'use strict';
const $=id=>document.getElementById(id),frame=$('analysis');
const chapters=[
 {id:'nodes',title:'关键节点识别',tag:'路线贡献 / 移除验证 / 功能影响',question:'哪些能力支撑任务路线，移除后能否保持可达，退化又会影响哪些目标？',hint:'先用原十五案例说明指标，再切换共享决策案例查看跨任务支撑；路线贡献和功能损失分别解释。'},
 {id:'edges',title:'瓶颈边识别',tag:'路线贡献 / 最小割集 / 退化响应',question:'结合路线贡献、单边和双边割集验证结构薄弱处，再看FDNA供给退化损失及限制分支。',hint:'结构移除与供给质量降低是不同实验；比较同一预算的边集合。'},
 {id:'paths',title:'脆弱路径分析',tag:'完整路线 / 概率边界 / 传播证据',question:'先看完整源到目标路线及明确概率条件下的可用性，再检查局部传播与联合受损响应。',hint:'没有关系概率时只报告确定性路线；不将FDNA参数当成功率，不将联合损失当路径独有贡献。'},
 {id:'structure',title:'结构指标与功能对照',tag:'结构排名 / 累计移除 / 参数对照',question:'不同排名关注什么，按相同数量移除节点后，结构可达损失如何变化？',hint:'先看结构排名与累计移除，再用差异化参数案例说明结构不变、功能响应改变；并列顺序不用于证明方法优劣。'},
 {id:'audit',title:'独立核验与结果导出',tag:'数值核验 / 可追溯报告',question:'用独立递推和距离算法检查结果，保留计算条件、响应记录及报告。',hint:'查看本次核验计数、误差与实际配置；可下载JSON和完整ZIP报告。'}
];
let step='nodes',activeCase='selected',changing=false,caseReady=true,lastJob=null,allowedJob=null,lastSignature='',timer,frameObserver,frameResizeObserver;
const jobs={};const params=new URLSearchParams(location.search);
let pendingSection=null;
function needsSharedUpgrade(state){return activeCase==='capabilities'&&!!state.current&&state.current.models[0].task_conditioning?.mode!=='independent_task_inputs';}
function sectionSwitchers(){
 const doc=frame.contentDocument;
 if(!doc?.createElement||!['edges','paths'].includes(step))return;
 const route=doc.getElementById(step==='edges'?'route-edges':'route-paths');
 if(!route)return;
 const heading=route.querySelector('h3');if(!heading)return;
 for(const [part,anchor] of [['structure',route.firstElementChild],['functional',heading]]){
  const id='case-switch-'+step+'-'+part;let box=doc.getElementById(id);
  if(!box){box=doc.createElement('div');box.id=id;box.className='inline-case-switch';anchor.before(box);}
  const signature=activeCase+'|'+part;if(box.dataset.signature===signature)continue;
  box.dataset.signature=signature;
  box.innerHTML='<strong>'+(part==='structure'?'结构路线 / 割集验证':'FDNA功能退化 / 传播响应')+'</strong><p>当前案例：'+caseTitle(activeCase)+'。'+(part==='functional'&&activeCase==='route_validation'?'本案例仅展示结构替代与可达性；功能退化表格和图片已隐藏，请切换原十五案例。':'冗余案例用于结构替代验证；FDNA演示使用原十五案例。')+'</p>';
  for(const name of part==='functional'?['selected']:['route_validation']){
   const button=doc.createElement('button');button.textContent=name==='selected'?'原十五 · 功能退化':'冗余网 · 结构验证';button.disabled=name===activeCase;
   button.onclick=async()=>{pendingSection={step,part};await changeCase(name);if(!jobs[name])$('calculate').scrollIntoView({block:'center'});};box.append(button);
  }
  if(part==='functional'&&activeCase==='selected'){
   const api=ui(),model=api?.presentationState().current?.models[0];
   if(model){
    const diagram=doc.createElement('div');diagram.className='functional-case-network';
    diagram.innerHTML='<h4>原十五案例 · 三条独立任务链</h4><div class="functional-network" aria-label="原十五案例三条任务链">'+api.network(model,model.weights)+'</div>';
    box.append(diagram);
   }
  }
 }
 if(pendingSection?.step===step){const target=doc.getElementById('case-switch-'+step+'-'+pendingSection.part);if(target){pendingSection=null;requestAnimationFrame(()=>window.scrollTo({top:window.scrollY+frame.getBoundingClientRect().top+target.getBoundingClientRect().top-24,behavior:'smooth'}));}}
}
function caseTitle(name){return {selected:'十五实体 · 三任务能力网',differentiated:'十五案例 · 差异化参数对照',capabilities:'共享决策能力 · 分叉汇合网',route_validation:'冗余路线 · 割集验证'}[name];}
function caseDescription(name){return name==='route_validation'?'纯拓扑冗余验证网，无任务绑定；显式模拟独立关系概率p＝0.8。不代表实际任务替代方案。':name==='differentiated'?'结构与原十五案例相同；仅 D132→A134 的 α 从0.6改为0.9。另两条链参数一致；模拟敏感性对照，并非实测差异。':name==='selected'?'9个能力节点、6条边；三条独立任务链，结构和参数对称。':'三条任务路线叠画：T1为O1→C_shared→F1，T2为O2→C_shared→F2，T3为O3→C_shared→F3。只共享能力与退化身份，输入按任务独立；不允许交叉拼接成九条任务路线。';}
function updateConditions(){const changed=activeCase==='differentiated',targets=activeCase==='route_validation'?'两个末端能力等权':'三个末端能力等权';$('case-conditions').textContent='有向无权结构图；'+(changed?'仅 D132→A134 的 α＝0.9，其余边 α＝0.6；':'各边 α＝0.6；')+'所有边 β＝80，根能力SE＝30 / 70，'+targets+'。效能损失为目标能力SE/100的加权下降量。';if(activeCase==='route_validation')$('case-conditions').textContent+=' 结构路线分析另登记独立关系概率p＝0.8；仅用于模拟验证。';$('parameter-control').hidden=!changed;$('selected-results').hidden=activeCase!=='selected';}
const overviewInputs={};let diagramSignature='';
async function loadOverviewInputs(){
 const names=['selected','differentiated','capabilities','route_validation'];
 const outcomes=await Promise.allSettled(names.map(async name=>{
  const response=await fetch('/experiment-lab/edge-analysis/examples/'+name);if(!response.ok)throw Error('网络图加载失败');
  const example=await response.json(),mapping=example.request.input.mapping;
  const edgeTasks=(mapping?.candidates||[]).filter(e=>e.exported).map(e=>({feeder:e.feeder,receiver:e.receiver,tasks:[...new Set((e.references||[]).map(r=>r.task))].sort()}));
  overviewInputs[name]={model:{...example.request.input.model,edge_tasks:edgeTasks},weights:example.request.config.targets};
 }));
 outcomes.forEach((outcome,i)=>{if(outcome.status==='rejected')overviewInputs[names[i]]={error:true};});
}
function drawOverview(api,state,usable){
 const input=overviewInputs[activeCase],model=usable?state.current.models[0]:input?.model;
 if(!model){if(input?.error)$('case-network').textContent='网络图暂时加载失败，请刷新页面重试。';return;}
 const signature=activeCase+'|'+(usable?state.current.job_id:'preview');if(signature===diagramSignature)return;
 $('case-network').innerHTML=api.network(model,usable?model.weights:input.weights);
 $('case-network-title').textContent=caseTitle(activeCase);
 $('case-network-size').textContent=model.nodes.length+' 个能力节点 · '+model.edges.length+' 条依赖边';
 $('case-network-description').textContent=caseDescription(activeCase)+(activeCase==='capabilities'?' 图中同色边属于同一任务，应沿同色边经过C，不换色切换任务。':'');
 diagramSignature=signature;
}
for(const name of ['selected','differentiated','capabilities','route_validation']){const id=params.get(name);if(/^[0-9a-f]{32}$/.test(id||''))jobs[name]=id;}
function ui(){try{return frame.contentWindow.EdgeAnalysisUI;}catch{return null;}}
function updateURL(){const query=new URLSearchParams();query.set('step',step);query.set('case',activeCase);for(const [key,id] of Object.entries(jobs))query.set(key,id);history.replaceState(null,'','?'+query);}
function resize(){if(frame.hidden)return;const doc=frame.contentDocument;if(doc)frame.style.height=Math.max(320,doc.body.scrollHeight+24)+'px';}
function setChapter(id){
 const entry=chapters.find(c=>c.id===id);if(!entry)return;step=id;lastSignature='';
 const index=chapters.indexOf(entry);$('chapter-number').textContent=String(index+1).padStart(2,'0')+' / '+(index<3?'核心分析':'补充分析');
 $('chapter-title').textContent=entry.title;$('chapter-tag').textContent=entry.tag;$('chapter-question').textContent=entry.question;$('interaction-hint').textContent=entry.hint;
 document.querySelectorAll('[data-step]').forEach(b=>{b.classList.toggle('active',b.dataset.step===id);if(b.dataset.step===id)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current');});
 $('previous').disabled=index===0;$('next').disabled=index===chapters.length-1;$('next').textContent=index<chapters.length-1?'下一节：'+chapters[index+1].title+' →':'已到最后一节';$('page-count').textContent=String(index+1).padStart(2,'0')+' / '+String(chapters.length).padStart(2,'0');
 ui()?.presentationTab(id);updateURL();resize();
 tick();
}
async function changeCase(name){
 if(changing||ui()?.presentationState().busy)return;
 changing=true;caseReady=false;lastJob=ui()?.presentationState().current?.job_id;allowedJob=null;lastSignature='';activeCase=name;$('case').value=name;
 diagramSignature='';$('case-network').textContent='正在切换网络图…';
 frame.hidden=true;$('empty-result').hidden=false;$('live-conclusion').textContent='正在加载当前案例；结果将在运行完成后显示。';$('calculate').disabled=true;
 $('case-description').textContent=caseDescription(name);
 updateURL();
 if(jobs[name]){frame.src='/experiment-lab/edge-analysis?report=1&job='+jobs[name];return;}
 try{const ok=await ui()?.presentationLoad(name);if(!ok)throw Error('案例加载失败，请重试或刷新页面。');caseReady=true;}
 catch(e){$('run-status').textContent=e.message;$('run-status').className='run-status error';}
 finally{changing=false;}
}
function summary(state){
 const model=state.current.models[0],label=id=>ui().presentationLabel(id);
 if(step==='nodes'&&model.route_criticality?.status==='complete'&&model.route_criticality.format_version==='capability-route-criticality-1.1'){const rows=model.route_criticality.node_rankings,first=rows[0];return (model.route_criticality.route_scope==='task_bound'?'任务绑定路线':'纯拓扑路线')+'贡献R：'+rows.filter(r=>r.rank===first.rank).length+' 个能力并列首位；'+label(first.id)+'，R='+first.score.toFixed(4)+'。移除可达损失与FDNA整体效能损失见下方，三类指标不混称。';}
 if(step==='audit'){const v=state.current.verification;return '独立核验'+(v.status==='passed'?'通过':'未通过')+'；边/路径重算 '+v.scalar_state_checks+' 个状态，最大误差 '+v.max_scalar_error.toExponential(2)+'。完整配置与报告见下方。';}
 if(step==='structure')return model.nodes.length+' 个能力节点、'+model.edges.length+' 条有向无权边；按所选结构指标与FDNA排名分别比较。';
 if(activeCase==='route_validation'&&['edges','paths'].includes(step))return '本案例仅展示结构路线、概率可达性与割集验证。FDNA退化结果已隐藏，请在中间入口切换原十五案例查看。';
 if(step==='paths'){const route=model.route_criticality;return (route?.status==='complete'?'当前有 '+route.routes.length+' 条完整源到目标路线；':'')+'FDNA另枚举 '+model.paths.length+' 条传播路径（含不同起点与长度）。路线可用性与联合受损损失分别解释。';}
 if(step==='edges'){const doc=frame.contentDocument,f=Number(doc.getElementById('view-fraction').value),covered=doc.getElementById('covered-only').checked;
   const rows=(covered?model.covered_rankings:model.rankings).filter(r=>r.fraction===f),r=rows[0];if(!r)return '当前范围没有可比较排名。';
   return '供给保留 '+f*100+'%：'+rows.filter(x=>x.rank===r.rank).length+' 条边并列首位；'+label(r.feeder)+' → '+label(r.receiver)+'，平均损失 '+Number(covered?r.covered_mean_loss:r.mean_loss).toFixed(6)+'。';}
 const doc=frame.contentDocument,f=Number(doc.getElementById('node-fraction').value),population=doc.getElementById('node-population').value;
 const rows=(model.nodes_analysis?.[population]||[]).filter(r=>r.fraction===f),r=rows[0];if(!r)return '当前范围没有可比较排名。';
 return '节点输出保留 '+f*100+'%：'+rows.filter(x=>x.rank===r.rank).length+' 个能力并列首位；'+label(r.id)+'，平均整体损失 '+r.mean_loss.toFixed(6)+'。末端目标也参与直接退化排名。';
}
function tick(){
 updateConditions();const api=ui();if(!api)return;const state=api.presentationState();
 if(changing&&state.error){changing=false;caseReady=false;delete jobs[activeCase];updateURL();}
 if(changing&&state.ready&&!state.busy&&state.current?.job_id===jobs[activeCase]){changing=false;caseReady=true;allowedJob=state.current.job_id;}
 $('calculate').disabled=changing||!caseReady||state.busy||!state.ready;$('case').disabled=changing||state.busy;
 $('calculate').textContent=changing?'正在加载案例…':state.busy?'正在分析与核验…':state.current?.job_id===allowedJob?'重新运行当前案例':'运行当前案例分析';
 if(!changing){$('run-status').textContent=state.status;$('run-status').className='run-status'+(state.error?' error':'');}
 const fresh=caseReady&&state.current&&!state.dirty&&!state.busy&&state.current.job_id!==lastJob;
 if(fresh){allowedJob=state.current.job_id;if(jobs[activeCase]!==allowedJob){jobs[activeCase]=allowedJob;updateURL();}}
 const usable=caseReady&&!changing&&!state.busy&&!state.dirty&&allowedJob===state.current?.job_id;
 const legacy=usable&&(state.current.models[0].route_criticality?.format_version!=='capability-route-criticality-1.1'||needsSharedUpgrade(state));
 drawOverview(api,state,usable&&!legacy);
 frame.hidden=!usable||legacy;$('empty-result').hidden=!!usable&&!legacy;
 if(legacy){$('calculate').textContent=needsSharedUpgrade(state)?'加载新版共享案例并运行':'重新运行以更新任务绑定';$('live-conclusion').textContent='该历史结果按旧路线或共享输入语义计算，已隐藏；请重新运行当前案例。';$('run-status').textContent=needsSharedUpgrade(state)?'旧输入缺少任务独立设置；点击按钮加载新版共享定义，保留分析参数后重新计算。':'历史结果需要更新：不能把纯拓扑交叉路径当作任务路线。';}
 if(usable&&!legacy){const signature=[allowedJob,step,frame.contentDocument.getElementById('node-fraction').value,frame.contentDocument.getElementById('node-population').value,frame.contentDocument.getElementById('view-fraction').value,frame.contentDocument.getElementById('covered-only').checked].join('|');
   if(signature!==lastSignature){api.presentationTab(step);$('live-conclusion').textContent=summary(state);lastSignature=signature;}
   sectionSwitchers();resize();
 }else if(state.busy)$('live-conclusion').textContent='正在计算当前案例并进行独立核验，完成后显示结果。';
}
document.querySelectorAll('[data-step]').forEach(b=>b.onclick=()=>setChapter(b.dataset.step));
$('previous').onclick=()=>setChapter(chapters[Math.max(0,chapters.findIndex(c=>c.id===step)-1)].id);
$('next').onclick=()=>setChapter(chapters[Math.min(chapters.length-1,chapters.findIndex(c=>c.id===step)+1)].id);
$('case').onchange=()=>changeCase($('case').value);
$('calculate').onclick=async()=>{
 const api=ui();if(!api)return;
 const state=api.presentationState();if(changing||state.busy)return;
 allowedJob=null;lastSignature='';
 if(needsSharedUpgrade(state)){
  changing=true;caseReady=false;lastJob=state.current.job_id;delete jobs[activeCase];updateURL();
  frame.hidden=true;$('empty-result').hidden=false;
  try{const ok=await api.presentationUpgradeShared();if(!ok)throw Error('共享案例更新未完成，请查看运行状态后重试。');}
  catch(e){$('run-status').textContent=e.message;$('run-status').className='run-status error';}
  finally{changing=false;caseReady=true;}
 }else await api.presentationRun();
};
frame.addEventListener('load',()=>{
 ui()?.presentationTab(step);
 frameObserver?.disconnect();frameResizeObserver?.disconnect();
 const body=frame.contentDocument?.body;if(!body)return;
 frameObserver=new MutationObserver(()=>requestAnimationFrame(resize));frameObserver.observe(body,{childList:true,subtree:true,attributes:true,characterData:true});
 frameResizeObserver=new ResizeObserver(()=>requestAnimationFrame(resize));frameResizeObserver.observe(body);
});
window.addEventListener('resize',resize);
if(['differentiated','capabilities','route_validation'].includes(params.get('case')))activeCase=params.get('case');
if(params.get('step')==='shared')activeCase='capabilities';
$('case').value=activeCase;
if(jobs[activeCase]){changing=true;frame.src='/experiment-lab/edge-analysis?report=1&job='+jobs[activeCase];}
else if(activeCase!=='selected')frame.src='/experiment-lab/edge-analysis?report=1&example='+activeCase;
$('case-description').textContent=caseDescription(activeCase);
// Preserve old shared-case bookmarks without retaining a duplicate chapter.
setChapter(chapters.some(c=>c.id===params.get('step'))?params.get('step'):'nodes');
loadOverviewInputs();
timer=setInterval(tick,350);window.addEventListener('pagehide',()=>{clearInterval(timer);frameObserver?.disconnect();frameResizeObserver?.disconnect();});
})();
