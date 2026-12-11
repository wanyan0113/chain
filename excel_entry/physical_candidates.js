'use strict';
const $=id=>document.getElementById(id),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles={insight:'侦察候选',coordination:'决策候选',manifestation:'打击候选'};
const states={capability_evidence_only:'能力证据已匹配，业务筛选待做',unproven:'未推得所需能力，非已证明不具备',blocked:'存在阻塞条件'};
let download=null;
function table(headers,rows){return '<table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(cell=>'<td>'+esc(cell)+'</td>').join('')+'</tr>').join('')+'</tbody></table>';}
function busy(value){$('load').disabled=value;$('run').disabled=value;$('input').disabled=value;$('stage').disabled=value;}
function dirty(){ $('results').hidden=true;$('chain-results').hidden=true;if(download){URL.revokeObjectURL(download);download=null;}$('download').removeAttribute('href');$('chain-download').removeAttribute('href'); }
async function load(){busy(true);dirty();try{const response=await fetch('/physical-input/'+($('stage').value==='chains'?'example-chains.json':'example.json'));if(!response.ok)throw Error('示例读取失败');$('input').value=JSON.stringify(await response.json(),null,2);$('status').className='';$('status').textContent='示例已加载，尚未开始推理。';}catch(e){$('status').className='error';$('status').textContent=e.message;}finally{busy(false);}}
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
$('input').oninput=()=>{dirty();$('status').textContent='输入已修改，请重新推理与核验。';};$('load').onclick=load;
$('run').onclick=async()=>{busy(true);dirty();$('status').className='';$('status').textContent='正在进行实际OWL推理及独立输入重放核验…';try{
 const response=await fetch('/physical-input/api/'+($('stage').value==='chains'?'chains':'preview'),{method:'POST',headers:{'Content-Type':'application/json'},body:$('input').value});
 const data=await response.json();if(!response.ok)throw Error(data.error||'推理失败');const r=data.result;
 if($('stage').value==='chains'){renderChains(data);return;}
 $('summary').textContent=r.input_snapshot.equipment.length+'台物理装备，生成'+r.role_entries.length+'个角色候选，形成'+r.assignments.length+'项任务能力匹配。核验：'+(data.verification.status==='passed'?'通过':'未通过')+'。';
 $('candidates').innerHTML=table(['物理装备','候选角色','已推得能力URI','引用任务'],r.role_entries.map(e=>[e.physical_id,roles[e.role],e.proven_capabilities.join('；'),e.task_references.map(t=>t.task).join('、')]));
 $('coverage').innerHTML=table(['任务','物理装备','角色需求','状态','未证实能力／阻塞原因'],r.capability_coverage.map(e=>[e.task,e.physical_id,roles[e.role],states[e.status],e.unproven_capabilities.concat(e.blocking_reasons).join('；')]));
 $('resources').innerHTML=table(['物理装备','关联角色候选数','共享容量','共享库存','后续状态'],r.physical_resource_proposals.map(e=>[e.physical_id,e.artifacts.length,e.capacity,e.consumable?e.inventory:'非消耗型','执行适配待接入']));
 $('evidence').textContent=JSON.stringify({ontology_audit:r.ontology_audit,task_requirements:r.requirements,owl_reasoning:r.owl_reasoning,verification:data.verification,diagnostics:r.diagnostics},null,2);
 download=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));$('download').href=download;$('results').hidden=false;$('status').textContent='角色候选草稿生成并核验完成；尚未进行成链和选网。';
 }catch(e){$('status').className='error';$('status').textContent=e.message;}finally{busy(false);}};
load();
