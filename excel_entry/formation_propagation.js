// Read a single accepted scan point. No fitting, interpolation or FDNA recalculation.
(function(root){'use strict';
function state(data,task,model,group,sourceRole,se){
 if(!['insight','coordination'].includes(sourceRole))throw Error('请选择侦察或决策产出作为干预起点');
 const index=data.curves.grid_x.indexOf(se);if(index<0)throw Error('该SE没有已核验扫描点');
 const nodes=['insight','coordination','manifestation'].map(role=>data.nodes.find(n=>n.task===task&&n.role===role));
 if(nodes.some(n=>!n))throw Error('任务产出节点不完整');
 const rows=data.curves.series.filter(r=>r.task_id===task&&r.model===model&&r.group===group);
 const r=rows.find(s=>s.source_role==='insight'),d=rows.find(s=>s.source_role==='coordination');
 if(!r||!d||Math.abs(r.baseline_target-d.baseline_target)>1e-8)throw Error('扫描基准不一致');
 const selected=sourceRole==='insight'?r:d;
 const middle=sourceRole==='insight'?r.intermediate_outputs[nodes[1].id]?.[index]:se;
 const baseline=[r.baseline_source,d.baseline_source,r.baseline_target];
 const current=[sourceRole==='insight'?se:r.baseline_source,middle,selected.grid_y[index]];
 if([...baseline,...current].some(v=>typeof v!=='number'||!Number.isFinite(v)))throw Error('缺少对应节点的已核验效能值');
 return{sourceRole,se,supported:selected.inside_affected_training_support[index],
  nodes:nodes.map((node,i)=>({id:node.id,member:node.member,role:node.role,baseline:baseline[i],current:current[i],
    delta:current[i]-baseline[i],isSource:node.role===sourceRole,affected:sourceRole==='insight'||i>0,
    outsideRange:current[i]<0||current[i]>100})),suspendedIncoming:sourceRole==='coordination'};
}
function diagram(view,members){
 const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const number=v=>v.toFixed(2),colors=['#5f8c70','#7593a7','#ba9564'],names=['侦察产出 R','决策产出 D','执行产出 A'];
 let svg='<defs><marker id="prop-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L7 4 L0 8" fill="#9aae88"/></marker></defs>';
 for(let i=0;i<2;i++){const suspended=i===0&&view.suspendedIncoming;
  svg+=`<path d="M${30+i*340+260} 125 H${30+(i+1)*340-12}" fill="none" stroke="${suspended?'#cdd5c7':'#9aae88'}" stroke-width="2" ${suspended?'stroke-dasharray="5 5"':''} marker-end="url(#prop-arrow)"/><text x="${330+i*340}" y="105" text-anchor="middle" font-size="10" fill="#91a084">${suspended?'本次暂停':'供给'}</text>`;
 }
 view.nodes.forEach((node,i)=>{const x=30+i*340,color=colors[i],delta=node.delta,change=Math.abs(delta)<1e-8?'与基准相同':(delta>0?'＋':'−')+number(Math.abs(delta));
  const label=node.isSource?'指定起点':node.affected?'模型响应':'保持基准';
  const bar=Math.max(0,Math.min(100,node.current))*2.12;
  svg+=`<g class="prop-node" data-role="${esc(node.role)}" data-value="${node.current}" data-baseline="${node.baseline}"><rect x="${x}" y="29" width="260" height="191" rx="9" fill="${node.isSource?'#f5f0e4':'#f8faf5'}" stroke="${node.isSource?'#bda474':color}" stroke-width="${node.isSource?'1.8':'1'}"/><text x="${x+20}" y="53" font-size="12" fill="${color}">${names[i]}</text><text x="${x+239}" y="53" text-anchor="end" font-size="10" fill="#94a087">${label}</text><text x="${x+20}" y="78" font-size="12" fill="#5c7450">${esc(members[node.member].name)}</text><text x="${x+20}" y="103" font-size="10" fill="#9aa78e">基准 SE ${number(node.baseline)}</text><text x="${x+20}" y="143" font-size="31" fill="${node.outsideRange?'#a56c55':'#4f6e40'}">${number(node.current)}</text><text x="${x+232}" y="141" text-anchor="end" font-size="11" fill="#94a284">当前 SE</text><rect x="${x+20}" y="160" width="212" height="5" rx="2" fill="#e3e9da"/><rect x="${x+20}" y="160" width="${bar}" height="5" rx="2" fill="${color}"/><text x="${x+20}" y="193" font-size="11" fill="${delta<0?'#a07e5a':'#769162'}">${change}</text><text x="${x+239}" y="193" text-anchor="end" font-size="10" fill="#a39178">${node.outsideRange?'超出SE范围':'相对基准'}</text></g>`;
 });
 return'<svg viewBox="0 0 1000 246" aria-label="当前任务R到D到A的基准与干预后效能传播">'+svg+'</svg>';
}
root.FormationPropagation={state,diagram};if(typeof module!=='undefined'&&module.exports)module.exports={state,diagram};
})(globalThis);
