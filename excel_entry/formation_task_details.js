(function(root){'use strict';
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const n=v=>typeof v==='number'?v.toLocaleString('zh-CN',{maximumFractionDigits:5}):String(v??'未登记');
const quantity=v=>v&&typeof v==='object'&&'value'in v?n(v.value)+(v.unit&&v.unit!=='1'?' '+v.unit:''):n(v);
const activity={observe:'侦察',decide:'决策',act:'执行',assess:'评估'};
const predicate={observed:'侦察完成',decided:'决策完成',completed:'任务完成'};
const flag=v=>v===true?'通过':v===false?'不通过':'待确认';
function goal(g){if(g?.test){const t=g.test;return(predicate[t.fact?.predicate]||t.fact?.predicate||'目标条件')+' '+({'eq':'＝','ge':'≥','le':'≤'}[t.op]||t.op)+' '+(t.value===true?'是':t.value===false?'否':n(t.value));}if(g?.all)return g.all.map(goal).join(' 且 ');if(g?.any)return g.any.map(goal).join(' 或 ');return'查看原始任务声明';}
function render(data,taskId,scope){
 const task=data.tasks.find(t=>t.id===taskId),$=id=>document.getElementById(id);
 const facts=[['任务编号',task.id],['目标编号',task.target],['开始时间',task.start_s==null?'未登记':n(task.start_s)+' s'],...Object.entries(task.attributes).map(([k,v])=>[k==='target_type'?'目标类型':k,v==='moonwell'?'本例模拟目标':quantity(v)])];
 $('task-attributes').innerHTML=facts.map(([k,v])=>`<div class="fact"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
 $('task-requirements').innerHTML=`<h3>完成目标</h3><p class="goal-value">${esc(goal(task.goal))}</p><h3>要求的活动</h3><div class="activity-steps">${(task.required_activities||[]).map(a=>`<span>${esc(activity[a]||a)}</span>`).join('<i>→</i>')}</div><h3>规划初始状态</h3><div class="initial-facts">${(task.initial_state||[]).map(s=>`<span>${esc(predicate[s.fact.predicate]||s.fact.predicate)}<b>${s.value===true?'已完成':s.value===false?'未完成':'未声明'}</b></span>`).join('')}</div>`;
 const selected=new Set(task.selected.steps.flatMap(s=>s.members));const rows=(task.contexts||[]).filter(c=>scope==='all'||selected.has(c.artifact));
 const columns=['成员','匹配关系','边界核对','上下文质量','最低质量','上下文耗时','环节耗时上限','能耗'];
 $('task-contexts').innerHTML='<table><thead><tr>'+columns.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(c=>{const a=c.attributes,m=data.members[c.artifact];return'<tr>'+[`<b>${esc(m.name)}</b><small class="context-member-role">${esc(m.role)}成员</small>`,a.source_relation===true?'匹配':a.source_relation===false?'不匹配':'待确认',flag(a.source_bound_passed),quantity(a.quality),quantity(a.minimum_quality),quantity(a.duration),quantity(a.max_duration),quantity(a.energy)].map((v,i)=>'<td>'+(i===0?v:esc(v))+'</td>').join('')+'</tr>';}).join('')+'</tbody></table><p class="micro">'+rows.length+'条登记 · '+(scope==='all'?'包括未匹配成员':'当前联合所选成员')+'</p>';
}
root.FormationTaskDetails={render};
})(globalThis);
