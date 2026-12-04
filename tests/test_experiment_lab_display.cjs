'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('excel_entry/experiment_lab.js','utf8');
const elements=new Map();
function element(id){if(!elements.has(id))elements.set(id,{innerHTML:'',textContent:'',value:'',classList:{toggle(){}},showModal(){},querySelectorAll(){return []}});return elements.get(id);}
const context=vm.createContext({document:{getElementById:element},ExperimentGraph:{memberLabel:(_,id)=>id,mount:()=>({})}});
vm.runInContext(source.slice(0,source.indexOf("\ndocument.querySelectorAll('.nav')")),context);
vm.runInContext(`
data={members:[{id:'R-Analysis',role:'coordination',attributes:{analysis_error:{value:.01,unit:'1'}},activity_metrics:{},available:true,capacity:1,cooldown_s:0}],tasks:[],candidates:[],selected:[],network:{makespan_s:17,cost_per_execution:28,score:.7},verification:{status:'passed'},origin:'test',source_hash:'abc'};
memberChanges={'R-Analysis':{analysis_error:.2}};
showMemberBase('R-Analysis');
`,context);
assert.match(element('detail-body').innerHTML,/修改待计算/);
assert.match(element('detail-body').innerHTML,/<small>解析误差<\/small>0.2/);
vm.runInContext(`data.members[0].attributes.analysis_error.value=.2;showMemberBase('R-Analysis');`,context);
assert.doesNotMatch(element('detail-body').innerHTML,/修改待计算/);
assert.match(element('detail-body').innerHTML,/<small>解析误差<\/small>0.2/);
vm.runInContext(`renderInputs=()=>{};renderTaskCoverage=()=>{};explore=()=>{};render();`,context);
assert.match(element('open-member-analysis').href,/normal_job=planning_observatory$/);
vm.runInContext(`data.scenario='precision';render();`,context);
assert.match(element('open-member-analysis').href,/normal_job=planning_precision$/);
vm.runInContext(`data.job_id='a'.repeat(32);render();data.job_id=null;`,context);
assert.match(element('open-member-analysis').href,/normal_job=a{32}$/);
assert.match(element('metrics').innerHTML,/整网完成时间/);
assert.match(element('metrics').innerHTML,/17 s/);
assert.match(element('metrics').innerHTML,/28,000 模拟元/);
vm.runInContext(`data.network=null;render();`,context);
assert.doesNotMatch(element('metrics').innerHTML,/17 s/);
vm.runInContext(`
data.members[0].attributes.analysis_error.value=.01;
data.members[0].reasoning={rules:[{class_uri:'PrecisionProcessor',capability:'PrimaryChannel',conditions:[{field:'analysis_error',op:'le',expected:.02,actual:{value:.01,unit:'1'}}]}]};
memberChanges={'R-Analysis':{analysis_error:.2}};
globalThis.pendingReasoning=memberReasoningView(data.members[0]);
`,context);
assert.match(context.pendingReasoning,/输入：0.2/);
assert.match(context.pendingReasoning,/≤ 0.02/);
assert.match(context.pendingReasoning,/待重新推理/);
assert.doesNotMatch(context.pendingReasoning,/输入：0.01|已推得：/);
vm.runInContext(`
data.members[0].attributes.analysis_error.value=.2;
data.members[0].reasoning.evaluated_rules=data.members[0].reasoning.rules.map(r=>({...r,entailed:false}));
globalThis.calculatedReasoning=memberReasoningView(data.members[0]);
`,context);
assert.match(context.calculatedReasoning,/输入：0.2/);
assert.match(context.calculatedReasoning,/本次未推得/);
assert.doesNotMatch(context.calculatedReasoning,/待重新推理|输入：0.01|已推得：/);
const recoveryJson=require('child_process').execFileSync(process.env.PYTHON||'.venv/Scripts/python.exe',[
 '-B','-c',"from zipfile import ZipFile;import sys;sys.stdout.buffer.write(ZipFile('docs/experiment-lab-evidence/4986514f6835462dade56ce98130a0a5/run.zip').read('report.json'))"
],{maxBuffer:64*1024*1024});
const archivedRecovery=JSON.parse(recoveryJson);
const recoveryFixture={recovery:archivedRecovery.ranked_plans};
context.fixture=recoveryFixture;
for(const plan of archivedRecovery.ranked_plans){
 for(const [id,t] of Object.entries(plan.network.tasks)){
  context.timelineTask=t;context.timelineId=id;
  const rendered=vm.runInContext('recoveryTaskTimeline(timelineId,timelineTask,35,17)',context);
  for(const stage of t.stages){assert.ok(rendered.includes(`${stage.start_ms/1000}–${stage.end_ms/1000} 秒`));}
  assert.match(rendered,/recovery-axis/);assert.match(rendered,/第17秒发现故障/);
 }
}
const normalForGraph={members:[],candidates:[],selected:Object.entries(archivedRecovery.ranked_plans[0].network.tasks).map(([task,t])=>({task,id:t.original_candidate_id,stages:t.stages.map((s,i)=>({activity:['observe','decide','act'][i],members:[task==='job-T14'&&i===1?'D101':task==='job-T14'&&i===2?'A68':s.member]}))}))};
context.normalForGraph=normalForGraph;
const frozenNormal=JSON.stringify(normalForGraph);
const recoveredView=vm.runInContext('recoveryGraphData(fixture,normalForGraph)',context);
const t14=recoveredView.selected.find(c=>c.task==='job-T14');
assert.deepEqual(Array.from(t14.stages,s=>s.members[0]),['R95','D33','A23']);
assert.equal(t14.stages[0].recovery_status,'保留已完成工作');assert.equal(t14.stages[1].recovery_status,'替换执行');
assert.equal(t14.stages[1].start_s,17.2);assert.equal(t14.stages[2].end_s,30.4);
assert.equal(JSON.stringify(normalForGraph),frozenNormal);
assert.equal(vm.runInContext('recoveryGraphData({recovery:[]},normalForGraph)',context),null);
const graph=require('../excel_entry/experiment_graph.js').model(recoveredView);
assert.equal(graph.nodes.filter(n=>n.kind!=='task').length,9);
assert.equal(graph.nodes.find(n=>n.task==='job-T14'&&n.stage===2).end,30.4);
const comparison=vm.runInContext('recoveryComparison(fixture)',context);
assert.match(comparison,/第1名/);assert.match(comparison,/第2名/);assert.match(comparison,/第3名/);
assert.match(comparison,/30.4 秒/);assert.match(comparison,/25,400 模拟元/);assert.match(comparison,/11.9 秒/);
const html=fs.readFileSync('excel_entry/experiment_lab.html','utf8');
assert.doesNotMatch(html,/id="recover"/);
// Exercise the actual shared-button dispatch with a stubbed execution endpoint.
const ui=vm.createContext({document:{getElementById:element,querySelectorAll:()=>[]},ExperimentGraph:{}});
vm.runInContext(source.replace(/load\('planning'\);\s*$/,''),ui);
vm.runInContext(`mode='primary';primaryData={job_id:'baseline',cost_display:{scale:1000}};weights=()=>({time:.3,accuracy:.3,cost:.4});run=(p,isRecovery)=>{globalThis.submitted={p,isRecovery};};selectedMemberRoles=()=>[];`,ui);
element('calculation-target').value='recovery';element('failed').value='A68';
for(const [id,value] of [['fault-time','17'],['switch-time','0.2'],['switch-cost','500']]){element(id).value=value;element(id).checkValidity=()=>true;}
element('run').onclick();
assert.equal(ui.submitted.p.mode,'recovery');assert.equal(ui.submitted.p.observed_at_s,17);assert.equal(ui.submitted.p.switch_cost,.5);assert.equal(ui.submitted.isRecovery,true);
element('calculation-target').value='normal';element('run').onclick();assert.equal(ui.submitted.p.mode,'primary');
console.log('Passed: pending vs calculated member attributes; planning network time/cost; no stale time without a network.');
