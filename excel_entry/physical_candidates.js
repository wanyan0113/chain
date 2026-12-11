'use strict';
const $=id=>document.getElementById(id),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles={insight:'侦察候选',coordination:'决策候选',manifestation:'打击候选'};
const states={capability_evidence_only:'能力证据已匹配，业务筛选待做',unproven:'未推得所需能力，非已证明不具备',blocked:'存在阻塞条件'};
let download=null;
function table(headers,rows){return '<table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(cell=>'<td>'+esc(cell)+'</td>').join('')+'</tr>').join('')+'</tbody></table>';}
function busy(value){$('load').disabled=value;$('run').disabled=value;$('input').disabled=value;$('stage').disabled=value;}
function dirty(){for(const id of ['results','chain-results','optimization-results','intake-results','scoping-results','scoped-owl-results','screening-results','migration-results'])$(id).hidden=true;if(download){URL.revokeObjectURL(download);download=null;}for(const id of ['download','chain-download','optimization-download','intake-download','scoping-download','scoped-owl-download','screening-download','migration-download'])$(id).removeAttribute('href');}
async function load(){
 busy(true);dirty();const stage=$('stage').value,migration=['intake','scoping','scoped-owl','screening','migration'].includes(stage);
 $('input-heading').textContent=migration?'1. 原十五输入'+(stage==='scoping'?'与显式作用域策略':'快照'):'1. 输入唯一物理装备及任务';
 $('input-hint').textContent=stage==='migration'?'沿用显式正常模拟基准，实际运行新旧完整成链、物理资源检查、主用评分、联合选择和静态备用对照；原入口保留。':stage==='screening'?'示例在输入中显式登记全装备健康的模拟基准，保留组件禁用；按实际能力生成角色视图并比较业务筛选、指标与权限，尚未运行完整链及主备用选网。':stage==='scoped-owl'?'读取原属性及作用域策略，实际运行组件规则与原规则的OWL推理；不覆盖原案例，不运行新选网。':migration?'读取原场景及配置，检查或拆分属性作用域；不覆盖原案例，不运行新能力推理或选网。':'一个装备只输入一次。示例根据模拟属性推理能力，不预先填写角色。加载示例不启动推理。';
 try{const filename=({chains:'example-chains.json',optimization:'example-optimization.json',intake:'example-intake.json',scoping:'example-scoping.json','scoped-owl':'example-scoped-owl.json',screening:'example-screening.json',migration:'example-migration.json'})[stage]||'example.json';const response=await fetch('/physical-input/'+filename);if(!response.ok)throw Error('示例读取失败');$('input').value=JSON.stringify(await response.json(),null,2);$('status').className='';$('status').textContent=migration?'原输入已加载，尚未开始检查或推理。':'示例已加载，尚未开始推理。';}catch(e){$('status').className='error';$('status').textContent=e.message;}finally{busy(false);}
}
function modeLabels(){const stage=$('stage').value,migration=['intake','scoping','scoped-owl','screening','migration'].includes(stage);$('load').textContent=migration?'加载原十五输入':'加载小案例';$('run').textContent=stage==='migration'?'运行完整迁移对照':stage==='screening'?'运行筛选与关系对照':stage==='scoped-owl'?'运行组件OWL并核验':stage==='scoping'?'生成作用域草稿并核对':migration?'运行迁移前检查':'运行当前步骤并核验';}
$('stage').onchange=()=>{modeLabels();return load();};
function renderChains(data){
 const r=data.result,team=r.team_report,owners=r.identity_trace.role_to_physical,chains=Object.values(team?.candidates||{});
 $('chain-summary').textContent=team?chains.length+'条可用链，'+team.feasible_networks.length+'组资源可行组合；核验'+(data.verification.status==='passed'?'通过':'未通过')+'。':'执行指标未补齐，本次没有启动可用链计算。';
 $('chains-table').innerHTML=table(['任务','活动与物理装备','开始时间','完成时间'],chains.map(c=>[c.task,c.plan.steps.map(s=>s.activity+'：'+s.members.map(n=>owners[n]).join('＋')).join(' → '),c.start_s,c.end_s]));
 const conditionNames={pass:'通过',fail:'不满足',unknown:'待证实'};
 const rows=[];for(const analysis of team?.analyses||[])for(const stage of analysis.stages)for(const row of stage.contributions)rows.push([analysis.task_id,stage.step.activity,owners[row.artifact],conditionNames[row.common_status]||row.common_status,Object.entries(row.capabilities).map(([cap,status])=>cap+'：'+(conditionNames[status]||status)).join('；')]);
 $('business-records').innerHTML=table(['任务','活动','物理装备','通用条件状态','逐能力判断'],rows);
 $('chain-rejections').textContent=JSON.stringify({执行条件:r.identity_trace.diagnostics,单链物理资源拒绝:team?.physical_resource_rejections||[],物理拒绝记录总数:team?.physical_resource_rejection_count||0,联合资源拒绝:team?.network_rejections||[],通信与复用拒绝:(team?.analyses||[]).map(a=>({task:a.task_id,rejections:a.rejected_chains})),核验:data.verification},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('chain-download').href=download;$('chain-results').hidden=false;$('status').textContent=team?'业务筛选、可用链与资源核验完成；未评分、未选择最优网。':'执行条件待补充，已保存缺失依据。';
}
function renderOptimization(data){
 const r=data.result,o=r.optimization_report,source=o?.source_report,owners=r.source_report.identity_trace.role_to_physical;
 const n=v=>typeof v==='number'?v.toFixed(6):'—',path=c=>c.plan.steps.map(s=>s.activity+'：'+s.members.map(m=>owners[m]).join('＋')).join(' → ');
 const statusNames={selected:'已选出候选集内最优网',feasible:'已找到可行网，最优性未证',blocked:'质量或评分条件待补充',blocked_source:'成链条件待补充',no_feasible_network:'已生成候选集内无资源可行网',undetermined:'搜索未完成，尚无已选可行网'};
 const audit=r.optimization_verification;
 const statusText=r.status==='selected'&&audit&&!audit.optimality_verified?'求解器报告候选集内最优，独立参考尚未完整确认':statusNames[r.status]||r.status;
 $('optimization-summary').textContent=statusText+'；核验'+(data.verification.status==='passed'?'通过':'未通过')+(o?.network?'；整网分数 '+n(o.network.score)+'，完成跨度 '+o.network.makespan_s+' 秒，费用 '+o.network.cost_per_execution+' '+o.network.cost_unit:'')+(audit?.reference_combinations!=null?'。独立穷举'+(audit.reference_complete?'已覆盖本次全部组合':'未覆盖全部组合')+'；独立结论核对'+(audit.optimality_verified?'通过':'尚未完整证实'):'');
 $('optimization-selected').innerHTML=table(['任务','活动与物理装备','链分数'],(o?.selected_candidate_ids||[]).map(cid=>[source.candidates[cid].task,path(source.candidates[cid]),n(o.evaluation.candidates[cid].score)]));
 const comparison=r.individual_comparison;
 $('individual-summary').textContent=comparison?(comparison.jointly_feasible?'这一组逐任务首选组合资源可行。':'这一组逐任务首选组合存在资源冲突，不能直接当作联合答案。'):'尚未完成评分，未作首选对照。';
 $('optimization-individual').innerHTML=table(['任务','逐任务首选物理链','分数','并列首选数'],(comparison?.individual_first_choices||[]).map(row=>[row.task,path(source.candidates[row.candidate_id]),n(row.score),row.tied_top_count]));
 const pools=o?.evaluation?.pools||[];
 $('optimization-pools').innerHTML=table(['任务','候选数','时间范围','质量指标范围','费用范围'],pools.map(p=>[p.task_id,p.candidate_ids.length,...['time','accuracy','cost'].map(k=>n(p.extrema[k].min)+' ～ '+n(p.extrema[k].max))]));
 const selected=new Set(o?.selected_candidate_ids||[]),rows=Object.entries(o?.evaluation?.candidates||{}).sort(([a,v],[b,w])=>source.candidates[a].task.localeCompare(source.candidates[b].task)||w.score-v.score||a.localeCompare(b));
 $('optimization-candidates').innerHTML=table(['任务','物理执行链','时间','串行质量指标','费用','时间归一化','质量归一化','费用归一化','链分数','是否选中'],rows.map(([cid,v])=>{const m=o.raw_metrics[cid].metrics;return [source.candidates[cid].task,path(source.candidates[cid]),n(m.time),n(m.accuracy),n(m.cost),n(v.normalized.time),n(v.normalized.accuracy),n(v.normalized.cost),n(v.score),selected.has(cid)?'选中':''];}));
 $('optimization-details').textContent=JSON.stringify({质量口径:r.input_snapshot.quality_policy,质量缺失或冲突:r.quality_diagnostics,评分阻塞依据:o?.blocked_reasons,搜索:o?.network_search,最优性:r.optimality,全局最优性:r.global_optimality,单任务首选组合:comparison,已选共享物理装备:r.selected_physical_assignments?.shared_equipment,核验:data.verification},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('optimization-download').href=download;$('optimization-results').hidden=false;$('status').textContent=statusNames[r.status]||r.status;
}
function renderIntake(data){
 const r=data.result,s=r.summary;
 $('intake-summary').textContent=s.role_entries+'个原角色条目对应'+s.physical_equipment+'台已声明物理装备；'+s.attribute_differences+'项属性差异、'+s.differing_link_pairs+'组关系差异待审。输入重放'+(data.verification.status==='passed'?'一致':'不一致')+'，迁移与选网对照尚未运行。';
 $('intake-equipment').innerHTML=table(['物理装备','原角色条目','一致字段数（未批准）'],r.equipment.map(e=>[e.physical_id,e.role_entries.join('、'),Object.keys(e.matching_attributes_unapproved).length]));
 $('intake-differences').innerHTML=table(['物理装备','属性','原条目取值'],r.attribute_differences.map(d=>[d.physical_id,d.field,d.observations.map(v=>v.role_entry+'：'+(v.present?JSON.stringify(v.value):'未提供')).join('；')]));
 $('intake-topics').innerHTML=table(['检查项','数量／配置','需要处理'],r.review_topics.map(t=>[t.code,t.count??JSON.stringify({organization_mode:t.organization_mode,article_table10:t.article_table10}),t.reason]));
 $('intake-details').textContent=JSON.stringify({资源差异:r.resource_differences,未声明身份:r.unresolved_role_entries,通信:r.links,活动指标:r.activity_metrics,本体角色条件:r.role_gated_axioms,保留约束:r.preserved_scene_sections,重放检查:data.verification},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('intake-download').href=download;$('intake-results').hidden=false;$('status').textContent='迁移前静态检查完成；待审，不是已迁移。';
}
function renderScoping(data){
 const r=data.result,d=r.scoped_input,s=r.summary;
 $('scoping-summary').textContent=s.equipment+'台装备、'+s.components+'个组件；'+s.public_fields+'类公共字段、'+s.component_fields+'类组件字段。原输入还原核对'+(data.verification.input_roundtrip?'通过':'未通过')+'；物理可用状态'+s.unassigned_physical_states+'项待登记。';
 $('scoping-equipment').innerHTML=table(['物理装备','公共属性','组件','物理可用状态'],d.equipment.map(e=>[e.id,JSON.stringify(e.attributes),e.components.map(c=>c.id).join('、'),'未登记']));
 $('scoping-components').innerHTML=table(['组件来源','物理装备','组件启用','原角色（追溯）','组件属性'],d.equipment.flatMap(e=>e.components.map(c=>[c.id,e.id,c.enabled?'启用，物理状态待登记':'已禁用',c.legacy_metadata.role,JSON.stringify(c.attributes)])));
 $('scoping-details').textContent=JSON.stringify({作用域策略:d.scoping_policy,保留关系:s.links_preserved,保留活动指标:s.metrics_preserved,输入还原:r.comparison,后续待办:r.blockers,核对:data.verification},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('scoping-download').href=download;$('scoping-results').hidden=false;$('status').textContent='作用域草稿已生成并核对；新OWL推理和可执行迁移未完成。';
}
function renderScopedOWL(data){
 const r=data.result,s=r.summary,names={AirObserve:'对空侦察',SurfaceObserve:'对面侦察',Dispatch:'决策协调',AirAct:'对空打击',SurfaceAct:'对面打击'},label=uri=>names[uri.split(':').at(-1)]||uri,caps=list=>list.map(label).join('、')||'未推得';
 $('scoped-owl-summary').textContent='实际HermiT推理与重放'+(data.verification.status==='passed'?'通过':'未通过')+'；'+s.components+'个组件、'+s.component_capability_pairs+'项能力关系。比较范围内原有能力'+(r.comparison.same_component_capabilities?'一致':'有变化')+'，任务需求'+(r.comparison.same_task_requirements?'一致':'有变化')+'。';
 $('scoped-owl-components').innerHTML=table(['组件','物理装备','新规则推得能力','原规则推得能力','新增／减少','使用状态'],r.components.map(c=>[c.component_id,c.physical_id,caps(c.proven_capabilities),caps(c.legacy_proven_capabilities),'新增：'+(c.added.length?caps(c.added):'无')+'；减少：'+(c.removed.length?caps(c.removed):'无'),!c.component_enabled?'组件禁用':'物理状态待登记']));
 $('scoped-owl-equipment').innerHTML=table(['物理装备','通过组件关系链推得的能力','支撑组件'],r.equipment.map(e=>[e.physical_id,caps(e.proven_capabilities),Object.entries(e.supporting_components).map(([cap,ids])=>label(cap)+'：'+ids.join('、')).join('；')]));
 $('scoped-owl-tasks').innerHTML=table(['任务','OWL推得所需能力'],Object.entries(r.task_requirements).map(([task,values])=>[task,caps(values)]));
 $('scoped-owl-details').textContent=JSON.stringify({比较范围:r.comparison_scope,比较:r.comparison,语义:r.semantics,后续待办:r.blockers,投影:r.owl_reasoning.data_projection,新推理:r.owl_reasoning,原推理:r.legacy_owl_reasoning,重放:data.verification},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('scoped-owl-download').href=download;$('scoped-owl-results').hidden=false;$('status').textContent='组件能力推理与对照完成；新筛选和主备用选网尚未接入。';
}
function renderScreening(data){
 const r=data.result,p=r.projection,s=r.summary,status={pass:'通过',fail:'不通过',unknown:'待补充'};
 $('screening-summary').textContent=s.role_views+'个能力证据支持的角色视图，'+s.stages+'个环节；本次流程范围内新旧业务候选'+(r.comparison.business_domains_match?'一致':'有差异')+'。流程搜索'+(s.flow_search_complete?'已完成声明范围':'未覆盖全部声明范围')+'；'+p.transition_checks+'组相邻关系检查'+(p.transition_checks_complete?'已完成本次范围':'未覆盖全部组合')+'；推理及原筛选器重放'+(data.verification.status==='passed'?'通过':'未通过')+'。';
 $('screening-domains').innerHTML=table(['任务','活动','原业务候选组件','新业务候选组件','新增／减少'],p.domain_comparison.map(c=>[c.task,c.activity,c.original_component_domain.join('、'),c.new_component_domain.join('、'),c.added.join('、')+' ／ '+c.removed.join('、')]));
 $('screening-rows').innerHTML=table(['任务','活动','组件','物理装备','业务条件','物理状态','活动指标','单环节检查'],p.stages.flatMap(stage=>stage.rows.map(row=>[stage.task,stage.activity,row.component_id,row.physical_id,status[row.business_status],row.physical_state.available===null?'未登记':row.physical_state.available?'可用':'不可用',row.metric_issue||(!row.metrics?'未进入指标检查':'时长 '+row.metrics.member.duration_s+' 秒；精度 '+row.metrics.member.accuracy+'；费用 '+row.metrics.member.cost.value),status[row.readiness_status]])));
 $('screening-transitions').innerHTML=table(['任务','前组件','后组件','关系要求','结果','检查依据'],p.transitions.map(t=>[t.task,t.component_from,t.component_to,t.incoming_relation,status[t.status],t.evidence.map(e=>e.relation+'：'+e.reason).join('；')]));
 $('screening-details').textContent=JSON.stringify({物理基准:p.physical_states,流程搜索:p.planning,原直接时延依据:p.direct_latency_basis,指标映射:p.adapted_member_metrics,权限来源:p.link_trace,未分配权限:p.unassigned_links,原约束:p.preserved_constraints,比较:r.comparison,边界:r.limitations,重放:data.verification},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('screening-download').href=download;$('screening-results').hidden=false;$('status').textContent='业务筛选、指标与相邻关系对照完成；尚未成链、评分或选主备用。';
}
function renderMigration(data){
 const r=data.result,c=r.chain_comparison,s=r.score_comparison,n=v=>typeof v==='number'?v.toFixed(10):'—',path=row=>row.stages.map(stage=>stage.activity+'：'+stage.components.join('＋')).join(' → '),proof=r.verification.optimization?.new;
 const optimality={candidate_set_optimum:'求解器报告候选集内最优',candidate_set_infeasible:'候选集内不可行',not_proven:'求解器最优性未证明',not_run:'未评分'};
 $('migration-summary').textContent=r.status==='blocked'?'输入条件尚未补齐，未生成完整链或分数。':'完整成链与资源对照已完成；'+(optimality[r.optimality]||r.optimality)+'；独立参考'+(proof?.optimality_verified?'已核对最优性':proof?'尚未完整核对最优性':'未运行评分核验')+'。'+(r.network?'当前分数 '+n(r.network.score)+'，完成跨度 '+r.network.makespan_s+' 秒，费用 '+r.network.cost_per_execution+' '+r.network.cost_unit:'');
 const tasks=Object.keys(c?.new_counts||{}).sort(),rows=tasks.map(task=>[task+'完整链数',c.old_counts[task]??0,c.new_counts[task]??0]);
 if(c)rows.push(['资源可行组合数',c.old_feasible_networks,c.new_feasible_networks],['新增／减少链数','—',c.added.length+' ／ '+c.removed.length],['时间／资源记录不一致数','—',c.arithmetic_mismatches.length]);
 if(s)rows.push(['最优网分数',n(s.old_network_score),n(s.new_network_score)],['逐链最大分数差','—',n(s.max_chain_score_difference)],['静态备用物理选项一致','—',s.same_static_standby_physical_options?'是':'否']);
 $('migration-comparison').innerHTML=table(['比较项','原流程','组件输入流程'],rows);
 $('migration-selected').innerHTML=table(['任务','选中组件链','物理装备','链分数'],r.chains.filter(row=>row.selected).map(row=>[row.task,path(row),row.stages.map(stage=>stage.physical.join('＋')).join(' → '),n(row.score)]));
 $('migration-standby').innerHTML=table(['任务','环节','主用装备','静态备用装备'],(s?.new_primary_standby||[]).map(row=>[row.task,row.stage+1,row.primary,row.standby.join('、')||'无已列出的可行静态备用']));
 $('migration-chains').innerHTML=table(['任务','组件链','时间','串行质量指标','费用','链分数','选中'],r.chains.map(row=>[row.task,path(row),row.metrics?.time??row.end_s-row.start_s,row.metrics?.accuracy??'—',row.metrics?.cost??'—',n(row.score),row.selected?'是':'']));
 $('migration-details').textContent=JSON.stringify({报告摘要:r.report_sha256,链与资源对照:c,评分与备用对照:s,独立核验:r.verification,全局最优性:r.global_optimality,输入阻塞:r.blockers,恢复FDNA:r.recovery_fdna,最终核验:data.verification},null,2);
 $('migration-download').href=data.download_url;$('migration-results').hidden=false;$('status').textContent=r.status==='blocked'?'输入待补充，已保存阻塞依据。':'迁移对照与核验完成；完整输入和结果可下载。';
}
$('input').oninput=()=>{dirty();$('status').textContent='输入已修改，请重新运行当前步骤。';};$('load').onclick=load;
$('run').onclick=async()=>{busy(true);dirty();$('status').className='';$('status').textContent=['intake','scoping'].includes($('stage').value)?'正在检查原输入、拆分作用域或核对还原记录…':'正在进行实际OWL推理及独立输入重放核验…';try{
 const endpoint=({chains:'chains',optimization:'optimize',intake:'intake',scoping:'scoping','scoped-owl':'scoped-owl',screening:'screening',migration:'migration'})[$('stage').value]||'preview';
 const response=await fetch('/physical-input/api/'+endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:$('input').value});
 const data=await response.json();if(!response.ok)throw Error(data.error||'推理失败');const r=data.result;
 if($('stage').value==='chains'){renderChains(data);return;}
 if($('stage').value==='optimization'){renderOptimization(data);return;}
 if($('stage').value==='intake'){renderIntake(data);return;}
 if($('stage').value==='scoping'){renderScoping(data);return;}
 if($('stage').value==='scoped-owl'){renderScopedOWL(data);return;}
 if($('stage').value==='screening'){renderScreening(data);return;}
 if($('stage').value==='migration'){renderMigration(data);return;}
 $('summary').textContent=r.input_snapshot.equipment.length+'台物理装备，生成'+r.role_entries.length+'个角色候选，形成'+r.assignments.length+'项任务能力匹配。核验：'+(data.verification.status==='passed'?'通过':'未通过')+'。';
 $('candidates').innerHTML=table(['物理装备','候选角色','已推得能力URI','引用任务'],r.role_entries.map(e=>[e.physical_id,roles[e.role],e.proven_capabilities.join('；'),e.task_references.map(t=>t.task).join('、')]));
 $('coverage').innerHTML=table(['任务','物理装备','角色需求','状态','未证实能力／阻塞原因'],r.capability_coverage.map(e=>[e.task,e.physical_id,roles[e.role],states[e.status],e.unproven_capabilities.concat(e.blocking_reasons).join('；')]));
 $('resources').innerHTML=table(['物理装备','关联角色候选数','共享容量','共享库存','后续状态'],r.physical_resource_proposals.map(e=>[e.physical_id,e.artifacts.length,e.capacity,e.consumable?e.inventory:'非消耗型','执行适配待接入']));
 $('evidence').textContent=JSON.stringify({ontology_audit:r.ontology_audit,task_requirements:r.requirements,owl_reasoning:r.owl_reasoning,verification:data.verification,diagnostics:r.diagnostics},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('download').href=download;$('results').hidden=false;$('status').textContent='角色候选草稿生成并核验完成；尚未进行成链和选网。';
 }catch(e){$('status').className='error';$('status').textContent=e.message;}finally{busy(false);}};
load();
