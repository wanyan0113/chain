'use strict';
const $=id=>document.getElementById(id),modes=()=>[...document.querySelectorAll('[name="input-mode"]')],mode=()=>modes().find(n=>n.checked).value;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const table=(headers,rows)=>'<table><thead><tr>'+headers.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(c=>'<td>'+esc(c)+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
const labels={equipment_only:'只输入装备，程序生成成员',equipment_components:'装备公共属性与功能组件，推理生成成员',equipment_members:'输入装备和已划分的成员'},roles={insight:'侦察',coordination:'决策',manifestation:'打击'};
let epoch=0;
function busy(value){for(const n of [...modes(),$('operation'),$('input'),$('load'),$('run')])n.disabled=value;}
function clear(){epoch++;$('results').hidden=true;for(const id of ['download','native-download']){$(id).removeAttribute('href');$(id).hidden=true;}}
function configure(){
 const automatic=mode()!=='equipment_members',components=mode()==='equipment_components';
 $('operation').innerHTML=(automatic?'<option value="preview">预览自动生成的成员</option>':'')+'<option value="chains">生成可行链</option><option value="optimization">评分与联合选网</option>';
 $('operation').value='optimization';
 $('mode-description').textContent=automatic?'由任务需求和装备能力证据生成成员候选，再进行筛选和选网。':'使用你提供的成员划分，不再自动生成成员；继续核验能力并进行原有筛选和选网。';
 $('input-heading').textContent=automatic?'2. 输入唯一物理装备及任务':'2. 输入装备登记及已划分成员';
 $('input-help').textContent=automatic?'默认示例为自动成员生成小案例，包含装备属性、任务及计算条件。每台装备登记一次。':'equipment登记装备身份与状态；scene.artifacts填写已有成员及属性、physical_id归属，其他流程、指标和关系沿用原格式。示例为原十五案例的显式正常模拟基准。';
 if(components){$('input-heading').textContent='2. 输入装备公共属性与功能组件';$('input-help').textContent='装备attributes为公共属性；components各自登记属性与状态，不预填角色。活动指标引用组件ID，通信声明引用物理装备ID。示例是模拟布尔属性案例，不代表实测能力验证。';}
}
async function load(){
 clear();const current=epoch,selectedMode=mode(),operation=$('operation').value;busy(true);$('input').value='';$('status').className='';$('status').textContent='正在加载当前输入方式…';
 try{const response=await fetch('/physical-input/entry-example/'+selectedMode+'/'+operation+'.json');if(!response.ok)throw Error('示例读取失败');const data=await response.json();if(current!==epoch)return;$('input').value=JSON.stringify(data,null,2);$('status').textContent='已加载“'+labels[selectedMode]+'”；尚未运行。';}
 catch(e){if(current===epoch){$('status').className='error';$('status').textContent=e.message;}}finally{if(current===epoch)busy(false);}
}
for(const n of modes())n.onchange=()=>{configure();return load();};$('operation').onchange=load;$('load').onclick=load;
$('input').oninput=()=>{clear();$('status').textContent='输入已修改，请重新运行当前方式。';};
$('run').onclick=async()=>{
 clear();const current=epoch,inputMode=mode(),operation=$('operation').value;busy(true);$('status').className='';$('status').textContent='正在处理“'+labels[inputMode]+'”并核验…';
 try{
  const raw=$('input').value;JSON.parse(raw);
  const body='{"format_version":"planning-input-1.0","input_mode":'+JSON.stringify(inputMode)+',"operation":'+JSON.stringify(operation)+',"data":'+raw+'}';
  const response=await fetch('/physical-input/api/entry',{method:'POST',headers:{'Content-Type':'application/json'},body}),data=await response.json();if(current!==epoch)return;if(!response.ok)throw Error(data.error||'运行失败');
  const r=data.result;if(r.input_mode!==inputMode||r.operation!==operation)throw Error('结果与当前选择不一致');
  const state={draft:'成员候选预览完成',selected:'求解器报告候选集内最优方案',feasible:'已找到可行方案，最优性未证',feasible_networks:'可行链及资源可行组合已生成',blocked:'评分条件待补充',blocked_source:'成链条件待补充',blocked_missing_execution_inputs:'执行条件待补充',no_feasible_network:'本次候选集内无可行网',no_feasible_network_in_bounds:'声明范围内无资源可行网',no_feasible_chain_in_bounds:'声明范围内无可行链',feasible_chains_timing_unverified:'已有候选链，时序尚未核验',undetermined:'搜索尚未确定结果'};
  $('summary').textContent=(state[r.status]||r.status)+'；'+r.chains.length+'条完整候选链，'+r.feasible_networks+'组资源可行组合；核验'+(data.verification.status==='passed'?'通过':'未通过')+'。'+(r.network?' 分数 '+r.network.score.toFixed(10)+'，完成跨度 '+r.network.makespan_s+' 秒。':'');
  $('result-mode').textContent='本轮输入方式：'+labels[r.input_mode]+'。'+(r.automatic_member_generation?'成员由本轮能力证据生成。':'保留本轮提供的成员ID、角色及属性，未调用自动成员生成。');
  $('members').innerHTML=table(['成员ID','角色','来源组件','所属装备','当前可用设置'],r.members.map(m=>[m.id,roles[m.role]||m.role,m.component_id||'—',m.physical_id,m.enabled?'可用':'不可用']));
  const path=c=>c.members.map(s=>s.activity+'：'+s.ids.join('＋')).join(' → '),n=v=>typeof v==='number'?v.toFixed(6):'—';
  $('selected').innerHTML=table(['任务','选中成员链','物理装备','链分数'],r.chains.filter(c=>c.selected).map(c=>[c.task,path(c),c.members.map(s=>s.physical.join('＋')).join(' → '),n(c.score)]));
  $('chains').innerHTML=table(['任务','成员链','完成时间','链分数'],r.chains.map(c=>[c.task,path(c),c.end_s??'—',n(c.score)]));
  $('standby-section').hidden=!r.standby.length;
  $('standby').innerHTML=table(['任务','活动','主用成员','静态备用成员','检查范围'],r.standby.map(s=>[s.task,s.activity,s.primary,s.choices.map(b=>b.rank+'：'+b.id+'（'+b.physical_id+'）').join('；')||'无已列出的可行备用',s.complete?'本次范围已检查':'预算内部分检查']));
  $('details').textContent=JSON.stringify({输入方式:r.input_mode,操作:r.operation,输入摘要:r.input_sha256,结果摘要:r.result_sha256,最优性:r.optimality,缺失或未证实依据:r.diagnostics,核验:data.verification},null,2);
  $('download').href=data.download_url;$('download').hidden=false;
  if(data.native_download_url){$('native-download').href=data.native_download_url;$('native-download').textContent=operation==='optimization'?'下载选网原格式报告':'下载可行链原格式报告';$('native-download').hidden=false;}
  $('results').hidden=false;$('status').textContent='本轮计算完成，已记录所选输入方式。';
 }catch(e){if(current===epoch){$('status').className='error';$('status').textContent=e.message;}}finally{if(current===epoch)busy(false);}
};
configure();load();
