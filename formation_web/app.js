'use strict';
const $=id=>document.getElementById(id);
const titles=['运行配置','任务链','联合网','单点分析','整体报告'];
const roles={insight:'侦察',coordination:'决策',manifestation:'执行'};
const env={normal:'正常环境',environment_hard:'严苛环境',environment_mild:'轻度环境'};
const modes={production_fast:'快速生产',production:'普通生产',development:'开发复核'};
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const num=v=>v==null?'—':Number(v).toFixed(3);
let runs=[],id='',data,task='',role='insight',group='normal',model='base',se=50;
let devices={},focusUid='',generation=0;
async function api(path,body){
 const res=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
 const val=await res.json();
 if(!res.ok)throw Error(val);
 return val;
}
const options=(arr,value,names={})=>arr.map(k=>`<option value="${esc(k)}" ${k===value?'selected':''}>${esc(names[k]||k)}</option>`).join('');
const table=(cols,rows)=>'<table><thead><tr>'+cols.map(v=>'<th>'+v+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table>';
const row=(cells,chosen=false)=>'<tr class="'+(chosen?'pick':'')+'">'+cells.map(x=>'<td>'+x+'</td>').join('')+'</tr>';
const btn=(key,v,label,active=false)=>`<button data-${key}="${esc(v)}" class="${active?'active':''}">${esc(label)}</button>`;
const label=t=>loadedNames[t]||t.replace(/^job-/,'');
const tasks=()=>Object.keys(data.chains).sort((a,b)=>a.localeCompare(b,'en',{numeric:true}));
function tab(){return Math.max(0,['setup','chain','network','point','report'].indexOf(location.hash.slice(1)))}
let inputs,choices=[],choicePage=0;
function showDetail(title,content){
 $('detailBody').innerHTML='<h2>'+esc(title)+'</h2>'+content;
 $('detail').showModal();
}
$('dismiss').onclick=()=>$('detail').close();
let chosenFile='',loadedNames={},swap=null,baseData;
function taskPicker(kind,selected,all=false){
 const list=all?['',...tasks()]:tasks();
 return '<label class="pickTask">任务<select id="'+kind+'">'+options(list,selected,{'':'全部任务',...Object.fromEntries(tasks().map(t=>[t,label(t)]))})+'</select></label>';
}
async function intake(file){
 const status=$('inputStatus');
 $('builtin').disabled=true;$('file').disabled=true;
 chosenFile='';inputs=null;$('inventory').innerHTML='';
 $('submit').disabled=true;
 status.textContent='正在解析案例并检查字段…';
 try{
  if(file&&file.size>4000000)throw Error('仅支持 4 MB 以内的 .xlsx 文件');
  const response=file?await fetch('/import',{method:'POST',body:file}):await fetch('/example',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  const result=await response.json();
  if(!response.ok)throw Error(result);
  inputs=result;
  chosenFile=result.token||'';
  status.textContent=(file?file.name:'内置案例')+' · '+result.targets.length+' 个任务 · '+(result.preview?'仅预览：现有联合计算规则限定原十五个任务和目标编号，不能按其他任务集提交。':result.units.length+' 台装备 · 已载入');
  renderInputs();
 }catch(err){status.textContent='导入未完成：'+err.message}
 finally{$('builtin').disabled=false;$('file').disabled=false;settings()}
}
$('file').onchange=async e=>{
 const file=e.target.files[0];
 if(file)await intake(file);
 e.target.value='';
};
$('builtin').onclick=()=>intake(null);
const phaseKeys=Object.keys(roles);
const ordered=c=>phaseKeys.map(k=>c.members.find(n=>n.role===k));
let blocked=new Map(),emergency=false,searchVersion=0;
function primaryUses(){
 const map=new Map();
 for(const t of tasks()){
  const c=baseData.chains[t];
  const add=(uid,desc,role)=>{
   if(!map.has(uid))map.set(uid,[]);
   map.get(uid).push({task:t,desc,role});
  };
  ordered(c).forEach((n,i)=>add(n.uid,roles[n.role],n.role));
  c.relays.forEach((via,i)=>via.forEach(uid=>add(uid,'中继 '+(i+1),'relay')));
 }
 return map;
}
let componentUid='',after=null,analysisSide='before',workLabel='',scenarioToken=0;

const partNames={...roles,relay:'中继模块'};
function partOptions(){
 const selected=componentUid;
 const items=[...new Set(primaryUses().get(selected)?.map(x=>x.role)||[])];
 const parts=['equipment',...items];
 return options(parts,parts[0],{equipment:'整机故障',...partNames});
}
function outageOptions(){
 const uses=primaryUses();
 const units=[...uses.keys()].sort((a,b)=>a.localeCompare(b,'en',{numeric:true}));
 if(!uses.has(componentUid))componentUid=units[0];
 return `<div class="row"><label>装备<select id="faultUnit">${options(units,componentUid)}</select></label>
 <label>受阻部位<select id="faultPart">${partOptions()}</select></label>
 ${btn('block','device','添加故障')}</div><div id="impactScope"></div>`;
}
function faultInfo(){
 if(!$('faultPart'))return;
 const kind=$('faultPart').value;
 const matches=primaryUses().get(componentUid).filter(x=>kind==='equipment'||x.role===kind);
 $('impactScope').textContent='影响 '+new Set(matches.map(x=>x.task)).size+' 条链：'+matches.map(x=>label(x.task)+' · '+x.desc).join('，');
}
function showSwitchResult(){
 if(!swap)return '';
 return '<div class="card"><h2>切换后的路径</h2>'+table(['任务','主备','侦察','中继','决策','中继','执行'],Object.entries(swap.changes).flatMap(([t])=>
 [baseData,solutionData].map((view,j)=>{
  const c=view.chains[t],[a,b,d]=ordered(c);
  return row([btn('chain',t,label(t)),j?'切换后':'故障前',a.uid,c.relays[0].join(' → ')||'直连',b.uid,c.relays[1].join(' → ')||'直连',d.uid],!!j);
 })))+'</div>';
}
let solutionData=null;
function sideControl(i){
 if(!swap)return '';
 const analytic=i>2;
 return `<section class="sideControl"><div class="row">
 <b>${analytic?'分析对象':'查看网络'}</b>
 ${btn('basis','before','故障前 · 主用',analysisSide==='before')}
 ${btn('basis','after','切换后 · 替换方案',analysisSide==='after')}
 ${btn('restore','yes','清空故障')}</div>
 <span>${Object.keys(swap.changes).map(t=>esc(label(t))).join('、')} 已更换链。${after?'情景模型已就绪，切换前后分别计算。':'切换后的单点与响应曲线需要重新生成样本并拟合。'}</span>
 ${workLabel?'<p role="status">'+esc(workLabel)+'</p>':''}</section>`;
}
function scenarioUrl(path){
 return '/'+path+'?id='+id+(analysisSide==='after'&&swap?'&variant='+swap.scenario:'');
}
function viewSide(side){
 analysisSide=side;
 data=side==='after'?(after||solutionData):baseData;
 generation++;focusUid='';focusTask='';interventionTarget='';
 devices={};
 for(const [t,c] of Object.entries(data.chains))for(const n of c.members)(devices[n.uid]??=[]).push(t);
 render();
}
async function rebuildCase(){
 const current=swap,requestId=++scenarioToken,run=id;
 const uri='/analysis?id='+run+'&variant='+current.scenario;
 try{
  workLabel='正在提交切换方案…';render();
  let state=await api(uri,{});
  while(requestId===scenarioToken&&current===swap&&run===id){
   if(state.state==='error')throw Error(state.step);
   if(state.state==='ready'){
    const result=await api('/data?id='+run+'&variant='+current.scenario);
    if(requestId!==scenarioToken||current!==swap||id!==run)return;
    after=result;workLabel='';
    if(analysisSide==='after')viewSide('after');else render();
    return;
   }
   workLabel=state.step;
   if($('caseStep'))$('caseStep').textContent=workLabel;
   await new Promise(resolve=>setTimeout(resolve,2000));
   if(requestId!==scenarioToken||current!==swap||run!==id)return;
   state=await api(uri);
  }
 }catch(err){
  if(requestId!==scenarioToken||current!==swap||run!==id)return;
  workLabel='';render();fail(err);
 }
}
function switchPanel(){
 const count=runs.find(r=>r.id===id).standby;
 const writes=[...blocked.entries()].map(([k,v])=>btn('unblock',k,v.text+'　✕',true)).join('');
 return `<section class="card"><h2>多处故障 · 联合切换</h2>
 ${count?`<p>沿用本轮配置：每个受阻阶段最多 ${count} 台静态备选，按候选链评分筛选。中继从已生成的路径中改选。</p>`:
 `<p>本轮仅主用，未配置静态备用。要临时改选，请勾选下方临时重选。</p><label><input id="emergency" type="checkbox" ${emergency?'checked':''}> 允许本次预演从现有候选链临时重选，不预留资源</label>`}
 ${outageOptions()}
 <h3>已选受阻对象 · ${blocked.size}</h3><div class="row">${writes||'尚未添加'}</div>
 <div class="row"><button data-search="yes" class="primary" ${!blocked.size||(!count&&!emergency)?'disabled':''}>检查联合替换</button>
 ${btn('restore','yes','清空并恢复主用')}</div>
 <small>所有受阻条件同时生效。检查时间冲突与共享容量，其他任务固定。已发布结果会保留。选择切换后的方案，可另行重算单点模型和报告。</small>
 <div id="standbys" role="status">${swap?swapSummary():''}</div></section>`;
}
function swapSummary(){
 return '<h3>通过联合容量核对 · '+Object.keys(swap.changes).length+' 条链已替换</h3>'+
 table(['任务','受影响位置','原主用','替换后'],Object.entries(swap.changes).flatMap(([t,c])=>{
  const base=baseData.chains[t],old=ordered(base).map(n=>n.uid);
  return [...old,...base.relays.map(v=>v.join(' → ')||'直连')].flatMap((v,i)=>{
   const next=i<3?c.members[i]:c.relays[i-3].join(' → ')||'直连';
   return v===next?[]:[row([btn('task',t,label(t)),i<3?roles[phaseKeys[i]]:'中继 '+(i-2),esc(v),esc(next)])];
  });
 }));
}
function updateFailure(key,on){
 if(on){
  const obj=JSON.parse(key);
  const text=obj.uid+' · '+(obj.type==='equipment'?'整机':partNames[obj.role]+'部件');
  blocked.set(key,{obj,text});
 }else blocked.delete(key);
 useStandby(null);
}
async function findReserve(){
 const token=++searchVersion;
 const status=$('standbys');
 const runId=id;
 const trigger=document.querySelector('[data-search]');if(trigger)trigger.disabled=true;
 status.textContent='正在按全部受阻条件检查联合方案…';
 try{
  const result=await api('/standby?id='+id,{failures:[...blocked.values()].map(x=>x.obj),emergency});
  if(token!==searchVersion||id!==runId)return;
  if(result.status==='feasible'){
   useStandby(result);$('replacementOutput')?.scrollIntoView({behavior:'smooth',block:'start'});return
  }
  const msg=result.status==='bounded'?'已达到检查预算，尚未确定是否可切换。':'在本次候选范围内没有同时满足约束的组合。';
  status.textContent=msg+' 保留原方案。'+Object.entries(result.counts).map(([t,v])=>label(t)+'：'+v+' 条').join('，');
 }catch(err){if(token===searchVersion)status.textContent=err.message}
 finally{if(trigger)trigger.disabled=false}
}
function useStandby(result){
 searchVersion++;
 scenarioToken++;workLabel='';after=null;interventionTarget='';analysisSide=result?'after':'before';
 data=structuredClone(baseData);swap=result;focusUid='';focusTask='';
 for(const [t,p] of Object.entries(result?.changes||{})){
  const c=data.chains[t];
  ordered(c).forEach((m,i)=>m.uid=p.members[i]);
  Object.assign(c,{schedule:p.schedule,relays:p.relays,score:p.score,metrics:p.metrics});
 }
 solutionData=result?data:null;
 Object.assign(filters.changed,{task:'',uid:''});
 viewSide(analysisSide);
}
function renderInputs(){
 if(inputs.preview){
  $('inventory').innerHTML='<div class="row"><label>导入任务<select id="previewTask">'+options(inputs.targets.map(t=>t.task),'',Object.fromEntries(inputs.targets.map(t=>[t.task,t.name])))+'</select></label></div><div id="previewInfo"></div>'+table(['任务编号','任务名称','目标编号','类别','起始秒','距离'],inputs.targets.map(t=>row([t.task,t.name,t.target,t.kind,t.start,t.distance].map(esc))));
  return;
 }
 const units=inputs.units,targets=inputs.targets;
 const eq=units.map((u,i)=>row([btn('unit',i,u.uid),u.available?'可用':'停用',u.capacity,u.cooldown,
 [...new Set(u.fields.map(a=>a[0]))].join('、'),u.metrics.length+' 组']));
 const goals=targets.map((t,i)=>row([btn('target',i,t.name),esc(t.target),esc(t.kind),t.start,esc(t.distance),t.contexts.length]));
 $('inventory').innerHTML='<p>这里展示导入的硬件字段和参数。运行装备推理后，在任务链查看实际选中的成员。 </p>'+
 '<div class="row">'+btn('sheet','equipment','装备属性 · '+units.length,true)+btn('sheet','targets','目标属性 · '+targets.length)+'</div>'+
 '<div class="scroll" id="equipment">'+table(['装备','状态','并发容量','冷却秒','部件','距离参数'],eq)+'</div>'+
 '<div class="scroll" id="targets" hidden>'+table(['任务','目标编号','目标类型','起始秒','模拟距离','条件记录'],goals)+'</div>';
}
function openInput(x){
 if(x.sheet){
  for(const key of ['equipment','targets'])$(key).hidden=key!==x.sheet;
  document.querySelectorAll('[data-sheet]').forEach(n=>n.classList.toggle('active',n.dataset.sheet===x.sheet));
 }
 if(x.unit!=null){
  const u=inputs.units[x.unit];
  showDetail(u.uid+' · 装备明细','<h3>输入活动参数</h3>'+(u.metrics.length?table(['活动代码','基础秒','精度','成本（元）','秒 / 距离','精度损失 / 距离','元 / 距离'],u.metrics.map(v=>row(v.map(esc)))):'未填写距离参数')+
  '<h3>物理属性</h3>'+table(['部件','属性原字段','输入值'],u.fields.map(f=>row(f.map(esc)))));
 }
 if(x.target!=null){
  const t=inputs.targets[x.target];
  showDetail(t.target+' · 装备条件','<p>目标类型 '+esc(t.kind)+'　起始 '+t.start+' 秒　模拟距离 '+esc(t.distance)+'</p>'+
  table(['装备','输入范围编码','距离','质量','最低质量','最长秒','能耗 kJ','来源关系','边界通过'],t.contexts.map(a=>row(a.map(v=>typeof v==='boolean'?(v?'是':'否'):typeof v==='number'?num(v):esc(v))))));
 }
}
async function loadChoices(el){
 if(!el.open||el.dataset.loaded)return;el.dataset.loaded='pending';
 const box=el.querySelector('div');
 box.textContent='正在读取该任务的候选链…';
 try{
 const result=await api('/choices?id='+id+'&task='+encodeURIComponent(task));
 if(!el.isConnected)return;
 choices=result;choicePage=0;el.dataset.loaded='1';drawChoices();
 }catch(e){delete el.dataset.loaded;box.textContent=e.message}
}
function drawChoices(){
 const start=choicePage*15;
 const topThree=choices.slice(0,3).map(([members,r,metrics,score])=>({members,relays:r,metrics,score}));
 $('choiceList').innerHTML='<h3>原候选池前三名</h3>'+table(['排名','装备顺序','两段中继','评分'],topThree.map((c,k)=>row([k+1,c.members.map(esc).join(' → '),c.relays.map(v=>esc(v||'直连')).join(' / '),Number(c.score).toFixed(6)])))+'<p>'+choices.length+' 条任务级备选链，按评分降序排列。联合选网还需满足其他任务的资源约束。</p>'+
 table(['序号','侦察 → 决策 → 执行','耗时（秒）','精度','成本（元）','评分'],choices.slice(start,start+15).map(([units,r,m,s],i)=>row([btn('candidate',i+start,'第 '+(start+i+1)+' 条'),units.map(esc).join(' → '),num(m.time),num(m.accuracy),num(m.cost),num(s)])))+
 '<div class="row">'+(start?btn('offset',choicePage-1,'上一页'):'')+(choices.length? (choicePage+1)+' / '+Math.ceil(choices.length/15):'')+(start+15<choices.length?btn('offset',choicePage+1,'下一页'):'')+'</div>';
}
function runName(r){
 const [,day,time]=r.id.split('-');
 return day.slice(0,4)+'年'+day.slice(4,6)+'月'+day.slice(6)+'日 '+time.match(/../g).join(':')+' · '+modes[r.mode]+' · '+r.workers+' 路';
}
function chain(){
 const c=data.chains[task],m=c.metrics;
 return '<div class="row">'+taskPicker('task',task)+'</div>'+
 '<div class="stats">'+[['总耗时（秒）',num(m.time)],['精度',(m.accuracy*100).toFixed(2)+'%'],['成本（元）',num(m.cost)],['综合评分',num(c.score)]].map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('')+'</div>'+
 '<div class="card"><h2>'+esc(label(task))+'　选中链</h2><div class="flow">'+Object.keys(roles).map((k,i)=>{
 const n=c.members.find(v=>v.role===k),s=c.schedule[i];
 return `<button data-device="${n.uid}">${roles[k]}<b>${n.uid}</b>${num(s.start_s)} – ${num(s.end_s)} 秒</button>`;
 }).join('<span>⟶</span>')+'</div><small>点击装备查看它在联合网中的位置</small></div>'+
 '<div class="card"><h2>通信路径</h2>'+table(['环节','中继装备','传输间隔（秒）'],c.relays.map((v,i)=>row([['侦察 → 决策','决策 → 执行'][i],esc(v.join(' → ')||'直连'),num(c.schedule[i+1].start_s-c.schedule[i].end_s)])))+'</div>'+
 (swap&&analysisSide==='after'&&swap.changes[task]?candidateDetails(task):'')+'<details class="card" ontoggle="loadChoices(this)"><summary>故障前 · 查看任务级候选前三名及全部备选</summary><div id="choiceList"></div></details>';
}
let focusTask='';
const filters={original:{uid:'',task:''},changed:{uid:'',task:''}};
function candidateDetails(t){
 const list=swap.ranked[t],shortage=swap.incomplete.includes(t);
 return '<details class="rankedOptions"><summary>'+esc(label(t))+' · 查看可切换候选链（'+list.length+' / 3）</summary>'+
 '<p>第 1 名已采用。固定其他链，逐条复核故障约束、时间与容量。不同任务的备用不可直接拼接。'+
 (shortage?'已到预算，仅列出已核对项。':list.length<3?'在本次候选范围内只有 '+list.length+' 条不同路径通过。':'')+'</p>'+
 table(['排名','侦察 → 决策 → 执行','两段中继','链评分','时间（秒）','精度','成本（元）'],list.map((c,i)=>row([
 i?'第 '+(i+1)+' 名':'第 1 名 · 采用',c.members.map(esc).join(' → '),
 c.relays.map(v=>esc(v.join(' → ')||'直连')).join(' / '),Number(c.score).toFixed(6),num(c.metrics.time),
 (c.metrics.accuracy*100).toFixed(2)+'%',num(c.metrics.cost)],i===0)))+'</details>';
}
function revisedChains(){
 return '<section class="card" id="revisedChains"><h2>切换后的任务链</h2><p>本轮候选范围内的最优联合方案 · 全网平均评分 '+Number(swap.mean_score).toFixed(6)+'。每条链默认只展示所采用的路径。</p>'+
 Object.entries(swap.changes).map(([t,c])=>{
 const [a,b,d]=c.members,[r1,r2]=c.relays;
 const prior=baseData.chains[t];
 const old=ordered(prior).map(n=>n.uid);
 const equip=(u,p)=>'<b class="'+(u===p?'':'changedUnit')+'">'+esc(u)+'</b>';
 const via=(via,index)=>'<small>'+equip(via.join(' → ')||'直连',prior.relays[index].join(' → ')||'直连')+'</small>';
 return '<article class="replacement"><div class="row">'+btn('chain',t,label(t))+'<b>评分 '+Number(c.score).toFixed(6)+'</b>　耗时 '+num(c.metrics.time)+' 秒　精度 '+(c.metrics.accuracy*100).toFixed(2)+'%　成本 '+num(c.metrics.cost)+' 元</div>'+
 '<div class="replacementLine">'+equip(a,old[0])+' → '+via(r1,0)+' → '+equip(b,old[1])+' → '+via(r2,1)+' → '+equip(d,old[2])+'</div><small>橙色标出更换的装备或中继</small>'+
 candidateDetails(t)+'</article>';
 }).join('')+'</section>';
}
function network(){
 const before=drawNetwork(baseData,'original');
 const replacement=swap?'<section id="replacementOutput">'+revisedChains()+'<h2>切换后的联合网</h2>'+drawNetwork(solutionData,'changed')+'</section>':'';
 return '<h2>原始联合网</h2>'+before+switchPanel()+replacement;
}
function drawNetwork(data,side){
 const uidMap={};
 for(const [t,c] of Object.entries(data.chains))for(const n of c.members)(uidMap[n.uid]??=[]).push(t);
 const devices=uidMap,graphName=side==='original'?'figureNet':'figureAlternate';
 const focusTask=filters[side].task,focusUid=filters[side].uid;

 const list=tasks(),colors=['#1362d1','#bc4c25','#7c46be','#087f96','#ba3d75','#856619','#3759ab','#a04b98','#456d88','#b44839','#6144a8','#277cb7','#a46529','#67548b','#0e459c'];
 const paths={},pos={},buckets=[[],[],[]];
 const related=focusUid?devices[focusUid]:focusTask?[focusTask]:list;
 for(const t of related){
  const c=data.chains[t];
  paths[t]=Object.keys(roles).map(k=>c.members.find(n=>n.role===k));
  paths[t].forEach((n,j)=>{
   if(!pos[n.uid]){pos[n.uid]={x:110+340*j,y:60+51*buckets[j].length};buckets[j].push(n.uid)}
  });
 }
 // Sort each layer around the mean rank of its neighbours to reduce crossings.
 const neighbours={};
 for(const line of Object.values(paths)){
  for(let i=0;i<2;i++){
   const a=line[i].uid,b=line[i+1].uid;
   (neighbours[a]??=[]).push(b);(neighbours[b]??=[]).push(a);
  }
 }
 // A unit may serve in two stages. Keep one box and keep both relay lanes clear.
 const stagesByUnit=new Map();
 for(const path of Object.values(paths))path.forEach((m,j)=>{
  if(!stagesByUnit.has(m.uid))stagesByUnit.set(m.uid,new Set());
  stagesByUnit.get(m.uid).add(j);
 });
 for(const [u,stages] of stagesByUnit){
  if(stages.size===1||stages.has(1)&&buckets[1].includes(u))continue;
  for(const layer of buckets){
   const ix=layer.indexOf(u);
   if(ix>=0)layer.splice(ix,1);
  }
  buckets[1].push(u);pos[u].x=450;
 }
 const height=94+Math.max(3,related.length,...buckets.map(a=>a.length))*60;
 const arrange=column=>column.forEach((uid,i)=>pos[uid].y=75+(i+.5)*(height-100)/column.length);
 buckets.forEach(arrange);
 for(let round=0;round<6;round++){
  for(const j of [0,2,1]){
   const mean=u=>neighbours[u].reduce((s,k)=>s+pos[k].y,0)/neighbours[u].length;
   buckets[j].sort((a,b)=>mean(a)-mean(b));arrange(buckets[j]);
  }
 }
 const captions=[];
 const tracks=related.map((t,slot)=>{
  const i=list.indexOf(t);
  const color=colors[i%colors.length],on=related.includes(t);
  return paths[t].slice(0,2).map((n,j)=>{
   const a=pos[n.uid],b=pos[paths[t][j+1].uid],x=280+340*j;
   const relay=data.chains[t].relays[j].join(' / ')||'直连';
   const cy=75+(slot+.5)*(height-100)/related.length;
   const outbound=Math.sign(x-a.x),inbound=Math.sign(b.x-x);
   const sx=a.x+53*outbound,tx=b.x-56*inbound;
   const path='M'+sx+' '+a.y+' C'+(sx+36*outbound)+' '+a.y+' '+(x-101*outbound)+' '+cy+' '+(x-80*outbound)+' '+cy+
     ' L'+(x+80*inbound)+' '+cy+' C'+(x+101*inbound)+' '+cy+' '+(tx-36*inbound)+' '+b.y+' '+tx+' '+b.y;
   if(on){
    const name=label(t),short=name.length>6?name.slice(0,5)+'…':name;
    captions.push(`<g data-route="${t}"><title>${esc(name)} · ${relay}</title><rect x="${x-80}" y="${cy-10}" width="160" height="20" rx="4" fill="white" stroke="${color}" stroke-opacity=".32"/><text x="${x}" y="${cy+4}" text-anchor="middle" style="fill:${color};font-size:11px;font-weight:600">${esc(short)} · ${relay.replaceAll('uid-','中继 ')}</text></g>`);
   }
   return `<g data-route="${t}" opacity="${on?1:.065}"><title>${esc(label(t))} · ${relay}</title>
   <path d="${path}" stroke="#fff" stroke-width="5" fill="none"/>
   <path d="${path}" stroke="${color}" stroke-width="${on&&related.length<list.length?3:1.75}" fill="none"/>
   <path d="M${b.x-63*inbound} ${b.y-4}l${10*inbound} 4 ${-10*inbound} 4Z" fill="${color}"/></g>`;
  }).join('');
 }).join('');
 const nodes=Object.entries(pos).map(([uid,{x,y}])=>{
 const active=devices[uid].some(t=>related.includes(t));
 return `<g data-device="${uid}" opacity="${active?1:.3}"><title>${devices[uid].map(t=>esc(label(t))).join(' / ')}</title><rect x="${x-52}" y="${y-17}" width="104" height="34" rx="8" fill="${uid===focusUid?'#10367d':devices[uid].length>1?'#2453a2':'#fff'}" stroke="#7fa2d9"/><text x="${x}" y="${y+5}" text-anchor="middle" style="fill:${devices[uid].length>1||uid===focusUid?'white':'#183767'};font-weight:600">${uid}</text></g>`;
 }).join('');
 return '<div class="graphWrap" data-side="'+side+'"><div class="row">'+taskPicker(side==='original'?'routeSelect':'afterRoute',focusTask,true)+btn('route','all','清除筛选')+'</div>'+
 '<div class="card"><h2>'+Object.keys(pos).length+' 台装备 · '+related.length+' 条选中链</h2>'+btn('export',graphName,'下载'+(side==='original'?'原始':'切换后')+'网 SVG')+'<p>点击设备查看经过该设备的链。深蓝为共享设备，同一台设备只画一次。箭头指向接收方，点线路或标签可单独查看任务。</p><svg id="'+graphName+'" xmlns="http://www.w3.org/2000/svg" style="width:100%;min-width:780px;font:13px Microsoft YaHei;fill:#1a365b;background:white" viewBox="0 0 900 '+height+'">'+Object.values(roles).map((v,i)=>`<text x="${110+340*i}" y="20" text-anchor="middle">${v}</text>`).join('')+[0,1,2].map(j=>'<rect x="'+(41+340*j)+'" y="31" width="138" height="'+(height-38)+'" fill="#f4f7fc" rx="12"/>').join('')+tracks+captions.join('')+nodes+'</svg></div>'+
 '<div class="card"><h2>线路明细</h2>'+table(['任务','侦察','中继','决策','中继','执行'],related.map(t=>{const [a,b,c]=paths[t],r=data.chains[t].relays;return row([btn('chain',t,label(t)),a.uid,r[0].join(' → ')||'直连',b.uid,r[1].join(' → ')||'直连',c.uid])}))+'</div></div>';
}
let interventionTarget='',pointScope='single',degreeMode='loss',loss=30;
function interventionList(){
 const chain=data.chains[task],members=ordered(chain);
 const list=members.map((n,i)=>({kind:'member',index:i,uid:n.uid,text:roles[n.role]+' · '+n.uid}));
 chain.relays.forEach((via,index)=>via.forEach(uid=>list.push({kind:'relay',uid,index,
   text:'中继 '+uid+' · '+roles[members[index].role]+' → '+roles[members[index+1].role]})));
 return list;
}
function interventionKey(v){return [v.kind,v.index,v.uid].join(':')}
function selectedTarget(){
 const all=interventionList();
 return all.find(o=>interventionKey(o)===interventionTarget)||all[0];
}
function point(){
 const all=interventionList(),item=selectedTarget();
 const relay=item.kind==='relay',percent=relay||degreeMode==='loss';
 const value=percent?loss:se,unit=percent?'%':'SE';
 const names=Object.fromEntries(all.map(a=>[interventionKey(a),a.text]));
 const connected=tasks().filter(t=>relay?data.chains[t].relays.some(path=>path.includes(item.uid)):data.chains[t].members.some(n=>n.uid===item.uid));
 return `<div class="card"><h2>选择干预对象</h2><div class="row">${taskPicker('task',task)}<label>模型<select id="model">${options(['base','free_delta'],model,{base:'基础模型',free_delta:'自由 δ 模型'})}</select></label>
 <label>环境<select id="group">${options(data.groups,group,env)}</select></label></div>
 <div class="row"><label>节点或中继<select id="impactTarget">${options(Object.keys(names),interventionKey(item),names)}</select></label>
 <label>作用范围<select id="pointScope">${options(['single','shared'],pointScope,{single:'仅本任务选中位置',shared:relay?'所有使用该中继的链路':'该装备承担的所有角色'})}</select></label></div>
 <p>本轮原方案中关联的任务：${connected.map(t=>esc(label(t))).join('、')}</p>
 <form id="query"><div class="row">${relay?'<b>传输损失</b>':'<select aria-label="干预方式" id="degreeMode">'+options(['loss','absolute'],degreeMode,{loss:'相对参考值下降 %',absolute:'直接指定节点 SE'})+'</select>'}
 <input type="range" id="slider" aria-label="干预程度" min="0" max="100" step=".1" value="${value}">
 <input aria-label="干预数值" type="number" min="0" max="100" required step="any" id="value" value="${value}">${unit}
 <button class="primary">计算影响</button></div></form>
 <small>${relay?'情景假设：接收端输入 = 发送端输出 × (1 − 损失比例)。同一中继在两段上使用时，选全网会在两段分别衰减。未对中继独立拟合。':'相对下降以每个节点自己的模型参考值为起点，直接指定时按输入值固定节点。'} 固定当前已发布网络，不触发替换。</small></div><div id="answer"></div>`;
}
async function calculatePoint(token){
 const target=selectedTarget();
 const absolute=target.kind==='member'&&degreeMode==='absolute';
 const amount=Number($('value').value);
 const rows=[];
 let supported=true;
 if(absolute){
  const jobs=[];
  for(const t of tasks())for(const m of data.chains[t].members){
   if(m.uid!==target.uid||pointScope==='single'&&(t!==task||phaseKeys[target.index]!==m.role))continue;
   jobs.push([t,m.role]);
  }
  if(new Set(jobs.map(([t])=>t)).size!==jobs.length)throw Error('同台装备承担多个角色时请选相对下降或单个成员');
  for(const [t,k] of jobs){
   const v=await api(scenarioUrl('point'),{task:t,role:k,model,group,se:amount,basis:'指定节点 SE'});
   if(token!==generation)return;
   supported&&=v.supported;
   rows.push({task:t,nodes:v.nodes,edges:[]});
  }
 }else{
  const response=await api(scenarioUrl('intervene'),{task,model,group,kind:target.kind,index:target.index,uid:target.uid,scope:pointScope,loss:amount});
  if(token!==generation)return;
  rows.push(...response.tasks);
  supported=rows.every(r=>r.supported);
 }
 $('answer').innerHTML='<div class="card"><h2>'+esc(target.text)+' · '+(absolute?'指定 SE '+amount:'损失 '+amount+'%')+' · '+rows.length+' 个任务</h2>'+
 table(['任务','角色','装备','无噪声模拟值','模型参考值','干预后','相对模型变化'],rows.flatMap(r=>r.nodes.map(n=>{
  const member=data.chains[r.task].members.find(u=>u.role===n.role);
  const via=r.edges.includes(phaseKeys.indexOf(n.role)-1);
  return row([esc(label(r.task)),roles[n.role]+(via?' · 中继接收端':''),member.uid,num(data.reference[member.id]),num(n.baseline),num(n.current),num(n.delta)],via||n.direct||n.isSource);
 })))+'<p>无噪声模拟值只用于对照。模型参考值由外生节点取 100 后计算。变化量按模型参考值计算。</p>'+
 (supported?'<small>输入在训练支持范围内。</small>':'<p class="warn">有输入超出训练范围，数值包含外推。</p>')+'</div>';
}
function pairedBars(rows){
 const values=rows.flatMap(r=>[r.R_to_A_supported_gain,r.D_to_A_supported_gain]).filter(Number.isFinite);
 const max=Math.max(1,...values);
 return '<figure class="rankBars"><figcaption>正常环境 · 自由 δ 模型　<span>● '+roles[phaseKeys[0]]+'</span>　<i>◆ '+roles[phaseKeys[1]]+'</i></figcaption>'+
 rows.map(r=>{
  const a=r.R_to_A_supported_gain,b=r.D_to_A_supported_gain;
  return '<div class="rankLine">'+btn('task',r.task_id,label(r.task_id))+
   '<div>'+[a,b].map((v,i)=>'<div class="bar"><b style="width:'+Math.min(100,100*Math.max(0,v||0)/max)+'%"></b></div>').join('')+'</div><span>'+num(a)+' / '+num(b)+'</span></div>';
 }).join('')+'</figure>';
}
function networkBrief(){
 if(!swap||!after)return '';
 const changes=Object.keys(swap.changes);
 return '<section class="card wide"><h2>两张网的差异</h2><small>按任务编号对齐，在正常环境下比较自由 δ 模型。两轮的训练支持区间可能不同。</small>'+
 table(['任务','故障前主用链','切换后装备','原决策增益','新决策增益','变化量'],changes.map(t=>{
  const [a,b]=[baseData,after].map(d=>d.results.find(x=>x.task_id===t)?.D_to_A_supported_gain);
  const path=d=>ordered(d.chains[t]).map(n=>n.uid).join(' → ');
  return row([esc(label(t)),path(baseData),path(after),num(a),num(b),num(a==null||b==null?null:b-a)]);
 }))+'</section>';
}
let centralView='equipment',centralMeasure='betweenness_normalized';
function nodeRankings(){
 if(!data.centrality)return '';
 const v=data.centrality[centralView],m=centralMeasure;
 const rank=m+'_rank',ties=m+'_ties';
 const full=v.rows.slice().sort((a,b)=>a[rank]-b[rank]||a.id.localeCompare(b.id,'en',{numeric:true}));
 const maximum=Math.max(...full.map(r=>r[m]));
 const title=centralView==='equipment'?'同一台装备合并为一个节点，沿实际通信路径纳入中继；同机传递和重复的同向连线不重复计数。':'逐任务保留角色产出，同一装备可有多个节点。中继只作为通信条件。';
 const findName=n=>n.tasks.map(t=>esc(label(t))).join('、');
 const top=full.filter(n=>n[rank]===1);
 const preview=top.length>4?'有 '+top.length+' 个节点并列第一，详见明细。':top.map(n=>esc(n.unit)+(centralView==='outputs'?'（'+findName(n)+' · '+n.roles.join('、')+'）':'')).join('、')+' 居首。';
 return `<section class="card wide nodeStudy"><h2>关键节点 · 结构中心性</h2>
 <div class="row"><label>网络<select id="centralView">${options(Object.keys(data.centrality),centralView,Object.fromEntries(Object.entries(data.centrality).map(([k,x])=>[k,x.title])))}</select></label>
 <label>排名依据<select id="centralMeasure">${options(Object.keys(v.metrics),m,v.metrics)}</select></label>
 <a href="${scenarioUrl('centrality')+'&view='+centralView}">下载本表全部指标 CSV</a></div>
 <p>${v.nodes} 个节点，${v.edges} 条有向边，${v.components} 个弱连通分量。${title}</p>
 <div class="chartRead"><figure class="rankBars"><figcaption>${v.metrics[m]} · 前 8 个节点（保留第 8 位并列）</figcaption>
 ${full.filter(n=>n[rank]<=8).map(n=>'<div class="rankLine"><small title="'+esc(n.label)+'">'+esc(centralView==='equipment'?n.unit:label(n.tasks[0])+' · '+n.roles[0])+'</small><div class="bar"><b style="width:'+(maximum?100*n[m]/maximum:0)+'%"></b></div><span>'+n[m].toFixed(6)+'</span></div>').join('')}</figure>
 <div class="finding"><h3>${v.metrics[m]}</h3><p>${maximum?preview+' 最高值为 '+maximum.toFixed(6)+'。':'全网该项为 0，无法据此区分。'}</p>
 <p>度看直接联系，介数看经过该点的最短路径，接近性区分上游与下游，并按可达比例修正。各项独立排名，不能直接推断失效损失。</p>
 <small>独立复算：${v.audit.status==='passed'?'通过':v.audit.status==='skipped'?'本轮跳过':'历史结果按拓扑补算，未另行复核'}</small></div></div>
 <details><summary>展开全部 ${v.nodes} 个节点 · 查看名次与并列</summary>${table(['名次','装备','关联任务','角色','入度','出度','度中心性','归一化介数','下游接近','上游接近','当前指标并列数'],
 full.map(n=>row([n[rank],esc(n.unit),findName(n),n.roles.join('、'),n.in_degree,n.out_degree,...['degree','betweenness_normalized','closeness_out','closeness_in'].map(k=>numFine(n[k])),n[ties]],n[rank]===1)))}</details></section>`;
}
const numFine=v=>v.toFixed(6);

function report(){
 const rows=[...data.results].sort((a,b)=>(b.D_to_A_supported_gain??-Infinity)-(a.D_to_A_supported_gain??-Infinity));
 const run=runs.find(r=>r.id===id),scenario=analysisSide==='after';
 const textBlock=([title,body])=>'<h3>'+esc(title)+'</h3><p>'+esc(body)+'</p>';
 const sections=data.analysis,offset=scenario?1:0;
 const links='<div class="row"><button class="primary" data-paper="html">下载图文版 HTML</button><a href="'+scenarioUrl('report')+'">下载正文 .md</a><a href="'+scenarioUrl('csv')+'">下载任务表 .csv</a></div>';
 return links+`<article class="paper" id="article"><section class="card wide intro">
 <small>${scenario?'切换后 · 故障情景重算':'故障前 · 原发布网络'}　/　${esc(runName(run))}</small>
 <h2>从侦察到执行：${rows.length} 个任务的响应</h2>${sections.slice(0,1+offset).map(textBlock).join('')}
 ${scenario?'<p>本轮故障：'+[...blocked.values()].map(v=>esc(v.text)).join('；')+'</p>':'<details><summary>报告保存位置</summary><code>'+esc(run.folder)+'</code></details>'}</section>
 ${networkBrief()}
 ${nodeRankings()}
 <section class="card reading">${sections.slice(1+offset,4+offset).map(textBlock).join('')}</section>
 <section class="card"><h2>任务增益对照</h2>${pairedBars(rows)}</section>
 <section class="card wide">${textBlock(sections.at(-2))}<div class="row">${taskPicker('task',task)}
 <label>拟合模型<select id="model">${options(['base','free_delta'],model,{base:'基础模型',free_delta:'自由 δ 模型'})}</select></label>
 <label>环境<select id="group">${options(data.groups,group,env)}</select></label></div>
 <div class="chartRead"><div id="plot"></div><div id="finding"></div></div></section>
 <section class="card wide"><h2>各任务的训练支持区间</h2><p>以下沿用正常环境和自由 δ 模型。支持区间越窄，能据此解读的干预幅度越有限。</p>
 ${table(['任务','侦察 → 执行','决策 → 执行','侦察支持区间','决策支持区间'],rows.map(v=>row([btn('task',v.task_id,label(v.task_id)),num(v.R_to_A_supported_gain),num(v.D_to_A_supported_gain),v.R_support?.join(' – ')||'—',v.D_support?.join(' – ')||'—'],v.task_id===task)))}</section>
 <section class="card wide caution">${textBlock(sections.at(-1))}</section></article>`;
}
function exportPaper(){
 if(!$('plot')?.querySelector('svg'))return notice('请等图表生成后再下载。');
 const copy=$('article').cloneNode(true);
 copy.querySelectorAll('.nodeStudy details').forEach(element=>element.open=true);
 copy.querySelectorAll('select').forEach(n=>n.replaceWith(n.selectedOptions[0]?.textContent||''));
 copy.querySelectorAll('button').forEach(b=>b.replaceWith(b.dataset.export?'':b.textContent));
 const doc='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>联合网情景报告</title><style>'+[...document.styleSheets[0].cssRules].map(v=>v.cssText).join('\\n')+'body{padding:4vw;max-width:1320px;margin:auto}section{overflow:visible}</style><body>'+copy.outerHTML+'</body></html>';
 const link=document.createElement('a');
 link.href=URL.createObjectURL(new Blob([doc],{type:'text/html;charset=utf-8'}));
 link.download=id+'-'+analysisSide+'-'+label(task)+'.html';link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),2000);
}

