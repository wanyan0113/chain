(function (root) {
'use strict';
const BASE='/experiment-lab/edge-analysis', $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=v=>typeof v==='number'&&Number.isFinite(v)?v.toFixed(6):'—';
const managed=new Set(['targets','weight_basis','retained_fractions','primary_fraction','baseline_policy','baseline_count','combination_budget','combination_fraction']);
let source=null, preview=null, current=null, modelIndex=0, busy=false, pendingImport=false, detailToken=0, activeEdges=[];
function status(message,kind=''){ $('status').textContent=message;$('status').className=kind; }
function table(headers,rows){return '<table><thead><tr>'+headers.map(v=>'<th scope="col">'+esc(v)+'</th>').join('')+'</tr></thead><tbody>'+(Array.isArray(rows)?rows.join(''):rows)+'</tbody></table>';}
function cells(values){return values.map(v=>'<td>'+esc(v)+'</td>').join('');}
function methodName(v){return ({static_loss:'固定单边损失排序',adaptive_greedy:'逐步重算贪心',betweenness:'边介数排序',target_reach:'目标可达数排序'})[v]||v.replace('random_','随机对照 ');}
function dataName(v){return v==='simulated'?'合成数据':v==='observed'?'声明为观测数据':'来源未注明';}
async function api(url,payload){
  const response=await fetch(url,payload===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const value=await response.json();if(!response.ok)throw Error(value.error||value.message||'请求失败');return value;
}
function setBusy(value){busy=value;document.querySelectorAll('aside input,aside select,aside textarea,aside button').forEach(e=>e.disabled=value);$('run').disabled=value||!source||pendingImport||preview?.fdna_ready===false;$('structure-run').disabled=value||!source||pendingImport;weightEnabling();}
function weightEnabling(){document.querySelectorAll('.target-row').forEach(row=>{row.querySelector('input[type=number]').disabled=busy||!row.querySelector('input[type=checkbox]').checked;});}
function dirty(){if(current)$('dirty').hidden=false;}
function fractions(){
  const parts=$('fractions').value.split(',').map(s=>s.trim());
  if(parts.some(s=>s===''))throw Error('保留比例请用英文逗号分隔，不能留空。');
  const values=parts.map(Number);
  if(!values.length||values.some(v=>!Number.isFinite(v)||v<0||v>1)||new Set(values).size!==values.length||!values.includes(1))throw Error('保留比例须在0到1之间、互不重复，并包含1。');
  return values;
}
function updateFractions(selected){
  try{const values=fractions(),old=selected??Number($('primary').value);$('primary').innerHTML=values.map(v=>'<option value="'+esc(v)+'">'+esc(v*100)+'% 输入保留</option>').join('');$('primary').value=String(values.includes(old)?old:values.at(-1));}catch(e){$('primary').innerHTML='';}
}
function fillForm(config){
  const nodes=preview.models[0].nodes;
  $('targets').innerHTML=nodes.map((n,i)=>'<div class="target-row" data-node="'+esc(n.id)+'"><label for="target-'+i+'"><input id="target-'+i+'" type="checkbox" '+(Object.hasOwn(config.targets||{},n.id)?'checked':'')+'> '+esc(n.label)+' <small>'+esc(n.label===n.id?'':n.id)+'</small></label><input type="number" min="0" step="any" aria-label="'+esc(n.id)+'的评价权重" value="'+esc(config.targets?.[n.id]??1)+'"></div>').join('');
  $('weight-basis').value=config.weight_basis||'';$('fractions').value=config.retained_fractions.join(', ');updateFractions(config.primary_fraction);
  $('baseline-policy').value=config.baseline_policy;$('baseline-count').value=config.baseline_count||2;$('baseline-count-label').hidden=config.baseline_policy!=='evenly_spaced_holdout';
  $('combo-budget').value=config.combination_budget;$('combo-fraction').value=config.combination_fraction;
  $('advanced').value=JSON.stringify(Object.fromEntries(Object.entries(config).filter(([k])=>!managed.has(k))),null,2);weightEnabling();
}
function buildConfig(){
  let other;try{other=JSON.parse($('advanced').value);}catch(e){throw Error('其他配置JSON格式错误：'+e.message);}
  if(!other||Array.isArray(other)||typeof other!=='object')throw Error('其他配置须为JSON对象。');
  if(Object.keys(other).some(k=>managed.has(k)))throw Error('目标、权重和受损档位请通过表单设置，不要在其他配置中重复填写。');
  const targets=Object.create(null);document.querySelectorAll('.target-row').forEach(row=>{if(row.querySelector('input[type=checkbox]').checked){const raw=row.querySelector('input[type=number]').value;if(raw.trim()==='')throw Error('评价权重不能为空。');targets[row.dataset.node]=Number(raw);}});
  if(!Object.keys(targets).length||Object.values(targets).some(w=>!Number.isFinite(w)||w<0)||!Object.values(targets).some(w=>w>0))throw Error('请选择评价目标，并填写至少一个正权重。');
  const requiredNumber=id=>{if($(id).value.trim()==='')throw Error('分析数值不能为空。');return Number($(id).value);};
  const config={...other,targets,weight_basis:$('weight-basis').value,retained_fractions:fractions(),primary_fraction:requiredNumber('primary'),baseline_policy:$('baseline-policy').value,combination_budget:requiredNumber('combo-budget'),combination_fraction:requiredNumber('combo-fraction')};
  if(config.baseline_policy==='evenly_spaced_holdout')config.baseline_count=requiredNumber('baseline-count');
  return config;
}
function network(model,weights={},selected=[],selectedNode=null){
  const nodes=model.nodes,edges=model.edges||[],depth=Object.fromEntries(nodes.map(n=>[n.id,0]));
  const contexts=model.route_criticality?.route_scope==='task_bound'?model.route_criticality.contexts:[];
  const boundEdges=model.edge_tasks||contexts.flatMap(c=>c.edges.map(([feeder,receiver])=>({feeder,receiver,tasks:[c.task]})));
  const tasks=[...new Set(boundEdges.flatMap(e=>e.tasks))].sort(),taskColors=['#527caa','#b17b42','#59896b','#896cac'];
  for(let pass=0;pass<nodes.length;pass++)for(const e of edges)depth[e.receiver]=Math.max(depth[e.receiver],depth[e.feeder]+1);
  const max=Math.max(0,...Object.values(depth)),layers=Array.from({length:max+1},()=>[]);for(const n of nodes)layers[depth[n.id]].push(n);
  // Keep independent task chains aligned instead of crossing merely by ID order.
  for(let i=1;i<layers.length;i++){
    const positions=new Map(layers.slice(0,i).flatMap(layer=>layer.map((n,j)=>[n.id,j/Math.max(1,layer.length-1)])));
    const center=n=>{const parents=edges.filter(e=>e.receiver===n.id).map(e=>positions.get(e.feeder)).filter(x=>x!==undefined);return parents.length?parents.reduce((a,b)=>a+b,0)/parents.length:1;};
    layers[i].sort((a,b)=>center(a)-center(b));
  }
  const height=Math.max(220,Math.max(...layers.map(a=>a.length))*95+60),width=Math.max(730,(max+1)*240),coords=Object.create(null);
  for(let i=0;i<layers.length;i++)for(let j=0;j<layers[i].length;j++)coords[layers[i][j].id]=[100+i*(width-200)/Math.max(1,max),40+(j+1)*(height-55)/(layers[i].length+1)];
  const edgeMarkup=edges.map(e=>{
    const [x,y]=coords[e.feeder],[xx,yy]=coords[e.receiver],gap=depth[e.receiver]-depth[e.feeder];
    const focus=selected.some(p=>p[0]===e.feeder&&p[1]===e.receiver),skip=gap>1&&Math.abs(y-yy)<20;
    const owners=[...new Set(boundEdges.filter(b=>b.feeder===e.feeder&&b.receiver===e.receiver).flatMap(b=>b.tasks))].sort();
    const taskIndex=owners.length===1?tasks.indexOf(owners[0]):-1;
    const stroke=focus?'#ac8450':taskIndex>=0?taskColors[taskIndex%taskColors.length]:'#b5c6ad';
    const bend=skip?Math.min(height*.35,40+gap*10):0;
    const curve='M '+(x+76)+' '+y+' C '+(x+115)+' '+(y-bend)+', '+(xx-115)+' '+(yy-bend)+', '+(xx-80)+' '+yy;
    return '<path data-skip="'+skip+'" data-task="'+esc(owners.join('、'))+'" d="'+curve+'" fill="none" stroke="'+stroke+'" stroke-width="'+(focus?3:owners.length?2.2:1.7)+'" marker-end="url(#'+(taskIndex>=0&&!focus?'ea-task-'+taskIndex%taskColors.length:'ea-arrow')+')"><title>'+esc((owners.length?owners.join('、')+' · ':'')+displayNode(e.feeder))+' &#8594; '+esc(displayNode(e.receiver))+'</title></path>';
  }).join('');
  const roleById=new Map((model.structure?.nodes||[]).map(n=>[n.id,n.mapping?.role]));
  const stages=layers.map((layer,i)=>{const roles=[...new Set(layer.map(n=>n.role||roleById.get(n.id)))];const label=roles.length===1?({insight:'侦察能力',coordination:'决策能力',manifestation:'打击能力'})[roles[0]]:null;const x=100+i*(width-200)/Math.max(1,max);return '<text x="'+x+'" y="23" text-anchor="middle" font-size="11" letter-spacing="1" fill="#859678">'+esc(label||'能力层 '+(i+1))+'</text>';}).join('');
  const taskMarkers=taskColors.map((color,i)=>'<marker id="ea-task-'+i+'" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="'+color+'"/></marker>').join('');
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+width+' '+height+'" role="img" aria-label="能力产品依赖DAG"><defs>'+taskMarkers+'<marker id="ea-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#66889c"/></marker></defs>'+stages+edgeMarkup+nodes.map(n=>{const [x,y]=coords[n.id],target=Object.hasOwn(weights,n.id),focus=n.id===selectedNode;return '<g data-selected-node="'+(focus?'true':'false')+'"><rect x="'+(x-76)+'" y="'+(y-30)+'" width="152" height="60" rx="10" fill="'+(focus?'#fff0cf':target?'#f3efe4':'#f1f6ed')+'" stroke="'+(focus?'#b37820':target?'#bca675':'#b6c9a9')+'"/><text x="'+x+'" y="'+(y-2)+'" text-anchor="middle" font-size="12" font-weight="600" fill="#31543e">'+esc(document.body.classList.contains('embedded-report')?friendlyLabel(n.label||n.id).split(' · ')[0]:(n.label.length>15?n.label.slice(0,14)+'…':n.label))+'</text><text x="'+x+'" y="'+(y+14)+'" text-anchor="middle" font-size="11" fill="#75876b">'+esc(document.body.classList.contains('embedded-report')?friendlyLabel(n.label||n.id).split(' · ').slice(1).join(' · '):(n.id.length>18?n.id.slice(0,15)+'…':n.id))+'</text><title>'+esc(n.id+' / '+n.label+(target?' · 评价权重 '+weights[n.id]:''))+'</title></g>';}).join('')+'</svg>';
}
function showSource(label){
  $('source-label').textContent=label+' · '+preview.models[0].nodes.length+'个能力节点';
  let identity=$('physical-preview');if(!identity){identity=document.createElement('details');identity.id='physical-preview';$('source-label').after(identity);}
  const model=preview.models[0];identity.hidden=!model.physical_identity;
  if(model.physical_identity)identity.innerHTML='<summary>运行前查看物理装备与能力展开</summary><pre>'+esc(JSON.stringify({登记:model.physical_identity.equipment,在网能力:Object.values(model.capability_instances).map(s=>({physical_id:s.physical_id,roles:s.source_aliases,capability:s.capability}))},null,2))+'</pre>';
  if(!current){const model=preview.models[0];$('network').innerHTML=network(model,preview.config.targets);$('binding').textContent='输入预览 · '+dataName(model.data_kind)+' · '+model.edges.length+'条依赖边；尚未运行分析。';}
}
async function loadExample(){
  if(busy)return;setBusy(true);
  try{const value=await api(BASE+'/examples/'+$('example').value);source=value.request;preview=value.preview;pendingImport=false;fillForm(preview.config);showSource('预设示例：'+$('example').selectedOptions[0].textContent);dirty();status('示例已加载。确认评价目标和参数后，点击运行分析。');}
  catch(e){status(e.message,'error');}finally{setBusy(false);}
}
async function readFile(id,required,raw=false){const file=$(id).files?.[0];if(!file){if(required)throw Error('请选择'+(id==='samples-file'?'SE样本':'输入')+'JSON文件。');return undefined;}if(file.size>8*1024*1024)throw Error('单个文件超过8MB，请精简输入或使用命令行。');try{const text=await file.text(),parsed=JSON.parse(text);return raw?text:parsed;}catch(e){throw Error(file.name+'：'+e.message);}}
async function importSource(){
  if(busy)return;setBusy(true);
  try{const kind=$('input-kind').value,request={mode:'edge_analysis',source_kind:kind},input=await readFile('input-file',true,kind==='fitted');
    if(kind!=='fitted')request.input=input;else{request.report=input;const samples=await readFile('samples-file',false,true);if(samples!==undefined)request.samples=samples;const mapping=await readFile('mapping-file',false,true);if(mapping!==undefined)request.mapping=mapping;}
    const config=await readFile('config-file',false);if(config!==undefined)request.config=config;
    const view=await api(BASE+'/api/preview',request);source=request;preview=view;pendingImport=false;fillForm(view.config);showSource('导入：'+$('input-file').files[0].name);dirty();status(view.fdna_ready===false?'导入成功。可独立运行无权结构分析；FDNA输入未就绪。'+(view.fdna_unavailable_reason||''):'导入成功。可先独立运行结构分析，或确认评价目标和条件后运行FDNA。');
  }catch(e){status(e.message,'error');}finally{setBusy(false);}
}
function currentModel(){return current?.models[modelIndex];}
function friendlyLabel(label){
  const names={AirObserve:'空中侦察',SurfaceObserve:'地表侦察',Dispatch:'决策调度',AirAct:'空中打击',SurfaceAct:'地表打击',AirInsightCapability:'空中侦察',RapidResponseCoordinationCapability:'快速响应决策',ShortRangeManifestationCapability:'近程打击'};
  return label.split(' · ').map(part=>names[part]||part).join(' · ');
}
function displayNode(id){
  if(!document.body.classList.contains('embedded-report'))return id;
  return friendlyLabel(currentModel()?.nodes.find(n=>n.id===id)?.label||id);
}
function chartUrl(kind){return BASE+'/jobs/'+current.job_id+'/charts/'+(modelIndex+1)+'/'+kind;}
function renderAudit(){
 let detail=$('audit-details');if(!detail){detail=document.createElement('div');detail.id='audit-details';$('audit').after(detail);}
 const v=current.verification,model=currentModel(),cfg=current.config;
 const sum=(items,key)=>(items||[]).reduce((total,item)=>total+(item[key]||0),0);
 const error=value=>typeof value==='number'?value.toExponential(3):'未提供';
 const maxError=items=>items?.length?Math.max(...items.map(a=>a.max_error||0)):undefined;
 const rows=[
  ['节点退化重算','另用标量递推计算节点干预后的状态和整体损失',sum(v.node_analysis,'states')+' 个状态 / '+sum(v.node_analysis,'values')+' 个节点值',error(maxError(v.node_analysis))],
  ['边与路径响应','独立重算供给受损、路径边集合及组合干预后的网络状态',v.scalar_state_checks+' 个状态 / '+v.scalar_value_checks+' 个节点值',error(v.max_scalar_error)],
  ['结构中心性','独立Floyd距离与最短路径计数，检查度、介数和接近中心性',sum(v.structure,'node_checks')+' 个节点 / '+sum(v.structure,'value_checks')+' 个指标值',error(maxError(v.structure))],
  ['局部传播敏感性','以有限差分核对局部导数；并列或分支切换处不强行给唯一导数',v.local_difference_checks+' 项通过；'+v.local_difference_skipped+' 项未作导数核验',error(v.max_difference_error)],
  ['路径传播关系','核对路径局部增益乘积，以及完整路径增益和与整网差分',v.path_product_checks+' 项乘积检查 / '+v.path_sum_difference_checks+' 项差分检查；'+v.path_sum_difference_skipped+' 项跳过',error(v.max_path_sum_error)],
  ['传播一致性','核对非下游不受影响、退化响应单调性和完整输入恢复',v.non_descendant_checks+' 项非下游 / '+v.monotonicity_checks+' 项单调性 / '+v.intact_checks+' 项恢复','按本次配置容差判断']
 ];
 detail.innerHTML='<div class="audit-banner"><span class="audit-check">✓</span><div><h3>本次计算独立核验'+(v.status==='passed'?'通过':'未通过')+'</h3><p>独立核验使用不同的计算实现检查输出是否一致；这证明实现与当前模型规则相符，不等同于实测数据验证或第三方认证。</p></div></div>'+
 '<h3>01 核验了什么</h3><div class="table-scroll">'+table(['检查项目','核验方法','本次检查量','最大误差 / 判定依据'],rows.map(r=>'<tr>'+r.map((s,i)=>'<td class="'+(i===1?'audit-method':'')+'">'+esc(s)+'</td>').join('')+'</tr>'))+'</div>'+
 '<h3>02 本次结果的计算条件</h3><div class="audit-facts">'+[
 ['当前网络',model.nodes.length+' 个能力节点 / '+model.edges.length+' 条依赖边'],
 ['结构口径','有向无权DAG，每边距离为1'],['评价目标',Object.keys(model.weights||{}).length+' 个目标能力；按登记权重归一化'],
 ['共同有效基准',model.common_baselines.length+' 个（边分析全部档位交集）'],['退化档位',cfg.retained_fractions.map(x=>x*100+'%').join(' / ')],['主要排名档位',cfg.primary_fraction*100+'% 保留'],
 ['数值容差',String(cfg.tolerance)],['数据性质',dataName(model.data_kind)]
 ].map(([a,b])=>'<div><span>'+esc(a)+'</span><b>'+esc(b)+'</b></div>').join('')+'</div>'+
 '<h3>03 可以导出哪些结果</h3><div class="table-scroll">'+table(['文件','内容','适合用途'],[
 ['完整 JSON','模型与来源、计算配置、逐场景响应、排名及排除记录','复跑、追溯与进一步处理'],
 ['完整报告 ZIP','JSON、CSV结果表、节点/边/路径图、结构对照及独立核验说明','汇报留档、结果检查和制表']
 ].map(r=>'<tr>'+cells(r)+'</tr>'))+'</div><p class="hint">下载入口在本节结果顶部。页面中文名称为展示用语；原始编号、能力URI和导出数据保留，以便追溯。</p>';
}
function render(){
  const model=currentModel();if(!model)return;activeEdges=[];detailToken++;
  document.body.classList.toggle('redundancy-structure-only',model.id==='route_validation');
  for(const tab of document.querySelectorAll('[data-tab]'))tab.disabled=current.mode==='capability_structure'&&tab.dataset.tab!=='structure';
  if(current.mode==='capability_structure'){renderStructureOnly();return;}
  $('network').innerHTML=network(model,model.weights);$('binding').textContent=model.nodes.length+'个能力节点 · '+model.edges.length+'条依赖边 · '+(model.mapping_status==='linked_declared_mapping'?'已关联成员与环节映射':'未关联成员来源');
  if(model.node_semantics==='scenario_member_capability')$('binding').textContent+=' · 成员＋能力共用节点';
  $('metrics').innerHTML=[['依赖边',model.edges.length],['共同有效基准',model.common_baselines.length],['已枚举路径',model.paths.length],['独立核验',current.verification.status==='passed'?'通过':'未通过']].map(([k,v])=>'<div class="metric"><b>'+esc(v)+'</b><span>'+esc(k)+'</span></div>').join('');
  $('validity').textContent='已登记基准 '+model.available_baselines+' 个；所有边及受损档位共同有效 '+model.common_baselines.length+' 个；训练覆盖内共同基准 '+model.covered_baselines.length+' 个。排名采用固定目标权重，缺失与越界记录不按零损失处理。';
  $('result-origin').textContent=current.origin+' · '+(current.status==='complete'?'已完成':'有模型不能排名');
  $('view-fraction').innerHTML=current.config.retained_fractions.map(v=>'<option value="'+esc(v)+'">'+esc(v*100)+'%</option>').join('');$('view-fraction').disabled=false;$('view-fraction').value=String(current.config.primary_fraction);
  $('covered-only').checked=false;$('exclusions').textContent=JSON.stringify({共同有效基准:model.common_baselines,覆盖内基准:model.covered_baselines,排除记录:model.exclusions},null,2);
  const budgets=[...new Set(model.paths.map(p=>p.budget))].sort((a,b)=>a-b);$('path-budget').innerHTML=budgets.map(b=>'<option value="'+b+'">'+b+'条边</option>').join('');$('path-budget').disabled=!budgets.length;if(budgets.length)$('path-budget').value=String(budgets.at(-1));
  $('path-note').textContent=model.path_search_complete?'':'路径搜索已触限，只展示已枚举范围，不能宣称全网最脆弱。';
  $('curve-note').textContent='实际累计预算 '+model.effective_budget+' 条边；排序选择基准 '+model.curve_selection_baselines.length+' 个，曲线共同基准 '+model.curve_baselines.length+' 个。自适应状态：'+({complete:'已完成',no_common_baselines:'无共同有效基准',blocked_candidate_outside_common_domain:'候选超出有效域，保留已完成前缀'})[model.adaptive_status]+'。';
  $('pair-table').classList.remove('empty');$('pair-table').innerHTML=model.pair_rankings.length?table(['排名','同时受损的两条边','平均损失','最差损失'],model.pair_rankings.slice(0,50).map(r=>'<tr>'+cells([r.rank,r.edges.map(([a,b])=>a+' → '+b).join(' / '),num(r.mean_loss),num(r.worst_loss)])+'</tr>')):'没有共同有效基准，不能生成双边组合排名。';
  $('ranking-chart').src=chartUrl('ranking');$('response-chart').src=chartUrl('response');$('curves-chart').src=chartUrl('curves');$('edge-charts').hidden=false;$('curves-chart').hidden=false;
  const audit=current.verification;$('audit').textContent='独立标量重算 '+audit.scalar_state_checks+' 个状态、'+audit.scalar_value_checks+' 个节点值；最大标量误差 '+audit.max_scalar_error.toExponential(3)+'。局部差分核验 '+audit.local_difference_checks+' 项，因并列或分支切换未作导数核验 '+audit.local_difference_skipped+' 项；完整路径增益和差分核验 '+audit.path_sum_difference_checks+' 项。';
  if(audit.node_analysis)$('audit').textContent+=' 节点干预独立重算 '+audit.node_analysis.reduce((n,a)=>n+a.states,0)+' 个状态、'+audit.node_analysis.reduce((n,a)=>n+a.values,0)+' 个节点值，最大误差 '+Math.max(...audit.node_analysis.map(a=>a.max_error)).toExponential(3)+'。';
  renderAudit();
  if(root.renderRouteCriticality){model._routeFraction=current.config.primary_fraction;root.renderRouteCriticality(root.EdgeAnalysisUI,model,current.verification,modelIndex);}
  const trace=document.createElement('details');trace.innerHTML='<summary>技术追溯信息（可选）</summary><pre>'+esc(JSON.stringify({result_job:current.job_id,source_sha256:current.source_sha256,model:model.id,scenario:model.scenario},null,2))+'</pre>';$('audit-details').append(trace);
  $('result-config').textContent=JSON.stringify(current.config,null,2);$('downloads').hidden=false;$('download-json').href=BASE+'/jobs/'+current.job_id+'/report.json';$('download-zip').href=BASE+'/jobs/'+current.job_id+'/bundle.zip';
  $('edge-detail').textContent='';$('path-detail').textContent='';renderEdges();renderPaths();renderNodes(true);renderStructure(true);
}
function snapshotChart(id, matches, description){
  const img=$(id);if(!img)return;
  img.hidden=!matches;
  if(img.parentElement?.id==='edge-charts'){const wrapper=document.createElement('div');img.before(wrapper);wrapper.append(img);}
  let note=$(id+'-scope');
  if(!note){note=document.createElement('p');note.id=id+'-scope';note.className='hint';img.insertAdjacentElement('beforebegin',note);}
  note.textContent=matches?description:'当前查看条件与导出静态图的设定不同，已隐藏该图；请以当前表格为准。'+description;
  note.hidden=!description;
}
function nodeSampleScope(data){
  const fields={rankings:'common_baselines',covered_rankings:'covered_baselines',node_edge_common_rankings:'node_edge_common_baselines'};
  return data[fields[$('node-population').value]]||[];
}
function liveEdgeCharts(model,fraction,covered,rows,field,baselines){
  const scope=covered?'训练覆盖内共同基准':'边共同有效基准';
  const svgText=(x,y,text,size=15,anchor='start')=>'<text x="'+x+'" y="'+y+'" font-size="'+size+'" text-anchor="'+anchor+'">'+esc(text)+'</text>';
  function publish(id,body,height){
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="'+height+'" viewBox="0 0 1000 '+height+'"><rect width="100%" height="100%" fill="white"/><g font-family="Microsoft YaHei, sans-serif" fill="#344f3b">'+body+'</g></svg>';
    $(id).src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);
    $(id).hidden=false;
    const scopeNote=$(id+'-scope');if(scopeNote)scopeNote.remove();
  }
  const ranked=rows.slice(0,20),maximum=Math.max(...ranked.map(r=>r[field]),0)*1.12||1;
  let bars=svgText(24,35,'依赖边 · 当前退化影响排名',23)+svgText(24,65,'供给保留 '+fraction*100+'% · '+scope+' '+baselines.length+' 个',14);
  ranked.forEach((r,i)=>{const y=105+i*46,w=r[field]/maximum*570;bars+=svgText(310,y+19,displayNode(r.feeder)+' → '+displayNode(r.receiver),14,'end')+'<rect x="325" y="'+y+'" width="'+w+'" height="27" fill="#456f58"/>'+svgText(335+w,y+20,Number(r[field]).toFixed(4),14);});
  if(!ranked.length)bars+=svgText(30,125,'当前范围没有共同有效基准，不能生成排名。');
  bars+=svgText(600,130+ranked.length*46,'平均加权效能损失（指标下降量）',15,'middle');
  publish('ranking-chart',bars,165+ranked.length*46);
  const all=covered?model.covered_rankings:model.rankings,groups=new Map();
  for(const r of all){const key=r.feeder+'|'+r.receiver;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
  const merged=new Map();
  for(const own of groups.values()){own.sort((a,b)=>a.fraction-b.fraction);const key=JSON.stringify(own.map(r=>[r.fraction,r[field]]));if(!merged.has(key))merged.set(key,{own,labels:[]});merged.get(key).labels.push(displayNode(own[0].feeder)+' → '+displayNode(own[0].receiver));}
  const ymax=Math.max(...all.map(r=>r[field]),0)*1.12||1,colors=['#456f58','#a48150','#628899','#969d73','#8c6c91','#b47661'];
  let lines=svgText(24,35,'供给保留比例与效能损失',23)+svgText(24,65,scope+' '+baselines.length+' 个 · 相同响应合并绘制',14);
  for(let k=0;k<=4;k++){const y=360-k*65;lines+='<path d="M90 '+y+' H940" stroke="#e0e6d9"/>'+svgText(78,y+5,(ymax*k/4).toFixed(3),13,'end');}
  for(const f of [0,.25,.5,.75,1])lines+=svgText(90+850*f,385,String(f),14,'middle');
  lines+=svgText(500,415,'供给保留比例',15,'middle')+svgText(24,90,'平均加权效能损失',14);
  let i=0;for(const {own,labels} of merged.values()){const color=colors[i%colors.length];lines+='<polyline fill="none" stroke="'+color+'" stroke-width="3" points="'+own.map(r=>(90+850*r.fraction)+','+(360-260*r[field]/ymax)).join(' ')+'"/>';for(const r of own)lines+='<circle cx="'+(90+850*r.fraction)+'" cy="'+(360-260*r[field]/ymax)+'" r="4" fill="'+color+'"/>';const y=450+i*30;lines+='<path d="M30 '+(y-5)+' h28" stroke="'+color+'" stroke-width="3"/>'+svgText(70,y,labels.join('；'),13);i++;}
  if(!all.length)lines+=svgText(150,180,'当前范围没有可用响应数据。');
  publish('response-chart',lines,475+i*30);
}
function renderEdges(){
  const model=currentModel();if(!model)return;detailToken++;$('edge-detail').textContent='';
  const fraction=Number($('view-fraction').value),covered=$('covered-only').checked,rows=(covered?model.covered_rankings:model.rankings).filter(r=>r.fraction===fraction),field=covered?'covered_mean_loss':'mean_loss';
  $('edge-table').classList.remove('empty');$('edge-table').innerHTML=rows.length?table(['并列名次','依赖边','平均损失','最差损失','限制状态'],rows.map(r=>{const f=covered?null:model.binding_frequencies.find(f=>f.feeder===r.feeder&&f.receiver===r.receiver&&f.fraction===fraction);return '<tr><td>'+esc(r.rank)+'</td><td><button class="row-button" data-edge="'+esc(r.id.split('@')[0])+'">'+esc(displayNode(r.feeder)+' → '+displayNode(r.receiver))+'</button></td>'+cells([num(r[field]),covered?'见完整报告':num(r.worst_loss),f?'COD '+num(f.cod_binding)+' / SOD联合 '+num(f.sod_joint):'—'])+'</tr>';}).join('')):(covered?'没有训练覆盖内共同基准，未生成该子集排名。':'没有共同有效基准，未生成正式排名。');
  const baselines=covered?model.covered_baselines:model.common_baselines;
  $('edge-table').insertAdjacentHTML('beforeend','<p class="hint">当前样本：'+esc(baselines.join('、')||'无')+'。'+(JSON.stringify([...model.common_baselines].sort())===JSON.stringify([...model.covered_baselines].sort())?'两种范围的样本相同，切换后数值不变。':'覆盖内范围可能减少样本或为空。')+'</p>');
  liveEdgeCharts(model,fraction,covered,rows,field,baselines);
}
async function selectEdge(id){
  const token=++detailToken,position=current.config.retained_fractions.indexOf(Number($('view-fraction').value));$('edge-detail').textContent='读取逐基准响应…';
  try{const value=await api(BASE+'/jobs/'+current.job_id+'/edge/'+modelIndex+'/'+id+'/'+position);if(token!==detailToken)return;
    activeEdges=[value.edge];$('network').innerHTML=network(currentModel(),currentModel().weights,activeEdges);
    const selectedSamples=new Set($('covered-only').checked?currentModel().covered_baselines:currentModel().common_baselines);
    value.responses=value.responses.filter(r=>selectedSamples.has(r.sample));
    const branches=new Map(value.branches.map(b=>[b.sample,b]));
    $('edge-detail').innerHTML='<h3>'+esc(value.edge.map(displayNode).join(' → '))+' · 输入保留 '+esc(value.fraction*100)+'%</h3>'+table(['基准','基准效能','受损后效能','损失','前后限制分支','状态'],value.responses.map(r=>{const b=branches.get(r.sample);return '<tr>'+cells([r.sample,num(r.J_base),num(r.J_after),num(r.loss),(b?.before.binding_candidates.join(' / ')||'—')+' → '+(b?.after.binding_candidates.join(' / ')||'—'),r.valid?(r.extrapolated?'有效 · 有外推':r.coverage_checked?'有效 · 已核验覆盖':'有效 · 覆盖未核验'):'缺失或越界，未纳入排名'])+'</tr>';}).join(''))+'<p class="hint">SOD是联合均值限制；COD可对应具体供给边。并列分支不强行指定唯一导数。完整约束余量和逐目标损失见报告下载。</p>';
  }catch(e){if(token===detailToken)$('edge-detail').textContent=e.message;}
}
function renderNodes(reset=false){
  const data=currentModel()?.nodes_analysis;if(!data||!data.rankings){$('node-table').textContent='此历史任务未包含节点分析，请重新运行。';return;}
  if(!$('intervention-level')){
    const label=document.createElement('label');label.innerHTML='干预对象 <select id="intervention-level"><option value="capability">单项能力</option><option value="equipment">物理装备（联合干预）</option></select>';
    $('panel-nodes').querySelector('.section-heading').append(label);
    $('intervention-level').onchange=()=>renderNodes();
    const detail=document.createElement('div');detail.id='equipment-view';$('node-table').before(detail);
  }
  const equipment=currentModel().equipment_analysis;
  $('intervention-level').options[1].disabled=!equipment;
  if(reset||!equipment)$('intervention-level').value='capability';
  const whole=$('intervention-level').value==='equipment';
  $('panel-nodes').querySelector('.section-heading h2').textContent=whole?'整装备联合干预排名':'整体关键节点排名';
  for(const id of ['node-table','node-detail','node-sample-summary','node-advanced','node-chart'])$(id).hidden=whole;
  $('equipment-view').hidden=!whole;
  if(whole){renderEquipment();return;}
  $('node-semantics-note').textContent=currentModel().node_semantics==='scenario_member_capability'?'逐个将能力状态SE降至完整基准值的指定比例，再重算依赖分支。共享能力节点只有一个SE，退化可影响所有使用它的任务；不表示该成员的其他能力或整个成员失效。':'逐个将节点输出降至完整基准输出的指定比例，暂停该节点入边递推，按同一组目标和权重重算整网损失。0表示输出为零，不代表物理成员失效；末端节点也参与排名。';
  if(currentModel().task_conditioning)$('node-semantics-note').textContent='各任务只使用本任务的输入和依赖边。共享能力受损时，将它在每个任务中的原输出分别乘保留比例并重算；共享节点SE只展示各任务状态的均值，不把该均值输入其他任务。任务明细给出真实分任务状态。';
  if(reset){$('node-fraction').innerHTML=current.config.retained_fractions.map(v=>'<option value="'+esc(v)+'">'+esc(v*100)+'%</option>').join('');$('node-chart').src=chartUrl('nodes');$('node-chart').hidden=false;$('node-fraction').disabled=false;$('node-fraction').value=String(current.config.primary_fraction);}
  detailToken++;$('node-detail').textContent='';
  if(reset)$('node-population').value='rankings';
  const samples=nodeSampleScope(data),same=[data.common_baselines,data.covered_baselines,data.node_edge_common_baselines].every(v=>JSON.stringify([...v].sort())===JSON.stringify([...data.common_baselines].sort()));
  const scopeNames={rankings:'节点共同有效基准',covered_rankings:'训练覆盖内共同基准',node_edge_common_rankings:'节点与边交集基准'};
  $('node-sample-summary').textContent='当前使用'+scopeNames[$('node-population').value]+'，共 '+samples.length+' 组：'+(samples.join('、')||'无')+'。平均损失为各组损失的均值，最差损失为其中最大值。点击能力节点查看逐基准状态变化；末端自身退化也计入整体损失。';
  $('node-validity').textContent='排名基准选择的是统计样本范围，不是更换算法或目标。节点共同有效 '+data.common_baselines.length+' 个；覆盖内 '+data.covered_baselines.length+' 个；与边分析交集 '+data.node_edge_common_baselines.length+' 个。当前样本：'+(samples.join('、')||'无')+'。'+(same?'三种范围包含相同样本，切换后排名和损失完全一致是正常结果。':'不同范围可能得到不同损失，也可能为空；样本不同不保证名次一定改变。');
  $('node-exclusions').textContent=JSON.stringify({common_baselines:data.common_baselines,covered_baselines:data.covered_baselines,node_edge_common_baselines:data.node_edge_common_baselines,exclusions:data.exclusions},null,2);
  const fraction=Number($('node-fraction').value),rows=(data[$('node-population').value]||[]).filter(r=>r.fraction===fraction);
  const ids=currentModel().nodes.map(n=>n.id).sort();
  $('node-table').innerHTML=rows.length?table(['并列名次','能力节点','平均整网损失','最差损失'],rows.map(r=>'<tr><td>'+esc(r.rank)+'</td><td><button class="row-button" data-node-index="'+ids.indexOf(r.id)+'">'+esc(document.body.classList.contains('embedded-report')?displayNode(r.id):(currentModel().nodes.find(n=>n.id===r.id)?.label||r.id)+' · '+r.id)+'</button></td>'+cells([num(r.mean_loss),num(r.worst_loss)])+'</tr>')):'该范围没有共同有效基准，不能排名。';
  snapshotChart('node-chart',fraction===current.config.primary_fraction&&$('node-population').value==='rankings','');
  if(root.renderRouteCriticality){const model=currentModel();model._routeFraction=fraction;model._routePopulation=$('node-population').value;root.renderRouteCriticality(root.EdgeAnalysisUI,model,current.verification,modelIndex);}
}
function renderEquipment(){
  const data=currentModel().equipment_analysis,fraction=Number($('node-fraction').value);
  const label=n=>friendlyLabel(currentModel().nodes.find(s=>s.id===n)?.label||n);
  $('node-semantics-note').textContent='这是固定方案静态干预，不切换备用。由显式物理身份展开该装备在网的全部能力，每项按自身完整基线同时钳制后重算。结构移除另行排除这些节点；两类结果分别解释。';
  const rows=data.rankings.filter(r=>r.fraction===fraction);
  $('equipment-view').innerHTML='<p>共同有效基准：'+esc(data.common_baselines.join('、')||'无')+'。点击装备先查看角色与能力展开，以及逐基准联合响应。</p><div class="table-scroll equipment-ranking">'+table(['名次','物理装备','关联在网能力','平均整网损失','最差损失','路线R（路线并集）','结构移除可达损失'],rows.map(r=>{
    const g=data.equipment.find(g=>g.id===r.id),s=data.structure.find(s=>s.id===r.id);
    return '<tr><td>'+esc(r.rank)+'</td><td><button class="row-button" data-equipment="'+esc(r.id)+'">'+esc(r.id)+'</button></td><td class="wrap">'+esc(g.nodes.map(label).join('、'))+'</td>'+cells([num(r.mean_loss),num(r.worst_loss),num(s?.score),num(s?.deletion_loss)])+'</tr>';
  }))+'</div><div id="equipment-detail" class="detail"></div>';
  $('equipment-view').onclick=e=>{
    const button=e.target.closest('button[data-equipment]');if(!button)return;
    const g=data.equipment.find(g=>g.id===button.dataset.equipment),records=data.records.filter(r=>r.id===g.id&&r.fraction===fraction);
    $('equipment-detail').innerHTML='<h3>'+esc(g.id)+' · 联合输出保留 '+esc(fraction*100)+'%</h3><p>全部角色：'+esc(g.role_ids.join('、'))+'；当前能力：'+esc(g.nodes.map(label).join('、'))+'；未进入本分析的角色：'+esc(g.out_of_scope_roles.join('、')||'无')+'。</p><div class="table-scroll">'+table(['基准','原效能','联合退化后效能','整体损失'],records.map(r=>'<tr>'+cells([r.sample,num(r.J_base),num(r.J_after),num(r.loss)])+'</tr>'))+'</div><details open><summary>各能力基线、钳制值和任务上下文</summary><pre>'+esc(JSON.stringify(records.map(r=>({sample:r.sample,event_id:r.event_id,baseline:r.baseline_values,clamps:r.clamps,task_clamps:r.task_clamps,values:r.values,task_values:r.task_values,valid:r.valid,reasons:r.reasons})),null,2))+'</pre></details>';
  };
}
async function selectNode(index){
  const token=++detailToken;$('node-detail').textContent='读取节点响应…';
  try{const fraction=Number($('node-fraction').value),position=current.config.retained_fractions.indexOf(fraction),value=await api(BASE+'/jobs/'+current.job_id+'/node/'+modelIndex+'/'+index+'/'+position);if(token!==detailToken)return;
    const samples=new Set(nodeSampleScope(currentModel().nodes_analysis));value.responses=value.responses.filter(r=>samples.has(r.sample));
    $('node-detail').innerHTML='<h3>'+esc(displayNode(value.node))+' · 输出保留 '+esc(fraction*100)+'%</h3>'+table(['基准','钳制输出','基准效能','退化后效能','整网损失','状态'],value.responses.map(r=>'<tr>'+cells([r.sample,num(r.forced_value),num(r.J_base),num(r.J_after),num(r.loss),r.valid?(r.extrapolated?'有效 · 有外推':r.coverage_checked?'有效 · 覆盖已核验':'有效 · 覆盖未核验'):'无效，未纳入排名'])+'</tr>'))+'<h4>成员与环节映射</h4><pre>'+esc(JSON.stringify(value.mapping||'未关联映射',null,2))+'</pre><h4>逐节点SE损失与排除依据</h4><pre>'+esc(JSON.stringify(value.responses.map(r=>({sample:r.sample,per_node_loss:r.per_node_loss,reasons:r.reasons,baseline_reasons:r.baseline_reasons})),null,2))+'</pre>';
    if(document.body.classList.contains('embedded-report')){
      const detail=$('node-detail'),responseTable=detail.querySelector('table').outerHTML;
      const taskLocal=value.responses.some(r=>r.task_values),tasks=new Map((value.task_contexts||[]).map(c=>[c.id,c.task]));
      const changed=taskLocal?value.responses.flatMap(r=>Object.entries(r.task_values||{}).flatMap(([cid,values])=>Object.entries(values).filter(([id,v])=>Math.abs(r.task_baseline_values[cid][id]-v)>1e-10).map(([id,v])=>'<tr>'+cells([r.sample,tasks.get(cid)||cid,displayNode(id),id===value.node?'直接干预':'本任务下游',num(r.task_baseline_values[cid][id]),num(v),num(r.task_baseline_values[cid][id]-v)])+'</tr>'))):value.responses.flatMap(r=>Object.entries(r.per_node_loss).filter(([,loss])=>Math.abs(loss)>1e-10).map(([id,loss])=>'<tr>'+cells([r.sample,displayNode(id),id===value.node?'直接干预':'下游响应',num(r.values[id]+loss),num(r.values[id]),num(loss)])+'</tr>'));
      detail.innerHTML='<h3>'+esc(displayNode(value.node))+' · 输出保留 '+esc(fraction*100)+'%</h3>'+responseTable+'<p class="hint">成员：'+esc(value.mapping?.subject||'—')+'；关联任务：'+esc((value.mapping?.tasks||[]).join('、')||'—')+'。'+(taskLocal?'按任务独立计算；共享能力的钳制输出汇总值仅供展示，实际状态见分任务明细。':'')+'</p><h4>能力状态变化</h4>'+table(taskLocal?['基准','任务','能力节点','影响类型','基准SE','退化后SE','SE损失']:['基准','能力节点','影响类型','基准SE','退化后SE','SE损失'],changed)+'<details><summary>能力URI、任务引用与原始核验记录</summary><pre>'+esc(JSON.stringify(value,null,2))+'</pre></details>';
    }
  }catch(e){if(token===detailToken)$('node-detail').textContent=e.message;}
}
function downloadLinks(){
  $('downloads').hidden=false;$('download-json').href=BASE+'/jobs/'+current.job_id+'/report.json';$('download-zip').href=BASE+'/jobs/'+current.job_id+'/bundle.zip';
}
function renderStructureOnly(){
  if($('audit-details'))$('audit-details').remove();
  const model=currentModel(),data=model.structure;
  $('network').innerHTML=network(model);$('binding').textContent='独立结构分析结果 · 未进行FDNA分析';
  $('metrics').innerHTML=[['节点',data.graph_summary.nodes],['依赖边',data.graph_summary.edges],['弱连通分量',data.graph_summary.weak_components.length],['独立核验','通过']].map(([k,v])=>'<div class="metric"><b>'+esc(v)+'</b><span>'+esc(k)+'</span></div>').join('');
  $('validity').textContent='有向无权图，每边距离为1；全声明节点统一归一化。结构任务不需要SE、FDNA参数或评价权重。';
  $('result-origin').textContent=current.origin;$('audit').textContent='独立Floyd距离和最短路径计数核验通过；结构节点 '+current.verification.structure.reduce((s,a)=>s+a.node_checks,0)+' 个。没有执行FDNA，不能据结构任务声称功能分析完成。';
  $('result-config').textContent=JSON.stringify(data.policy,null,2);downloadLinks();renderStructure(true);selectTab('structure');
}
function renderStructure(reset=false){
  const model=currentModel(),data=model?.structure;if(!data){$('structure-table').textContent='历史任务没有结构指标，请重新运行。';return;}
  if(reset){
    const previous=$('structure-metric').value;$('structure-metric').innerHTML=Object.entries(data.metric_labels).map(([k,v])=>'<option value="'+esc(k)+'">'+esc(v)+'</option>').join('');$('structure-metric').value=Object.hasOwn(data.metric_labels,previous)?previous:'betweenness_normalized';
    const fractions=[...new Set((model.structure_comparison?.comparisons||[]).map(g=>g.fraction))];
    $('structure-fraction').innerHTML=fractions.map(v=>'<option value="'+esc(v)+'">'+esc(v*100)+'% 节点输出保留</option>').join('');
    if(fractions.length)$('structure-fraction').value=String(current.config.primary_fraction);
    $('structure-fraction').disabled=!fractions.length;$('structure-population').disabled=!fractions.length;
    $('structure-chart').src=chartUrl('structure');$('structure-chart').hidden=false;
  }
  const metric=$('structure-metric').value,group=model.structure_comparison?.comparisons.find(g=>g.fraction===Number($('structure-fraction').value)&&g.population===$('structure-population').value);
  $('structure-policy').textContent='有向无权DAG · 每边距离1；归一化使用全部 '+data.graph_summary.nodes+' 个声明节点。结构与功能分别评价，不合成总分。';
  $('structure-binding').textContent=group?'':'FDNA对照不可用：本次仅进行结构分析或历史任务没有功能结果；功能列留空，不记作零损失。';
  $('structure-definitions').textContent=JSON.stringify({policy:data.policy,topology_sha256:data.topology_sha256,source:data.topology.source,graph:data.graph_summary,tie_tolerance:data.tie_tolerance,fdna:model.structure_comparison?{model:model.id,weights:model.structure_comparison.weights,weight_basis:model.structure_comparison.weight_basis,baseline_policy:model.structure_comparison.baseline_policy,data_kind:model.structure_comparison.data_kind,domain:model.structure_comparison.domain,source_sha256:model.structure_comparison.fdna_source_sha256}:null},null,2);
  const functional=new Map((group?.rows||[]).map(r=>[r.id,r])),rows=[...data.rankings[metric]];
  if($('structure-order').value==='fdna')rows.sort((a,b)=>(functional.get(a.id)?.fdna_rank??Infinity)-(functional.get(b.id)?.fdna_rank??Infinity)||a.id.localeCompare(b.id));
  const routeRows=new Map((model.route_criticality?.format_version==='capability-route-criticality-1.1'?model.route_criticality.node_rankings:[]).map(r=>[r.id,r]));
  $('structure-detail').textContent='';$('structure-table').innerHTML=table(['结构名次','能力节点','指标值','并列数','路线R名次','路线R值','FDNA名次','平均整网损失','最差损失'],rows.map(r=>{const node=data.nodes.find(n=>n.id===r.id),f=functional.get(r.id),route=routeRows.get(r.id);return '<tr><td>'+esc(r.rank)+'</td><td><button class="row-button" data-structure-node="'+esc(r.id)+'">'+esc(node.label)+' · '+esc(document.body.classList.contains('embedded-report')?'':r.id)+'</button></td>'+cells([num(r.value),r.tie_size,route?.rank??'不可用',num(route?.score),f?.fdna_rank??'不可用',num(f?.mean_loss),num(f?.worst_loss)])+'</tr>';}));
  snapshotChart('structure-chart',true,'此图汇总固定的无权结构指标；更换FDNA档位或样本不会改变拓扑。当前所选指标与功能排名以表格为准。');
}
function selectStructureNode(id){
  const model=currentModel(),data=model.structure,node=data.nodes.find(n=>n.id===id);if(!node)return;
  const edges=model.edges.filter(e=>e.feeder===id||e.receiver===id).map(e=>[e.feeder,e.receiver]);$('network').innerHTML=network(model,model.weights||{},edges,id);
  $('structure-detail').innerHTML='<h3>'+esc(document.body.classList.contains('embedded-report')?displayNode(id):node.label)+'</h3><p>直接供给来源 '+esc(node.in_degree)+' 个；直接下游 '+esc(node.out_degree)+' 个。可达上游 '+esc(node.reachable_in)+' 个、距离和 '+esc(node.distance_sum_in)+'；可达下游 '+esc(node.reachable_out)+' 个、距离和 '+esc(node.distance_sum_out)+'。</p><details><summary>完整结构与映射记录</summary><pre>'+esc(JSON.stringify(node,null,2))+'</pre></details>';
}
function renderPaths(){
  const model=currentModel();if(!model)return;detailToken++;$('path-detail').textContent='';
  const budget=Number($('path-budget').value),paths=model.paths.filter(p=>p.budget===budget),local=new Map(model.local_path_rankings.map(r=>[r.id,r])),joint=new Map(model.path_joint_rankings.filter(r=>r.budget===budget).map(r=>[r.id,r]));
  paths.sort((a,b)=>(joint.get(a.id)?.rank??Infinity)-(joint.get(b.id)?.rank??Infinity)||a.id.localeCompare(b.id));
  $('path-table').classList.remove('empty');$('path-table').innerHTML=paths.length?table(['联合损失名次','能力路径','局部平均增益','联合平均损失'],paths.map(p=>'<tr><td>'+esc(joint.get(p.id)?.rank??'—')+'</td><td class="wrap"><button class="row-button" data-path="'+esc(p.id)+'">'+esc(p.nodes.map(displayNode).join(' → '))+'</button></td>'+cells([num(local.get(p.id)?.mean_gain),num(joint.get(p.id)?.mean_loss)])+'</tr>').join('')):'指定范围内没有此预算下的非平凡路径。';
}
async function selectPath(id){
  const token=++detailToken;$('path-detail').textContent='读取路径证据…';
  try{const value=await api(BASE+'/jobs/'+current.job_id+'/path/'+modelIndex+'/'+id);if(token!==detailToken)return;activeEdges=value.path.edges;$('network').innerHTML=network(currentModel(),currentModel().weights,activeEdges);
    const local=new Map(value.local.map(r=>[r.sample,r]));$('path-detail').innerHTML='<h3>'+esc(value.path.nodes.map(displayNode).join(' → '))+'</h3>'+table(['基准','局部增益','联合损失','末端响应','路径上分支切换'],value.joint.map(r=>'<tr>'+cells([r.sample,num(local.get(r.sample)?.gain),num(r.loss),r.valid?(r.path_evidence.target_responded?'有数值响应':'未观察到数值响应'):'结果无效',r.path_evidence.branch_switch_nodes.join(' / ')||'无'])+'</tr>').join(''))+'<p class="hint">局部增益单位为目标SE / 源节点SE，仅适用于完整基准的唯一活动分支。联合损失来自这组边受损后的全网重算。</p>';
  }catch(e){if(token===detailToken)$('path-detail').textContent=e.message;}
}
function selectTab(name){document.querySelectorAll('[data-tab]').forEach(tab=>{const active=tab.dataset.tab===name;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;$('panel-'+tab.dataset.tab).hidden=!active;});}
async function poll(id,retries=0){
  let retrieved=false;
  try{const state=await api('/experiment-lab/api/jobs/'+id);retrieved=true;
    if(state.status==='running'){status('计算中 · '+state.phase);setTimeout(()=>poll(id),700);return;}
    if(state.status!=='completed')throw Error(state.message||'计算失败，请检查输入。');
    if(!['edge_analysis','capability_structure'].includes(state.result?.mode))throw Error('该任务不是能力依赖分析。');
    const request=await api(BASE+'/jobs/'+id+'/request.json');const view=await api(BASE+'/api/preview',request);
    source=request;preview=view;pendingImport=false;current=state.result;modelIndex=0;
    fillForm(current.config||view.config);showSource('当前分析输入');$('model-select').innerHTML=current.models.map((m,i)=>'<option value="'+i+'">'+esc(({base:'基础式',fixed_delta:'固定δ',free_delta:'冻结自由δ'})[m.name]||'模型 '+(i+1))+'</option>').join('');$('model-select').disabled=false;$('model-select').closest('label').hidden=current.models.length===1;
    $('dirty').hidden=true;render();setBusy(false);status(current.status==='complete'?'分析及独立核验完成。可点击依赖边或路径查看证据，并下载完整报告。':'重算及核验已完成，但有模型没有共同有效基准，不能排名。请查看排除记录。',current.status==='complete'?'success':'');
    if(current.mode==='capability_structure')status('无权结构分析及独立核验完成。FDNA未执行，可查看结构指标和下载报告。','success');
  }catch(e){
    if(!retrieved&&retries<3){status('暂时无法读取计算状态，正在重试…');setTimeout(()=>poll(id,retries+1),700);return;}
    setBusy(false);status(e.message,'error');
  }
}
async function run(){
  if(busy||!source)return;
  try{if(pendingImport)throw Error('文件选择已改变，请先确认导入。');const config=buildConfig(),request={...source,mode:'edge_analysis',config,source_sha256:preview.source_sha256};
    setBusy(true);detailToken++;dirty();status('正在提交分析…');const task=await api(BASE+'/api/run',request);history.replaceState(null,'','?job='+task.id);poll(task.id);
  }catch(e){setBusy(false);status(e.message,'error');}
}
async function upgradeSharedExample(){
  if(busy)return false;
  try{
    const config=buildConfig();
    setBusy(true);dirty();status('正在加载新版共享案例，保留当前分析参数…');
    const latest=await api(BASE+'/examples/capabilities');
    if(latest.request.input?.task_conditioning?.mode!=='independent_task_inputs')throw Error('新版共享案例缺少任务独立设置，请更新本地服务。');
    const request={...latest.request,config};
    const view=await api(BASE+'/api/preview',request);
    source=request;preview=view;pendingImport=false;$('example').value='capabilities';
    fillForm(config);showSource('新版共享决策案例');
    setBusy(false);await run();return !$('status').className.includes('error');
  }catch(e){setBusy(false);status('共享案例更新失败：'+e.message,'error');return false;}
}
async function runStructure(){
  if(busy||!source||pendingImport)return;
  try{const request={...source,mode:'capability_structure',source_sha256:preview.source_sha256};delete request.config;
    setBusy(true);detailToken++;dirty();status('提交独立无权结构分析，不执行FDNA…');const task=await api(BASE+'/api/run',request);history.replaceState(null,'','?job='+task.id);poll(task.id);
  }catch(e){setBusy(false);status(e.message,'error');}
}
function init(){
  document.querySelectorAll('#edge-charts img,#structure-chart').forEach(img=>{img.title='点击查看原尺寸图表';img.style.cursor='zoom-in';img.tabIndex=0;img.setAttribute('role','link');const open=()=>{if(img.getAttribute('src'))root.open(img.src,'_blank','noopener');};img.onclick=open;img.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();open();}};});
  if(new URLSearchParams(location.search).get('report')==='1')document.body.classList.add('embedded-report');
  const preset=new URLSearchParams(location.search).get('example');
  if(['selected','differentiated','capabilities','route_validation'].includes(preset))$('example').value=preset;
  $('load-example').onclick=loadExample;$('import').onclick=importSource;$('run').onclick=run;
  $('structure-run').onclick=runStructure;
  for(const id of ['structure-metric','structure-fraction','structure-population','structure-order'])$(id).onchange=()=>renderStructure();
  $('structure-table').onclick=e=>{const b=e.target.closest('button[data-structure-node]');if(b)selectStructureNode(b.dataset.structureNode);};
  $('input-kind').onchange=()=>{$('fitted-files').hidden=$('input-kind').value!=='fitted';$('main-file-label').textContent=$('input-kind').value==='fitted'?'冻结拟合报告 JSON':$('input-kind').value==='topology'?'有向无权纯拓扑 JSON':'模型与场景文件';pendingImport=true;$('run').disabled=true;$('structure-run').disabled=true;dirty();};
  for(const id of ['input-file','samples-file','mapping-file','config-file'])$(id).onchange=()=>{pendingImport=true;$('run').disabled=true;$('structure-run').disabled=true;dirty();status('文件选择已改变，请点击“确认导入并预览”。');};
  document.querySelectorAll('aside input,aside select,aside textarea').forEach(e=>e.addEventListener('input',()=>{dirty();if(e.id==='fractions')updateFractions();if(e.id==='baseline-policy')$('baseline-count-label').hidden=e.value!=='evenly_spaced_holdout';weightEnabling();}));
  $('model-select').onchange=()=>{modelIndex=Number($('model-select').value);render();};$('view-fraction').onchange=renderEdges;$('covered-only').onchange=renderEdges;$('path-budget').onchange=renderPaths;$('node-fraction').onchange=()=>renderNodes();$('node-population').onchange=()=>renderNodes();$('node-table').onclick=e=>{const b=e.target.closest('button[data-node-index]');if(b)selectNode(b.dataset.nodeIndex);};
  $('edge-table').onclick=e=>{const button=e.target.closest('button[data-edge]');if(button)selectEdge(button.dataset.edge);};$('path-table').onclick=e=>{const button=e.target.closest('button[data-path]');if(button)selectPath(button.dataset.path);};
  const tabs=[...document.querySelectorAll('[data-tab]')];tabs.forEach((tab,i)=>{tab.onclick=()=>selectTab(tab.dataset.tab);tab.onkeydown=e=>{let next;if(e.key==='ArrowRight')next=tabs[(i+1)%tabs.length];if(e.key==='ArrowLeft')next=tabs[(i+tabs.length-1)%tabs.length];if(e.key==='Home')next=tabs[0];if(e.key==='End')next=tabs.at(-1);if(next){e.preventDefault();selectTab(next.dataset.tab);next.focus();}};});
  const job=new URLSearchParams(location.search).get('job');if(job){if(!/^[0-9a-f]{32}$/.test(job)){status('任务编号无效，请加载示例或导入数据。','error');return;}setBusy(true);poll(job);}else loadExample();
}
root.EdgeAnalysisUI={esc,num,network,table,buildConfig,render,selectEdge,selectPath,
  presentationLabel:displayNode,
  presentationState:()=>({busy,ready:!!preview,current,dirty:current&&!$('dirty').hidden,status:$('status').textContent,error:$('status').className==='error'}),
  presentationTab:(tab,graph=false)=>{if(!['nodes','edges','paths','structure','audit'].includes(tab))return;document.body.dataset.reportTab=tab;document.body.classList.toggle('report-graph',graph);if(tab!=='audit')selectTab(tab);},
  presentationLoad:async name=>{if(busy||!['selected','differentiated','capabilities','route_validation'].includes(name))return false;$('example').value=name;await loadExample();return $('status').className!=='error';},
  presentationUpgradeShared:upgradeSharedExample,
  presentationRun:run};
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})(window);
