// Actual isolated headless Edge QA; built-in Node APIs, no user browser profile.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
const options={};for(let i=2;i<process.argv.length;i+=2)options[process.argv[i]]=process.argv[i+1];
for(const k of ['--browser','--profile','--output-dir','--url'])assert(options[k],`Missing ${k}`);
const base=new URL(options['--url']);assert.equal(base.hostname,'127.0.0.1');
const output=path.resolve(options['--output-dir']),profile=path.resolve(options['--profile']);
assert(output!==profile&&!output.startsWith(profile+path.sep)&&!profile.startsWith(output+path.sep));
for(const directory of [output,profile]){try{assert.equal((await fs.readdir(directory)).length,0,'Use new/empty QA paths');}catch(e){if(e.code!=='ENOENT')throw e;}await fs.mkdir(directory,{recursive:true});}
const child=spawn(options['--browser'],['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-background-networking',
  '--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
let endpoint='',stderr='';child.stderr.on('data',b=>{stderr+=String(b);const match=stderr.match(/DevTools listening on (ws:\/\/[^\s]+)/);if(match)endpoint=match[1];});
const sockets=[];
async function until(fn,label,timeout=30000){const end=Date.now()+timeout;while(Date.now()<end){const value=await fn();if(value)return value;await new Promise(r=>setTimeout(r,150));}throw Error('Timed out: '+label);}
async function connect(url){const ws=new WebSocket(url);await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});});sockets.push(ws);let id=0;const pending=new Map(),events=[];
  ws.addEventListener('message',event=>{const m=JSON.parse(event.data);if(!m.id){events.push(m);return;}const p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(Error(JSON.stringify(m.error))):p.resolve(m.result);}});
  return {events,send(method,params={}){return new Promise((resolve,reject)=>{const current=++id,timer=setTimeout(()=>{pending.delete(current);reject(Error('CDP timeout: '+method));},15000);pending.set(current,{resolve,reject,timer});ws.send(JSON.stringify({id:current,method,params}));});}};
}
async function evaluate(c,expression){const r=await c.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;}
async function snap(c,name){const r=await c.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await fs.writeFile(path.join(output,name),Buffer.from(r.data,'base64'));}
try{
  await until(()=>endpoint,'browser startup');const remote=new URL(endpoint);
  const targets=await fetch(`http://${remote.host}/json/list`).then(r=>r.json());const page=targets.find(t=>t.type==='page');assert(page);
  const c=await connect(page.webSocketDebuggerUrl);await c.send('Page.enable');await c.send('Runtime.enable');await c.send('Network.enable');
  await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
  await c.send('Page.navigate',{url:new URL('/#edge-analysis',base).href});
  await until(()=>evaluate(c,"document.querySelector('#panel-edge-analysis iframe')?.contentDocument?.querySelector('#run')?.disabled===false"),'workspace FDNA entry');
  assert.equal(await evaluate(c,"document.querySelector('#tab-edge-analysis').getAttribute('aria-selected')"),'true');
  await snap(c,'01_workspace.png');
  await c.send('Page.navigate',{url:new URL('/experiment-lab/edge-analysis',base).href});
  await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'initial example');
  await snap(c,'02_input_preview.png');
  assert.match(await evaluate(c,"document.querySelector('#binding').textContent"),/尚未运行/);
  assert.equal(c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST'&&e.params.request.url.endsWith('/api/run')).length,0,'Preview must not start a calculation');
  await evaluate(c,"document.querySelector('#run').click()");
  await until(async()=>{const text=await evaluate(c,"document.querySelector('#status').textContent");if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(text);return text.includes('分析及独立核验完成。');},'real worker calculation',60000);
  const first=await evaluate(c,"({job:new URLSearchParams(location.search).get('job'),rows:document.querySelectorAll('#edge-table tbody tr').length,audit:document.querySelector('#audit').textContent})");
  assert.equal(first.rows,6);assert.match(first.audit,/92 个状态/);
  await evaluate(c,"document.querySelector('#tab-structure').click();document.querySelector('#tab-structure').scrollIntoView({block:'start'});document.querySelector('button[data-structure-node]').click()");
  assert.equal(await evaluate(c,"document.querySelectorAll('#structure-table tbody tr').length"),6);
  assert.equal(await evaluate(c,"document.querySelectorAll('#network [data-selected-node=true]').length"),1);
  assert.match(await evaluate(c,"document.querySelector('#structure-detail').textContent"),/可达下游/);
  await until(()=>evaluate(c,"document.querySelector('#structure-chart').complete&&document.querySelector('#structure-chart').naturalWidth>0"),'unweighted structure chart');
  await snap(c,'11_structure_comparison.png');
  await evaluate(c,"document.querySelector('#structure-metric').value='closeness_in';document.querySelector('#structure-metric').dispatchEvent(new Event('change'));document.querySelector('#structure-fraction').value='0.5';document.querySelector('#structure-fraction').dispatchEvent(new Event('change'));document.querySelector('#structure-population').value='node_edge_common_rankings';document.querySelector('#structure-population').dispatchEvent(new Event('change'))");
  assert.equal(await evaluate(c,"document.querySelectorAll('#structure-table tbody tr').length"),6);
  await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#tab-nodes').scrollIntoView({block:'start'});document.querySelector('button[data-node-index]').click()");
  assert.equal(await evaluate(c,"document.querySelectorAll('#node-table tbody tr').length"),6);
  await until(()=>evaluate(c,"document.querySelectorAll('#node-detail tbody tr').length===2"),'node responses and downstream losses');
  await until(()=>evaluate(c,"document.querySelector('#node-chart').complete&&document.querySelector('#node-chart').naturalWidth>0"),'node ranking chart');
  await snap(c,'08_node_ranking.png');
  await evaluate(c,"document.querySelector('#node-fraction').value='0.5';document.querySelector('#node-fraction').dispatchEvent(new Event('change'));document.querySelector('#node-population').value='node_edge_common_rankings';document.querySelector('#node-population').dispatchEvent(new Event('change'))");
  assert.equal(await evaluate(c,"document.querySelectorAll('#node-table tbody tr').length"),6);
  await evaluate(c,"document.querySelector('#tab-edges').click()");
  await evaluate(c,"document.querySelector('#tab-edges').scrollIntoView({block:'start'});document.querySelector('button[data-edge]').click()");
  await until(()=>evaluate(c,"document.querySelectorAll('#edge-detail tbody tr').length===2"),'edge response and branch evidence');
  await snap(c,'03_edge_rank_and_evidence.png');
  await evaluate(c,"document.querySelector('#view-fraction').value='0.5';document.querySelector('#view-fraction').dispatchEvent(new Event('change'))");
  assert.equal(await evaluate(c,"document.querySelectorAll('#edge-table tbody tr').length"),6);
  await evaluate(c,"document.querySelector('#tab-paths').click();document.querySelector('button[data-path]').click()");
  await until(()=>evaluate(c,"document.querySelectorAll('#path-detail tbody tr').length===2"),'path finite response');
  await snap(c,'04_path_diagnostics.png');
  await evaluate(c,"document.querySelector('#tab-combinations').click()");
  assert.equal(await evaluate(c,"document.querySelectorAll('#pair-table tbody tr').length"),15);
  await until(()=>evaluate(c,"document.querySelector('#curves-chart').complete&&document.querySelector('#curves-chart').naturalWidth>0"),'actual chart loaded');
  await snap(c,'05_joint_loss.png');
  const downloads=await evaluate(c,"Promise.all(['download-json','download-zip'].map(async id=>{const r=await fetch(document.getElementById(id).href);const data=await r.arrayBuffer();return {id,status:r.status,size:data.byteLength,signature:[...new Uint8Array(data).slice(0,2)]};}))");
  assert(downloads.every(d=>d.status===200&&d.size>100));assert.deepEqual(downloads[1].signature,[80,75]);
  await evaluate(c,"document.querySelector('#combo-budget').value='1';document.querySelector('#combo-budget').dispatchEvent(new Event('input',{bubbles:true}))");
  assert.equal(await evaluate(c,"document.querySelector('#dirty').hidden"),false);
  assert.equal(await evaluate(c,"document.querySelector('#result-config').textContent.includes('\"combination_budget\": 2')"),true,'Old result config remains frozen');
  // Exercise real JSON file import through the visible controls.
  await evaluate(c,"document.querySelector('#import-panel').open=true;document.querySelector('#input-kind').value='direct';document.querySelector('#input-kind').dispatchEvent(new Event('change'))");
  const documentNode=(await c.send('DOM.getDocument')).root.nodeId;
  const inputNode=(await c.send('DOM.querySelector',{nodeId:documentNode,selector:'#input-file'})).nodeId;
  await c.send('DOM.setFileInputFiles',{nodeId:inputNode,files:[path.resolve('data/fdna/edge_path_analysis/input.json')]});
  await evaluate(c,"document.querySelector('#import').click()");
  await until(()=>evaluate(c,"document.querySelector('#status').textContent.includes('导入成功')"),'uploaded model preview');
  assert.equal(await evaluate(c,"document.querySelectorAll('#targets input[type=checkbox]:checked').length"),0,'Uploaded model cannot invent target weights');
  await evaluate(c,"document.querySelector('#run').click()");
  await until(()=>evaluate(c,"document.querySelector('#status').className==='error'"),'empty business targets rejected');
  assert.match(await evaluate(c,"document.querySelector('#status').textContent"),/请选择评价目标/);
  // A reload restores the completed job and its bound request without recomputing.
  await c.send('Page.navigate',{url:new URL('/experiment-lab/edge-analysis?job='+first.job,base).href});
  await until(()=>evaluate(c,"document.querySelector('#status')?.className==='success'"),'restore bound completed result');
  await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await evaluate(c,"document.querySelector('#tab-edges').scrollIntoView({block:'start'});document.querySelector('button[data-edge]').click()");
  await until(()=>evaluate(c,"document.querySelectorAll('#edge-detail tbody tr').length===2"),'mobile detail');
  const mobile=await evaluate(c,"({width:innerWidth,scrollWidth:document.documentElement.scrollWidth})");assert(mobile.scrollWidth<=mobile.width+1,'Mobile document must not overflow');
  await snap(c,'06_mobile.png');
  await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#tab-nodes').scrollIntoView({block:'start'});document.querySelector('button[data-node-index]').click()");
  await until(()=>evaluate(c,"document.querySelectorAll('#node-detail tbody tr').length===2"),'mobile node details');
  assert(await evaluate(c,"document.documentElement.scrollWidth<=innerWidth+1"),'Node detail must not overflow mobile page');
  await snap(c,'09_mobile_nodes.png');
  let fittedCheck=null;
  if(options['--fitted-dir']){
    await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
    await evaluate(c,"document.querySelector('#import-panel').open=true;document.querySelector('#input-kind').value='fitted';document.querySelector('#input-kind').dispatchEvent(new Event('change'))");
    const doc=(await c.send('DOM.getDocument')).root.nodeId;
    for(const [selector,name] of [['#input-file','report.json'],['#samples-file','samples.json'],['#config-file','config.json']]){
      const nodeId=(await c.send('DOM.querySelector',{nodeId:doc,selector})).nodeId;
      await c.send('DOM.setFileInputFiles',{nodeId,files:[path.resolve(options['--fitted-dir'],name)]});
    }
    await evaluate(c,"document.querySelector('#import').click()");
    await until(async()=>{if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(await evaluate(c,"document.querySelector('#status').textContent"));return evaluate(c,"document.querySelector('#status').textContent.includes('导入成功')");},'frozen report raw-text import');
    await evaluate(c,"document.querySelector('#run').click()");
    await until(async()=>{if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(await evaluate(c,"document.querySelector('#status').textContent"));return evaluate(c,"document.querySelector('#status').className==='success'");},'all frozen variants calculation',60000);
    assert.equal(await evaluate(c,"document.querySelector('#model-select').options.length"),3);
    await evaluate(c,"document.querySelector('#model-select').value='2';document.querySelector('#model-select').dispatchEvent(new Event('change'));document.querySelector('#model-select').scrollIntoView({block:'center'})");
    fittedCheck=await evaluate(c,"({job:new URLSearchParams(location.search).get('job'),models:document.querySelector('#model-select').options.length,selected:document.querySelector('#model-select').selectedOptions[0].textContent,rows:document.querySelectorAll('#edge-table tbody tr').length,audit:document.querySelector('#audit').textContent})");
    assert.match(fittedCheck.selected,/自由δ/);assert.equal(fittedCheck.rows,6);await snap(c,'07_frozen_models.png');
  }
  await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
  await evaluate(c,"document.querySelector('#example').value='selected';document.querySelector('#load-example').click()");
  await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#source-label').textContent.includes('十五实体')"),'business example preview');
  await evaluate(c,"document.querySelector('#run').click()");
  await until(async()=>{if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(await evaluate(c,"document.querySelector('#status').textContent"));return evaluate(c,"document.querySelector('#status').className==='success'");},'selected business plan calculation',60000);
  await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#tab-nodes').scrollIntoView({block:'start'});document.querySelector('button[data-node-index]').click()");
  assert.equal(await evaluate(c,"document.querySelectorAll('#node-table tbody tr').length"),9);
  await until(()=>evaluate(c,"document.querySelector('#node-detail').textContent.includes('step_id')"),'selected plan member mapping');
  await snap(c,'10_selected_business_nodes.png');
  const business=await evaluate(c,"({job:new URLSearchParams(location.search).get('job'),nodeRows:document.querySelectorAll('#node-table tbody tr').length,mapped:document.querySelector('#binding').textContent.includes('已关联成员')})");
  assert(business.mapped);
  await evaluate(c,"document.querySelector('#tab-structure').click();document.querySelector('#tab-structure').scrollIntoView({block:'start'})");
  assert.equal(await evaluate(c,"document.querySelectorAll('#structure-table tbody tr').length"),9);
  await snap(c,'12_business_structure.png');
  let capabilityStates=null;
  if(options['--capability-states']){
    await evaluate(c,"document.querySelector('#example').value='capabilities';document.querySelector('#load-example').click()");
    await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#source-label').textContent.includes('共享协调能力网')"),'shared capability source');
    await evaluate(c,"document.querySelector('#run').click()");
    await until(async()=>{if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(await evaluate(c,"document.querySelector('#status').textContent"));return evaluate(c,"document.querySelector('#status').className==='success'");},'shared capability FDNA',60000);
    const id=await evaluate(c,"new URLSearchParams(location.search).get('job')");
    const result=await fetch(new URL('/experiment-lab/edge-analysis/jobs/'+id+'/report.json',base)).then(r=>r.json());const job=result.jobs[0];
    const states=Object.values(job.model_snapshot.mapping.sidecar.capability_instances),shared=states.filter(s=>s.subject==='C_shared');
    assert.equal(states.length,7);assert.equal(shared.length,1);assert.equal(shared[0].task_references.length,3);
    assert.equal(job.structure.graph_summary.weak_components.length,1);
    const responses=job.nodes_analysis.records.filter(r=>r.id===shared[0].id&&r.fraction===0);
    assert.equal(responses.length,2);assert(responses.every(r=>Object.keys(job.weights).every(n=>r.per_node_loss[n]>0)));
    assert.match(await evaluate(c,"document.querySelector('#binding').textContent"),/成员＋能力共用节点/);
    await evaluate(c,"document.querySelector('#network').scrollIntoView({block:'center'})");await snap(c,'19_capability_state_network.png');
    const index=job.model_snapshot.model.nodes.map(n=>n.id).sort().indexOf(shared[0].id);
    await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#tab-nodes').scrollIntoView({block:'start'});document.querySelector('[data-node-index=\""+index+"\"]').click()");
    await until(()=>evaluate(c,"document.querySelectorAll('#node-detail tbody tr').length===2"),'shared capability responses');
    assert.match(await evaluate(c,"document.querySelector('#node-semantics-note').textContent"),/其他能力/);
    await snap(c,'20_capability_state_degradation.png');
    assert(await evaluate(c,"document.documentElement.scrollWidth<=innerWidth+1"),'Shared capability desktop page must not overflow');
    await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
    await evaluate(c,"document.querySelector('#tab-nodes').scrollIntoView({block:'start'})");
    assert(await evaluate(c,"document.documentElement.scrollWidth<=innerWidth+1"),'Shared capability mobile page must not overflow');
    await snap(c,'21_capability_state_mobile.png');
    await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
    capabilityStates={job:id,nodes:7,edges:6,components:1,shared_ability_nodes:1,task_references:3,all_tasks_respond:true};
  }
  let confluence=null;
  if(options['--confluence']){
    await evaluate(c,"document.querySelector('#example').value='confluence';document.querySelector('#load-example').click()");
    await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#source-label').textContent.includes('三任务分叉汇合')"),'confluence generated input');
    await evaluate(c,"document.querySelector('#run').click()");
    await until(async()=>{if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(await evaluate(c,"document.querySelector('#status').textContent"));return evaluate(c,"document.querySelector('#status').className==='success'");},'confluence numerical worker',60000);
    const id=await evaluate(c,"new URLSearchParams(location.search).get('job')");
    const report=await fetch(new URL('/experiment-lab/edge-analysis/jobs/'+id+'/report.json',base)).then(r=>r.json());
    const own=report.jobs[0];assert.equal(own.structure.graph_summary.weak_components.length,1);assert.equal(own.model_snapshot.model.edges.length,9);
    assert.equal(own.model_snapshot.mapping.sidecar.candidates.filter(c=>c.cross_chain_evidence&&c.exported).length,3);
    assert(await evaluate(c,"document.querySelectorAll('#network path[data-skip=true]').length>=1"),'Long shortcut must be visibly curved rather than hidden under the chain');
    await evaluate(c,"document.querySelector('#network').scrollIntoView({block:'center'})");await snap(c,'15_confluence_network.png');
    await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#tab-nodes').scrollIntoView({block:'start'});document.querySelector('button[data-node-index]').click()");
    await until(()=>evaluate(c,"document.querySelectorAll('#node-detail tbody tr').length===3"),'confluence downstream node evidence');
    await snap(c,'16_confluence_node.png');
    await evaluate(c,"document.querySelector('#tab-paths').click();document.querySelector('button[data-path]').click()");
    await until(()=>evaluate(c,"document.querySelectorAll('#path-detail tbody tr').length===3"),'confluence path evidence');
    await snap(c,'17_confluence_path.png');
    await evaluate(c,"document.querySelector('#tab-structure').click();document.querySelector('#tab-structure').scrollIntoView({block:'start'})");
    await snap(c,'18_confluence_structure.png');
    confluence={job:id,nodes:own.model_snapshot.model.nodes.length,edges:9,components:1,paths:own.paths.paths.length,cross_chain_edges:3};
  }
  await evaluate(c,"document.querySelector('#import-panel').open=true;document.querySelector('#input-kind').value='topology';document.querySelector('#input-kind').dispatchEvent(new Event('change'))");
  const structureDoc=(await c.send('DOM.getDocument')).root.nodeId;
  for(const selector of ['#config-file','#samples-file','#mapping-file']){
    const nodeId=(await c.send('DOM.querySelector',{nodeId:structureDoc,selector})).nodeId;
    await c.send('DOM.setFileInputFiles',{nodeId,files:[]});
  }
  const topologyInput=(await c.send('DOM.querySelector',{nodeId:structureDoc,selector:'#input-file'})).nodeId;
  await c.send('DOM.setFileInputFiles',{nodeId:topologyInput,files:[path.resolve('data/fdna/graph_analysis/topology.json')]});
  await evaluate(c,"document.querySelector('#import').click()");
  await until(()=>evaluate(c,"document.querySelector('#status').textContent.includes('导入成功')"),'pure topology preview');
  assert.equal(await evaluate(c,"document.querySelector('#run').disabled"),true,'Pure topology cannot execute FDNA');
  await evaluate(c,"document.querySelector('#structure-run').click()");
  await until(async()=>{if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(await evaluate(c,"document.querySelector('#status').textContent"));return evaluate(c,"document.querySelector('#status').className==='success'");},'standalone structure worker',60000);
  assert.match(await evaluate(c,"document.querySelector('#result-origin').textContent"),/FDNA/);
  assert.equal(await evaluate(c,"document.querySelectorAll('#structure-table tbody tr').length"),5);
  assert.match(await evaluate(c,"document.querySelector('#structure-binding').textContent"),/不可用/);
  const structuralJob=await evaluate(c,"new URLSearchParams(location.search).get('job')");
  const structuralReport=await fetch(new URL('/experiment-lab/edge-analysis/jobs/'+structuralJob+'/report.json',base)).then(r=>r.json());
  assert.equal(structuralReport.fdna_executed,false);assert.equal(structuralReport.jobs[0].structure.policy.weighted,false);
  const structuralZip=await fetch(new URL('/experiment-lab/edge-analysis/jobs/'+structuralJob+'/bundle.zip',base));assert.equal(structuralZip.status,200);
  await c.send('Page.navigate',{url:new URL('/experiment-lab/edge-analysis?job='+structuralJob,base).href});
  await until(()=>evaluate(c,"document.querySelector('#status')?.className==='success'"),'standalone restore without recomputation');
  await evaluate(c,"document.querySelector('#tab-structure').scrollIntoView({block:'start'});document.querySelector('button[data-structure-node]').click()");
  await snap(c,'13_standalone_structure.png');
  await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await evaluate(c,"document.querySelector('#tab-structure').scrollIntoView({block:'start'})");
  assert(await evaluate(c,"document.documentElement.scrollWidth<=innerWidth+1"),'Structure mobile page must not overflow');
  await snap(c,'14_structure_mobile.png');
  const errors=c.events.filter(e=>e.method==='Runtime.exceptionThrown');assert.deepEqual(errors,[],'No uncaught JS exception');
  const runPosts=c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST'&&e.params.request.url.endsWith('/api/run')).length;
  assert.equal(runPosts,(options['--fitted-dir']?4:3)+(options['--confluence']?1:0)+(options['--capability-states']?1:0),'Only explicit runs start tasks, including one standalone structure task');
  const report={status:'passed',method:'isolated_headless_Edge_CDP',base_url:base.href,job_id:first.job,checked_at_utc:new Date().toISOString(),
    first_run:first,business_case:business,confluence,capabilityStates,standalone_structure:{job:structuralJob,fdna_executed:false,download_status:structuralZip.status},download_checks:downloads,mobile,actual_run_posts:runPosts,fitted_report_import:fittedCheck,
    checks:['unweighted structural metrics and FDNA comparison','upstream closeness and comparison fraction/population switches','structural node highlighting','independent topology task without FDNA','standalone downloads and reload','structure mobile layout','node rankings and details','node fractions and common populations','mobile node layout','selected business plan and member mapping','workspace entry','preview without calculation','real subprocess and audit','edge details','fraction switch','path details','joint loss','charts','ZIP and JSON download','dirty result binding','JSON import','explicit target requirement','reload without recomputation','mobile layout','no uncaught JS exceptions'],
    limitation:'Native browser and desktop tool runtimes could not initialize; screenshots inspected separately.'};
  await fs.writeFile(path.join(output,'browser_check.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
}finally{
  if(endpoint){try{const control=await connect(endpoint);await control.send('Browser.close');}catch{}}
  if(child.exitCode===null)await new Promise(resolve=>{const timer=setTimeout(()=>{if(child.exitCode===null)child.kill();resolve();},2000);child.once('exit',()=>{clearTimeout(timer);resolve();});});
  for(const ws of sockets)if(ws.readyState===WebSocket.OPEN)ws.close();
}