async function plot(token){
 const lines=await api(scenarioUrl('curves')+'&task='+encodeURIComponent(task)+'&model='+model+'&group='+group);
 if(token!==generation)return;
 const reference=analysisSide==='after'?'切换后':'故障前';
 const lossAt=l=>l.grid_y[100]-l.grid_y[60];
 const inRange=l=>l.inside?.[100]&&l.inside?.[60];
 $('finding').innerHTML='<small>'+reference+'方案 · '+esc(label(task))+'</small><h3>把输入从 100 调到 60，执行端变化多少？</h3>'+
 lines.map(l=>'<p>'+roles[l.source_role]+'：从 '+num(l.grid_y[100])+' 变为 '+num(l.grid_y[60])+'，'+(lossAt(l)>1e-8?'下降 '+num(lossAt(l)):lossAt(l)<-1e-8?'上升 '+num(-lossAt(l)):'基本不变')+' 点。'+(inRange(l)?'两个端点都在训练支持区间内。':'端点涉及外推，不用作排名。')+'</p>').join('')+
 '<small>图、文字使用上方同一任务、环境和模型。上方整体排名采用固定的正常环境自由 δ 模型。</small>';
 const ys=lines.flatMap(l=>l.grid_y);
 const min=Math.floor(Math.min(...ys,0)/25)*25,max=Math.ceil(Math.max(...ys,100)/25)*25;
 const x=v=>84+6.5*v,y=v=>318-260*(v-min)/(max-min);
 const svg=['<svg class="plot" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 395" style="background:white;font:14px Microsoft YaHei;fill:#294267">',
 '<text x="84" y="26" style="font-size:16px;font-weight:600">'+esc(label(task))+'　'+env[group]+'　'+(model==='base'?'基础模型':'自由 δ 模型')+'</text>'];
 for(let v=min;v<=max;v+=25){
  svg.push(`<path stroke="#dde4f0" stroke-dasharray="3 4" d="M84 ${y(v)}H734"/><text x="72" y="${y(v)+5}" text-anchor="end">${v}</text>`);
 }
 for(let i=0;i<=100;i+=10){
  svg.push(`<path d="M${x(i)} 318v6" stroke="#334b6c"/><text x="${x(i)}" y="344" text-anchor="middle">${i}</text>`);
 }
 svg.push('<path d="M84 58V318H734" stroke="#334b6c" fill="none"/><text transform="translate(23 188) rotate(-90)" text-anchor="middle">执行 SE</text><text x="408" y="377" text-anchor="middle">干预 SE</text>');
 for(const l of lines){
  const first=l.source_role==='insight',color=first?'#1457bd':'#be4f18',lx=first?500:624;
  const points=l.grid_y.map((v,i)=>x(i)+','+y(v)).join(' ');
  svg.push(`<g stroke="${color}" stroke-width="2.6" fill="none" stroke-dasharray="${first?'none':'8 5'}"><polyline points="${points}"/><path d="M${lx} 22h38"/></g><text x="${lx+45}" y="27">${roles[l.source_role]}</text>`);
  l.grid_y.forEach((v,i)=>{
   if(i%10!==(first?0:5))return;
   svg.push(`<g fill="white" stroke="${color}" stroke-width="2"><title>${roles[l.source_role]} SE ${i} → 执行 ${num(v)}</title>${first?`<circle cx="${x(i)}" cy="${y(v)}" r="4"/>`:`<rect x="${x(i)-4}" y="${y(v)-4}" width="8" height="8"/>`}</g>`);
  });
 }
 $('plot').innerHTML=svg.join('')+'</svg><small>含外推区间。圆点与方点交错标注，实线和虚线重合时表示两种干预得到相同响应。</small>'+btn('export','plot','下载曲线 SVG');
}
function render(){
 const i=tab(),token=++generation;
 if(i!==2)searchVersion++;
 document.querySelector('nav').innerHTML=titles.map((t,j)=>btn('tab',j,t,j===i)).join('');
 $('settings').hidden=i!==0;
 $('page').hidden=i===0;
 if(!i)return;
 if(!data){
  $('page').innerHTML='<h1>'+titles[i]+'</h1><div class="card"><h2>尚未选定网络</h2><p>从顶部选择一轮历史结果，或回到运行配置导入案例、计算新网络。</p>'+btn('tab',0,'返回运行配置')+'</div>';
  return;
 }
 
 const needsModel=swap&&analysisSide==='after'&&!after&&i>=3;
 const intro=(i===2?'':sideControl(i))+'<h1>'+titles[i]+'</h1>';
 if(needsModel){
  $('page').innerHTML=intro+'<section class="card"><h2>切换后的模型尚未生成</h2><p>基于当前通过容量审核的链和路径，重新生成样本、拟合两种模型，再计算所有环境曲线。计算期间可切回故障前结果。</p><p id="caseStep">'+esc(workLabel||'等待启动')+'</p>'+(workLabel?'':'<button class="primary" data-rebuild="yes">重算切换后模型与报告</button>')+'</section>';
  return;
 }
 $('page').innerHTML=intro+
 [chain,network,point,report][i-1]()+'<details><summary>'+data.warnings.length+' 条运行警告</summary>'+[...new Set(data.warnings)].map(w=>esc(w)+' × '+data.warnings.filter(a=>a===w).length).join('<br>')+'</details>';
 if(i===2)faultInfo();
 if(i===4)plot(token).catch(fail);
}
function fail(e){$('error').textContent=e.message}
async function load(idNext){
 const token=++generation;
 const result=await api('/data?id='+idNext);
 if(token!==generation)return;
 componentUid='';analysisSide='before';after=solutionData=null;workLabel='';scenarioToken++;blocked.clear();emergency=false;interventionTarget='';searchVersion++;data=result;baseData=structuredClone(result);swap=null;id=idNext;loadedNames=runs.find(r=>r.id===id).names||{};
 devices={};focusUid='';focusTask='';
 if(!data.chains[task])task=tasks()[0];
 

 $('scope').innerHTML='<div class="row">'+taskPicker('navigateTask',task)+btn('chain',task,'查看任务链')+'</div>';
 for(const [t,c] of Object.entries(data.chains))for(const n of c.members)(devices[n.uid]??=[]).push(t);
 if(!data.groups.includes(group))group=data.groups[0];
 $('error').textContent='';render();
}
let posting=false,defaultFolder='',jobList=[],noticeTimer;
function notice(msg){
 $('feedback').textContent=msg;
 $('approvalStatus').textContent=msg;
 clearTimeout(noticeTimer);
 noticeTimer=setTimeout(()=>{$('feedback').textContent='';$('approvalStatus').textContent=''},12000);
}
function stageName(key){
 if(!key)return '装备推理';
 if(key.startsWith('task/')){
  const [,name,kind]=key.split('/');
  return name+' · '+(kind==='native'?'任务构链':'评分');
 }
 return ({input_preflight:'运行检查',joint_network:'联合选网',source_package:'整理来源包',capability_facts:'能力事实',
 task_output_structure:'建立网络',se_generation:'生成模拟样本',fit_inputs:'准备拟合',fit_and_publish:'拟合模型',
 dependency_scan:'扫描依赖曲线',final_report:'生成报告'})[key]||key;
}
function running(job){return ['running','queued','cancelling'].includes(job.state)}
function drawJobs(){
 const active=jobList.filter(running);
 const latest=jobList.filter(j=>!running(j)).slice(-2).reverse();
 const show=[...active,...latest];
 $('jobs').innerHTML=show.map(j=>{
  const phase={queued:'等待启动',running:'运行中',cancelling:'正在停止',cancelled:'已取消',failed:'运行失败',complete:'已完成'}[j.state];
  const details=j.state==='running'?(j.current?'正在计算：'+stageName(j.current):j.published?'已完成：'+stageName(j.published):j.stage):j.state==='failed'?j.reason:j.state==='cancelled'?j.stage:'';
  const compact=modes[j.mode.replace('-','_')]+' · '+j.workers+' 路 · '+j.created.slice(11)+
      (j.state==='running'&&j.published_count?' · 已发布 '+j.published_count+' 个阶段':'');
  const action=['queued','running'].includes(j.state)?btn('cancel',j.id,j.state==='queued'?'取消排队':'取消运行'):
    j.state==='complete'&&runs.some(r=>r.id===j.run)?btn('view',j.run,'查看报告'):'';
  return '<article class="job '+j.state+'"><div><b>'+phase+'　'+esc(details||'')+'</b><small>'+esc(compact)+'　编号 '+j.id.slice(0,6)+'</small>'+
    '<div class="location">'+esc(j.path||j.directory)+'</div></div>'+action+'</article>';
 }).join('');
}
function newRequest(){
 const form=$('setup').elements;
 return {mode:form.mode.value,workers:Number(form.width.value),environment:[...form.level].map(v=>Number(v.value)),
  input:chosenFile,standby:Number(form.reserveCount.value),directory:$('destination').value.trim()||defaultFolder};
}
function identical(){
 if(!chosenFile)return false;
 const job=newRequest();
 return jobList.some(j=>running(j)&&j.source_hash===inputs?.fingerprint&&j.mode===job.mode&&j.workers===job.workers&&
  j.standby===job.standby&&j.environment.every((v,i)=>v===job.environment[i])&&j.directory.replaceAll('\\','/')===job.directory.replaceAll('\\','/'));
}
async function cancelJob(key){
 const job=jobList.find(v=>v.id===key);
 if(!job||!running(job))return;
 if(job.state==='running'&&!confirm('停止本次运行及它启动的计算进程？已写入的文件会保留。下次需要重新启动分析。'))return;
 try{
  const result=await api('/cancel',{id:key});
  notice(result.state==='cancelled'?'已取消排队。':'已请求停止，正在等待计算进程退出。');
  await refresh();
 }catch(err){fail(err)}
}
$('pickFolder').onclick=async()=>{
 $('pickFolder').disabled=true;
 try{
  const folder=await api('/choose',{});
  if(folder)$('destination').value=folder;
 }catch(err){fail(err)}
 finally{$('pickFolder').disabled=false;settings()}
};
$('defaultFolder').onclick=()=>{$('destination').value=defaultFolder;settings()};
$('destination').oninput=settings;
let refreshId=0;

