(function(root){
'use strict';
root.renderRouteCriticality=function(api,model,verification,index){
 const {esc,num,table}=api,data=model.route_criticality,label=id=>api.presentationLabel(id);
 function section(id,heading,html){let box=document.getElementById(id);if(!box){box=document.createElement('div');box.id=id;box.className='route-reference';document.getElementById('panel-'+({ 'route-nodes':'nodes','route-edges':'edges','route-paths':'paths','route-comparison':'structure'}[id])).prepend(box);}box.innerHTML='<h2>'+heading+'</h2>'+html;}
 if(!data||data.status!=='complete'||data.format_version!=='capability-route-criticality-1.1'){
  for(const [id,title] of [['route-nodes','节点路线贡献'],['route-edges','边贡献与割集'],['route-paths','完整路线与传播诊断'],['route-comparison','累计移除对照']])section(id,title,'<p class="hint">'+(!data||data.format_version!=='capability-route-criticality-1.1'?'历史结果未核对任务绑定，请重新运行；不再展示旧路线排名。':'本次路线分析未形成完整结果：'+esc(data.status)+'。不发布部分排名。')+'</p>');return;
 }
 const probabilities=data.mode==='deterministic_topology_no_probability_estimate'?'未输入关系成功概率：仅分析全部边存在时的结构路线，不估计任务成功率。':'采用单独登记的关系成功概率，精确枚举 '+data.probability_states+' 种边状态；同一条边在多条路线中共享同一状态。';
 const taskBound=data.route_scope==='task_bound';
 const binding=taskBound?'按任务与已选链逐边绑定源、目标和中间能力，只计本任务允许的路线；共享节点不允许切换到其他任务。':'';
 const functional=model.id==='route_validation'?'':model.task_conditioning?'FDNA也按任务独立输入计算，共享能力退化同时作用于各任务；共享节点SE均值仅供展示，不作为其他任务输入。':'';
 const context='<p>'+binding+'</p><p>每条路线的贡献＝目标归一化权重×路线存活概率；经过同一节点或边的路线贡献相加得到R。</p><p class="hint">'+probabilities+' '+functional+' 结构可达不保证全部资源、时序或共同供给条件满足。</p>';
 const edgeContext='<p>每条路线的贡献＝目标归一化权重×路线存活概率；经过同一节点或边的路线贡献相加得到R。</p><p class="hint">'+probabilities+'</p>';
 function rowsTable(rows,edge=false){return table(['贡献名次',edge?'依赖边':'能力节点','路线数','路线贡献R','移除后可达损失'],rows.map(r=>'<tr>'+[r.rank,edge?label(r.feeder)+' → '+label(r.receiver):label(r.id),r.route_count,num(r.score),num(r.deletion_loss)].map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>'));}
 const curves=data.curves.filter(c=>c.kind==='node'),methodNames={route_R:'路线贡献R',degree:'度',betweenness:'介数',closeness_out:'下游接近',fdna_loss:'FDNA损失',single_deletion_loss:'单边移除损失'};
 const curveTable=table(['累计移除数',...curves.map(c=>methodNames[c.method]||c.method)],Array.from({length:Math.max(...curves.map(c=>c.points.length))},(_,k)=>'<tr><td>'+k+'</td>'+curves.map(c=>'<td>'+num(c.points.find(p=>p.removed_count===k)?.loss)+'</td>').join('')+'</tr>'));
 let nodeHtml=context+rowsTable(data.node_rankings)+'<p class="hint">R描述参与多少有效路线；移除损失描述在本拓扑中是否容易被其他路线替代。二者不同：参与路线多，不一定不可替代。</p>';
 section('route-comparison','按不同排名累计移除的对照','<p>各策略按初始排名依次移除相同数量的节点，表内为结构可达损失。下方结构表可对照度、介数、接近中心性、路线R与FDNA排名。</p>'+curveTable);
 section('route-nodes','节点关键性 · 路线贡献与功能影响',nodeHtml);
 const cuts=data.cut_sets.filter(r=>r.minimal_cut_targets.length).sort((a,b)=>a.budget-b.budget||b.loss-a.loss);
 section('route-edges','边关键性 · 路线贡献与最小割集',edgeContext+rowsTable(data.edge_rankings,true)+'<details open><summary>单边 / 双边最小割集（当前枚举预算内）</summary>'+table(['受损边数','移除边集合','失去全部路线的目标','联合可达损失','单边损失之和'],cuts.map(r=>'<tr>'+[r.budget,r.edges.map(([a,b])=>label(a)+' → '+label(b)).join('；'),r.minimal_cut_targets.map(label).join('、'),num(r.loss),num(r.sum_single_losses)].map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>'))+'<p class="hint">仅检查1、2条边的集合，不宣称找全任意规模割集；双边同时移除与FDNA供给质量降至0属于不同实验。</p></details><h3>FDNA单边供给退化响应</h3>');
 const routes=[...data.routes].sort((a,b)=>a.edge_count-b.edge_count||b.exposure_probability-a.exposure_probability||a.id.localeCompare(b.id));
 section('route-paths',taskBound?'任务绑定的完整路线':'纯拓扑完整路线 · 冗余验证',context+table(['任务／范围','完整源→目标路线','边数','路线可用性','中断概率','加权路线贡献'],routes.slice(0,250).map(r=>'<tr>'+[r.task||'纯拓扑',r.nodes.map(label).join(' → '),r.edge_count,num(r.survival_probability),num(r.exposure_probability),num(r.weighted_route_contribution)].map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>'))+'<p class="hint">概率未提供时的1只表示本次全部边存在，不能据此估计成功率。下方FDNA局部增益与联合受损响应分别解释，不合成总分。</p><h3>FDNA局部传播与路径边集合退化</h3>');
};
})(window);
