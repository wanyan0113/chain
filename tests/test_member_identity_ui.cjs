// Real archived/recomputed results; a small DOM stub exercises rendering and
// request construction, not layout or real browser click behavior.
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const graph=require('../excel_entry/experiment_graph.js');
const folder=process.argv[2];
const cache=new Map();
const read=name=>{
 if(folder)return JSON.parse(fs.readFileSync(`${folder}/${name}.json`,'utf8'));
 if(cache.has(name))return JSON.parse(JSON.stringify(cache.get(name)));
 const script=name==='baseline'?"from excel_entry.experiment_lab import baseline;import json;print(json.dumps(baseline('primary')))":
  "from excel_entry.experiment_lab import summarize;from zipfile import ZipFile;import json;print(json.dumps(summarize(json.loads(ZipFile('docs/experiment-lab-evidence/4986514f6835462dade56ce98130a0a5/run.zip').read('report.json')),'recovery','fixed archive')))";
 const value=JSON.parse(require('child_process').execFileSync(process.env.PYTHON||'.venv/Scripts/python.exe',['-B','-c',script],{maxBuffer:32*1024*1024}));cache.set(name,value);return JSON.parse(JSON.stringify(value));
};
const elements=new Map();
function el(id){if(!elements.has(id))elements.set(id,{id,value:({'wt':30,'wa':30,'wc':40,'task-select':'job-T14','member-role':'all','switch-cost':'500','switch-time':'0.2','fault-time':'17'}[id]??''),innerHTML:'',textContent:'',dataset:{},selectedOptions:[],classList:{toggle(){}},querySelector(){return null},querySelectorAll(){return []},checkValidity(){return true},addEventListener(){},insertAdjacentHTML(_,s){this.innerHTML+=s},showModal(){},close(){},remove(){},before(x){elements.set(x.id,x)}});return elements.get(id)}
const ctx={document:{getElementById:el,querySelectorAll(){return []},querySelector(){return null},createElement:el},ExperimentGraph:graph,console,URL,Blob,setTimeout,clearTimeout};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('excel_entry/experiment_lab.js','utf8').replace(/load\('planning'\);\s*$/,''),ctx);
const evaluate=s=>vm.runInContext(s,ctx);
function show(name){ctx.fixture=read(name);evaluate("mode='primary';data=fixture;settings();fillSettings(data);render();");return ctx.fixture}
const base=show('baseline');
const raw=JSON.parse(fs.readFileSync('formation_generator/selected_small_case/network_n15_t3_seed770000.json','utf8'));
assert.equal(graph.memberGroups(base).length,15);
assert.equal(raw.units.filter(u=>Object.keys(u.nodes).length>1).length,6);
for(const u of raw.units){for(const id of Object.values(u.nodes))assert.equal(graph.memberLabel(base,id),'成员#'+u.uid)}
const nodes=graph.model(base).nodes;
assert.equal(nodes.filter(n=>n.kind!=='task').length,9);
const t14=base.selected.find(c=>c.task==='job-T14');
assert.equal(nodes.find(n=>n.candidate===t14.id&&n.stage===1).label,'成员#201（D101）');
assert.equal(nodes.find(n=>n.candidate===t14.id&&n.stage===2).label,'成员#201（A68）');
assert.match(el('member-count').innerHTML,/13.*15.*19.*22/);
assert.match(el('failed').innerHTML,/成员#201（D101 \/ A68）/);
assert.equal((el('failed').innerHTML.match(/成员#201/g)||[]).length,1);
assert.match(el('disabled').innerHTML,/成员#33（R33 \/ D33 \/ C33）/);
el('disabled').selectedOptions=[{value:'D101'},{value:'R178'}];
const disabled=JSON.parse(evaluate("JSON.stringify(selectedMemberRoles('disabled'))"));
assert.deepEqual(disabled,['D101','A68','R178','A112']);
for(const c of base.selected){for(let i=0;i<c.stages.length;i++){
 ctx.cid=c.id;ctx.index=i;evaluate('showStage(cid,index)');
 assert.match(el('detail-body').innerHTML,/成员#/);
 for(const option of base.standby?.find(b=>b.task_id===c.task&&b.stage_index===i)?.standby||[])
  assert.ok(el('detail-body').innerHTML.includes(graph.memberLabel(base,option.artifact)));
}}
for(const m of base.members){ctx.mid=m.id;evaluate('showMember(mid)');assert.match(el('detail-title').textContent,/成员#/)}
evaluate("tab='candidates';explore();");assert.match(el('explorer').innerHTML,/成员#201/);
for(const name of ['time_weight','cost_weight','disable_201']){
 if(!folder||!fs.existsSync(`${folder}/${name}.json`))continue;
 const d=show(name);for(const c of d.selected)for(const s of c.stages)for(const id of s.members)assert.ok(el('network-list').innerHTML.includes(graph.memberLabel(d,id)));
 if(name==='disable_201'){
  assert.match(el('member-count').innerHTML,/12.*15.*17.*22/);
  for(const id of ['D101','A68']){assert.equal(d.members.find(m=>m.id===id).available,false);assert.ok(!d.selected.some(c=>c.stages.some(s=>s.members.includes(id))))}
 }
}
for(const name of ['fault_201','fault_33','weighted_fault']){
 if(folder?!fs.existsSync(`${folder}/${name}.json`):name!=='fault_201')continue;
 show(name==='weighted_fault'?'time_weight':'baseline');ctx.fixtureRecovery=read(name);evaluate('recovery=fixtureRecovery;renderRecovery();');
 assert.match(el('recovery').innerHTML,/成员#/);
 const roleIds=ctx.fixtureRecovery.failed;
 assert.ok(roleIds.includes(name==='fault_33'?'R33':'D101'));
 assert.ok(roleIds.includes(name==='fault_33'?'C33':'A68'));
}
show(folder?'time_weight':'baseline');evaluate('run=(payload,isRecovery)=>{globalThis.sent={payload,isRecovery}}');
el('failed').value='D101';el('wt-number').value='80';el('wa-number').value='10';el('wc-number').value='10';el('calculation-target').value='recovery';el('run').onclick();
assert.equal(ctx.sent.payload.normal_job,ctx.fixture.job_id||'baseline');
assert.equal(ctx.sent.payload.switch_cost,.5);
assert.equal(ctx.sent.payload.weights.time,.8);
assert.deepEqual(Array.from(ctx.sent.payload.failed),['D101']);
ctx.URL={createObjectURL(blob){ctx.exportBlob=blob;return 'blob:test'},revokeObjectURL(){}};
el('a').click=()=>{};el('export').onclick();
ctx.exportBlob.text().then(text=>{
 const exported=JSON.parse(text);const entry=exported.member_identity.find(g=>g.physical_id==='physical-201');
 assert.deepEqual(entry.role_ids,['D101','A68']);assert.equal(exported.normal.job_id,ctx.fixture.job_id);
 console.log('Identity UI: member grouping, baseline, standby, archived recovery, export and weighted request binding passed (DOM stub). Extra rerun cases are checked only when an explicit fixture directory is supplied.');
});
