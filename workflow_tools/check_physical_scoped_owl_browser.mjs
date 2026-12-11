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
 await evaluate(c,"document.querySelector('#stage').value='scoped-owl';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-scoped-owl-request-1.0')"),'scoped owl request');
 assert.equal(c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length,0);
 await evaluate(c,"globalThis.originalOWL=document.querySelector('#input').value;document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#scoped-owl-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'actual HermiT new/legacy and replay',120000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#scoped-owl-components tbody tr').length"),22);
 assert.equal(await evaluate(c,"document.querySelectorAll('#scoped-owl-equipment tbody tr').length"),15);
 assert.equal(await evaluate(c,"document.querySelectorAll('#scoped-owl-tasks tbody tr').length"),3);
 const metadata=await evaluate(c,"fetch(document.querySelector('#scoped-owl-download').href).then(r=>r.json()).then(d=>({summary:d.result.summary,status:d.result.status,engine:d.result.owl_reasoning.engine,compared:d.result.comparison.same_component_capabilities,tasks:d.result.comparison.same_task_requirements,executable:d.result.executable,verification:d.verification.status,support:d.result.equipment.find(e=>e.physical_id==='physical-201').supporting_components}))");
 assert.equal(metadata.engine,'HermiT');assert.equal(metadata.status,'evidence_computed');assert.equal(metadata.compared,true);assert.equal(metadata.tasks,true);assert.equal(metadata.executable,false);assert.equal(metadata.verification,'passed');
 assert.equal(metadata.summary.component_capability_pairs,26);assert.equal(metadata.summary.component_differences,0);
 assert.deepEqual(metadata.support,{'urn:declared-work:demo-v1:AirAct':['A68'],'urn:declared-work:demo-v1:Dispatch':['D101']});
 await evaluate(c,"document.querySelector('#scoped-owl-results').scrollIntoView()");await snap(c,'01_component_capabilities.png');
 await evaluate(c,"document.querySelector('#scoped-owl-equipment').scrollIntoView()");await snap(c,'02_physical_support.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate(c,"document.querySelector('#scoped-owl-results').scrollIntoView()");
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width,JSON.stringify(width));await snap(c,'03_mobile.png');
 // Missing controller fact must not be supplied from the legacy D101 role.
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(originalOWL);delete v.scope_request.source.scene.artifacts.find(a=>a.id==='D101').attributes.is_controller;f.value=JSON.stringify(v);f.dispatchEvent(new Event('input'));}");
 assert.equal(await evaluate(c,"document.querySelector('#scoped-owl-results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#scoped-owl-download').hasAttribute('href')"),false);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#scoped-owl-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'missing attribute remains unknown',120000);
 const missing=await evaluate(c,"fetch(document.querySelector('#scoped-owl-download').href).then(r=>r.json()).then(d=>d.result.components.find(c=>c.component_id==='D101'))");
 assert.equal(missing.proven_capabilities.length,0);assert.equal(missing.unknown_required_inputs.length,1);assert(missing.unproven_capabilities.includes('urn:declared-work:demo-v1:Dispatch'));
 for(const [mode,version] of [['scoping','physical-scoping-request-1.0'],['intake','physical-migration-intake-1.0'],['optimization','physical-optimization-input-1.0'],['chains','physical-chain-input-1.0'],['candidates','physical-candidate-input-1.0']]){
  await evaluate(c,`document.querySelector('#stage').value=${JSON.stringify(mode)};document.querySelector('#stage').dispatchEvent(new Event('change'))`);
  await until(()=>evaluate(c,`!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes(${JSON.stringify(version)})`),'old mode '+mode);
 }
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',metadata,checks:['no automatic computation','actual scoped and legacy HermiT with replay','22 component and 15 physical rows','three actual task requirements','physical component witnesses','JSON export','mobile containment','missing attribute not replaced by role','dirty invalidation','previous five modes','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