async function refresh(){
 const serial=++refreshId;
 const state=await api('/history');
 if(serial!==refreshId)return;
 runs=state.runs;
 if(!defaultFolder){
  defaultFolder=state.directory;
  if(!$('destination').value)$('destination').value=defaultFolder;
 }
 jobList=state.jobs;
 drawJobs();settings();
 $('runs').innerHTML=options(['',...runs.map(r=>r.id)],id,{'':'请选择历史结果',...Object.fromEntries(runs.map(r=>[r.id,runName(r)]))});
 if(!id)$('scope').textContent='选择一轮已发布结果后可查看任务链。';
 
}
$('runs').onchange=e=>{
 const value=e.target.value;
 scenarioToken++;searchVersion++;id='';data=null;baseData=null;swap=null;blocked.clear();generation++;
 $('scope').textContent='';$('page').innerHTML='';
 if(value)load(value).catch(fail);else render();
};
window.onhashchange=render;
document.onclick=e=>{
 const x=e.target.closest('[data-tab],[data-task],[data-chain],[data-device],[data-route]')?.dataset;
 const a=e.target.closest('button')?.dataset;
 const side=e.target.closest('[data-side]')?.dataset.side;
 if(a){
  if(a.paper){exportPaper();return}
  if(a.cancel){cancelJob(a.cancel);return}
  if(a.view){$('runs').value=a.view;load(a.view).then(()=>location.hash='report').catch(fail);return}
  if(a.search)findReserve();
  if(a.block){
   const uid=$('faultUnit').value,role=$('faultPart').value;
   const fault=role==='equipment'?{type:'equipment',uid}:{type:'part',uid,role};
   if(role==='equipment'){
    for(const [k,v] of blocked)if(v.obj.uid===uid)blocked.delete(k);
   }else if([...blocked.values()].some(v=>v.obj.uid===uid&&v.obj.type==='equipment'))return notice('该设备已被标记为整机故障。');
   updateFailure(JSON.stringify(fault),true);return;
  }
  if(a.basis){viewSide(a.basis);return}
  if(a.rebuild){rebuildCase();return}
  if(a.unblock)updateFailure(a.unblock,false);
  if(a.restore){blocked.clear();emergency=false;useStandby(null)}
  if(a.export){
   const figure=$(a.export).querySelector('svg')||$(a.export);
   const link=document.createElement('a');
   link.href=URL.createObjectURL(new Blob([figure.outerHTML],{type:'image/svg+xml;charset=utf-8'}));
   link.download=a.export==='plot'?'响应曲线.svg':a.export==='figureNet'?'原始联合网.svg':'切换后联合网.svg';
   link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000);
  }
  openInput(a);
  if(a.offset!=null){choicePage=Number(a.offset);drawChoices()}
  if(a.candidate!=null){
   const [u,r,m,s]=choices[a.candidate];
   showDetail(label(task)+' · 备选链 '+(Number(a.candidate)+1),table(['环节','装备','后续中继'],u.map((v,j)=>row([Object.values(roles)[j],esc(v),esc(r[j]||'—')])))+'<p>时间 '+num(m.time)+' 秒　精度 '+num(m.accuracy)+'　成本 '+num(m.cost)+' 元　评分 '+num(s)+'</p>');
  }
 }
 if(!x)return;
 if(x.tab)location.hash=['setup','chain','network','point','report'][x.tab];
 if(x.task){task=x.task;if(tab()!==1)location.hash='chain';else render()}
 if(x.chain){
  task=x.chain;
  if(side&&swap)viewSide(side==='changed'?'after':'before');
  if(tab()===1)render();else location.hash='chain'
 }
 if(x.route){
  Object.assign(filters[side||'original'],{uid:'',task:x.route==='all'?'':x.route});render()
 }
 if(x.device){
  const group=side||(analysisSide==='after'?'changed':'original');
  Object.assign(filters[group],{task:'',uid:x.device});
  if(tab()===2)render();else location.hash='network'
 }
};
document.onchange=e=>{
 if(e.target.dataset.loss){updateFailure(e.target.dataset.loss,e.target.checked);return}
 const v=e.target.value;
 switch(e.target.id){
 case 'centralMeasure':centralMeasure=v;break;
 case 'centralView':centralView=v;break;
 case 'previewTask':{
  const target=inputs.targets.find(t=>t.task===v);
  $('previewInfo').textContent=target.name+' · '+target.target+' · 模拟距离 '+target.distance;
  return;
 }
 case 'navigateTask':task=v;location.hash='chain';return;
 case 'faultUnit':componentUid=v;$('faultPart').innerHTML=partOptions();faultInfo();return;
 case 'faultPart':faultInfo();return;
 case 'emergency':emergency=e.target.checked;useStandby(null);return;
 case 'impactTarget':interventionTarget=v;break;
 case 'degreeMode':degreeMode=v;break;
 case 'pointScope':pointScope=v;break;
 case 'routeSelect':Object.assign(filters.original,{task:v,uid:''});break;
 case 'afterRoute':Object.assign(filters.changed,{task:v,uid:''});break;
 case 'task':task=v;interventionTarget='';break;
 case 'group':group=v;break;
 case 'model':model=v;break;
 case 'role':role=v;break;
 case 'device':focusUid=v;break;
 default:return;
 }
 render();
};
document.oninput=e=>{
 if(['slider','value'].includes(e.target.id)){
  generation++;$('answer').textContent='';
  if(selectedTarget().kind==='relay'||degreeMode==='loss')loss=Number(e.target.value);else se=Number(e.target.value);$(e.target.id==='value'?'slider':'value').value=e.target.value;
 }
};
document.onsubmit=async e=>{
 e.preventDefault();
 if(e.target.id!=='query')return;
 const token=++generation;
 $('answer').textContent='正在载入模型并核对单点…';
 try{
 await calculatePoint(token);
 }catch(err){if(token===generation)$('answer').textContent=err.message}
};
$('launch').onclick=()=>location.hash='setup';
function settings(){
 const form=$('setup').elements,pointOnly=form.scope.value==='point';
 for(const input of document.querySelectorAll('[name=level],[name=mode],[name=width]'))input.disabled=pointOnly;
 $('reserve').disabled=pointOnly;
 $('storage').disabled=pointOnly;
 const dupe=!pointOnly&&identical();
 $('submit').disabled=posting||(!pointOnly&&!chosenFile)||dupe;
 if(!pointOnly&&!chosenFile&&!posting)$('approvalStatus').textContent='先在任务输入中导入 Excel 或选择内置案例，即可启动。';
 else if($('approvalStatus').textContent.startsWith('先在任务输入'))$('approvalStatus').textContent='';
 $('submit').textContent=posting?'正在提交…':pointOnly?'进入单点分析':dupe?'相同任务已提交':'启动分析';
 $('note').textContent=pointOnly?'使用上方选中的已发布结果，无需重新构链。':form.mode.value==='production-fast'?'首次验收后直接使用已选链和资源容量，省去重复检查。所有曲线点照常生成，跳过每条曲线的 3 次抽查。':'重新核对任务链和资源容量，并对每条曲线抽查 3 个点。';
}
$('setup').onchange=settings;
$('close').onclick=()=>{$('setup').reset();settings()};
$('setup').onsubmit=async e=>{
 e.preventDefault();
 const form=e.target.elements;
 if(form.scope.value==='point'){if(!data)return fail(Error('请在上方选择历史结果'));location.hash='point';return}
 if(posting||identical())return notice('相同任务已在运行或等待中。');
 if(!chosenFile)return fail(Error('请先导入 Excel 或选择内置案例'));
 const values=[...form.level].map(n=>Number(n.value));
 if(!(values[0]<values[1]&&values[1]<values[2]))return fail(Error('请按正常、轻度、严苛的顺序递增填写环境强度'));
 posting=true;settings();notice('已收到点击，正在提交…');
 try{
  const result=await api('/run',newRequest());
  $('error').textContent='';
  notice((result.duplicate?'相同设置已提交，沿用现有任务':'已提交分析')+' · '+result.id.slice(0,6));
  await refresh();
  $('jobs').scrollIntoView({behavior:'smooth',block:'center'});
 }catch(err){fail(err);notice('提交状态请以上方进度为准：'+err.message)}
 finally{posting=false;settings()}
};

settings();
render();refresh().catch(fail);setInterval(()=>refresh().catch(fail),2500);
