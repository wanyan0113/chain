'use strict';
const $=id=>document.getElementById(id),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles={insight:'侦察候选',coordination:'决策候选',manifestation:'打击候选'};
const states={capability_evidence_only:'能力证据已匹配，业务筛选待做',unproven:'未推得所需能力，非已证明不具备',blocked:'存在阻塞条件'};
let download=null;
function table(headers,rows){return '<table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(cell=>'<td>'+esc(cell)+'</td>').join('')+'</tr>').join('')+'</tbody></table>';}
function busy(value){$('load').disabled=value;$('run').disabled=value;$('input').disabled=value;$('stage').disabled=value;}
function dirty(){ $('results').hidden=true;$('chain-results').hidden=true;$('optimization-results').hidden=true;if(download){URL.revokeObjectURL(download);download=null;}for(const id of ['download','chain-download','optimization-download'])$(id).removeAttribute('href'); }
async function load(){busy(true);dirty();try{const filename=({chains:'example-chains.json',optimization:'example-optimization.json'})[$('stage').value]||'example.json';const response=await fetch('/physical-input/'+filename);if(!response.ok)throw Error('示例读取失败');$('input').value=JSON.stringify(await response.json(),null,2);$('status').className='';$('status').textContent='示例已加载，尚未开始推理。';}catch(e){$('status').className='error';$('status').textContent=e.message;}finally{busy(false);}}
$('stage').onchange=load;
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
$('input').oninput=()=>{dirty();$('status').textContent='输入已修改，请重新推理与核验。';};$('load').onclick=load;
$('run').onclick=async()=>{busy(true);dirty();$('status').className='';$('status').textContent='正在进行实际OWL推理及独立输入重放核验…';try{
 const endpoint=({chains:'chains',optimization:'optimize'})[$('stage').value]||'preview';
 const response=await fetch('/physical-input/api/'+endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:$('input').value});
 const data=await response.json();if(!response.ok)throw Error(data.error||'推理失败');const r=data.result;
 if($('stage').value==='chains'){renderChains(data);return;}
 if($('stage').value==='optimization'){renderOptimization(data);return;}
 $('summary').textContent=r.input_snapshot.equipment.length+'台物理装备，生成'+r.role_entries.length+'个角色候选，形成'+r.assignments.length+'项任务能力匹配。核验：'+(data.verification.status==='passed'?'通过':'未通过')+'。';
 $('candidates').innerHTML=table(['物理装备','候选角色','已推得能力URI','引用任务'],r.role_entries.map(e=>[e.physical_id,roles[e.role],e.proven_capabilities.join('；'),e.task_references.map(t=>t.task).join('、')]));
 $('coverage').innerHTML=table(['任务','物理装备','角色需求','状态','未证实能力／阻塞原因'],r.capability_coverage.map(e=>[e.task,e.physical_id,roles[e.role],states[e.status],e.unproven_capabilities.concat(e.blocking_reasons).join('；')]));
 $('resources').innerHTML=table(['物理装备','关联角色候选数','共享容量','共享库存','后续状态'],r.physical_resource_proposals.map(e=>[e.physical_id,e.artifacts.length,e.capacity,e.consumable?e.inventory:'非消耗型','执行适配待接入']));
 $('evidence').textContent=JSON.stringify({ontology_audit:r.ontology_audit,task_requirements:r.requirements,owl_reasoning:r.owl_reasoning,verification:data.verification,diagnostics:r.diagnostics},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('download').href=download;$('results').hidden=false;$('status').textContent='角色候选草稿生成并核验完成；尚未进行成链和选网。';
 }catch(e){$('status').className='error';$('status').textContent=e.message;}finally{busy(false);}};
load();
