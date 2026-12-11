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
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'initial mode');
 await evaluate(c,"document.querySelector('#stage').value='migration';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-scoped-migration-request-1.0')"),'full migration request');
 assert.equal(c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length,0);
 await evaluate(c,"globalThis.migrationOriginal=document.querySelector('#input').value;document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#migration-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'actual complete chains, joint selection and independent reference',300000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#migration-chains tbody tr').length"),144);
 assert.equal(await evaluate(c,"document.querySelectorAll('#migration-selected tbody tr').length"),3);
 assert.equal(await evaluate(c,"document.querySelectorAll('#migration-standby tbody tr').length"),9);
 const download=await evaluate(c,"document.querySelector('#migration-download').href");
 const metadata=await evaluate(c,"fetch(document.querySelector('#migration-download').href).then(r=>{if(!r.ok)throw Error('export');return r.json();}).then(r=>({status:r.status,newCounts:r.chain_comparison.new_counts,nets:r.chain_comparison.new_feasible_networks,sameChains:r.chain_comparison.same_chain_set,sameNets:r.chain_comparison.same_feasible_network_set,score:r.score_comparison.new_network_score,maxScoreDifference:r.score_comparison.max_chain_score_difference,sameStandby:r.score_comparison.same_static_standby_physical_options,reference:r.verification.optimization.new.reference_combinations,proved:r.verification.optimization.new.optimality_verified,fullCandidateCount:Object.keys(r.new_team.candidates).length,sourcePhysicalMode:r.new_team.input_snapshot.scene.policies.physical_resource_mode,reuseScope:r.new_team.input_snapshot.scene.policies.reuse_identity_scope,fdna:r.recovery_fdna}))");
 assert.equal(metadata.status,'optimization_compared');assert.deepEqual(metadata.newCounts,{'job-T14':56,'job-T32':60,'job-T36':28});assert.equal(metadata.nets,5118);assert.equal(metadata.sameChains,true);assert.equal(metadata.sameNets,true);assert.equal(metadata.maxScoreDifference,0);assert.equal(metadata.sameStandby,true);assert.equal(metadata.reference,94080);assert.equal(metadata.proved,true);assert.equal(metadata.fullCandidateCount,144);assert.equal(metadata.sourcePhysicalMode,'shared_equipment_v1');assert.equal(metadata.reuseScope,'component');assert.equal(metadata.fdna,'not_run');assert(Math.abs(metadata.score-.6262585267336361)<1e-12);
 assert.equal(await fetch(new URL('/physical-input/migration-artifacts/not-a-valid-id/report.json',base)).then(r=>r.status),404);
 await evaluate(c,"document.querySelector('#migration-results').scrollIntoView()");await snap(c,'01_comparison.png');
 await evaluate(c,"document.querySelector('#migration-chains').scrollIntoView()");await snap(c,'02_full_chains.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await evaluate(c,"document.querySelector('#migration-results').scrollIntoView()");
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width,JSON.stringify(width));await snap(c,'03_mobile.png');
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(migrationOriginal);for(const s of v.screening_request.physical_states){s.available=null;s.origin='unassigned';s.source_refs=[];s.basis='';}f.value=JSON.stringify(v);f.dispatchEvent(new Event('input'));}");
 assert.equal(await evaluate(c,"document.querySelector('#migration-results').hidden"),true);assert.equal(await evaluate(c,"document.querySelector('#migration-download').hasAttribute('href')"),false);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#migration-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'unknown states block full chains',120000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#migration-chains tbody tr').length"),0);
 const blocked=await evaluate(c,"fetch(document.querySelector('#migration-download').href).then(r=>r.json()).then(r=>({status:r.status,team:r.new_team,optimization:r.new_optimization,blockers:r.blockers.length}))");
 assert.equal(blocked.status,'blocked');assert.equal(blocked.team,null);assert.equal(blocked.optimization,null);assert(blocked.blockers>0);
 for(const [mode,version] of [['screening','physical-scoped-screening-request-1.0'],['scoped-owl','physical-scoped-owl-request-1.0'],['scoping','physical-scoping-request-1.0'],['intake','physical-migration-intake-1.0'],['optimization','physical-optimization-input-1.0'],['chains','physical-chain-input-1.0'],['candidates','physical-candidate-input-1.0']]){
  await evaluate(c,`document.querySelector('#stage').value=${JSON.stringify(mode)};document.querySelector('#stage').dispatchEvent(new Event('change'))`);
  await until(()=>evaluate(c,`!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes(${JSON.stringify(version)})`),'old mode '+mode);
 }
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',metadata,download,blocked,checks:['no automatic computation','actual new and legacy full chains','144 complete candidates and three selected chains','5118 feasible networks','independent 94080-combination optimum reference','static standby comparison','full report download','artifact path rejection','unknown states block chains and scores','mobile containment','dirty invalidation','previous seven modes','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
