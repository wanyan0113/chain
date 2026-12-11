// Isolated headless Edge: real computation, case switching, restore and layout.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
const options={};for(let i=2;i<process.argv.length;i+=2)options[process.argv[i]]=process.argv[i+1];
for(const key of ['--browser','--profile','--output-dir','--url'])assert(options[key]);
const base=new URL(options['--url']);assert.equal(base.hostname,'127.0.0.1');
const output=path.resolve(options['--output-dir']),profile=path.resolve(options['--profile']);assert.notEqual(output,profile);
for(const dir of [output,profile]){try{assert.equal((await fs.readdir(dir)).length,0);}catch(e){if(e.code!=='ENOENT')throw e;}await fs.mkdir(dir,{recursive:true});}
const child=spawn(options['--browser'],['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-background-networking','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
let endpoint='';child.stderr.on('data',data=>{const match=String(data).match(/DevTools listening on (ws:\/\/[^\s]+)/);if(match)endpoint=match[1];});
const sockets=[];
async function until(fn,label,timeout=60000){const end=Date.now()+timeout;while(Date.now()<end){if(await fn())return;await new Promise(r=>setTimeout(r,180));}throw Error('Timed out: '+label);}
async function connect(url){const ws=new WebSocket(url);await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});});sockets.push(ws);let id=0;const pending=new Map(),events=[];
 ws.addEventListener('message',event=>{const value=JSON.parse(event.data);if(!value.id){events.push(value);return;}const item=pending.get(value.id);if(item){pending.delete(value.id);clearTimeout(item.timer);value.error?item.reject(Error(JSON.stringify(value.error))):item.resolve(value.result);}});
 return {events,send(method,params={}){return new Promise((resolve,reject)=>{const current=++id,timer=setTimeout(()=>{pending.delete(current);reject(Error(method));},20000);pending.set(current,{resolve,reject,timer});ws.send(JSON.stringify({id:current,method,params}));});}};
}
async function evaluate(c,expression){const result=await c.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(result.exceptionDetails)throw Error(JSON.stringify(result.exceptionDetails));return result.result.value;}
async function snap(c,name){const result=await c.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await fs.writeFile(path.join(output,name),Buffer.from(result.data,'base64'));}
try {
 await until(()=>endpoint,'browser startup');const remote=new URL(endpoint),targets=await fetch(`http://${remote.host}/json/list`).then(r=>r.json());
 const c=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);await c.send('Page.enable');await c.send('Runtime.enable');await c.send('Network.enable');
 await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
 await c.send('Page.navigate',{url:new URL('/physical-input/lab',base).href});
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'first-step compatibility');
 await evaluate(c,"document.querySelector('#stage').value='optimization';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-optimization-input-1.0')"),'optimization input');
 const posts=()=>c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length;
 assert.equal(posts(),0);await evaluate(c,"globalThis.baseOptimizationInput=document.querySelector('#input').value;document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#optimization-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'real joint optimization and independent reference',120000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#optimization-candidates tbody tr').length"),16);
 assert.equal(await evaluate(c,"document.querySelectorAll('#optimization-selected tbody tr').length"),2);
 assert.equal(await evaluate(c,"document.querySelectorAll('#optimization-pools tbody tr').length"),2);
 assert(await evaluate(c,"document.querySelector('#individual-summary').textContent.includes('资源冲突')"));
 const metadata=await evaluate(c,"fetch(document.querySelector('#optimization-download').href).then(r=>r.json()).then(d=>({status:d.result.status,optimality:d.result.optimality,reference:d.result.optimization_verification.reference_combinations,feasible:d.result.optimization_verification.reference_feasible,score:d.result.optimization_report.network.score,greedyFeasible:d.result.individual_comparison.jointly_feasible,verified:d.verification.status}))");
 assert.deepEqual(metadata,{status:'selected',optimality:'candidate_set_optimum',reference:64,feasible:4,score:.5,greedyFeasible:false,verified:'passed'});
 await evaluate(c,"document.querySelector('#optimization-results').scrollIntoView()");await snap(c,'01_joint_selection.png');
 await evaluate(c,"document.querySelector('#optimization-candidates').scrollIntoView()");await snap(c,'02_frozen_candidate_scores.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate(c,"document.querySelector('#optimization-results').scrollIntoView()");
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width,JSON.stringify(width));await snap(c,'03_mobile.png');
 // No stage quality is supplied: keep all source chains and block all scoring.
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(baseOptimizationInput);v.quality_policy.mode='explicit_stage_quality';v.quality_policy.profiles=[];f.value=JSON.stringify(v,null,2);f.dispatchEvent(new Event('input'));}");
 assert.equal(await evaluate(c,"document.querySelector('#optimization-results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#optimization-download').hasAttribute('href')"),false);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{assert.equal(await evaluate(c,"document.querySelector('#status').className==='error'"),false);return evaluate(c,"!document.querySelector('#optimization-results').hidden");},'blocked quality output',120000);
 const blocked=await evaluate(c,"fetch(document.querySelector('#optimization-download').href).then(r=>r.json()).then(d=>({status:d.result.status,pool:Object.keys(d.result.optimization_report.source_report.candidates).length,hasEvaluation:'evaluation' in d.result.optimization_report}))");
 assert.deepEqual(blocked,{status:'blocked',pool:16,hasEvaluation:false});assert.equal(await evaluate(c,"document.querySelectorAll('#optimization-candidates tbody tr').length"),0);
 // A production search cap remains unproven even when the reference is complete.
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(baseOptimizationInput);v.max_network_nodes=1;f.value=JSON.stringify(v,null,2);f.dispatchEvent(new Event('input'));document.querySelector('#run').click();}");
 await until(async()=>{assert.equal(await evaluate(c,"document.querySelector('#status').className==='error'"),false);return evaluate(c,"!document.querySelector('#optimization-results').hidden");},'budget proof boundary',120000);
 const budget=await evaluate(c,"fetch(document.querySelector('#optimization-download').href).then(r=>r.json()).then(d=>({optimality:d.result.optimality,verifiedOptimum:d.result.optimization_verification.optimality_verified}))");
 assert.deepEqual(budget,{optimality:'not_proven',verifiedOptimum:false});
 await evaluate(c,"document.querySelector('#stage').value='chains';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-chain-input-1.0')&&!document.querySelector('#input').value.includes('physical-optimization-input-1.0')"),'second-step compatibility');
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',metadata,checks:['three-step navigation','preview without computation','actual inference, chain scoring and joint optimization','full frozen pools','individual best conflicts','JSON export and independent reference','desktop and mobile tables','editing invalidates stale results','missing quality preserves chains and blocks scores','search budget remains unproven','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
